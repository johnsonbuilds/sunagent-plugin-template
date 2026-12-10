"""Composition root: the one place that decides what this app is.

It assembles the generic host (sessions, turns, observation, workspace) with
this domain's board workflow, its own routes and the Next.js front end.
``sunagent[host]`` is a dependency; do not copy ``sessions.py`` or ``turns.py``
into this project.

Replace ``create_domain_router`` with your domain commands.  The board, the
restart action and the front end are the sample workflow: keep them if your
domain needs a task board, or delete them together with ``board*.py``,
``executor.py`` and ``console/routers.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI

from agent_runtime import storage
from agent_runtime.model_catalog import ModelCatalogError
from sunagent_host.http.app import create_app as host_create_app
from sunagent_host.http.auth import (
    DEFAULT_USER,
    PASSWORD_ENV,
    USER_ENV,
    BasicAuth,
    BearerToken,
    auth_warning,
)
from sunagent_host.inspect.workspace import WorkspaceBrowser
from sunagent_host.sessions import SessionStore
from sunagent_host.turns import TurnService

from .board import BoardStore
from .board_service import BoardService
from .console.frontend import mount_frontend
from .console.routers import create_board_router, create_restart_router

_GRACEFUL_TIMEOUT = 10

_UNSET: Any = object()


def create_domain_router() -> APIRouter:
    """The domain's own commands.  Replace this example."""
    router = APIRouter()

    @router.get("/api/example")
    async def example() -> dict[str, Any]:
        return {"ok": True, "domain": "template"}

    return router


def create_app(*, sessions: SessionStore | None = None,
               board: BoardStore | None = None,
               workspace: WorkspaceBrowser | None = None,
               enable_executor: bool = True,
               plugins: "tuple[Any, ...] | None" = None,
               auth: Any = _UNSET,
               cors_origins: Sequence[str] = (),
               frontend_root: Path | str | None = None) -> FastAPI:
    """Build the app: host routes + domain routes + board + the front end."""
    if sessions is None:
        sessions = SessionStore(default_origin="template")
    sessions.load()
    if board is None:
        # Keep this app's board apart from any other domain app's board.
        board = BoardStore(storage.state_dir() / "template")
    board.load()

    turns = TurnService(sessions, plugins=plugins)
    service = BoardService(board, sessions, turns,
                           enable_executor=enable_executor)
    # The board reacts to host events; the host never imports the board.
    turns.on_turn_finished(service.executor.wake)
    turns.on_session_deleting(service.cancel_session)
    turns.on_session_deleted(service.unlink_session)
    turns.on_shutdown(service.executor.request_stop)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.start()
        try:
            yield
        finally:
            await service.stop()

    if auth is _UNSET:
        auth = BasicAuth.from_env()

    app = host_create_app(
        turns,
        routers=[create_domain_router(),
                 create_board_router(service, turns),
                 create_restart_router()],
        lifespan=lifespan,
        auth=auth,
        cors_origins=cors_origins,
        health_contributor=lambda: {
            "tasks": len(board.list_all()),
            "executor": service.executor.status(),
        },
        workspace=workspace,
    )
    app.state.board = board
    app.state.board_service = service
    app.state.executor = service.executor
    mount_frontend(app, frontend_root)
    return app


async def _serve(app: Any, host: str, port: int, log_level: str,
                 reload: bool) -> None:
    import uvicorn

    config = uvicorn.Config(
        "sunagent_plugin_template.app:create_app" if reload else app,
        factory=reload, host=host, port=port, log_level=log_level,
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
    parser.add_argument("--reload", action="store_true",
                        help="restart the server when the source changes")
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
        from agent_runtime.harness import HarnessError, resolve_harness
        from agent_runtime.plugins import resolve_runtime_config
        try:
            runtime = resolve_runtime_config()
            resolve_harness(harness, extra_dirs=runtime.harness_dirs)
        except HarnessError as exc:
            if args.harness:
                parser.error(str(exc))
            print(f"sunagent-plugin-template: AGENT_RUNTIME_HARNESS={harness!r} "
                  f"unavailable ({exc}), falling back to the default harness",
                  file=sys.stderr)
            os.environ.pop("AGENT_RUNTIME_HARNESS", None)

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

    try:
        app = None if args.reload else create_app(
            auth=auth, cors_origins=args.cors_origins)
    except ModelCatalogError as exc:
        print(f"sunagent-plugin-template: cannot start: {exc}",
              file=sys.stderr)
        raise SystemExit(1) from None

    try:
        asyncio.run(_serve(app, args.host, args.port, args.log_level,
                           args.reload))
    except KeyboardInterrupt:
        raise SystemExit(130)


if __name__ == "__main__":
    main()
