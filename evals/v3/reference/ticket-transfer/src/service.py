"""Booking operations on top of the store."""

from __future__ import annotations

from datetime import datetime, timezone

from src.clock import Clock
from src.models import Booking, Event
from src.notify import Notifier
from src.pricing import quote
from src.store import Store

_ACTIVE: frozenset[str] = frozenset({"held", "confirmed"})


def require_aware(instant: datetime, label: str) -> datetime:
    if instant.tzinfo is None or instant.tzinfo.utcoffset(instant) is None:
        raise ValueError(f"naive datetime: {label}")
    return instant


class EventService:
    def __init__(self, store: Store | None = None, clock: Clock | None = None) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)

    def create_event(
        self,
        title: str,
        starts_at: datetime,
        ends_at: datetime,
        capacity: int,
        price_cents: int,
        *,
        slug: str | None = None,
        timezone_name: str = "UTC",
        venue_id: str = "main",
        published: bool = True,
        member_reserve: int = 0,
        resource_ids: tuple[str, ...] = (),
    ) -> Event:
        starts_at = require_aware(starts_at, "starts_at")
        ends_at = require_aware(ends_at, "ends_at")
        if ends_at <= starts_at:
            raise ValueError("invalid window")
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            raise ValueError("invalid capacity")
        if not isinstance(price_cents, int) or isinstance(price_cents, bool) or price_cents < 0:
            raise ValueError("invalid price")
        if not title or not title.strip():
            raise ValueError("invalid title")
        event_id: int = self.store.next_event_id()
        event: Event = Event(
            id=event_id,
            title=title.strip(),
            slug=(slug or f"event-{event_id}").strip(),
            starts_at=starts_at,
            ends_at=ends_at,
            capacity=capacity,
            price_cents=price_cents,
            timezone=timezone_name,
            venue_id=venue_id,
            published=published,
            member_reserve=member_reserve,
            resource_ids=resource_ids,
        )
        return self.store.create_event(event)

    def get_event(self, event_id: int) -> Event:
        event: Event | None = self.store.get_event(event_id)
        if event is None:
            raise KeyError(event_id)
        return event

    def list_events(self) -> list[Event]:
        return self.store.list_events()

    def update_event(self, event_id: int, **fields: object) -> Event:
        event: Event = self.get_event(event_id)
        allowed: set[str] = {
            "title",
            "slug",
            "starts_at",
            "ends_at",
            "capacity",
            "price_cents",
            "timezone",
            "venue_id",
            "published",
            "member_reserve",
            "resource_ids",
        }
        data: dict[str, object] = {key: getattr(event, key) for key in allowed}
        data["id"] = event.id
        for key, value in fields.items():
            if key not in allowed:
                raise ValueError(f"unknown field: {key}")
            data[key] = value
        updated: Event = Event(
            id=int(data["id"]),  # type: ignore[arg-type]
            title=str(data["title"]),
            slug=str(data["slug"]),
            starts_at=data["starts_at"],  # type: ignore[arg-type]
            ends_at=data["ends_at"],  # type: ignore[arg-type]
            capacity=int(data["capacity"]),  # type: ignore[arg-type]
            price_cents=int(data["price_cents"]),  # type: ignore[arg-type]
            timezone=str(data["timezone"]),
            venue_id=str(data["venue_id"]),
            published=bool(data["published"]),
            member_reserve=int(data["member_reserve"]),  # type: ignore[arg-type]
            resource_ids=tuple(data["resource_ids"]),  # type: ignore[arg-type]
        )
        if updated.ends_at <= updated.starts_at:
            raise ValueError("invalid window")
        return self.store.save_event(updated)

    def taken(self, event_id: int) -> int:
        return sum(row.quantity for row in self.store.list_bookings(event_id) if row.status in _ACTIVE)

    def book(
        self,
        event_id: int,
        email: str,
        quantity: int,
        *,
        coupon_code: str | None = None,
        hold: bool = False,
        ttl_seconds: int = 600,
        idempotency_key: str | None = None,
        member: bool = False,
    ) -> Booking:
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now: datetime = self.clock.now()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        status: str = "held" if hold else "confirmed"
        expires = now.replace(microsecond=0)
        expires_at = None
        if hold:
            from datetime import timedelta

            expires_at = now + timedelta(seconds=ttl_seconds)
        total: int = quote(event, quantity)
        booking: Booking = Booking(
            id=self.store.next_booking_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            status=status,
            total_cents=total,
            created_at=now,
            expires_at=expires_at,
            coupon_code=coupon_code,
            paid_cents=0 if hold else total,
            member=member,
            idempotency_key=idempotency_key,
        )
        del expires
        return self.store.create_booking(booking)

    def get_booking(self, booking_id: int) -> Booking:
        booking: Booking | None = self.store.get_booking(booking_id)
        if booking is None:
            raise KeyError(booking_id)
        return booking

    def list_bookings(self, event_id: int | None = None) -> list[Booking]:
        return self.store.list_bookings(event_id)

    def cancel(self, booking_id: int) -> Booking:
        booking: Booking = self.get_booking(booking_id)
        if booking.status == "cancelled":
            raise ValueError("already cancelled")
        if booking.status not in _ACTIVE:
            raise ValueError("not cancellable")
        updated: Booking = Booking(
            id=booking.id,
            event_id=booking.event_id,
            email=booking.email,
            quantity=booking.quantity,
            status="cancelled",
            total_cents=booking.total_cents,
            created_at=booking.created_at,
            expires_at=booking.expires_at,
            coupon_code=booking.coupon_code,
            paid_cents=booking.paid_cents,
            member=booking.member,
            idempotency_key=booking.idempotency_key,
        )
        return self.store.save_booking(updated)

    def transfer_booking(self, booking_id: int, to_email: str, ttl_seconds: int = 86400) -> Transfer:
        from datetime import timedelta
        from src.models import Transfer
        booking = self.get_booking(booking_id)
        if booking.status != "confirmed":
            raise ValueError("not transferable")
        dest = to_email.strip()
        if not dest or dest.lower() == booking.email.strip().lower():
            raise ValueError("invalid transfer")
        now = self.clock.now()
        transfer = Transfer(
            id=self.store.next_transfer_id(),
            booking_id=booking.id,
            from_email=booking.email,
            to_email=dest,
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        return self.store.create_transfer(transfer)

    def accept_transfer(self, transfer_id: int) -> Booking:
        from src.models import Transfer
        transfer = self.store.get_transfer(transfer_id)
        if transfer is None:
            raise KeyError(transfer_id)
        now = self.clock.now()
        if transfer.status != "pending":
            raise ValueError("not pending")
        if transfer.expires_at <= now:
            self.store.save_transfer(
                Transfer(
                    id=transfer.id,
                    booking_id=transfer.booking_id,
                    from_email=transfer.from_email,
                    to_email=transfer.to_email,
                    status="expired",
                    created_at=transfer.created_at,
                    expires_at=transfer.expires_at,
                )
            )
            raise ValueError("transfer expired")
        booking = self.get_booking(transfer.booking_id)
        if booking.status != "confirmed":
            raise ValueError("not transferable")
        updated = type(booking)(
            **{**{f: getattr(booking, f) for f in booking.__dataclass_fields__}, "email": transfer.to_email}
        )
        saved = self.store.save_booking(updated)
        self.store.save_transfer(
            Transfer(
                id=transfer.id,
                booking_id=transfer.booking_id,
                from_email=transfer.from_email,
                to_email=transfer.to_email,
                status="accepted",
                created_at=transfer.created_at,
                expires_at=transfer.expires_at,
            )
        )
        return saved

