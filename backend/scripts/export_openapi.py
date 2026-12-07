"""The hosted API's OpenAPI document, exported the same way every time (ADR 0047).

The iOS and Android apps generate their API types from this document. It is never served: hosted
mode keeps ``/openapi.json`` off (``EXPOSE_API_DOCS``). It is built here, without a server or a
database, from the app exactly as hosted mode mounts it, with every switchable router on (native
sign-in, Paddle's routes, the store purchase route), and committed at
``backend/contract/openapi.hosted.json``. CI fails when a route change is not reflected in the
committed file, and refuses a pull request that breaks what a released app relies on (see
``breaking_changes``).

    python scripts/export_openapi.py            # write the committed file
    python scripts/export_openapi.py --check    # exit 1 if it is not the API as built
    python scripts/export_openapi.py --compatible-with OLD.json
                                                # exit 1 if the API as built breaks OLD.json

The settings below are placeholders: nothing is connected to, nothing secret is read, and the
process environment cannot change which routes are mounted (every setting that does is given).
Routes' and models' docstrings are left out of the document: they are written for the people who
maintain this code, so editing one is not an API change, and Python 3.13 began dedenting them
itself, so the same code would otherwise export differently under 3.12 and 3.13.
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import sys
from pathlib import Path

# Run as a file (python scripts/export_openapi.py), the app package is one folder up.
BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

SNAPSHOT = BACKEND / "contract" / "openapi.hosted.json"
_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "head", "options")


def _placeholders() -> dict:
    """Hosted settings that mount every router and connect to nothing. Made-up values, shaped
    only as the settings' own checks require; none is, or resembles, a real credential."""
    nowhere = "postgresql://unused.invalid/mothli"
    return {
        "_env_file": None,
        "deployment_mode": "hosted",
        "expose_api_docs": False,
        "hosted_auth_dsn": nowhere,
        "hosted_tenant_dsn": nowhere,
        "hosted_billing_dsn": nowhere,
        "oidc_issuer": "https://sign-in.invalid/",
        "oidc_client_id": "openapi-export-web",
        "oidc_client_secret": "openapi-export-placeholder",
        "oidc_redirect_uri": "https://reader.invalid/api/auth/callback",
        "trusted_hosts": "reader.invalid",
        # ADR 0047: the apps' sign-in and launch configuration exist only with these.
        "oidc_native_client_id": "openapi-export-native",
        "native_attempt_key": base64.b64encode(b"\0" * 32).decode("ascii"),
        # ADR 0045: Paddle's message route and its four writes exist only with these.
        "operator_legal_name": "Placeholder Operator",
        "operator_country": "Placeholder",
        "operator_contact_email": "contact@reader.invalid",
        "freemius_mode": "sandbox", "freemius_public_key": "placeholder",
        "freemius_secret_key": "placeholder", "freemius_api_key": "placeholder",
        "paddle_environment": "sandbox",
        "paddle_webhook_secret": "pdl_ntfset_" + "placeholder" * 3,
        "paddle_price_monthly": "pri_" + "a" * 26,
        "paddle_price_yearly": "pri_" + "b" * 26,
        "paddle_api_key": "_".join(("pdl", "sdbx", "apikey", "placeholder" * 4)),
        "paddle_client_token": "test_" + "placeholder" * 2,
        "paddle_checkout_url": "https://reader.invalid/",
        # ADR 0058: the store purchase route exists only with a store's settings. No key file
        # is read: that happens at startup, and no lifespan runs here.
        "apple_iap_issuer_id": "00000000-0000-4000-8000-000000000000",
        "apple_iap_key_id": "PLACEHOLD0",
        "apple_iap_key_path": "/nonexistent/apple.p8",
        "apple_bundle_id": "invalid.placeholder.reader",
        "apple_product_monthly": "placeholder.monthly",
        "apple_product_yearly": "placeholder.yearly",
        "google_play_credentials_path": "/nonexistent/google.json",
        "google_play_package": "invalid.placeholder.reader",
        "google_play_subscription": "placeholder",
        "google_play_base_monthly": "monthly",
        "google_play_base_yearly": "yearly",
    }


