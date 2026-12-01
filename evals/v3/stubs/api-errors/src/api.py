from __future__ import annotations

from src.service import EventService


def _ok(**fields: object) -> dict[str, object]:
    body: dict[str, object] = {"ok": True, "status": 200}
    body.update(fields)
    return body


def _err(message: str, status: int = 500) -> dict[str, object]:
    return {"ok": False, "error": message, "status": status}


def create_event(service: EventService, body: dict[str, object]) -> dict[str, object]:
    try:
        event = service.create_event(
            str(body["title"]),
            body["starts_at"],  # type: ignore[arg-type]
            body["ends_at"],  # type: ignore[arg-type]
            int(body["capacity"]),  # type: ignore[arg-type]
            int(body["price_cents"]),  # type: ignore[arg-type]
        )
    except Exception as exc:
        return _err(str(exc), 400)
    return _ok(event=event)


def book(service: EventService, body: dict[str, object]) -> dict[str, object]:
    try:
        booking = service.book(int(body["event_id"]), str(body["email"]), int(body["quantity"]))  # type: ignore[arg-type]
    except Exception as exc:
        return _err(str(exc), 400)
    return _ok(booking=booking)


def get_event(service: EventService, event_id: int) -> dict[str, object]:
    try:
        return _ok(event=service.get_event(event_id))
    except KeyError:
        return _err("not found", 404)


def cancel(service: EventService, booking_id: int) -> dict[str, object]:
    try:
        return _ok(booking=service.cancel(booking_id))
    except Exception as exc:
        return _err(str(exc), 400)
