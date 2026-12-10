"""The template console's own commands: board tasks and a restart action."""

from __future__ import annotations

import asyncio
import logging
import shlex
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool

from sunagent_host.http.errors import require_harness, require_model
from sunagent_host.sessions import Session
from sunagent_host.turns import TurnService

from ..board import (
    BoardNotFoundError,
    BoardStorageError,
    BoardValidationError,
)
from ..board_service import BoardService


logger = logging.getLogger(__name__)

_RESTART_DELAY_SECONDS = 0.5


class CommentRequest(BaseModel):
    body: str = Field(default="", max_length=10_000)


class CreateTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=20_000)
    status: str = "backlog"
    priority: str = "normal"
    tags: list[str] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=200)
    harness: str | None = Field(default=None, max_length=200)
    # ``null`` lets the harness decide; an explicit value wins.  Strict:
    # a string boolean would silently flip whether a run is judged on
    # producing files at all.
    expects_artifact: StrictBool | None = None


class PatchTaskRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=20_000)
    status: str | None = None
    position: int | None = Field(default=None, ge=0)
    priority: str | None = None
    tags: list[str] | None = None
    model: str | None = Field(default=None, max_length=200)
    harness: str | None = Field(default=None, max_length=200)
    expects_artifact: StrictBool | None = None


class ExecutorStateRequest(BaseModel):
    paused: bool


def _board_http_error(exc: Exception) -> HTTPException:
    """Map a board failure to the response the client should see."""
    if isinstance(exc, BoardNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, BoardValidationError):
        return HTTPException(status_code=400, detail=str(exc))
    logger.exception("template.board.failed")
    return HTTPException(status_code=500, detail="could not save the board")


