"""The API document the iOS and Android apps generate their types from (ADR 0047 part 8).

The break it catches: a route added, removed or changed without the committed document
(``backend/contract/openapi.hosted.json``) following, so the apps' types silently drift from the
server; an export that differs from run to run (so the check could never pass), or that depends on
the environment; a breaking change (an operation removed, a request field or parameter newly
required) that the compatibility check lets through, or an additive one it refuses.
"""

from __future__ import annotations

import copy
import json

import pytest

from scripts import export_openapi


@pytest.fixture(scope="module")
def built() -> dict:
    return export_openapi.build_document()


def test_the_committed_document_is_the_api_as_built(built) -> None:
    committed = export_openapi.SNAPSHOT.read_text(encoding="utf-8")
    assert committed == export_openapi.render(built), (
        "backend/contract/openapi.hosted.json is not the API as built: run "
        "`python scripts/export_openapi.py` in backend/ and commit the result")


def test_the_export_is_the_same_every_time_whatever_the_environment(built, monkeypatch) -> None:
    for name, value in (("EXPOSE_API_DOCS", "true"), ("OIDC_NATIVE_CLIENT_ID", ""),
                        ("PADDLE_API_KEY", ""), ("PADDLE_WEBHOOK_SECRET", ""),
                        ("DEPLOYMENT_MODE", "local"), ("AI_CONSENT_VERSION", "7")):
        monkeypatch.setenv(name, value)
    assert export_openapi.render(export_openapi.build_document()) == export_openapi.render(built)


def test_the_document_holds_every_route_a_first_app_build_needs(built) -> None:
    """Every switchable router is mounted for the export: the apps' sign-in and configuration,
    consent, the reader's routes and Paddle's (which the apps never call, but the document is the
    whole hosted API)."""
    paths = built["paths"]
    for path, method in (
            ("/api/auth/native/start", "post"), ("/api/auth/native/session", "post"),
            ("/api/auth/native/create", "post"), ("/api/client/config", "get"),
            ("/api/auth/session", "get"), ("/api/auth/logout", "post"),
            ("/api/consent/ai", "get"), ("/api/consent/ai", "put"),
            ("/api/books", "get"), ("/api/books", "post"), ("/api/books/{book_id}/epub", "get"),
            ("/api/books/{book_id}/position", "put"), ("/api/books/{book_id}/read-page", "put"),
            ("/api/books/{book_id}/ask/stream", "post"), ("/api/reader/ask/stream", "post"),
            ("/api/account/export", "get"), ("/api/account/delete", "post"),
            ("/api/billing/plan", "get"), ("/api/billing/checkout", "post")):
        assert method in paths.get(path, {}), (method, path)
    # The native routes read their bodies themselves; the document still describes them.
    session = paths["/api/auth/native/session"]["post"]["requestBody"]["content"]
    assert set(session["application/json"]["schema"]["required"]) == {
        "attempt", "id_token", "device_id"}
    # Every reference in the document leads somewhere (a generator stops at one that does not).
    def refs(node):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from ([value] if key == "$ref" else refs(value))
        elif isinstance(node, list):
            for value in node:
                yield from refs(value)
    assert not [ref for ref in refs(built)
                if ref.rsplit("/", 1)[1] not in built["components"]["schemas"]]
    # The public pages are HTML for browsers, never part of the apps' API.
    assert not [path for path in paths if not path.startswith("/api/")]
    # Docstrings are for maintainers: editing one is no API change (and Python 3.12 and 3.13
    # dedent them differently).
    assert not [operation for item in paths.values() for operation in item.values()
                if "description" in operation]
    assert not [name for name, schema in built["components"]["schemas"].items()
                if "description" in schema]


def _with_operation(document: dict, path: str, method: str, operation: dict) -> dict:
    changed = copy.deepcopy(document)
    changed.setdefault("paths", {}).setdefault(path, {})[method] = operation
    return changed


def _body(required: list[str], properties: dict) -> dict:
    return {"requestBody": {"required": True, "content": {"application/json": {
        "schema": {"$ref": "#/components/schemas/In"}}}},
            "components": {"In": {"type": "object", "required": required,
                                  "properties": properties}}}


def _document(required: list[str], properties: dict, parameters=()) -> dict:
    shape = _body(required, properties)
    return {"paths": {"/api/thing": {"put": {"requestBody": shape["requestBody"],
                                             "parameters": list(parameters)}}},
            "components": {"schemas": shape["components"]}}


def test_a_breaking_change_is_found_and_an_additive_one_is_not() -> None:
    old = _document(["name"], {"name": {"type": "string"},
                               "nested": {"$ref": "#/components/schemas/Nested"}})
    old["components"]["schemas"]["Nested"] = {"type": "object", "required": [],
                                              "properties": {"x": {"type": "string"}}}
    assert export_openapi.breaking_changes(old, old) == []

    # Additive: a new optional field, a new operation, a parameter that stays optional.
    grown = copy.deepcopy(old)
    grown["components"]["schemas"]["In"]["properties"]["colour"] = {"type": "string"}
    grown = _with_operation(grown, "/api/new", "get", {"responses": {}})
    grown["paths"]["/api/thing"]["put"]["parameters"] = [
        {"in": "query", "name": "page", "required": False}]
    assert export_openapi.breaking_changes(old, grown) == []

    # Breaking: a field newly required (top level and nested), a parameter newly required, a
    # media type no longer taken, an operation removed.
    stricter = copy.deepcopy(old)
    stricter["components"]["schemas"]["In"]["required"] = ["name", "colour", "nested"]
    stricter["components"]["schemas"]["Nested"]["required"] = ["x"]
    stricter["paths"]["/api/thing"]["put"]["parameters"] = [
        {"in": "query", "name": "page", "required": True}]
    assert export_openapi.breaking_changes(old, stricter) == [
        "PUT /api/thing: application/json field colour is now required",
        "PUT /api/thing: application/json field nested is now required",
        "PUT /api/thing: application/json field nested.x is now required",
        "PUT /api/thing: parameter query:page is now required"]
    moved = copy.deepcopy(old)
    content = moved["paths"]["/api/thing"]["put"]["requestBody"]["content"]
    content["multipart/form-data"] = content.pop("application/json")
    assert export_openapi.breaking_changes(old, moved) == [
        "PUT /api/thing: application/json is no longer accepted"]
    assert export_openapi.breaking_changes(old, {"paths": {}}) == ["PUT /api/thing: removed"]


def test_the_command_checks_the_committed_document_and_compatibility(
        built, tmp_path, monkeypatch, capsys) -> None:
    assert export_openapi.main(["--check"]) == 0
    stale = tmp_path / "openapi.hosted.json"
    stale.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(export_openapi, "SNAPSHOT", stale)
    assert export_openapi.main(["--check"]) == 1
    assert "is not the API as built" in capsys.readouterr().err

    # The API as built is compatible with itself, and not with one that had a route it lacks.
    same = tmp_path / "same.json"
    same.write_text(json.dumps(built), encoding="utf-8")
    assert export_openapi.main(["--compatible-with", str(same)]) == 0
    wider = _with_operation(built, "/api/gone", "get", {"responses": {}})
    old = tmp_path / "old.json"
    old.write_text(json.dumps(wider), encoding="utf-8")
    assert export_openapi.main(["--compatible-with", str(old)]) == 1
    assert "GET /api/gone: removed" in capsys.readouterr().err
