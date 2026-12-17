"""Domain records for the venue booking service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Event:
    id: int
    title: str
    slug: str
    starts_at: datetime
    ends_at: datetime
    capacity: int
    price_cents: int
    timezone: str = "UTC"
    venue_id: str = "main"
    published: bool = True
    member_reserve: int = 0
    resource_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Booking:
    id: int
    event_id: int
    email: str
    quantity: int
    status: str
    total_cents: int
    created_at: datetime
    expires_at: datetime | None = None
    coupon_code: str | None = None
    paid_cents: int = 0
    member: bool = False
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class WaitlistEntry:
    id: int
    event_id: int
    email: str
    quantity: int
    created_at: datetime
    status: str = "waiting"


@dataclass(frozen=True, slots=True)
class Coupon:
    code: str
    kind: str
    amount: int
    group: str = ""
    min_spend_cents: int = 0
    usage_limit: int = 0
    used: int = 0


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: int
    event_id: int
    at: datetime
    changes: tuple[tuple[str, object, object], ...]


@dataclass(frozen=True, slots=True)
class Transfer:
    id: int
    booking_id: int
    from_email: str
    to_email: str
    status: str
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Notification:
    kind: str
    email: str
    event_id: int
    at: datetime
    payload: str = ""
