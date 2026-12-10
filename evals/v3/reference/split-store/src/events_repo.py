"""Event persistence port."""

from __future__ import annotations

from src.models import Event


class EventRepository:
    def __init__(self) -> None:
        self._items: dict[int, Event] = {}
        self._next: int = 1

    def next_id(self) -> int:
        value = self._next
        self._next += 1
        return value

    def create(self, event: Event) -> Event:
        self._items[event.id] = event
        return event

    def get(self, event_id: int) -> Event | None:
        return self._items.get(event_id)

    def list(self) -> list[Event]:
        return [self._items[key] for key in sorted(self._items)]

    def save(self, event: Event) -> Event:
        if event.id not in self._items:
            raise KeyError(event.id)
        self._items[event.id] = event
        return event
