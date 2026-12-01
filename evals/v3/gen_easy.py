from __future__ import annotations

from gen_lib import PREAMBLE, add_task, read_fix

SERVICE = read_fix("service.py")
PRICING = read_fix("pricing.py")


def _with_helpers(service: str, helpers: str, book: str | None = None) -> str:
    text = service
    if "def normalize_email" not in helpers:
        pass
    needle = "_ACTIVE: frozenset[str] = frozenset({\"held\", \"confirmed\"})\n"
    if helpers and needle in text:
        text = text.replace(needle, needle + "\n" + helpers + "\n", 1)
    if book is not None:
        start = text.index("    def book(")
        end = text.index("    def get_booking(")
        text = text[:start] + book + "\n" + text[end:]
    return text


BOOK_HEAD = '''    def book(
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
'''


def build() -> None:
    _email()
    _slug()
    _money_tax()
    _window()
    _limit()
    _csv()
    _duration()
    _cursor()
    _idem()
    _settings()


def _email() -> None:
    helpers = '''
def normalize_email(email: str) -> str:
    text: str = (email or "").strip().lower()
    if "@" not in text:
        raise ValueError("invalid email")
    local, domain = text.split("@", 1)
    if not local or not domain or "@" in domain or " " in text:
        raise ValueError("invalid email")
    if domain in {"gmail.com", "googlemail.com"}:
        domain = "gmail.com"
        local = local.split("+", 1)[0].replace(".", "")
        if not local:
            raise ValueError("invalid email")
    return f"{local}@{domain}"
'''
    book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        email = normalize_email(email)
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        for existing in self.store.list_bookings(event_id):
            if existing.status in _ACTIVE and existing.email == email:
                raise ValueError("duplicate email")
        now = self.clock.now()
        from datetime import timedelta, timezone
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        status = "held" if hold else "confirmed"
        expires_at = (now + timedelta(seconds=ttl_seconds)) if hold else None
        total = quote(event, quantity)
        booking = Booking(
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
        return self.store.create_booking(booking)
'''
    stub_book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        email = email.strip().lower()
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now = self.clock.now()
        total = quote(event, quantity)
        booking = Booking(
            id=self.store.next_booking_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            status="confirmed",
            total_cents=total,
            created_at=now,
            expires_at=None,
            coupon_code=coupon_code,
            paid_cents=total,
            member=member,
            idempotency_key=idempotency_key,
        )
        return self.store.create_booking(booking)
'''
    tests = PREAMBLE + '''
class TestEmailNormalize(unittest.TestCase):
    def test_gmail_dots_and_plus_are_the_same_mailbox(self) -> None:
        service = _service()
        event = _event(service)
        first = service.book(event.id, "  Ada.Lovelace+fest@GMail.com  ", 1)
        self.assertEqual(first.email, "adalovelace@gmail.com")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "adalovelace@googlemail.com", 1)
        self.assertEqual(str(caught.exception), "duplicate email")

    def test_non_gmail_keeps_dots_and_rejects_bad_addresses(self) -> None:
        service = _service()
        event = _event(service)
        a = service.book(event.id, "ada.l@example.com", 1)
        b = service.book(event.id, "adal@example.com", 1)
        self.assertEqual(a.email, "ada.l@example.com")
        self.assertEqual(b.email, "adal@example.com")
        with self.assertRaises(ValueError):
            service.book(event.id, "nodomain", 1)
        with self.assertRaises(ValueError):
            service.book(event.id, "ada+tag@gmail.com", 1)  # local becomes empty? ada is kept... plus tag ada is ok
        # empty after stripping plus on gmail "+" only
        with self.assertRaises(ValueError):
            service.book(event.id, "+tag@gmail.com", 1)
        other = _event(service, title="Other", slug="other")
        # same mailbox may book a different event
        service.book(other.id, "adalovelace@gmail.com", 1)


if __name__ == "__main__":
    unittest.main()
'''
    # wait: second book ada+tag@gmail.com after adalovelace is already booked - normalize of ada+tag@gmail.com is ada@gmail.com, not a duplicate of adalovelace. That's fine, it would succeed. The comment is wrong. I'll use +tag@gmail.com for empty local. Good.
    # "ada+tag@gmail.com" would succeed as ada@gmail.com - remove that assertion.
    tests = tests.replace(
        '''        with self.assertRaises(ValueError):
            service.book(event.id, "ada+tag@gmail.com", 1)  # local becomes empty? ada is kept... plus tag ada is ok
        # empty after stripping plus on gmail "+" only
        with self.assertRaises(ValueError):
            service.book(event.id, "+tag@gmail.com", 1)
''',
        '''        with self.assertRaises(ValueError):
            service.book(event.id, "+tag@gmail.com", 1)
''',
    )
    add_task(
        task_id="email-normalize",
        difficulty="easy",
        title="Normalize booking emails and reject duplicates",
        description=(
            "Change EventService.book so the stored email is a normalized address, and so a second "
            "active (held or confirmed) booking for the same event and same mailbox is rejected with "
            "ValueError('duplicate email'). Normalization: strip surrounding whitespace, lowercase, "
            "and require exactly one @ with a non-empty local and domain part. For gmail.com and "
            "googlemail.com, treat the domain as gmail.com, drop a +tag from the local part, and "
            "remove dots from the local part. A local part that becomes empty is invalid "
            "(ValueError('invalid email')). Other domains keep dots and plus signs. The same "
            "mailbox may still book a different event. Leave capacity and pricing behavior unchanged."
        ),
        acceptance="normalized emails are unique per event among active bookings; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": _with_helpers(SERVICE, helpers, book)},
        stub={"src/service.py": _with_helpers(SERVICE, "", stub_book)},
    )


