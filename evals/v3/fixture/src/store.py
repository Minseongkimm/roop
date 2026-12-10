"""In-memory storage for events, bookings, and related records."""

from __future__ import annotations

from src.models import AuditEntry, Booking, Coupon, Event, Notification, Transfer, WaitlistEntry


class Store:
    def __init__(self) -> None:
        self._events: dict[int, Event] = {}
        self._bookings: dict[int, Booking] = {}
        self._waitlist: dict[int, WaitlistEntry] = {}
        self._coupons: dict[str, Coupon] = {}
        self._transfers: dict[int, Transfer] = {}
        self._audit: list[AuditEntry] = []
        self._notifications: list[Notification] = []
        self._idem: dict[str, int] = {}
        self._members: set[str] = set()
        self._next: dict[str, int] = {
            "event": 1,
            "booking": 1,
            "waitlist": 1,
            "transfer": 1,
            "audit": 1,
        }

    def _alloc(self, name: str) -> int:
        value: int = self._next[name]
        self._next[name] = value + 1
        return value

    def create_event(self, event: Event) -> Event:
        self._events[event.id] = event
        return event

    def next_event_id(self) -> int:
        return self._alloc("event")

    def get_event(self, event_id: int) -> Event | None:
        return self._events.get(event_id)

    def get_event_by_slug(self, slug: str) -> Event | None:
        for event in self._events.values():
            if event.slug == slug:
                return event
        return None

    def list_events(self) -> list[Event]:
        return [self._events[key] for key in sorted(self._events)]

    def save_event(self, event: Event) -> Event:
        if event.id not in self._events:
            raise KeyError(event.id)
        self._events[event.id] = event
        return event

    def create_booking(self, booking: Booking) -> Booking:
        self._bookings[booking.id] = booking
        return booking

    def next_booking_id(self) -> int:
        return self._alloc("booking")

    def get_booking(self, booking_id: int) -> Booking | None:
        return self._bookings.get(booking_id)

    def list_bookings(self, event_id: int | None = None) -> list[Booking]:
        rows: list[Booking] = [self._bookings[key] for key in sorted(self._bookings)]
        if event_id is None:
            return rows
        return [row for row in rows if row.event_id == event_id]

    def save_booking(self, booking: Booking) -> Booking:
        if booking.id not in self._bookings:
            raise KeyError(booking.id)
        self._bookings[booking.id] = booking
        return booking

    def next_waitlist_id(self) -> int:
        return self._alloc("waitlist")

    def create_waitlist(self, entry: WaitlistEntry) -> WaitlistEntry:
        self._waitlist[entry.id] = entry
        return entry

    def get_waitlist(self, entry_id: int) -> WaitlistEntry | None:
        return self._waitlist.get(entry_id)

    def list_waitlist(self, event_id: int) -> list[WaitlistEntry]:
        rows: list[WaitlistEntry] = [
            self._waitlist[key] for key in sorted(self._waitlist) if self._waitlist[key].event_id == event_id
        ]
        return rows

    def save_waitlist(self, entry: WaitlistEntry) -> WaitlistEntry:
        if entry.id not in self._waitlist:
            raise KeyError(entry.id)
        self._waitlist[entry.id] = entry
        return entry

    def put_coupon(self, coupon: Coupon) -> Coupon:
        self._coupons[coupon.code] = coupon
        return coupon

    def get_coupon(self, code: str) -> Coupon | None:
        return self._coupons.get(code)

    def next_transfer_id(self) -> int:
        return self._alloc("transfer")

    def create_transfer(self, transfer: Transfer) -> Transfer:
        self._transfers[transfer.id] = transfer
        return transfer

    def get_transfer(self, transfer_id: int) -> Transfer | None:
        return self._transfers.get(transfer_id)

    def save_transfer(self, transfer: Transfer) -> Transfer:
        if transfer.id not in self._transfers:
            raise KeyError(transfer.id)
        self._transfers[transfer.id] = transfer
        return transfer

    def list_transfers(self) -> list[Transfer]:
        return [self._transfers[key] for key in sorted(self._transfers)]

    def next_audit_id(self) -> int:
        return self._alloc("audit")

    def add_audit(self, entry: AuditEntry) -> AuditEntry:
        self._audit.append(entry)
        return entry

    def list_audit(self, event_id: int) -> list[AuditEntry]:
        return [entry for entry in self._audit if entry.event_id == event_id]

    def add_notification(self, note: Notification) -> Notification:
        self._notifications.append(note)
        return note

    def list_notifications(self) -> list[Notification]:
        return list(self._notifications)

    def get_idempotent(self, key: str) -> int | None:
        return self._idem.get(key)

    def put_idempotent(self, key: str, booking_id: int) -> None:
        self._idem[key] = booking_id

    def add_member(self, email: str) -> None:
        self._members.add(email)

    def is_member(self, email: str) -> bool:
        return email in self._members
