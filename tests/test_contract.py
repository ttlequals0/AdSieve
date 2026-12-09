"""
Contract tests: the checked-in OpenAPI file, and the fixtures against the app's models.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import fastapi
import fastapi.routing
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api.admin_auth import require_admin
from app.api.deps import get_settings
from app.core.database import Database, SqliteDatabase, get_db
from app.main import app
from app.models import (
    ad_scopes,
    admin,
    common,
    health,
    patterns,
    quota,
    shows,
    sponsors,
    stats,
    sync,
    votes,
)
from app.models.common import ADMIN_CONTRACT_VERSION, CONTRACT_VERSION, ErrorCode, ErrorResponse
from tests.script_loader import load_script
from tests.write_helpers import SETTINGS

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "contract"
FIXTURES = CONTRACT / "fixtures"
INDEX = json.loads((FIXTURES / "index.json").read_text(encoding="ascii"))
ADMIN_INDEX = json.loads((FIXTURES / "admin-index.json").read_text(encoding="ascii"))
ENTRIES: list[dict[str, Any]] = INDEX["fixtures"] + ADMIN_INDEX["fixtures"]
MODELS = {
    name: obj
    for module in (
        admin,
        ad_scopes,
        common,
        health,
        patterns,
        quota,
        shows,
        sponsors,
        stats,
        sync,
        votes,
    )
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
    return load_script("generate_openapi")


def read_document(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads((CONTRACT / name).read_text(encoding="ascii"))
    return document


def operation_ids(document: dict[str, Any]) -> list[str]:
    return [op["operationId"] for item in document["paths"].values() for op in item.values()]


def test_openapi_files_are_current(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["generate_openapi.py", "--check"])
    assert generator().main() == 0, capsys.readouterr().out


def test_generator_check_flags_a_stale_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = generator()
    monkeypatch.setattr(sys, "argv", ["generate_openapi.py", "--check"])
    for attr, name in (("CLIENT_TARGET", "openapi.json"), ("ADMIN_TARGET", "admin-openapi.json")):
        stale = tmp_path / name
        stale.write_text("{}\n", encoding="ascii")
        with monkeypatch.context() as patch:
            patch.setattr(module, attr, stale)
            assert module.main() == 1
        assert f"contract/{name} is out of date" in capsys.readouterr().out


def test_contract_versions_agree() -> None:
    assert INDEX["contract_version"] == CONTRACT_VERSION
    assert ADMIN_INDEX["admin_contract_version"] == ADMIN_CONTRACT_VERSION
    assert read_document("openapi.json")["info"]["version"] == CONTRACT_VERSION
    assert read_document("admin-openapi.json")["info"]["version"] == ADMIN_CONTRACT_VERSION


def test_every_route_is_in_exactly_one_document() -> None:
    client, admin = (
        operation_ids(read_document("openapi.json")),
        operation_ids(read_document("admin-openapi.json")),
    )
    assert client and admin
    assert not set(client) & set(admin)
    assert sorted(client + admin) == sorted(operation_ids(app.openapi()))


def test_the_admin_document_is_exactly_the_bearer_guarded_routes() -> None:
    admin, client = read_document("admin-openapi.json"), read_document("openapi.json")
    for document, guarded in ((admin, True), (client, False)):
        for item in document["paths"].values():
            for op in item.values():
                assert bool(op.get("security")) is guarded, op["operationId"]
    assert {"HTTPBearer"} == set(admin["components"]["securitySchemes"])
    assert "securitySchemes" not in client["components"]


def test_the_client_document_holds_no_admin_schema() -> None:
    client, admin = read_document("openapi.json"), read_document("admin-openapi.json")
    only_admin = set(admin["components"]["schemas"]) - set(client["components"]["schemas"])
    assert only_admin
    # Every client schema is reachable from a client route.
    used = set(re.findall(r"#/components/schemas/([A-Za-z0-9_.-]+)", json.dumps(client)))
    assert used == set(client["components"]["schemas"])


def test_a_route_of_the_admin_router_goes_to_the_admin_document_whatever_its_path() -> None:
    module = generator()
    probe = FastAPI()
    odd = APIRouter(dependencies=[Depends(require_admin)])

    @odd.get("/ops/odd", operation_id="odd_admin_route")
    async def odd_route() -> dict[str, str]:
        return {}

    @probe.get("/admin/looks-admin", operation_id="open_route")
    async def open_route() -> dict[str, str]:
        return {}

    probe.include_router(odd)
    client, admin = module.split_routes(probe.routes)
    assert operation_ids(module.build(probe, admin, admin=True)) == ["odd_admin_route"]
    assert operation_ids(module.build(probe, client, admin=False)) == ["open_route"]


def test_the_route_split_fails_loudly_when_fastapi_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = generator()
    only_open = FastAPI()
    only_guarded = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @only_open.get("/open", operation_id="only_open")
    async def open_route() -> dict[str, str]:
        return {}

    guarded = APIRouter(dependencies=[Depends(require_admin)])

    @guarded.get("/guarded", operation_id="only_guarded")
    async def guarded_route() -> dict[str, str]:
        return {}

    only_guarded.include_router(guarded)
    with pytest.raises(RuntimeError, match=r"\d+ client and 0 admin"):
        module.split_routes(only_open.routes)
    with pytest.raises(RuntimeError, match=r"0 client and 1 admin"):
        module.split_routes(only_guarded.routes)
    monkeypatch.delattr(fastapi.routing, "iter_route_contexts")
    with pytest.raises(RuntimeError, match=rf"FastAPI {fastapi.__version__}.*missing"):
        module.split_routes(app.routes)


def test_shared_schemas_are_identical_in_both_documents() -> None:
    client = read_document("openapi.json")["components"]["schemas"]
    admin = read_document("admin-openapi.json")["components"]["schemas"]
    for name in client.keys() & admin.keys():
        assert client[name] == admin[name], name


def test_fixture_indexes_follow_the_documents() -> None:
    for entries, document in (
        (INDEX["fixtures"], read_document("openapi.json")),
        (ADMIN_INDEX["fixtures"], read_document("admin-openapi.json")),
    ):
        assert entries
        assert {e["operation_id"] for e in entries} <= set(operation_ids(document))


def test_every_route_status_has_a_fixture() -> None:
    have = {(e["operation_id"], e["status"]) for e in ENTRIES}
    for op, info in OPS.items():
        for status in info["responses"]:
            if status == 405:
                continue  # shared answer, pinned by test_every_operation_documents_the_405_answer
            assert (op, status) in have, f"{op} {status} has no fixture"
    for e in ENTRIES:
        info = OPS[e["operation_id"]]
        assert e["status"] in info["responses"], f"{e['operation_id']} {e['status']}"
        assert (e["method"], e["route"]) == (info["method"], info["path"])


def test_every_operation_documents_the_405_answer() -> None:
    for name in ("openapi.json", "admin-openapi.json"):
        for path, methods in read_document(name)["paths"].items():
            for method, op in methods.items():
                response = op["responses"]["405"]
                where = f"{name} {method} {path}"
                schema = response["content"]["application/json"]["schema"]
                assert schema["$ref"] == "#/components/schemas/ErrorResponse", where
                assert "Allow" in response["headers"], where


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
