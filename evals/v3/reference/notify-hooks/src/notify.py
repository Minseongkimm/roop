"""Notification sink used by later tasks. The fixture records nothing on its own."""

from __future__ import annotations

from src.models import Notification
from src.store import Store


class Notifier:
    def __init__(self, store: Store) -> None:
        self.store: Store = store

    def emit(self, note: Notification) -> None:
        self.store.add_notification(note)