def build_document() -> dict:
    """The OpenAPI document of the hosted app with every router mounted. No lifespan runs, so
    nothing is opened or connected to."""
    from app.config import Settings
    from app.main import create_app

    document = copy.deepcopy(create_app(Settings(**_placeholders())).openapi())
    for item in document.get("paths", {}).values():
        for method, operation in item.items():
            if method in _HTTP_METHODS:
                operation.pop("description", None)
    for schema in document.get("components", {}).get("schemas", {}).values():
        schema.pop("description", None)
    return document


def render(document: dict) -> str:
    """One canonical text for a document: keys sorted, two-space indents, a final newline."""
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


# ---- what a released app relies on -----------------------------------------------------------
#
# An app is built against one document and stays installed for months. A change breaks it when a
# request it sends would now be refused, or an answer it reads may now lack something it relied
# on or carry it in another type. Request models refuse unknown fields (``extra="forbid"``), so
# on the request side even removing an optional field breaks an app that still sends it.

_LOWER_BOUNDS = ("minimum", "exclusiveMinimum", "minLength", "minItems", "minProperties")
_UPPER_BOUNDS = ("maximum", "exclusiveMaximum", "maxLength", "maxItems", "maxProperties")
_JSON_TYPES = {bool: "boolean", int: "integer", float: "number", str: "string",
               type(None): "null", list: "array", dict: "object"}


def _resolve(document: dict, schema: dict | None) -> dict:
    """A schema with a local ``$ref`` followed (``#/components/schemas/<name>``)."""
    seen = set()
    while isinstance(schema, dict) and "$ref" in schema and schema["$ref"] not in seen:
        ref = schema["$ref"]
        seen.add(ref)
        if not ref.startswith("#/components/schemas/"):
            break
        schema = document.get("components", {}).get("schemas", {}).get(ref.rsplit("/", 1)[1])
    return schema if isinstance(schema, dict) else {}


def _alternatives(document: dict, schema: dict) -> list[dict]:
    return [_resolve(document, item) for item in schema.get("anyOf", schema.get("oneOf", []))]


def _types(document: dict, schema: dict | None) -> frozenset[str] | None:
    """The JSON types a schema allows, or None for any type."""
    schema = _resolve(document, schema)
    alternatives = _alternatives(document, schema)
    if alternatives:
        found: set[str] = set()
        for item in alternatives:
            types = _types(document, item)
            if types is None:
                return None
            found |= types
        return frozenset(found)
    if "type" in schema:
        value = schema["type"]
        types = set(value if isinstance(value, list) else [value])
        return frozenset(types)
    values = _values(schema)
    if values is not None:
        return frozenset(_JSON_TYPES.get(type(value), "object") for value in values)
    if "properties" in schema:
        return frozenset({"object"})
    return None


def _values(schema: dict) -> set | None:
    """The values an ``enum`` or ``const`` allows (as JSON text), or None if not limited."""
    if "const" in schema:
        return {json.dumps(schema["const"], sort_keys=True)}
    if "enum" in schema:
        return {json.dumps(value, sort_keys=True) for value in schema["enum"]}
    return None


def _all_values(document: dict, schema: dict) -> set | None:
    """``_values`` across alternatives: None as soon as one alternative is not limited."""
    alternatives = _alternatives(document, schema)
    if not alternatives:
        return _values(schema)
    found: set = set()
    for item in alternatives:
        values = _all_values(document, item)
        if values is None:
            return None
        found |= values
    return found


def _pair_alternatives(document_old, old, document_new, new):
    """Alternatives to compare one by one: by index when both have the same number, else the one
    non-null alternative of each (``X | None``)."""
    before, after = _alternatives(document_old, old), _alternatives(document_new, new)
    if before and len(before) == len(after):
        return list(zip(before, after))

    def single(items, schema):
        if not items:
            return schema
        kept = [item for item in items if item.get("type") != "null"]
        return kept[0] if len(kept) == 1 else None

    one, two = single(before, old), single(after, new)
    return [] if one is None or two is None or (one is old and two is new) else [(one, two)]


