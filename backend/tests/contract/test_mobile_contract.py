"""The API document the iOS and Android apps generate their types from (ADR 0047 part 8).

The break it catches: a route added, removed or changed without the committed document
(``backend/contract/openapi.hosted.json``) following, so the apps' types silently drift from the
server; an export that differs from run to run (so the check could never pass), or that depends on
the environment; a breaking change the compatibility check lets through (each kind it knows is
tested on its own: a request made invalid, an answer losing a field or changing its type), or an
additive one it refuses.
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
                        ("APPLE_BUNDLE_ID", ""), ("GOOGLE_PLAY_PACKAGE", ""),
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


def test_the_document_holds_what_the_apps_sell_the_plan_with(built) -> None:
    """ADR 0058: the purchase route with its body (the product may be null or left out: the
    store names the plan) and its refusals by code, the plan with who pays, every source and
    the app's store section, and the plan's ending with the store sources (optional there: an
    older server sends none)."""
    purchase = built["paths"]["/api/billing/store/purchases"]["post"]
    body = purchase["requestBody"]["content"]["application/json"]["schema"]
    assert set(body["required"]) == {"store", "reference"}
    assert body["additionalProperties"] is False
    assert body["properties"]["store"]["enum"] == ["apple", "google"]
    assert body["properties"]["product"]["anyOf"] == [
        {"enum": ["monthly", "yearly"], "type": "string"}, {"type": "null"}]
    codes = {status: answer["content"]["application/json"]["schema"]["properties"]["detail"][
        "properties"]["code"]["enum"] for status, answer in purchase["responses"].items()
        if status in ("409", "422", "429", "502", "503")}
    # The app finishes a purchase on 200, on 409 purchase_other_account and on 422
    # purchase_invalid, and keeps it on anything else: a body or a reference that judges no
    # purchase, a store that could not be asked, and the route's own bounds (told to wait).
    assert codes == {"409": ["purchase_other_account"],
                     "422": ["purchase_invalid", "request_invalid"],
                     "429": ["purchase_rate_limited"],
                     "502": ["store_unreachable"],
                     "503": ["store_busy"]}
    assert set(purchase["responses"]) == {"200", "403", "409", "413", "422", "429", "502",
                                          "503"}
    schemas = built["components"]["schemas"]
    plan = {"$ref": "#/components/schemas/PlanOut"}
    assert purchase["responses"]["200"]["content"]["application/json"]["schema"] == plan
    assert built["paths"]["/api/billing/plan"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"] == plan
    assert set(schemas["PlanOut"]["required"]) == {
        "state", "why", "plan", "next_date", "subscribed", "cancel_scheduled",
        "payment_retrying", "paid_by", "sources", "manage", "checkout", "store"}
    assert set(schemas["PlanSourceOut"]["required"]) == {
        "provider", "plan", "renews", "next_date", "retrying", "manage_at"}
    assert set(schemas["StoreOut"]["required"]) == {
        "products", "account_token", "can_buy", "why_not"}
    assert schemas["StoreOut"]["properties"]["why_not"]["anyOf"][0]["enum"] == [
        "paying", "ai_consent", "deleting"]
    assert set(schemas["GoogleProductsOut"]["required"]) == {"subscription", "monthly", "yearly"}
    assert built["paths"]["/api/billing/ending"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"] == {"$ref": "#/components/schemas/EndingOut"}
    assert set(schemas["EndingOut"]["required"]) == {"wont_renew", "ends"}
    assert schemas["EndingOut"]["properties"]["sources"]["items"] == {
        "$ref": "#/components/schemas/PlanSourceOut"}


def _with_operation(document: dict, path: str, method: str, operation: dict) -> dict:
    changed = copy.deepcopy(document)
    changed.setdefault("paths", {}).setdefault(path, {})[method] = operation
    return changed


THING = "PUT /api/thing:"
BODY = "request application/json body"
ANSWER = "answer 200 application/json"
_DELETE = object()

IN = {"type": "object", "additionalProperties": False, "required": ["version"],
      "properties": {
          "version": {"type": "integer", "minimum": 1, "maximum": 100},
          "decision": {"type": "string", "enum": ["granted", "declined", "withdrawn"]},
          "note": {"anyOf": [{"type": "string", "maxLength": 50}, {"type": "null"}]},
          "nested": {"$ref": "#/components/schemas/Nested"},
          "tags": {"type": "array", "items": {"type": "string"}}}}
NESTED = {"type": "object", "required": [], "properties": {"x": {"type": "string"}}}
OUT = {"type": "object", "required": ["state", "count"],
       "properties": {"state": {"type": "string", "enum": ["new", "paying"]},
                      "count": {"type": "integer"},
                      "current": {"anyOf": [{"$ref": "#/components/schemas/Nested"},
                                            {"type": "null"}]}}}
PAGE = {"in": "query", "name": "page", "required": False,
        "schema": {"type": "integer", "minimum": 0}}


def _old() -> dict:
    """One operation as FastAPI writes them: its body and answer behind references, a
    parameter, and a nested model used by both."""
    operation = {"requestBody": {"required": True, "content": {"application/json": {
        "schema": {"$ref": "#/components/schemas/In"}}}}, "parameters": [copy.deepcopy(PAGE)],
        "responses": {"200": {"description": "ok", "content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/Out"}}}}}}
    return {"paths": {"/api/thing": {"put": operation}},
            "components": {"schemas": {"In": copy.deepcopy(IN), "Out": copy.deepcopy(OUT),
                                       "Nested": copy.deepcopy(NESTED)}}}


def _changed(change) -> list[str]:
    old = _old()
    new = copy.deepcopy(old)
    change(new["components"]["schemas"], new["paths"]["/api/thing"]["put"])
    return export_openapi.breaking_changes(old, new)


def _set(path: str, value):
    """A change: set (or, with ``_DELETE``, remove) a dotted path under the schemas."""
    def change(schemas, _operation):
        *parents, last = path.split(".")
        node = schemas
        for part in parents:
            node = node[int(part)] if isinstance(node, list) else node[part]
        if value is _DELETE:
            del node[last]
        else:
            node[last] = value
    return change


def _parameter(**change):
    return lambda _schemas, operation: operation["parameters"][0]["schema"].update(change)


def _media(_schemas, operation):
    content = operation["requestBody"]["content"]
    content["multipart/form-data"] = content.pop("application/json")


@pytest.mark.parametrize(("change", "expected"), [
    # Requests: anything that makes a request valid before invalid now.
    (_set("In.properties.decision.enum", ["granted", "declined"]),
     f"{THING} {BODY}.decision no longer accepts ['\"withdrawn\"']"),
    (_set("In.properties.version.type", "string"),
     f"{THING} {BODY}.version type is now ['string'] (was ['integer'])"),
    (_set("In.properties.version.maximum", 1),
     f"{THING} {BODY}.version maximum is now 1 (was 100)"),
    (_set("In.properties.version.minimum", 2),
     f"{THING} {BODY}.version minimum is now 2 (was 1)"),
    (_set("In.properties.tags.items.maxLength", 10),
     f"{THING} {BODY}.tags[] maxLength is now 10 (was None)"),
    (_set("In.properties.note.anyOf.0.maxLength", 20),
     f"{THING} {BODY}.note maxLength is now 20 (was 50)"),
    (_set("In.properties.note.anyOf", [{"type": "string"}]),
     f"{THING} {BODY}.note type is now ['string'] (was ['null', 'string'])"),
    (_set("In.properties.decision.pattern", "^g"),
     f"{THING} {BODY}.decision pattern is now '^g' (was None)"),
    (_set("Nested.properties.x.format", "uuid"),
     f"{THING} {BODY}.nested.x format is now 'uuid' (was None)"),
    (_set("In.properties.version", _DELETE),
     f"{THING} {BODY}.version was removed and is now refused"),
    (_set("In.required", ["version", "decision"]), f"{THING} {BODY}.decision is now required"),
    (_set("Nested.required", ["x"]), f"{THING} {BODY}.nested.x is now required"),
    (_set("Nested.additionalProperties", False),
     f"{THING} {BODY}.nested no longer accepts fields it does not name"),
    (_set("In.properties.version.multipleOf", 2),
     f"{THING} {BODY}.version multipleOf is now 2 (was None)"),
    (_set("In.properties.tags.uniqueItems", True), f"{THING} {BODY}.tags items must now be unique"),
    (_parameter(maximum=5), f"{THING} parameter query:page maximum is now 5 (was None)"),
    (_parameter(type="string"),
     f"{THING} parameter query:page type is now ['string'] (was ['integer'])"),
    (lambda _schemas, operation: operation["parameters"][0].update(required=True),
     f"{THING} parameter query:page is now required"),
    (_media, f"{THING} application/json is no longer accepted"),
    # Answers: anything an app could have relied on, removed or in another type.
    (_set("Out.properties.count", _DELETE), f"{THING} {ANSWER}.count was removed"),
    (_set("Out.properties.count.type", "string"),
     f"{THING} {ANSWER}.count type is now ['string'] (was ['integer'])"),
    (_set("Out.properties.count.type", ["integer", "null"]),
     f"{THING} {ANSWER}.count type is now ['integer', 'null'] (was ['integer'])"),
    (_set("Out.required", ["state"]), f"{THING} {ANSWER}.count may now be missing"),
    (_set("Nested.properties", {}), f"{THING} {ANSWER}.current.x was removed"),
    (lambda _schemas, operation: operation["responses"].pop("200"),
     f"{THING} answer 200 application/json was removed"),
])
def test_each_kind_of_breaking_change_is_found(change, expected) -> None:
    found = _changed(change)
    assert expected in found, found


@pytest.mark.parametrize("change", [
    _set("In.properties.decision.enum", ["granted", "declined", "withdrawn", "maybe"]),
    _set("In.properties.version.maximum", 1000),
    _set("In.properties.version.minimum", 0),
    _set("In.properties.version.type", ["integer", "string"]),
    _set("In.properties.version.type", "number"),
    _set("In.properties.colour", {"type": "string"}),
    _set("In.additionalProperties", True),
    _set("In.properties.note.anyOf.0.maxLength", 500),
    _set("Out.properties.extra", {"type": "string"}),
    _set("Out.properties.state.enum", ["new", "paying", "ended"]),
    _set("Out.required", ["state", "count", "current"]),
    lambda _schemas, operation: operation["parameters"].append(
        {"in": "query", "name": "sort", "required": False, "schema": {"type": "string"}}),
])
def test_an_additive_change_is_not_a_break(change) -> None:
    assert _changed(change) == []


def test_removing_an_operation_is_a_break_and_adding_one_is_not() -> None:
    old = _old()
    assert export_openapi.breaking_changes(old, {"paths": {}}) == ["PUT /api/thing: removed"]
    assert export_openapi.breaking_changes(
        old, _with_operation(old, "/api/new", "get", {"responses": {}})) == []


def test_the_api_as_built_catches_the_reviewed_probes(built) -> None:
    """The four changes to PUT /api/consent/ai's body the first version of the check let
    through, made to the document as built."""
    for edit, expected in (
            (lambda body: body["properties"]["decision"].update(enum=["granted", "declined"]),
             "decision no longer accepts"),
            (lambda body: body["properties"]["version"].update(type="string"),
             "version type is now ['string']"),
            (lambda body: body["properties"]["version"].update(maximum=1),
             "version maximum is now 1"),
            (lambda body: body["properties"].pop("version"), "version was removed")):
        new = copy.deepcopy(built)
        edit(new["components"]["schemas"]["AIConsentIn"])
        found = export_openapi.breaking_changes(built, new)
        assert [line for line in found if line.startswith("PUT /api/consent/ai:")
                and expected in line], found
    assert export_openapi.breaking_changes(built, built) == []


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
