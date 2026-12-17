"""Thin dict handlers around EventService, with HTTP-like status codes."""

from __future__ import annotations

from src.service import EventService


def _ok(**fields: object) -> dict[str, object]:
    body: dict[str, object] = {"ok": True, "status": 200}
    body.update(fields)
    return body


def _err(message: str, status: int) -> dict[str, object]:
    return {"ok": False, "error": message, "status": status}


def _map(exc: BaseException) -> dict[str, object]:
    text = str(exc) or "invalid"
    if isinstance(exc, KeyError):
        return _err("not found", 404)
    if isinstance(exc, (TypeError, ValueError)):
        if text in {"sold out", "already cancelled", "schedule conflict", "idempotency conflict"}:
            return _err(text, 409)
        return _err(text, 400)
    return _err(text, 400)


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
        if isinstance(exc, KeyError) and "title" in str(exc):
            return _err("invalid", 400)
        return _map(exc)
    return _ok(event=event)


def book(service: EventService, body: dict[str, object]) -> dict[str, object]:
    try:
        booking = service.book(int(body["event_id"]), str(body["email"]), int(body["quantity"]))  # type: ignore[arg-type]
    except Exception as exc:
        return _map(exc)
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
        return _map(exc)