def _slug() -> None:
    helpers = '''
import re
import unicodedata

_RESERVED_SLUGS: frozenset[str] = frozenset({"admin", "api", "new", "edit", "events"})


def slugify(title: str, taken: set[str]) -> str:
    decomposed: str = unicodedata.normalize("NFKD", title)
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    if not text:
        text = "event"
    base: str = text
    candidate: str = base
    index: int = 2
    while candidate in taken or candidate in _RESERVED_SLUGS:
        candidate = f"{base}-{index}"
        index += 1
    return candidate
'''
    # patch create_event to use slugify when slug is None or empty
    src = SERVICE
    old = '''        event_id: int = self.store.next_event_id()
        event: Event = Event(
            id=event_id,
            title=title.strip(),
            slug=(slug or f"event-{event_id}").strip(),
'''
    new = '''        event_id: int = self.store.next_event_id()
        taken: set[str] = {item.slug for item in self.store.list_events()}
        resolved: str = slug.strip() if slug and slug.strip() else slugify(title, taken)
        if slug and slug.strip():
            resolved = slug.strip()
            if resolved in taken:
                raise ValueError("duplicate slug")
        else:
            resolved = slugify(title, taken)
        event: Event = Event(
            id=event_id,
            title=title.strip(),
            slug=resolved,
'''
    ref = _with_helpers(src.replace(old, new, 1), helpers)
    # stub: naive lower and spaces to hyphen, no reserved, no uniqueness suffix
    stub_repl = '''        event_id: int = self.store.next_event_id()
        resolved: str = (slug or title).strip().lower().replace(" ", "-")
        event: Event = Event(
            id=event_id,
            title=title.strip(),
            slug=resolved,
'''
    stub = src.replace(old, stub_repl, 1)
    tests = PREAMBLE + '''
class TestSlugUnique(unittest.TestCase):
    def test_unicode_reserved_and_collisions(self) -> None:
        service = _service()
        first = _event(service, title="Café Concert!")
        self.assertEqual(first.slug, "cafe-concert")
        second = _event(service, title="Cafe Concert")
        self.assertEqual(second.slug, "cafe-concert-2")
        reserved = _event(service, title="Admin")
        self.assertEqual(reserved.slug, "admin-2")
        third = _event(service, title="---")
        self.assertEqual(third.slug, "event")
        # explicit slug is kept if unique
        named = _event(service, title="X", slug="custom-slug")
        self.assertEqual(named.slug, "custom-slug")
        with self.assertRaises(ValueError) as caught:
            _event(service, title="Y", slug="custom-slug")
        self.assertEqual(str(caught.exception), "duplicate slug")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="slug-unique",
        difficulty="easy",
        title="Generate unique event slugs from titles",
        description=(
            "When EventService.create_event is called without a slug (None or blank), derive one from "
            "the title: NFKD-normalize and drop combining marks (so Café becomes Cafe), casefold, replace any run of characters other than a-z0-9 with "
            "a single hyphen, and strip leading and trailing hyphens. If the result is empty, use "
            "'event'. Reserved slugs admin, api, new, edit, and events are not allowed as the final "
            "slug; if the candidate is reserved or already used by another event, append -2, -3, ... "
            "until it is free. If a non-blank slug is provided, use it as-is (after strip) and raise "
            "ValueError('duplicate slug') when it is already taken. Do not change an explicit slug to "
            "avoid reserved words. Leave title unchanged besides the existing strip."
        ),
        acceptance="auto slugs are unique, reserved, and unicode-safe; explicit duplicates fail; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _money_tax() -> None:
    ref = '''"""Price quotes with coupons and tax, using banker's rounding."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise ValueError("invalid quantity")
    if not isinstance(tax_bps, int) or isinstance(tax_bps, bool) or tax_bps < 0:
        raise ValueError("invalid tax")
    subtotal = Decimal(event.price_cents) * Decimal(quantity)
    if coupon is not None:
        if coupon.kind == "percent":
            if coupon.amount < 0 or coupon.amount > 100:
                raise ValueError("invalid coupon")
            discount = (subtotal * Decimal(coupon.amount) / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
        elif coupon.kind == "amount":
            if coupon.amount < 0:
                raise ValueError("invalid coupon")
            discount = Decimal(min(coupon.amount, int(subtotal)))
        else:
            raise ValueError("invalid coupon")
        subtotal -= discount
    if subtotal < 0:
        subtotal = Decimal(0)
    tax = (subtotal * Decimal(tax_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
    return int(subtotal + tax)
'''
    stub = '''"""Naive quote that rounds tax the wrong way and allows bools."""

from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    subtotal = event.price_cents * quantity
    if coupon is not None and coupon.kind == "percent":
        subtotal -= subtotal * coupon.amount // 100
    elif coupon is not None:
        subtotal -= coupon.amount
    tax = (subtotal * tax_bps + 9999) // 10000
    return subtotal + tax
'''
    tests = PREAMBLE + '''
from src.models import Coupon
from src.pricing import quote

class TestMoneyTax(unittest.TestCase):
    def test_bankers_rounding_and_percent_coupon(self) -> None:
        service = _service()
        event = _event(service, price=101)
        coupon = Coupon(code="P", kind="percent", amount=15)
        # 101 * 2 = 202, 15% of 202 = 30.3 -> 30 (HALF_EVEN), taxable 172, tax 8.6% of 172
        # we only test quote(), not book
        self.assertEqual(quote(event, 2, coupon, tax_bps=0), 172)
        # 2.5 -> even; 15% of 15 = 2.25 -> 2
        event2 = _event(service, title="B", slug="b", price=15)
        self.assertEqual(quote(event2, 1, Coupon(code="Q", kind="percent", amount=15)), 13)

    def test_amount_coupon_tax_and_rejects_bool(self) -> None:
        service = _service()
        event = _event(service, price=1000)
        self.assertEqual(quote(event, 1, Coupon(code="A", kind="amount", amount=250), tax_bps=1000), 825)
        # tax of 12.5 -> 12 (half to even)
        event3 = _event(service, title="C", slug="c", price=125)
        self.assertEqual(quote(event3, 1, tax_bps=1000), 137)
        with self.assertRaises(ValueError):
            quote(event, True, tax_bps=0)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            quote(event, 1, tax_bps=True)  # type: ignore[arg-type]
        self.assertEqual(quote(event, 1, Coupon(code="Z", kind="amount", amount=5000)), 0)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="money-tax",
        difficulty="easy",
        title="Quote prices with coupons and banker's rounding",
        description=(
            "Replace src/pricing.py quote(event, quantity, coupon=None, tax_bps=0) so it computes an "
            "integer cent total. quantity must be an int (not bool) >= 1; tax_bps must be an int "
            "(not bool) >= 0. Otherwise raise ValueError('invalid quantity') or ValueError('invalid tax'). "
            "Start from price_cents * quantity. If a coupon is given, kind 'percent' subtracts "
            "amount percent of the subtotal, and kind 'amount' subtracts amount cents but never more "
            "than the subtotal. Other kinds or a negative percent/amount, or a percent outside 0..100, "
            "raise ValueError('invalid coupon'). Round the percent discount and the tax (tax_bps / 10000 "
            "of the post-discount subtotal) to the nearest cent with ROUND_HALF_EVEN (banker's rounding). "
            "The total is never negative. book() does not need to change for this task."
        ),
        acceptance="quote applies coupons and tax with HALF_EVEN rounding; unittest passes",
        src_files=["src/pricing.py"],
        tests=tests,
        reference={"src/pricing.py": ref},
        stub={"src/pricing.py": stub},
    )




def _patch_create_event_overlap(service: str, body_after_validate: str) -> str:
    marker = (
        "        starts_at = require_aware(starts_at, \"starts_at\")\n"
        "        ends_at = require_aware(ends_at, \"ends_at\")\n"
        "        if ends_at <= starts_at:\n"
        "            raise ValueError(\"invalid window\")\n"
    )
    if marker not in service:
        raise RuntimeError("create_event marker missing")
    return service.replace(marker, marker + body_after_validate, 1)


def _window() -> None:
    check = '''        venue: str = venue_id.strip()
        for other in self.store.list_events():
            if other.venue_id.strip() != venue:
                continue
            if starts_at < other.ends_at and ends_at > other.starts_at:
                raise ValueError("schedule conflict")
'''
    # stub: closed interval (back-to-back treated as conflict) or only same title
    stub_check = '''        venue: str = venue_id.strip()
        for other in self.store.list_events():
            if other.venue_id.strip() != venue:
                continue
            if starts_at <= other.ends_at and ends_at >= other.starts_at:
                raise ValueError("schedule conflict")
'''
    tests = PREAMBLE + '''
class TestWindowOverlap(unittest.TestCase):
    def test_overlap_and_back_to_back(self) -> None:
        service = _service()
        now = service.clock.now()
        a_start, a_end = now + timedelta(days=1), now + timedelta(days=1, hours=2)
        _event(service, title="A", starts=a_start, ends=a_end, venue="hall")
        with self.assertRaises(ValueError) as caught:
            _event(service, title="B", starts=a_start + timedelta(hours=1), ends=a_end + timedelta(hours=1), venue="hall")
        self.assertEqual(str(caught.exception), "schedule conflict")
        # back-to-back is allowed
        later = _event(service, title="C", starts=a_end, ends=a_end + timedelta(hours=1), venue="hall")
        self.assertEqual(later.title, "C")
        # a different venue may overlap
        _event(service, title="D", starts=a_start, ends=a_end, venue="other")
        # touching from the left
        _event(service, title="E", starts=a_start - timedelta(hours=1), ends=a_start, venue="hall")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="window-overlap",
        difficulty="easy",
        title="Reject overlapping events at the same venue",
        description=(
            "In EventService.create_event, reject a new event when another event already exists at the "
            "same venue_id and the half-open windows [starts_at, ends_at) overlap. Raise "
            "ValueError('schedule conflict'). Back-to-back events (one starts at the other's end) are "
            "allowed. Events at a different venue_id may overlap freely. Existing window validation "
            "(aware datetimes, ends after starts) stays as it is."
        ),
        acceptance="same-venue overlaps fail; back-to-back and other venues pass; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": _patch_create_event_overlap(SERVICE, check)},
        stub={"src/service.py": _patch_create_event_overlap(SERVICE, stub_check)},
    )


def _limit() -> None:
    # Patch __init__ and book
    init_old = '''    def __init__(self, store: Store | None = None, clock: Clock | None = None) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
'''
    init_new = '''    def __init__(
        self,
        store: Store | None = None,
        clock: Clock | None = None,
        max_bookings_per_window: int = 3,
        window_seconds: int = 3600,
    ) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
        self.max_bookings_per_window: int = max_bookings_per_window
        self.window_seconds: int = window_seconds
'''
    book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        mailbox: str = email.strip().lower()
        now = self.clock.now()
        from datetime import timedelta, timezone
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        window_start = now - timedelta(seconds=self.window_seconds)
        recent: int = 0
        for existing in self.store.list_bookings():
            if existing.email.strip().lower() != mailbox:
                continue
            if existing.status not in _ACTIVE:
                continue
            created = existing.created_at
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if window_start < created <= now:
                recent += 1
        if recent >= self.max_bookings_per_window:
            raise ValueError("rate limited")
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        status = "held" if hold else "confirmed"
        expires_at = (now + timedelta(seconds=ttl_seconds)) if hold else None
        total = quote(event, quantity)
        booking = Booking(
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
        return self.store.create_booking(booking)
'''
    stub_book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        now = self.clock.now()
        count = len(self.store.list_bookings())
        if count >= 3:
            raise ValueError("rate limited")
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        total = quote(event, quantity)
        booking = Booking(
            id=self.store.next_booking_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            status="confirmed",
            total_cents=total,
            created_at=now,
            expires_at=None,
            coupon_code=coupon_code,
            paid_cents=total,
            member=member,
            idempotency_key=idempotency_key,
        )
        return self.store.create_booking(booking)
'''
    ref = _with_helpers(SERVICE.replace(init_old, init_new, 1), "", book)
    stub = _with_helpers(SERVICE.replace(init_old, init_new, 1), "", stub_book)
    tests = PREAMBLE + '''
class TestSlidingLimit(unittest.TestCase):
    def test_three_then_block_and_expire(self) -> None:
        service = _service()
        event = _event(service, capacity=20)
        other = _event(service, title="Other", slug="other", capacity=20)
        service.book(event.id, "ada@example.com", 1)
        service.clock.advance(10)
        service.book(other.id, "Ada@example.com", 1)
        service.clock.advance(10)
        service.book(event.id, "ada@example.com", 1)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1)
        self.assertEqual(str(caught.exception), "rate limited")
        # a different email is fine
        service.book(event.id, "bob@example.com", 1)
        # after the first booking leaves the 3600s window
        service.clock.advance(3600 - 20 + 1)
        again = service.book(event.id, "ada@example.com", 1)
        self.assertEqual(again.email, "ada@example.com")

    def test_cancelled_and_custom_limit(self) -> None:
        service = EventService(clock=_clock(), max_bookings_per_window=1, window_seconds=60)
        event = _event(service)
        first = service.book(event.id, "ada@example.com", 1)
        service.cancel(first.id)
        # cancelled does not count
        service.book(event.id, "ada@example.com", 1)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="sliding-limit",
        difficulty="easy",
        title="Rate-limit bookings per email in a sliding window",
        description=(
            "Give EventService two constructor arguments, max_bookings_per_window=3 and "
            "window_seconds=3600, stored on the instance. In book(), count this email's active "
            "(held or confirmed) bookings whose created_at is in the half-open window "
            "(now - window_seconds, now]. Compare emails case-insensitively after strip. Count "
            "bookings across every event. If the count is already at the limit, raise "
            "ValueError('rate limited') before taking capacity. Cancelled bookings do not count. "
            "Store the email as the caller provided it."
        ),
        acceptance="the sliding window limits active bookings per email; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _csv() -> None:
    ref = '''"""Export event attendees as CSV."""

from __future__ import annotations

import csv
import io

from src.service import EventService

_ACTIVE: frozenset[str] = frozenset({"held", "confirmed"})


def export_attendees(service: EventService, event_id: int) -> str:
    service.get_event(event_id)
    rows: list[tuple[str, int, str, int, int]] = []
    for booking in service.store.list_bookings(event_id):
        if booking.status not in _ACTIVE:
            continue
        rows.append((booking.email, booking.quantity, booking.status, booking.total_cents, booking.id))
    rows.sort(key=lambda item: (item[0], item[4]))
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\\n")
    writer.writerow(["email", "quantity", "status", "total_cents"])
    for email, quantity, status, total, _booking_id in rows:
        writer.writerow([email, quantity, status, total])
    return buffer.getvalue()
'''
    stub = '''"""Incomplete attendee export."""

from __future__ import annotations

from src.service import EventService


def export_attendees(service: EventService, event_id: int) -> str:
    lines: list[str] = ["email,quantity,status"]
    for booking in service.store.list_bookings(event_id):
        lines.append(f"{booking.email},{booking.quantity},{booking.status}")
    return "\\n".join(lines)
'''
    tests = PREAMBLE + '''
from src.attendees import export_attendees

class TestCsvAttendees(unittest.TestCase):
    def test_header_sort_quotes_and_skips_cancelled(self) -> None:
        service = _service()
        event = _event(service, capacity=20)
        service.book(event.id, "zoe@example.com", 2)
        service.book(event.id, "ada@example.com", 1)
        gone = service.book(event.id, "mia@example.com", 1)
        service.cancel(gone.id)
        service.book(event.id, "a,weird@example.com", 1)
        other = _event(service, title="Other", slug="other")
        service.book(other.id, "skip@example.com", 1)
        text = export_attendees(service, event.id)
        rows = list(__import__("csv").reader(text.splitlines()))
        self.assertEqual(rows[0], ["email", "quantity", "status", "total_cents"])
        self.assertTrue(text.endswith("\\n"))
        emails = [row[0] for row in rows[1:]]
        self.assertEqual(emails, ["a,weird@example.com", "ada@example.com", "zoe@example.com"])
        self.assertIn('"a,weird@example.com"', text)
        self.assertNotIn("mia@example.com", text)
        self.assertNotIn("skip@example.com", text)
        self.assertEqual(rows[2], ["ada@example.com", "1", "confirmed", "1000"])
        self.assertEqual(rows[3], ["zoe@example.com", "2", "confirmed", "2000"])



if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="csv-attendees",
        difficulty="easy",
        title="Export attendees to RFC-style CSV",
        description=(
            "Add src/attendees.py with export_attendees(service, event_id) -> str. It must look up "
            "the event (KeyError if missing), then write a CSV with header "
            "email,quantity,status,total_cents and one row per held or confirmed booking of that "
            "event. Cancelled bookings and bookings of other events are omitted. Sort rows by email "
            "then booking id. Use the csv module (commas in emails must be quoted). Use Unix "
            "newlines. quantity and total_cents are integers."
        ),
        acceptance="CSV export is sorted, quoted, and skips cancelled rows; unittest passes",
        src_files=["src/attendees.py"],
        tests=tests,
        reference={"src/attendees.py": ref},
        stub={"src/attendees.py": stub},
    )


def _duration() -> None:
    ref = '''"""Parse compact and ISO-8601 durations into timedeltas."""

from __future__ import annotations

import re
from datetime import timedelta

_COMPACT: re.Pattern[str] = re.compile(
    r"^(?:(?P<d>\\d+)d)?(?:(?P<h>\\d+)h)?(?:(?P<m>\\d+)m)?(?:(?P<s>\\d+)s)?$"
)


def parse_duration(text: str) -> timedelta:
    raw: str = (text or "").strip()
    if not raw:
        raise ValueError("invalid duration")
    if raw.startswith("P") or raw.startswith("p"):
        return _parse_iso(raw.upper())
    match = _COMPACT.fullmatch(raw.lower())
    if match is None or not any(match.groups()):
        raise ValueError("invalid duration")
    days = int(match.group("d") or 0)
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m") or 0)
    seconds = int(match.group("s") or 0)
    return timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)


def _parse_iso(raw: str) -> timedelta:
    if raw in {"P", "PT"} or "W" in raw or "Y" in raw or "M" in raw and "T" not in raw:
        raise ValueError("invalid duration")
    # Reject years/months/weeks explicitly; months after T are minutes.
    if re.search(r"P[^T]*[YM]", raw) or "W" in raw:
        raise ValueError("invalid duration")
    match = re.fullmatch(
        r"P(?:(?P<d>\\d+)D)?(?:T(?:(?P<h>\\d+)H)?(?:(?P<m>\\d+)M)?(?:(?P<s>\\d+)S)?)?",
        raw,
    )
    if match is None or not any(match.group(name) for name in ("d", "h", "m", "s")):
        raise ValueError("invalid duration")
    return timedelta(
        days=int(match.group("d") or 0),
        hours=int(match.group("h") or 0),
        minutes=int(match.group("m") or 0),
        seconds=int(match.group("s") or 0),
    )
'''
    stub = '''from __future__ import annotations

from datetime import timedelta


def parse_duration(text: str) -> timedelta:
    text = text.strip().lower()
    if text.endswith("m"):
        return timedelta(minutes=int(text[:-1]))
    if text.endswith("h"):
        return timedelta(hours=int(text[:-1]))
    raise ValueError("invalid duration")
'''
    tests = PREAMBLE + '''
from datetime import timedelta
from src.duration import parse_duration

class TestDurationParse(unittest.TestCase):
    def test_compact_and_iso(self) -> None:
        self.assertEqual(parse_duration("2h30m"), timedelta(hours=2, minutes=30))
        self.assertEqual(parse_duration("90m"), timedelta(minutes=90))
        self.assertEqual(parse_duration("1d2h"), timedelta(days=1, hours=2))
        self.assertEqual(parse_duration("PT15M"), timedelta(minutes=15))
        self.assertEqual(parse_duration("P1DT2H"), timedelta(days=1, hours=2))
        self.assertEqual(parse_duration("  45s "), timedelta(seconds=45))

    def test_rejects_bad_values(self) -> None:
        for bad in ["", "P", "PT", "P1Y", "P2W", "P1M", "-2h", "2 hours", "h30m"]:
            with self.assertRaises(ValueError) as caught:
                parse_duration(bad)
            self.assertEqual(str(caught.exception), "invalid duration")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="duration-parse",
        difficulty="easy",
        title="Parse compact and ISO-8601 durations",
        description=(
            "Add src/duration.py with parse_duration(text) -> datetime.timedelta. Accept a compact "
            "form like 2h30m, 90m, 1d2h, 45s (any combination of d/h/m/s, lowercase or uppercase, "
            "optional surrounding whitespace) and an ISO-8601 subset: PnD, PTnH, PTnM, PTnS, and "
            "combinations such as P1DT2H or PT15M. Reject empty input, bare P or PT, years, months, "
            "weeks, negatives, and free text with ValueError('invalid duration'). Do not accept a "
            "leading minus."
        ),
        acceptance="compact and ISO durations parse; invalid input is rejected; unittest passes",
        src_files=["src/duration.py"],
        tests=tests,
        reference={"src/duration.py": ref},
        stub={"src/duration.py": stub},
    )


def _cursor() -> None:
    helpers = '''
def _aware(value):
    from datetime import timezone
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
'''
    # append method before end of class - after update_event or list_events
    method = '''
    def list_events_page(
        self,
        limit: int,
        cursor: str | None = None,
        published_only: bool = True,
    ) -> dict[str, object]:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 50:
            raise ValueError("invalid limit")
        events = list(self.store.list_events())
        if published_only:
            events = [event for event in events if event.published]
        def sort_key(event: Event):
            instant = event.starts_at
            if instant.tzinfo is None:
                from datetime import timezone as tz
                instant = instant.replace(tzinfo=tz.utc)
            return (instant, event.id)
        events.sort(key=sort_key)
        start = 0
        if cursor:
            try:
                last_id = int(cursor)
            except (TypeError, ValueError) as exc:
                raise ValueError("invalid cursor") from exc
            index = next((i for i, event in enumerate(events) if event.id == last_id), None)
            if index is None:
                raise ValueError("invalid cursor")
            start = index + 1
        page = events[start : start + limit]
        next_cursor: str | None = str(page[-1].id) if start + limit < len(events) and page else (str(page[-1].id) if start + len(page) < len(events) else None)
        if start + len(page) < len(events) and page:
            next_cursor = str(page[-1].id)
        else:
            next_cursor = None
        return {"items": page, "next_cursor": next_cursor}
'''
    # stub: ignores published_only, no sort, no cursor validation
    stub_method = '''
    def list_events_page(self, limit: int, cursor: str | None = None, published_only: bool = True) -> dict[str, object]:
        events = list(self.store.list_events())
        start = int(cursor or 0)
        page = events[start:start + limit]
        return {"items": page, "next_cursor": str(start + limit)}
'''
    # insert before last line (end of file, class already ended? service.py ends with methods inside class)
    # File ends with update_event method. Append before EOF still inside class if last lines are method body.
    ref = SERVICE.rstrip() + "\n" + method + "\n"
    stub = SERVICE.rstrip() + "\n" + stub_method + "\n"
    tests = PREAMBLE + '''
class TestCursorPage(unittest.TestCase):
    def test_order_published_and_cursor(self) -> None:
        service = _service()
        now = service.clock.now()
        late = _event(service, title="Late", slug="late", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=1))
        early = _event(service, title="Early", slug="early", starts=now + timedelta(days=1), ends=now + timedelta(days=1, hours=1))
        hidden = _event(service, title="Hidden", slug="hidden", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=1), published=False)
        mid = _event(service, title="Mid", slug="mid", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=1))
        first = service.list_events_page(2)
        self.assertEqual([item.slug for item in first["items"]], ["early", "mid"])
        self.assertEqual(first["next_cursor"], str(mid.id))
        second = service.list_events_page(2, cursor=first["next_cursor"])
        self.assertEqual([item.slug for item in second["items"]], ["late"])
        self.assertIsNone(second["next_cursor"])
        all_items = service.list_events_page(10, published_only=False)
        self.assertEqual([item.slug for item in all_items["items"]], ["early", "hidden", "mid", "late"])
        with self.assertRaises(ValueError):
            service.list_events_page(0)
        with self.assertRaises(ValueError):
            service.list_events_page(51)
        with self.assertRaises(ValueError):
            service.list_events_page(True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            service.list_events_page(2, cursor="nope")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="cursor-page",
        difficulty="easy",
        title="Cursor-paginate events by start time",
        description=(
            "Add EventService.list_events_page(limit, cursor=None, published_only=True) -> "
            "{'items', 'next_cursor'}. limit must be an int (not bool) from 1 to 50 inclusive, else "
            "ValueError('invalid limit'). Sort by starts_at ascending, then id. When published_only is "
            "true, skip unpublished events. cursor is the decimal id (as a string) of the last item on "
            "the previous page; the next page starts after that event in the sorted list. An unknown or "
            "non-integer cursor raises ValueError('invalid cursor'). next_cursor is str(id) of the last "
            "item of this page when more items remain, otherwise None. An empty last page has "
            "next_cursor None."
        ),
        acceptance="pages are ordered, honor published_only, and use opaque id cursors; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _idem() -> None:
    book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        key: str | None = idempotency_key.strip() if idempotency_key and idempotency_key.strip() else None
        email_key: str = email.strip().lower()
        if key:
            previous_id = self.store.get_idempotent(key)
            if previous_id is not None:
                previous = self.get_booking(previous_id)
                if (
                    previous.event_id == event_id
                    and previous.email.strip().lower() == email_key
                    and previous.quantity == quantity
                ):
                    return previous
                raise ValueError("idempotency conflict")
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now = self.clock.now()
        from datetime import timedelta, timezone
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        status = "held" if hold else "confirmed"
        expires_at = (now + timedelta(seconds=ttl_seconds)) if hold else None
        total = quote(event, quantity)
        booking = Booking(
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
            idempotency_key=key,
        )
        created = self.store.create_booking(booking)
        if key:
            self.store.put_idempotent(key, created.id)
        return created
'''
    stub_book = BOOK_HEAD + '''
        event: Event = self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        if idempotency_key and idempotency_key in self.store.idempotency:
            return self.store.idempotency[idempotency_key]
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now = self.clock.now()
        total = quote(event, quantity)
        booking = Booking(
            id=self.store.next_booking_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            status="confirmed",
            total_cents=total,
            created_at=now,
            expires_at=None,
            coupon_code=coupon_code,
            paid_cents=total,
            member=member,
            idempotency_key=idempotency_key,
        )
        created = self.store.create_booking(booking)
        if idempotency_key:
            self.store.idempotency[idempotency_key] = created
        return created
'''
    tests = PREAMBLE + '''
class TestIdempotentBook(unittest.TestCase):
    def test_replay_same_payload(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        first = service.book(event.id, "ada@example.com", 2, idempotency_key=" k1 ")
        again = service.book(event.id, "Ada@example.com", 2, idempotency_key="k1")
        self.assertEqual(first.id, again.id)
        self.assertEqual(service.taken(event.id), 2)

    def test_conflict_and_blank_key(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        service.book(event.id, "ada@example.com", 1, idempotency_key="k1")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 2, idempotency_key="k1")
        self.assertEqual(str(caught.exception), "idempotency conflict")
        with self.assertRaises(ValueError):
            service.book(event.id, "bob@example.com", 1, idempotency_key="k1")
        a = service.book(event.id, "c@example.com", 1, idempotency_key="   ")
        b = service.book(event.id, "d@example.com", 1, idempotency_key=None)
        self.assertNotEqual(a.id, b.id)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="idempotent-book",
        difficulty="easy",
        title="Make bookings idempotent by key",
        description=(
            "When book() is given a non-blank idempotency_key (strip whitespace; blank or None means "
            "no key), remember the created booking on store.idempotency under the stripped key. A later "
            "call with the same key must return that booking and must not take more capacity if the "
            "payload matches: same event_id, same email (strip, case-insensitive), and same quantity. "
            "A mismatched payload raises ValueError('idempotency conflict'). Keys are global, not per "
            "event. Leave other book() behavior unchanged."
        ),
        acceptance="replays return the same booking; conflicts and blank keys are handled; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": _with_helpers(SERVICE, "", book)},
        stub={"src/service.py": _with_helpers(SERVICE, "", stub_book)},
    )


def _settings() -> None:
    ref = '''"""Load nested JSON settings with includes and env overrides."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def load_settings(path: str | Path, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    resolved = Path(path).resolve()
    data: dict[str, Any] = _load(resolved, set())
    if environ:
        for raw_key, raw_value in environ.items():
            if not raw_key.startswith("SETTINGS_"):
                continue
            key: str = raw_key[len("SETTINGS_"):].lower()
            data[key] = _coerce(raw_value)
    return data


