"""Cancellation primitives; scope implementation arrives in Phase 4."""

from .exceptions import Cancelled
from .scopes import CancelScope, current_effective_deadline

__all__ = ["Cancelled", "CancelScope", "current_effective_deadline"]