def create_board_router(service: BoardService, turns: TurnService) -> APIRouter:
    """Build the board commands for one board service."""
    board = service.board
    sessions = turns.sessions
    runner = turns.runner
    executor = service.executor
    router = APIRouter()

    @router.get("/api/board")
    async def get_board() -> dict[str, Any]:
        return service.snapshot()

    @router.patch("/api/board/executor")
    async def set_executor(payload: ExecutorStateRequest) -> dict[str, Any]:
        executor.set_paused(payload.paused)
        return service.snapshot()

    @router.post("/api/board/tasks", status_code=201)
    async def create_task(payload: CreateTaskRequest) -> dict[str, Any]:
        if payload.model:
            require_model(runner.catalog, payload.model)
        if payload.harness:
            require_harness(runner, payload.harness)
        try:
            board.create(payload.title, description=payload.description,
                         status=payload.status, priority=payload.priority,
                         tags=payload.tags,
                         model=payload.model, harness=payload.harness,
                         expects_artifact=payload.expects_artifact)
        except (BoardValidationError, BoardStorageError) as exc:
            raise _board_http_error(exc) from exc
        if payload.status == "todo":
            executor.wake()
        return service.snapshot()

    @router.patch("/api/board/tasks/{task_id}")
    async def patch_task(task_id: str,
                         payload: PatchTaskRequest) -> dict[str, Any]:
        before = board.get(task_id)
        if before is None:
            raise HTTPException(status_code=404, detail="task not found")
        patch = {key: value for key, value in
                 payload.model_dump(exclude_unset=True).items()
                 # ``expects_artifact: null`` is a real edit ("let the
                 # harness decide"), not "field omitted".
                 if value is not None or key == "expects_artifact"}
        if patch.get("model"):
            require_model(runner.catalog, patch["model"])
        if patch.get("harness"):
            require_harness(runner, patch["harness"])

        linked = sessions.get(before.session_id) if before.session_id else None
        harness_edit = ("harness" in patch
                        and patch["harness"] != before.harness)
        if linked is not None and harness_edit and linked.harness_locked:
            raise HTTPException(
                status_code=409,
                detail="harness is locked for this task's conversation")

        try:
            board.update(task_id, patch)
        except (BoardNotFoundError, BoardValidationError,
                BoardStorageError) as exc:
            raise _board_http_error(exc) from exc

        after = board.get(task_id)
        assert after is not None
        if linked is not None:
            changed = False
            if "model" in patch and linked.model != after.model:
                linked.model = after.model
                changed = True
            if ("harness" in patch and not linked.harness_locked
                    and linked.harness != after.harness):
                linked.harness = after.harness
                changed = True
            if changed:
                linked.updated_at = time.time()
                sessions.save(linked)
        if before.status == "doing" and after.status != "doing":
            executor.cancel_task(task_id)
        if after.status == "todo":
            executor.wake()
        return service.snapshot()

    @router.delete("/api/board/tasks/{task_id}")
    async def delete_task(task_id: str,
                          delete_session: bool = False) -> dict[str, Any]:
        task = board.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="task not found")
        if task.status == "doing":
            executor.cancel_task(task_id)
        deleted_session = False
        if delete_session and task.session_id:
            executor.cancel_session(task.session_id)
            session: Session | None = sessions.get(task.session_id)
            if session is not None:
                await turns.cancel_session_turn(session)
            deleted_session = sessions.delete(task.session_id)
        try:
            board.delete(task_id)
        except BoardStorageError as exc:
            raise _board_http_error(exc) from exc
        return {"board": service.snapshot(),
                "deleted_session": deleted_session}

    @router.post("/api/board/tasks/{task_id}/session")
    async def create_task_session(task_id: str) -> dict[str, Any]:
        try:
            session_id, created = service.ensure_session(task_id)
        except (BoardNotFoundError, BoardValidationError,
                BoardStorageError) as exc:
            raise _board_http_error(exc) from exc
        return {"board": service.snapshot(),
                "session_id": session_id, "created": created}

    @router.get("/api/board/tasks/{task_id}")
    async def get_task(task_id: str) -> dict[str, Any]:
        try:
            return board.detail(task_id, sessions)
        except (BoardNotFoundError, BoardStorageError) as exc:
            raise _board_http_error(exc) from exc

    @router.post("/api/board/tasks/{task_id}/comments", status_code=201)
    async def add_task_comment(task_id: str,
                               payload: CommentRequest) -> dict[str, Any]:
        try:
            _, deferred = board.add_comment(task_id, payload.body)
            detail = board.detail(task_id, sessions)
        except (BoardNotFoundError, BoardValidationError,
                BoardStorageError) as exc:
            raise _board_http_error(exc) from exc
        executor.wake()
        return {"board": service.snapshot(), "detail": detail,
                "deferred": deferred}

    return router


def create_restart_router() -> APIRouter:
    """``POST /api/system/restart`` runs ``./run.sh restart`` here."""
    router = APIRouter()

    @router.post("/api/system/restart")
    async def restart_system() -> dict[str, Any]:
        script = Path.cwd() / "run.sh"
        if not script.is_file():
            raise HTTPException(status_code=500,
                                detail="run.sh not found in the current directory")

        # Land the restart script's output in console.log. When it aborts (a
        # stale harness, a failed frontend build) the reason must stay
        # visible; the old server is already gone, so /dev/null made every
        # failed restart look like a silent death.
        log_path = (Path.cwd() / "console.log").resolve()
        command = (
            f"exec >> {shlex.quote(str(log_path))} 2>&1; "
            f'echo "[restart] $(date -Is) ./run.sh restart"; '
            f"sleep {_RESTART_DELAY_SECONDS}; "
            f"exec ./run.sh restart"
        )
        try:
            await asyncio.create_subprocess_exec(
                "bash", "-c", command,
                cwd=str(Path.cwd()),
                stdin=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:
            logger.exception("template.restart.failed")
            raise HTTPException(status_code=500,
                                detail=f"could not run ./run.sh restart: {exc}")
        return {"ok": True, "command": "./run.sh restart"}

    return router


__all__ = ["create_board_router", "create_restart_router"]
