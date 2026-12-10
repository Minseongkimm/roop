"""In-memory storage backed by event and booking repositories."""

from __future__ import annotations

from src.bookings_repo import BookingRepository
from src.events_repo import EventRepository
from src.models import AuditEntry, Booking, Coupon, Event, Notification, Transfer, WaitlistEntry


class Store:
    def __init__(
        self,
        events: EventRepository | None = None,
        bookings: BookingRepository | None = None,
    ) -> None:
        self.events: EventRepository = events or EventRepository()
        self.bookings: BookingRepository = bookings or BookingRepository()
        self._waitlist: dict[int, WaitlistEntry] = {}
        self._coupons: dict[str, Coupon] = {}
        self._transfers: dict[int, Transfer] = {}
        self._audit: list[AuditEntry] = []
        self._notifications: list[Notification] = []
        self._idem: dict[str, int] = {}
        self._members: set[str] = set()
        self._next: dict[str, int] = {
            "waitlist": 1,
            "transfer": 1,
            "audit": 1,
        }

    def _alloc(self, name: str) -> int:
        value: int = self._next[name]
        self._next[name] = value + 1
        return value

    def create_event(self, event: Event) -> Event:
        return self.events.create(event)

    def next_event_id(self) -> int:
        return self.events.next_id()

    def get_event(self, event_id: int) -> Event | None:
        return self.events.get(event_id)

    def get_event_by_slug(self, slug: str) -> Event | None:
        for event in self.events.list():
            if event.slug == slug:
                return event
        return None

    def list_events(self) -> list[Event]:
        return self.events.list()

    def save_event(self, event: Event) -> Event:
        return self.events.save(event)

    def create_booking(self, booking: Booking) -> Booking:
        return self.bookings.create(booking)

    def next_booking_id(self) -> int:
        return self.bookings.next_id()

    def get_booking(self, booking_id: int) -> Booking | None:
        return self.bookings.get(booking_id)

    def list_bookings(self, event_id: int | None = None) -> list[Booking]:
        return self.bookings.list(event_id)

    def save_booking(self, booking: Booking) -> Booking:
        return self.bookings.save(booking)

    def next_waitlist_id(self) -> int:
        return self._alloc("waitlist")

    def create_waitlist(self, entry: WaitlistEntry) -> WaitlistEntry:
        self._waitlist[entry.id] = entry
        return entry

    def get_waitlist(self, entry_id: int) -> WaitlistEntry | None:
        return self._waitlist.get(entry_id)

    def list_waitlist(self, event_id: int) -> list[WaitlistEntry]:
        return [self._waitlist[key] for key in sorted(self._waitlist) if self._waitlist[key].event_id == event_id]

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
