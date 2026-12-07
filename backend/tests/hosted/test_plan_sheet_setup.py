"""Hosted and development content security policies forbid external checkout scripts."""
import re
from pathlib import Path
from app.main import _CONTENT_SECURITY_POLICY

ROOT = Path(__file__).resolve().parents[3]

def test_paddle_origins_are_retired():
    for policy in (_CONTENT_SECURITY_POLICY, (ROOT / "deploy/Caddyfile").read_text(),
                   (ROOT / "frontend/vite.config.ts").read_text()):
        assert ".paddle.com" not in policy

def test_the_dev_server_sets_the_backends_policy_with_only_its_own_additions() -> None:
    """The break it catches: Paddle allowed in production but blocked under ``npm run dev`` (or
    the reverse), or the dev server's policy drifting from the backend's in any other way than
    its hot-reload socket and preamble."""
    from app.main import _CONTENT_SECURITY_POLICY

    config = (ROOT / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
    block = config.split('"Content-Security-Policy": [', 1)[1].split("].join", 1)[0]
    dev = "; ".join(re.findall(r'^\s+"(.+)",$', block, flags=re.M))
    assert dev.replace("connect-src 'self' ws:", "connect-src 'self'") == \
        _CONTENT_SECURITY_POLICY
