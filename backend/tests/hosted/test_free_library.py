"""The free library in hosted mode (ADR 0041 part 11), without a database: which routes each mode
mounts, and the fence around the one outbound fetch. The network is never reached: every fetch here
goes to an in-memory transport, and a test that forgot to give one fails instead of fetching."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app import classics
from app.api import classics as local_classics
from app.config import Settings
from app.hosted.tenant import classics as hosted_classics
from app.main import create_app
from tests.hosted.test_companion_read_map_postgres import hosted_settings

ENTRY = {"id": "158", "pg": 158}
MIRROR = "https://gutenberg.pglaf.org/cache/epub/158/pg158-images-3.epub"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse():
        pytest.fail("a test reached for the real network")

    monkeypatch.setattr(hosted_classics, "_transport", refuse)


def network(monkeypatch, handler) -> list[str]:
    seen = []

    def recorded(request):
        seen.append(str(request.url))
        return handler(request)

    monkeypatch.setattr(hosted_classics, "_transport", lambda: httpx.MockTransport(recorded))
    return seen


def classics_routes(app) -> dict[tuple[str, str], tuple[str, ...]]:
    """{(method, path): the route's tags} for every free-library route the app serves: the local
    router is tagged ``classics``, the hosted one ``hosted-library`` (the tenant inventory's tag)."""
    return {(method.upper(), path): tuple(operation["tags"])
            for path, operations in app.openapi()["paths"].items() if path.startswith("/api/classics")
            for method, operation in operations.items()}


def test_local_and_hosted_catalogue_routes_keep_separate_cover_storage(tmp_path):
    local = create_app(Settings(_env_file=None, allow_stub=True, data_dir=str(tmp_path / "data")))
    local_tag, hosted_tag = tuple(local_classics.router.tags), tuple(hosted_classics.router.tags)
    assert local_tag == ("classics",) and hosted_tag == ("hosted-library",)
    assert classics_routes(local) == {
        ("GET", "/api/classics"): local_tag,
        ("GET", "/api/classics/front"): local_tag,
        ("GET", "/api/classics/{classic_id}"): local_tag,
        ("GET", "/api/classics/{classic_id}/cover"): local_tag,
        ("POST", "/api/classics/covers/warm"): local_tag,
        ("POST", "/api/classics/{classic_id}"): local_tag,
    }
    hosted = create_app(hosted_settings("postgresql://unused.invalid/db", tmp_path / "objects"))
    assert classics_routes(hosted) == {
        ("GET", "/api/classics"): hosted_tag,
        ("GET", "/api/classics/front"): hosted_tag,
        ("GET", "/api/classics/{classic_id}"): hosted_tag,
        ("GET", "/api/classics/{classic_id}/cover"): hosted_tag,
        ("POST", "/api/classics/{classic_id}"): hosted_tag,
    }


def test_the_hosted_fetch_takes_the_book_from_the_mirror_only(monkeypatch):
    seen = network(monkeypatch, lambda request: httpx.Response(200, content=b"EPUBBYTES"))
    assert hosted_classics._download(ENTRY, 1000) == b"EPUBBYTES"
    assert seen == [MIRROR]


@pytest.mark.parametrize("location", [
    "https://evil.example/book.epub",
    "http://www.gutenberg.org/cache/epub/158/pg158.epub",
    "https://www.gutenberg.org:8443/x.epub",
    "https://user@www.gutenberg.org/x.epub",
    "https://gutenberg.org.evil.example/x.epub",
    "http://169.254.169.254/latest/meta-data/",
    "http://127.0.0.1:8000/api/books",
    "file:///etc/passwd",
])
def test_a_redirect_anywhere_but_the_reviewed_hosts_is_never_followed(monkeypatch, location):
    """The break it catches: a response from the source sending the server to another host, a
    plain-HTTP address, another port, an address with credentials, or the server's own network."""
    seen = network(monkeypatch, lambda request: httpx.Response(302, headers={"location": location}))
    with pytest.raises(classics.ClassicUnavailable, match="somewhere unexpected"):
        hosted_classics._download(ENTRY, 1000)
    assert seen == [MIRROR]


def test_an_address_pointing_off_the_reviewed_hosts_is_refused_before_any_request(monkeypatch):
    """The break it catches: a catalogue address (or a later edit of one) that is not on the
    reviewed hosts being fetched at all."""
    seen = network(monkeypatch, lambda request: httpx.Response(200, content=b"EPUBBYTES"))
    monkeypatch.setattr(classics, "_DOWNLOAD_URLS", ("https://books.evil.example/{pg}.epub",
                                                     "http://www.gutenberg.org/{pg}.epub"))
    with pytest.raises(classics.ClassicUnavailable, match="somewhere unexpected"):
        hosted_classics._download(ENTRY, 1000)
    assert seen == []


def test_the_hosted_fetch_uses_no_proxy_from_the_environment(monkeypatch):
    """The break it catches: an HTTPS_PROXY in the server's environment carrying the fetch past
    the client's own transport (and past the deadline), to a host nobody reviewed."""
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    seen = network(monkeypatch, lambda request: httpx.Response(200, content=b"EPUBBYTES"))
    assert hosted_classics._download(ENTRY, 1000) == b"EPUBBYTES"
    assert seen == [MIRROR]


def test_the_hosted_fetch_is_bounded_in_size_and_in_time(monkeypatch):
    """The break it catches: a download read past the upload limit, or one the source trickles
    out for ever, holding a server thread."""
    network(monkeypatch, lambda request: httpx.Response(200, content=b"x" * 2000))
    with pytest.raises(classics.ClassicTooLarge):
        hosted_classics._download(ENTRY, 1000)

    def trickle(request):
        def chunks():
            for _ in range(20):
                time.sleep(0.02)
                yield b"x"
        return httpx.Response(200, content=chunks())

    seen = network(monkeypatch, trickle)
    monkeypatch.setattr(hosted_classics, "FETCH_SECONDS", 0.1)
    started = time.monotonic()
    with pytest.raises(classics.ClassicUnavailable):
        hosted_classics._download(ENTRY, 1000)
    assert time.monotonic() - started < 1.0
    assert seen == [MIRROR]           # the deadline also stops the fallback address


def test_a_mirror_that_sends_slowly_leaves_the_rest_of_the_deadline_to_the_main_site(monkeypatch):
    """Round 2 M9: the mirror sent a 16.9 MB book at about 50 KB/s, a steady trickle no per-step
    timeout notices, so the whole deadline went on it and the main site, which sends the same
    file in seconds, was never asked; the reader got the proxy's 504 after 2 minutes."""
    def slow_mirror(request):
        if request.url.host != "gutenberg.pglaf.org":
            return httpx.Response(200, content=b"the book")

        def chunks():
            for _ in range(50):
                time.sleep(0.02)
                yield b"x"
        return httpx.Response(200, content=chunks())

    seen = network(monkeypatch, slow_mirror)
    monkeypatch.setattr(hosted_classics, "MIRROR_SECONDS", 0.1)
    started = time.monotonic()
    assert hosted_classics._download(ENTRY, 1000) == b"the book"
    assert time.monotonic() - started < 0.5
    assert seen == [MIRROR, "https://www.gutenberg.org/ebooks/158.epub3.images"]


class _Source(BaseHTTPRequestHandler):
    """A source on this machine that answers as ``server.ways`` says for the host the request was
    meant for: "stall" sends its headers and a first chunk, then nothing until the test ends;
    "flow" sends a chunk every 0.1 s for ``server.flowing`` seconds, then stalls, and "flow to
    close" does the same with no length, so the body ends where the connection closes; "hop"
    waits 0.3 s, then sends the reader back to the mirror; "book" sends the book."""

    def do_GET(self):
        way = self.server.ways[self.headers["x-meant-for"]]
        if way == "hop":
            time.sleep(0.3)
            self.send_response(302)
            self.send_header("Location", MIRROR)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if way != "flow to close":
            self.send_header("Content-Length", "8" if way == "book" else "100000")
        self.end_headers()
        if way == "book":
            self.wfile.write(b"the book")
            return
        flowing = time.monotonic() + (self.server.flowing if way.startswith("flow") else 0)
        while True:
            self.wfile.write(b"x" * 10)
            self.wfile.flush()
            if time.monotonic() >= flowing:
                break
            time.sleep(0.1)
        self.server.ended.wait(10)

    def log_message(self, *args):
        pass


class _ToSource(httpx.HTTPTransport):
    """The real network stack, sent to ``_Source`` on this machine instead of the source."""

    def __init__(self, port):
        super().__init__()
        self._port = port

    def handle_request(self, request):
        request.headers["x-meant-for"] = request.url.host
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._port)
        return super().handle_request(request)


@pytest.fixture()
def source(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Source)
    server.daemon_threads, server.ended = True, threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(hosted_classics, "_transport", lambda: _ToSource(server.server_port))
    yield server
    server.ended.set()
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(("ways", "flowing", "read", "mirror", "whole", "fetched", "within"), [
    # A read that stalls past the whole deadline: it ends at the deadline, not at the read's own
    # 30 s timeout, and the main site has no time left.
    ({"gutenberg.pglaf.org": "stall", "www.gutenberg.org": "stall"}, 0, None, 10.0, 1.0, None,
     1.4),
    # The mirror stalls: it is cut off at its share, and the main site sends the book.
    ({"gutenberg.pglaf.org": "stall", "www.gutenberg.org": "book"}, 0, None, 0.5, 5.0,
     b"the book", 0.9),
    # The mirror sends the reader back to itself, 0.3 s a hop: its share counts from the first
    # hop, not each, so the main site is asked at 0.5 s, not after every hop is spent.
    ({"gutenberg.pglaf.org": "hop", "www.gutenberg.org": "book"}, 0, None, 0.5, 5.0,
     b"the book", 0.9),
    # Production's case, scaled down: the body starts with more time left than the read
    # timeout, flows, then stalls with less left than it (after deadline - read timeout). It
    # ends at the deadline, 2 s, not when the stalled read times out, 1.5 + 1 s.
    ({"gutenberg.pglaf.org": "flow", "www.gutenberg.org": "flow"}, 1.5, 1.0, 10.0, 2.0, None,
     2.3),
    # The same on the mirror: it hands over at its share, 1 s, not at 0.5 + 0.8 s.
    ({"gutenberg.pglaf.org": "flow", "www.gutenberg.org": "book"}, 0.5, 0.8, 1.0, 5.0,
     b"the book", 1.2),
    # And with no length: the shutdown ends the body as a close would, and the part that came
    # is not taken for the book (performance R2-N3).
    ({"gutenberg.pglaf.org": "flow to close", "www.gutenberg.org": "book"}, 0.5, 0.8, 1.0, 5.0,
     b"the book", 1.2),
])
def test_no_wait_on_the_network_carries_the_fetch_past_its_deadlines(
        monkeypatch, source, ways, flowing, read, mirror, whole, fetched, within):
    """Code review R2-S1 and R2F-S1, security R2W-3: the deadlines were read only between steps,
    so one stalled read could take its whole 30 s timeout, and a connect 10 s, past them (a 1 s
    deadline ran 2.58 s), and each redirect on the mirror started its share again. Then the
    timeouts were cut to the time left, but httpcore reads a body's read timeout once, as the
    body starts, so a body that flowed and then stalled still ran a read timeout past (a 2 s
    deadline ran 3.81 s)."""
    source.ways, source.flowing = ways, flowing
    if read is not None:
        monkeypatch.setattr(hosted_classics, "_TIMEOUT", httpx.Timeout(read))
    monkeypatch.setattr(hosted_classics, "MIRROR_SECONDS", mirror)
    monkeypatch.setattr(hosted_classics, "FETCH_SECONDS", whole)
    started = time.monotonic()
    if fetched is None:
        with pytest.raises(classics.ClassicUnavailable):
            hosted_classics._download(ENTRY, 1000)
    else:
        assert hosted_classics._download(ENTRY, 1000) == fetched
    assert time.monotonic() - started < within
