"""Thin dict handlers around EventService."""

from __future__ import annotations

from src.service import EventService


def _ok(**fields: object) -> dict[str, object]:
    body: dict[str, object] = {"ok": True}
    body.update(fields)
    return body


def _err(message: str) -> dict[str, object]:
    return {"ok": False, "error": message}


def create_event(service: EventService, body: dict[str, object]) -> dict[str, object]:
    try:
        event = service.create_event(
            str(body["title"]),
            body["starts_at"],  # type: ignore[arg-type]
            body["ends_at"],  # type: ignore[arg-type]
            int(body["capacity"]),  # type: ignore[arg-type]
            int(body["price_cents"]),  # type: ignore[arg-type]
        )
    except (KeyError, TypeError, ValueError) as exc:
        return _err(str(exc) or "invalid")
    return _ok(event=event)


def book(service: EventService, body: dict[str, object]) -> dict[str, object]:
    try:
        booking = service.book(int(body["event_id"]), str(body["email"]), int(body["quantity"]))  # type: ignore[arg-type]
    except KeyError:
        return _err("not found")
    except (TypeError, ValueError) as exc:
        return _err(str(exc) or "invalid")
    return _ok(booking=booking)


def get_event(service: EventService, event_id: int) -> dict[str, object]:
    try:
        return _ok(event=service.get_event(event_id))
    except KeyError:
        return _err("not found")


def cancel(service: EventService, booking_id: int) -> dict[str, object]:
    try:
        return _ok(booking=service.cancel(booking_id))
    except KeyError:
        return _err("not found")
    except ValueError as exc:
        return _err(str(exc) or "invalid")