def _load(path: Path, seen: set[Path]) -> dict[str, Any]:
    if path in seen:
        raise ValueError("include cycle")
    if not path.is_file():
        raise ValueError("missing include")
    seen = set(seen)
    seen.add(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("invalid settings")
    includes = payload.get("include") or []
    if isinstance(includes, str):
        includes = [includes]
    merged: dict[str, Any] = {}
    for rel in includes:
        child = (path.parent / rel).resolve()
        merged.update(_load(child, seen))
    for key, value in payload.items():
        if key == "include":
            continue
        merged[key] = value
    return merged


def _coerce(raw: str) -> object:
    lowered: str = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    try:
        if raw.isdigit() or (raw.startswith("-") and raw[1:].isdigit()):
            return int(raw)
    except Exception:
        pass
    return raw
'''
    stub = '''from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


def load_settings(path: str | Path, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.pop("include", None)
    if environ:
        data.update({k: v for k, v in environ.items()})
    return data
'''
    tests = PREAMBLE + '''
import json
from pathlib import Path
from src.settings import load_settings

class TestConfigIncludes(unittest.TestCase):
    def test_includes_override_env_and_cycles(self) -> None:
        root = Path(self.id().replace(".", "_") + "_cfg")
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        root.mkdir()
        (root / "base.json").write_text(json.dumps({"timezone": "UTC", "tax_bps": 0, "name": "base"}), encoding="utf-8")
        (root / "local.json").write_text(
            json.dumps({"include": "base.json", "tax_bps": 100, "venue": "hall"}),
            encoding="utf-8",
        )
        data = load_settings(root / "local.json")
        self.assertEqual(data["timezone"], "UTC")
        self.assertEqual(data["tax_bps"], 100)
        self.assertEqual(data["name"], "base")
        self.assertEqual(data["venue"], "hall")
        self.assertNotIn("include", data)
        env = load_settings(root / "local.json", environ={"SETTINGS_TAX_BPS": "250", "SETTINGS_LIVE": "true", "IGNORE": "1"})
        self.assertEqual(env["tax_bps"], 250)
        self.assertIs(env["live"], True)
        self.assertNotIn("IGNORE", env)
        (root / "a.json").write_text(json.dumps({"include": "b.json"}), encoding="utf-8")
        (root / "b.json").write_text(json.dumps({"include": "a.json"}), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            load_settings(root / "a.json")
        self.assertEqual(str(caught.exception), "include cycle")
        with self.assertRaises(ValueError):
            load_settings(root / "missing.json")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="config-includes",
        difficulty="easy",
        title="Load JSON settings with includes and env overrides",
        description=(
            "Add src/settings.py with load_settings(path, environ=None) -> dict. Files are JSON "
            "objects. An 'include' key may be a string or a list of paths relative to the including "
            "file; load includes first, then let the current file's other keys win. Detect cycles with "
            "ValueError('include cycle') and a missing file with ValueError('missing include'). Drop "
            "the include key from the result. If environ is given, keys starting with SETTINGS_ override "
            "the result: strip the prefix, lowercase the rest, coerce 'true'/'false' to bools and "
            "digit strings (optional leading minus) to int. Ignore other env keys."
        ),
        acceptance="includes merge, env overrides, and cycles fail; unittest passes",
        src_files=["src/settings.py"],
        tests=tests,
        reference={"src/settings.py": ref},
        stub={"src/settings.py": stub},
    )
