"""
Contract tests: the checked-in OpenAPI file, and the fixtures against the app's models.
"""

import importlib.util
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.deps import get_settings
from app.core.database import Database, SqliteDatabase, get_db
from app.main import app
from app.models import ad_scopes, admin, common, health, patterns, shows, sync, votes
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION, ErrorCode, ErrorResponse
from tests.write_helpers import SETTINGS

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract"
FIXTURES = CONTRACT / "fixtures"
INDEX = json.loads((FIXTURES / "index.json").read_text(encoding="ascii"))
ADMIN_INDEX = json.loads((FIXTURES / "admin-index.json").read_text(encoding="ascii"))
ENTRIES: list[dict[str, Any]] = INDEX["fixtures"] + ADMIN_INDEX["fixtures"]
MODELS = {
    name: obj
    for module in (admin, ad_scopes, common, health, patterns, shows, sync, votes)
    for name, obj in vars(module).items()
    if isinstance(obj, type) and issubclass(obj, BaseModel)
}


def operations() -> dict[str, dict[str, Any]]:
    """operationId -> method, path and {status: response model} from the generated OpenAPI."""
    ops: dict[str, dict[str, Any]] = {}
    for path, methods in app.openapi()["paths"].items():
        for method, op in methods.items():
            responses = {}
            for status, response in op["responses"].items():
                ref = response["content"]["application/json"]["schema"]["$ref"]
                responses[int(status)] = MODELS[ref.rsplit("/", 1)[1]]
            ops[op["operationId"]] = {
                "method": method.upper(),
                "path": path,
                "responses": responses,
            }
    return ops


OPS = operations()


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="ascii"))
    return data


def ids(entries: list[dict[str, Any]]) -> list[str]:
    return [f"{e['operation_id']}-{e['status']}-{e['name']}" for e in entries]


def generator() -> Any:
    spec = importlib.util.spec_from_file_location(
        "generate_openapi", ROOT / "scripts" / "generate_openapi.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_document(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((CONTRACT / name).read_text(encoding="ascii"))
    return document


def test_openapi_files_are_current() -> None:
    module = generator()
    assert (CONTRACT / "openapi.json").read_text(encoding="ascii") == module.render()
    assert (CONTRACT / "admin-openapi.json").read_text(encoding="ascii") == module.render_admin()


def test_generator_check_flags_a_stale_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = generator()
    monkeypatch.setattr(sys, "argv", ["generate_openapi.py", "--check"])
    assert module.main() == 0
    for attr, name in (("CLIENT_TARGET", "openapi.json"), ("ADMIN_TARGET", "admin-openapi.json")):
        stale = tmp_path / name
        stale.write_text("{}\n", encoding="ascii")
        with monkeypatch.context() as patch:
            patch.setattr(module, attr, stale)
            assert module.main() == 1
        assert name in capsys.readouterr().out


def test_contract_versions_agree() -> None:
    assert INDEX["contract_version"] == CONTRACT_VERSION
    assert ADMIN_INDEX["admin_contract_version"] == ADMIN_CONTRACT_VERSION
    assert read_document("openapi.json")["info"]["version"] == CONTRACT_VERSION
    assert read_document("admin-openapi.json")["info"]["version"] == ADMIN_CONTRACT_VERSION


def test_every_route_is_in_exactly_one_document() -> None:
    client = set(read_document("openapi.json")["paths"])
    admin = set(read_document("admin-openapi.json")["paths"])
    assert client and admin
    assert not client & admin
    assert client | admin == set(app.openapi()["paths"])
    assert not any(p == "/admin" or p.startswith("/admin/") for p in client)
    assert all(p.startswith("/admin/") for p in admin)


def test_admin_routes_cannot_reach_the_client_document() -> None:
    client = read_document("openapi.json")
    admin = read_document("admin-openapi.json")
    assert "securitySchemes" not in client["components"]
    assert "/admin" not in json.dumps(client)
    only_admin = set(admin["components"]["schemas"]) - set(client["components"]["schemas"])
    assert only_admin
    # Every client schema is reachable from a client route, and none is admin only.
    client_refs = set(re.findall(r"#/components/schemas/([A-Za-z0-9_.-]+)", json.dumps(client)))
    assert client_refs == set(client["components"]["schemas"])
    assert not client_refs & only_admin


def test_shared_schemas_are_identical_in_both_documents() -> None:
    client = read_document("openapi.json")["components"]["schemas"]
    admin = read_document("admin-openapi.json")["components"]["schemas"]
    for name in client.keys() & admin.keys():
        assert client[name] == admin[name], name


def test_fixture_indexes_split_by_document() -> None:
    assert all(not e["route"].startswith("/admin") for e in INDEX["fixtures"])
    assert ADMIN_INDEX["fixtures"]
    assert all(e["route"].startswith("/admin/") for e in ADMIN_INDEX["fixtures"])


def test_every_route_status_has_a_fixture() -> None:
    have = {(e["operation_id"], e["status"]) for e in ENTRIES}
    for op, info in OPS.items():
        for status in info["responses"]:
            assert (op, status) in have, f"{op} {status} has no fixture"
    for e in ENTRIES:
        info = OPS[e["operation_id"]]
        assert e["status"] in info["responses"], f"{e['operation_id']} {e['status']}"
        assert (e["method"], e["route"]) == (info["method"], info["path"])


def test_index_lists_every_file() -> None:
    listed = {e["request"] for e in ENTRIES} | {e["response"] for e in ENTRIES}
    on_disk = {p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*.json")} - {
        "index.json",
        "admin-index.json",
    }
    assert listed == on_disk
    assert len(listed) == 2 * len(ENTRIES)


@pytest.mark.parametrize("entry", ENTRIES, ids=ids(ENTRIES))
def test_response_fixture_parses(entry: dict[str, Any]) -> None:
    fixture = load(entry["response"])
    assert fixture["status"] == entry["status"]
    model = OPS[entry["operation_id"]]["responses"][entry["status"]]
    declared = OPS[entry["operation_id"]]["responses"]
    if entry["status"] >= 400 and model is not declared.get(200):
        assert model is ErrorResponse
    parsed = model.model_validate(fixture["body"])
    if isinstance(parsed, ErrorResponse):
        assert parsed.code in set(ErrorCode)
        if parsed.code == ErrorCode.rejected:
            assert parsed.reasons
        if parsed.code == ErrorCode.rate_limited:
            assert fixture["headers"]["Retry-After"] == str(parsed.retry_after)
    # Round trip: no field is dropped or defaulted silently.
    assert parsed.model_dump(mode="json", exclude_none=True) == _strip_none(fixture["body"])


def _strip_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_strip_none(v) for v in value]
    return value


