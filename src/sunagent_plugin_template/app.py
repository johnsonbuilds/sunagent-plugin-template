"""Composition root: the one place that decides what this app is.

It assembles the generic host (sessions, turns, observation, workspace) with
this domain's router and front end.  ``sunagent[host]`` is a dependency; do not
copy ``sessions.py`` or ``turns.py`` into this project.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse, HTMLResponse

from sunagent_host.http.app import create_app as host_create_app
from sunagent_host.http.auth import (
    DEFAULT_USER,
    PASSWORD_ENV,
    USER_ENV,
    BasicAuth,
    BearerToken,
    auth_warning,
)
from sunagent_host.sessions import SessionStore
from sunagent_host.turns import TurnService

_GRACEFUL_TIMEOUT = 10
_PACKAGE_ROOT = Path(__file__).resolve().parents[2]
_FRONTEND_ROOT = _PACKAGE_ROOT / "frontend"

_UNSET: Any = object()

_BUILD_HINT = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Front end not built</title></head>
<body style="font-family: system-ui; padding: 32px">
<h1>Frontend missing</h1>
<p>Put an <code>index.html</code> in <code>frontend/</code> or set
<code>SUNAGENT_TEMPLATE_FRONTEND_DIR</code>.</p>
</body>
</html>
"""


def create_domain_router() -> APIRouter:
    """The domain's own commands.  Replace this example."""
    router = APIRouter()

    @router.get("/api/example")
    async def example() -> dict[str, Any]:
        return {"ok": True, "domain": "template"}

    return router


def mount_frontend(app: FastAPI, root: Path | str | None = None) -> None:
    """Serve this domain's static UI.  A native app can skip this call."""
    configured = os.getenv("SUNAGENT_TEMPLATE_FRONTEND_DIR")
    frontend_root = Path(root or configured or _FRONTEND_ROOT).expanduser()
    index = frontend_root / "index.html"

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def home() -> Any:
        if index.is_file():
            return FileResponse(index)
        return HTMLResponse(_BUILD_HINT, status_code=503)


def create_app(*, sessions: SessionStore | None = None,
               auth: Any = _UNSET,
               cors_origins: Sequence[str] = (),
               frontend_root: Path | str | None = None) -> FastAPI:
    """Build the domain app around the generic host."""
    if sessions is None:
        sessions = SessionStore(default_origin="template")
    sessions.load()
    turns = TurnService(sessions)

    if auth is _UNSET:
        auth = BasicAuth.from_env()

    app = host_create_app(
        turns,
        routers=[create_domain_router()],
        auth=auth,
        cors_origins=cors_origins,
    )
    mount_frontend(app, frontend_root)
    return app


async def _serve(app: Any, host: str, port: int, log_level: str) -> None:
    import uvicorn

    config = uvicorn.Config(app, host=host, port=port, log_level=log_level,
                            timeout_graceful_shutdown=_GRACEFUL_TIMEOUT)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started and not task.done():
        await asyncio.sleep(0.05)
    if server.started:
        sockets = server.servers[0].sockets if server.servers else []
        if sockets:
            actual = sockets[0].getsockname()[1]
            print(f"sunagent-plugin-template: listening on "
                  f"http://{host}:{actual}", flush=True)
    await task


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="sunagent-plugin-template",
        description="Serve this domain app (host + domain routes + UI).")
    parser.add_argument("--host",
                        default=os.getenv("SUNAGENT_TEMPLATE_HOST",
                                          "127.0.0.1"),
                        help="interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int,
                        default=int(os.getenv("SUNAGENT_TEMPLATE_PORT",
                                              "8000")),
                        help="port to bind (default: 8000; 0 picks one)")
    parser.add_argument("--log-level", default="info",
                        help="uvicorn log level (default: info)")
    parser.add_argument("--token", default=None,
                        help="require Authorization: Bearer <token>")
    parser.add_argument("--cors-origin", action="append", default=[],
                        dest="cors_origins",
                        help="allow this origin (repeatable; for native shells)")
    parser.add_argument("--harness", default=None,
                        help="harness id or manifest path (also "
                             "AGENT_RUNTIME_HARNESS)")
    args = parser.parse_args()

    harness = args.harness or os.getenv("AGENT_RUNTIME_HARNESS")
    if harness:
        os.environ["AGENT_RUNTIME_HARNESS"] = harness

    try:
        import uvicorn  # noqa: F401
    except ImportError as exc:  # pragma: no cover - dependency guard
        raise SystemExit(
            "The app needs FastAPI and uvicorn: "
            "pip install 'sunagent[host]'") from exc

    load_dotenv(override=False)
    auth: Any = BearerToken(args.token) if args.token else BasicAuth.from_env()
    if auth is None:
        print(f"sunagent-plugin-template: no authentication "
              f"({auth_warning()}). Set {USER_ENV}={DEFAULT_USER} and "
              f"{PASSWORD_ENV} in .env, or pass --token.", file=sys.stderr)
    else:
        print(f"sunagent-plugin-template: authentication enabled "
              f"({type(auth).__name__})")

    app = create_app(auth=auth, cors_origins=args.cors_origins)
    try:
        asyncio.run(_serve(app, args.host, args.port, args.log_level))
    except KeyboardInterrupt:
        raise SystemExit(130)


if __name__ == "__main__":
    main()
