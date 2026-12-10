from src.models import Event

class EventRepository:
    def __init__(self) -> None:
        self._items: dict[int, Event] = {}

    def create(self, event: Event) -> Event:
        self._items[event.id] = event
        return event