@pytest.mark.parametrize("entry", ENTRIES, ids=ids(ENTRIES))
def test_request_fixture_against_app(entry: dict[str, Any]) -> None:
    request = load(entry["request"])
    kind = entry["request_kind"]
    if kind == "oversize":
        assert request["body"] is None and request["body_size_bytes"] > 16 * 1024
        return
    if kind == "unsized":
        assert request["body"] is None and "Content-Length" in request["body_note"]
        return
    if kind == "valid":
        return  # run end to end in the read, write and admin fixture tests
    path = entry["route"].format(**request["path_params"])

    async def empty_db() -> Database:
        return SqliteDatabase()

    app.dependency_overrides[get_db] = empty_db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    client = TestClient(app)
    response = client.request(
        entry["method"],
        path,
        headers=request["headers"],
        params=request["query"],
        json=request["body"],
    )
    app.dependency_overrides.clear()
    body = response.json()
    # The app itself refuses it, with the fixture's status and code.
    expected = load(entry["response"])
    assert response.status_code == entry["status"], body
    assert body["code"] == expected["body"]["code"]
    if "reasons" in expected["body"]:
        assert {r["field"] for r in body["reasons"]} == {
            r["field"] for r in expected["body"]["reasons"]
        }


def test_submit_and_sync_fixtures_cover_scripts() -> None:
    scripts: set[str] = set()
    for e in ENTRIES:
        if e["operation_id"] in ("submit_pattern", "get_changes") and e["status"] in (200, 201):
            text = json.dumps(load(e["request"]), ensure_ascii=False)
            text += json.dumps(load(e["response"]), ensure_ascii=False)
            scripts.update(
                unicodedata.name(c).split(" ")[0] for c in text if ord(c) > 127 and c.isalpha()
            )
    assert {"CYRILLIC", "ARABIC", "CJK", "LATIN", "HIRAGANA"} <= scripts


def test_fixture_files_are_ascii() -> None:
    for path in FIXTURES.rglob("*.json"):
        path.read_text(encoding="ascii")
