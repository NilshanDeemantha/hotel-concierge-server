"""Shared tool execution context and safe error-handling wrapper for Gemini tool calls."""

import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

from firebase_admin import firestore

from concierge.constants import TOOL_FAILURE_MESSAGE
from concierge.runtime.effects import ReplyEffects
from core.errors import DomainError


@dataclass
class ToolContext:
    """Per-reply context injected into every Xenia toolset."""

    uid: str
    conversation_id: str
    message_id: str
    effects: ReplyEffects = field(default_factory=ReplyEffects)
    already_sent_images: frozenset[str] = frozenset()
    db_factory: Callable[[], Any] | None = None

    def db(self):
        return self.db_factory() if self.db_factory is not None else firestore.client()


def guarded(action: Callable[[], dict]) -> dict:
    """Runs a tool action without ever raising into Gemini: returns {'error': ...} on failure."""
    try:
        return action()
    except DomainError as err:
        print(f"xenia tool refused: {err.message}")
        return {"error": err.message}
    except Exception:
        print("xenia tool failed")
        traceback.print_exc()
        return {"error": TOOL_FAILURE_MESSAGE}
