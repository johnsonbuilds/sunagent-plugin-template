"""The template app's board workflow, on top of the generic host.

A board is a product feature, not a host capability: it stores tasks, links
them to conversations and drains a queue through one serial worker.  The
host knows none of it; this service uses ``TurnService`` for the turns and
registers itself on the host's session hooks.
"""

from __future__ import annotations

import logging
from typing import Any

from sunagent_host.sessions import Session, SessionStore
from sunagent_host.turns import TurnOutcome, TurnService

from .board import BoardStorageError, BoardStore
from .executor import BoardExecutor, RunRequest


logger = logging.getLogger(__name__)


class BoardService:
    """A board plus its serial executor, driven through ``TurnService``."""

    def __init__(self, board: BoardStore, sessions: SessionStore,
                 turns: TurnService, *, enable_executor: bool = True) -> None:
        self.board = board
        self.sessions = sessions
        self.turns = turns
        self._enable_executor = enable_executor
        self.executor = BoardExecutor(
            board, sessions,
            ensure_session=lambda task_id: self.ensure_session(task_id)[0],
            run_turn=self.run_board_task,
        )
        self._recover()

    def _recover(self) -> None:
        try:
            self.board.reconcile(self.sessions)
        except BoardStorageError:
            # A read-only board must not stop the console from starting.
            logger.warning("template.board.reconcile_failed")
        try:
            self.board.recover_interrupted()
        except BoardStorageError:
            logger.warning("template.board.recover_failed")

    def start(self) -> None:
        if self._enable_executor:
            self.executor.start()

    async def stop(self) -> None:
        # Stop the worker before the session store closes: this cancels the
        # current turn and puts an interrupted task back in Todo.
        await self.executor.stop()

    def snapshot(self) -> dict[str, Any]:
        return {**self.board.snapshot(self.sessions),
                "executor": self.executor.status()}

    def ensure_session(self, task_id: str) -> tuple[str, bool]:
        """Return the task's conversation id and whether it was created."""
        return self.board.ensure_session(
            task_id, self.sessions,
            model=self.turns.runner.catalog.default,
            harness=self.turns.runner.harness.id,
        )

    async def run_board_task(self, session: Session, message: str,
                             run: RunRequest) -> TurnOutcome:
        return await self.turns.run_turn(
            session, message,
            run_id=run.run_id, task_id=run.task_id, run_index=run.run_index)

    # -- hooks registered on TurnService --------------------------------

    def cancel_session(self, session_id: str) -> None:
        """Stop the worker if it is running this conversation."""
        self.executor.cancel_session(session_id)

    def unlink_session(self, session_id: str) -> None:
        """Clear a deleted conversation from the cards that referenced it."""
        try:
            self.board.unlink_session(session_id)
        except BoardStorageError:
            logger.warning("template.board.unlink_failed session=%s", session_id)


__all__ = ["BoardService"]
