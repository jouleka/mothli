"""The ``X-Mothli-Client`` header the native apps send on every request (ADR 0047).

    X-Mothli-Client: platform=ios; version=1.4.0; build=57; update=embedded; runtime=<fingerprint>

It says which build of which app is asking, so an old build can be told to update (HTTP 426,
``app/main.py`` ``_ClientVersionGate``) and a bearer token is only looked up for its own platform
(``app/hosted/auth/api.py``). It is not a security boundary: a client that lies about it only
lies about its compatibility. The web sends no such header, and a request without one is never
refused for it.

The grammar is strict: at most 256 bytes; ``key=value`` pairs separated by ``;`` with optional
spaces; each key at most once; ``platform``, ``version`` and ``build`` required; keys this server
does not know are ignored (so the apps may add some). Anything else is not a header at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from starlette.datastructures import Headers

CLIENT_HEADER = "X-Mothli-Client"
MAX_HEADER_BYTES = 256
PLATFORMS = ("ios", "android")

_PAIR = re.compile(r"([a-z][a-z0-9_]{0,31})=([A-Za-z0-9._+|-]{1,128})")
_VERSION = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6}){0,3}")
_BUILD = re.compile(r"[0-9]{1,9}")
_UPDATE = re.compile(r"embedded|[A-Za-z0-9-]{1,64}")
_RUNTIME = re.compile(r"[A-Za-z0-9._+-]{1,128}")


@dataclass(frozen=True, slots=True)
class ClientInfo:
    platform: str
    version: str
    build: int
    update: str | None = None
    runtime: str | None = None


def parse_client_value(value: str) -> ClientInfo | None:
    """One header value, or None when it does not follow the grammar exactly."""
    if not value or len(value.encode("utf-8", errors="replace")) > MAX_HEADER_BYTES:
        return None
    fields: dict[str, str] = {}
    for part in value.split(";"):
        match = _PAIR.fullmatch(part.strip(" "))
        if match is None or match[1] in fields:
            return None
        fields[match[1]] = match[2]
    platform, version, build = fields.get("platform"), fields.get("version"), fields.get("build")
    if platform not in PLATFORMS or version is None or build is None:
        return None
    if not _VERSION.fullmatch(version) or not _BUILD.fullmatch(build):
        return None
    update, runtime = fields.get("update"), fields.get("runtime")
    if update is not None and not _UPDATE.fullmatch(update):
        return None
    if runtime is not None and not _RUNTIME.fullmatch(runtime):
        return None
    return ClientInfo(platform=platform, version=version, build=int(build), update=update,
                      runtime=runtime)


def client_header_present(headers: Headers) -> bool:
    return CLIENT_HEADER.lower() in headers


def parse_client_header(headers: Headers) -> ClientInfo | None:
    """The request's client, or None: no header, more than one, or one not in the grammar."""
    values = headers.getlist(CLIENT_HEADER)
    if len(values) != 1:
        return None
    return parse_client_value(values[0])
