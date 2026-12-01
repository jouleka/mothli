"""The hosted API's OpenAPI document, exported the same way every time (ADR 0047).

The iOS and Android apps generate their API types from this document. It is never served: hosted
mode keeps ``/openapi.json`` off (``EXPOSE_API_DOCS``). It is built here, without a server or a
database, from the app exactly as hosted mode mounts it, with every switchable router on (native
sign-in, Paddle's routes), and committed at ``backend/contract/openapi.hosted.json``. CI fails
when a route change is not reflected in the committed file, and refuses a pull request that
breaks what a released app relies on (see ``breaking_changes``).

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
        "paddle_environment": "sandbox",
        "paddle_webhook_secret": "pdl_ntfset_" + "placeholder" * 3,
        "paddle_price_monthly": "pri_" + "a" * 26,
        "paddle_price_yearly": "pri_" + "b" * 26,
        "paddle_api_key": "_".join(("pdl", "sdbx", "apikey", "placeholder" * 4)),
        "paddle_client_token": "test_" + "placeholder" * 2,
        "paddle_checkout_url": "https://reader.invalid/",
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


def _required_fields(document: dict, schema: dict | None, prefix: str = "",
                     depth: int = 0) -> set[str]:
    """Every field a request must carry, as dotted paths, through nested objects."""
    schema = _resolve(document, schema)
    found = set()
    if depth > 8:
        return found
    for name in schema.get("required", []):
        path = f"{prefix}{name}"
        found.add(path)
        found |= _required_fields(document, schema.get("properties", {}).get(name),
                                  path + ".", depth + 1)
    return found


def _operations(document: dict) -> dict[tuple[str, str], dict]:
    return {(method.upper(), path): operation
            for path, item in document.get("paths", {}).items()
            for method, operation in item.items() if method in _HTTP_METHODS}


def _request(document: dict, operation: dict) -> tuple[bool, dict[str, set[str]], set[str]]:
    """(whether a body is required, each body media type's required fields, the required
    parameters as ``in:name``)."""
    body = operation.get("requestBody") or {}
    fields = {media: _required_fields(document, content.get("schema"))
              for media, content in body.get("content", {}).items()}
    parameters = {f"{item.get('in')}:{item.get('name')}"
                  for item in operation.get("parameters", []) if item.get("required")}
    return bool(body.get("required")), fields, parameters


def breaking_changes(old: dict, new: dict) -> list[str]:
    """What in ``new`` would break a client built against ``old`` (ADR 0047 part 8: paths
    are unversioned and changes are additive only): an operation removed, a request body
    newly required or a media type no longer taken, and a request field or parameter newly
    required. Responses are not described by the routes yet, so they are not compared."""
    found = []
    before, after = _operations(old), _operations(new)
    for key in sorted(before):
        method, path = key
        if key not in after:
            found.append(f"{method} {path}: removed")
            continue
        was_required, was_fields, was_parameters = _request(old, before[key])
        is_required, is_fields, is_parameters = _request(new, after[key])
        if is_required and not was_required:
            found.append(f"{method} {path}: a request body is now required")
        for media, fields in sorted(was_fields.items()):
            if media not in is_fields:
                found.append(f"{method} {path}: {media} is no longer accepted")
                continue
            for field in sorted(is_fields[media] - fields):
                found.append(f"{method} {path}: {media} field {field} is now required")
        for parameter in sorted(is_parameters - was_parameters):
            found.append(f"{method} {path}: parameter {parameter} is now required")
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