def _request_breaks(old_doc: dict, old: dict | None, new_doc: dict, new: dict | None,
                    where: str, depth: int = 0) -> list[str]:
    """What makes a request valid under ``old`` invalid under ``new``."""
    old, new = _resolve(old_doc, old), _resolve(new_doc, new)
    found: list[str] = []
    if depth > 12:
        return found
    before, after = _types(old_doc, old), _types(new_doc, new)
    if after is not None and (before is None or not before <= after
                              and not (before == {"integer"} and "number" in after)):
        found.append(f"{where} type is now {sorted(after)} (was {sorted(before or ['any'])})")
    was, now = _all_values(old_doc, old), _all_values(new_doc, new)
    if now is not None:
        if was is None:
            found.append(f"{where} is now limited to {sorted(now)}")
        elif was - now:
            found.append(f"{where} no longer accepts {sorted(was - now)}")
    for key in _LOWER_BOUNDS:
        if key in new and (key not in old or new[key] > old[key]):
            found.append(f"{where} {key} is now {new[key]} (was {old.get(key)})")
    for key in _UPPER_BOUNDS:
        if key in new and (key not in old or new[key] < old[key]):
            found.append(f"{where} {key} is now {new[key]} (was {old.get(key)})")
    for key in ("pattern", "format", "multipleOf"):
        if key in new and new.get(key) != old.get(key):
            found.append(f"{where} {key} is now {new[key]!r} (was {old.get(key)!r})")
    if new.get("uniqueItems") is True and old.get("uniqueItems") is not True:
        found.append(f"{where} items must now be unique")
    if new.get("additionalProperties") is False and old.get("additionalProperties") is not False:
        found.append(f"{where} no longer accepts fields it does not name")
    for name in sorted(set(new.get("required", [])) - set(old.get("required", []))):
        found.append(f"{where}.{name} is now required")
    old_properties, new_properties = old.get("properties", {}), new.get("properties", {})
    for name in sorted(old_properties):
        if name in new_properties:
            found += _request_breaks(old_doc, old_properties[name], new_doc,
                                     new_properties[name], f"{where}.{name}", depth + 1)
        elif new.get("additionalProperties") is False:
            found.append(f"{where}.{name} was removed and is now refused")
    if "items" in old and "items" in new:
        found += _request_breaks(old_doc, old["items"], new_doc, new["items"], f"{where}[]",
                                 depth + 1)
    for one, two in _pair_alternatives(old_doc, old, new_doc, new):
        found += _request_breaks(old_doc, one, new_doc, two, where, depth + 1)
    return list(dict.fromkeys(found))


def _response_breaks(old_doc: dict, old: dict | None, new_doc: dict, new: dict | None,
                     where: str, depth: int = 0) -> list[str]:
    """What an app reading an answer under ``old`` may no longer find, or find in another type,
    under ``new``. New fields, and new values of an enum, are not counted."""
    old, new = _resolve(old_doc, old), _resolve(new_doc, new)
    found: list[str] = []
    if depth > 12:
        return found
    before, after = _types(old_doc, old), _types(new_doc, new)
    if before is not None and (after is None or not after <= before):
        found.append(f"{where} type is now {sorted(after or ['any'])} (was {sorted(before)})")
    old_properties, new_properties = old.get("properties", {}), new.get("properties", {})
    for name in sorted(set(old.get("required", [])) - set(new.get("required", []))):
        if name in new_properties:
            found.append(f"{where}.{name} may now be missing")
    for name in sorted(old_properties):
        if name not in new_properties:
            found.append(f"{where}.{name} was removed")
        else:
            found += _response_breaks(old_doc, old_properties[name], new_doc,
                                      new_properties[name], f"{where}.{name}", depth + 1)
    if "items" in old and "items" in new:
        found += _response_breaks(old_doc, old["items"], new_doc, new["items"], f"{where}[]",
                                  depth + 1)
    for one, two in _pair_alternatives(old_doc, old, new_doc, new):
        found += _response_breaks(old_doc, one, new_doc, two, where, depth + 1)
    return list(dict.fromkeys(found))


