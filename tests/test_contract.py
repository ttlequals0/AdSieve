"""
Contract tests: the checked-in OpenAPI file, and the fixtures against the app's models.
"""

import importlib.util
import json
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
from app.models.common import CONTRACT_VERSION, ErrorCode, ErrorResponse
from tests.write_helpers import SETTINGS

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract"
FIXTURES = CONTRACT / "fixtures"
INDEX = json.loads((FIXTURES / "index.json").read_text(encoding="ascii"))
ENTRIES: list[dict[str, Any]] = INDEX["fixtures"]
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


def test_openapi_file_is_current() -> None:
    spec = importlib.util.spec_from_file_location(
        "generate_openapi", ROOT / "scripts" / "generate_openapi.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    on_disk = (CONTRACT / "openapi.json").read_text(encoding="ascii")
    assert on_disk == module.render(), "run scripts/generate_openapi.py"


def test_contract_version_agrees() -> None:
    assert INDEX["contract_version"] == CONTRACT_VERSION
    assert (
        json.loads((CONTRACT / "openapi.json").read_text())["info"]["version"] == CONTRACT_VERSION
    )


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
        "index.json"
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