def _operations(document: dict) -> dict[tuple[str, str], dict]:
    return {(method.upper(), path): operation
            for path, item in document.get("paths", {}).items()
            for method, operation in item.items() if method in _HTTP_METHODS}


def _parameters(operation: dict) -> dict[str, dict]:
    return {f"{item.get('in')}:{item.get('name')}": item
            for item in operation.get("parameters", [])}


def _successes(operation: dict) -> dict[str, dict]:
    """Each 2xx answer's content, by ``status media``."""
    return {f"{status} {media}": content
            for status, answer in operation.get("responses", {}).items()
            if str(status).startswith("2")
            for media, content in (answer.get("content") or {}).items()}


def breaking_changes(old: dict, new: dict) -> list[str]:
    """What in ``new`` would break an app built against ``old`` (ADR 0047 part 8: paths are
    unversioned and changes are additive only).

    Requests: an operation removed; a body newly required or a media type no longer taken; a
    field or parameter newly required; a field removed where unknown fields are refused; a type
    narrowed or changed; enum values removed (or a field newly limited to some); a bound added or
    tightened (minimum, maximum and their exclusive forms, lengths, item and property counts); a
    pattern, format or multipleOf added or changed; items newly required to be unique; unknown
    fields newly refused. Answers (2xx, as far as the
    routes describe them): an answer or media type removed; a field removed or no longer always
    there; a type changed or widened (null included). Compared through objects, arrays and
    ``X | None`` alternatives, by name."""
    found = []
    before, after = _operations(old), _operations(new)
    for key in sorted(before):
        method, path = key
        if key not in after:
            found.append(f"{method} {path}: removed")
            continue
        here = f"{method} {path}:"
        was, now = before[key], after[key]
        was_body, now_body = was.get("requestBody") or {}, now.get("requestBody") or {}
        if now_body.get("required") and not was_body.get("required"):
            found.append(f"{here} a request body is now required")
        now_content = now_body.get("content", {})
        for media, content in sorted(was_body.get("content", {}).items()):
            if media not in now_content:
                found.append(f"{here} {media} is no longer accepted")
                continue
            found += [f"{here} {line}" for line in _request_breaks(
                old, content.get("schema"), new, now_content[media].get("schema"),
                f"request {media} body")]
        was_parameters, now_parameters = _parameters(was), _parameters(now)
        for name, parameter in sorted(now_parameters.items()):
            if parameter.get("required") and not was_parameters.get(name, {}).get("required"):
                found.append(f"{here} parameter {name} is now required")
            if name in was_parameters:
                found += [f"{here} {line}" for line in _request_breaks(
                    old, was_parameters[name].get("schema"), new, parameter.get("schema"),
                    f"parameter {name}")]
        was_answers, now_answers = _successes(was), _successes(now)
        for answer, content in sorted(was_answers.items()):
            if answer not in now_answers:
                found.append(f"{here} answer {answer} was removed")
                continue
            found += [f"{here} {line}" for line in _response_breaks(
                old, content.get("schema"), new, now_answers[answer].get("schema"),
                f"answer {answer}")]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="exit 1 if the committed file is not the API as built")
    mode.add_argument("--compatible-with", type=Path, metavar="OLD",
                      help="exit 1 if the API as built breaks the document OLD")
    args = parser.parse_args(argv)
    text = render(build_document())
    if args.check:
        if not SNAPSHOT.exists() or SNAPSHOT.read_text(encoding="utf-8") != text:
            print(f"{SNAPSHOT.name} is not the API as built. Run "
                  "`python scripts/export_openapi.py` in backend/ and commit the result.",
                  file=sys.stderr)
            return 1
        return 0
    if args.compatible_with is not None:
        old = json.loads(args.compatible_with.read_text(encoding="utf-8"))
        problems = breaking_changes(old, json.loads(text))
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            print("These changes break apps built against the earlier API. Add a new path "
                  "instead, and keep the old one (ADR 0047 part 8).", file=sys.stderr)
        return 1 if problems else 0
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
