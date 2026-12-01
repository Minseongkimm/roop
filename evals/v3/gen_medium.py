from __future__ import annotations

from gen_lib import PREAMBLE, add_task, read_fix

SERVICE = read_fix("service.py")
API = read_fix("api.py")
PRICING = read_fix("pricing.py")


def append(service: str, methods: str) -> str:
    return service.rstrip() + "\n" + methods + "\n"


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if old not in source:
        raise RuntimeError(f"missing {label}")
    return source.replace(old, new, 1)


def build() -> None:
    _hold()
    _waitlist_promote()
    _coupon()
    _refund()
    _transfer()
    _search()
    _recurring()
    _audit()
    _api()
    _waitlist_on_capacity()


TAKEN = '''    def taken(self, event_id: int) -> int:
        return sum(row.quantity for row in self.store.list_bookings(event_id) if row.status in _ACTIVE)
'''

TAKEN_EXPIRE = '''    def taken(self, event_id: int) -> int:
        self.expire_holds()
        return sum(row.quantity for row in self.store.list_bookings(event_id) if row.status in _ACTIVE)
'''


def _hold() -> None:
    methods = '''
    def expire_holds(self) -> int:
        now = self.clock.now()
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        expired = 0
        for booking in self.store.list_bookings():
            if booking.status != "held":
                continue
            if booking.expires_at is None:
                continue
            expires = booking.expires_at
            if expires.tzinfo is None:
                from datetime import timezone
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= now:
                self.store.save_booking(
                    type(booking)(
                        **{**{f: getattr(booking, f) for f in booking.__dataclass_fields__}, "status": "expired"}
                    )
                )
                expired += 1
        return expired

    def confirm(self, booking_id: int) -> Booking:
        booking = self.get_booking(booking_id)
        if booking.status == "expired":
            raise ValueError("hold expired")
        if booking.status != "held":
            raise ValueError("not held")
        now = self.clock.now()
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        if booking.expires_at is not None:
            expires = booking.expires_at
            if expires.tzinfo is None:
                from datetime import timezone
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= now:
                self.expire_holds()
                raise ValueError("hold expired")
        updated = type(booking)(
            **{
                **{f: getattr(booking, f) for f in booking.__dataclass_fields__},
                "status": "confirmed",
                "paid_cents": booking.total_cents,
                "expires_at": None,
            }
        )
        return self.store.save_booking(updated)
'''
    # Booking is imported; using type(booking) and __dataclass_fields__ is ok.
    stub_methods = '''
    def expire_holds(self) -> int:
        return 0

    def confirm(self, booking_id: int) -> Booking:
        booking = self.get_booking(booking_id)
        updated = type(booking)(
            **{
                **{f: getattr(booking, f) for f in booking.__dataclass_fields__},
                "status": "confirmed",
                "paid_cents": booking.total_cents,
            }
        )
        return self.store.save_booking(updated)
'''
    ref = replace_once(append(SERVICE, methods), TAKEN, TAKEN_EXPIRE, "taken")
    stub = append(SERVICE, stub_methods)
    tests = PREAMBLE + '''
class TestReservationHold(unittest.TestCase):
    def test_hold_uses_capacity_then_expires(self) -> None:
        service = _service()
        event = _event(service, capacity=2, price=500)
        held = service.book(event.id, "ada@example.com", 2, hold=True, ttl_seconds=60)
        self.assertEqual(held.status, "held")
        self.assertEqual(service.taken(event.id), 2)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "sold out")
        service.clock.advance(60)
        self.assertEqual(service.taken(event.id), 0)
        self.assertEqual(service.get_booking(held.id).status, "expired")
        late = service.book(event.id, "bob@example.com", 2)
        self.assertEqual(late.status, "confirmed")

    def test_confirm_and_reject_late_confirm(self) -> None:
        service = _service()
        event = _event(service, capacity=3)
        held = service.book(event.id, "ada@example.com", 1, hold=True, ttl_seconds=30)
        confirmed = service.confirm(held.id)
        self.assertEqual(confirmed.status, "confirmed")
        self.assertEqual(confirmed.paid_cents, confirmed.total_cents)
        with self.assertRaises(ValueError) as caught:
            service.confirm(confirmed.id)
        self.assertEqual(str(caught.exception), "not held")
        late = service.book(event.id, "bob@example.com", 1, hold=True, ttl_seconds=10)
        service.clock.advance(10)
        with self.assertRaises(ValueError) as caught:
            service.confirm(late.id)
        self.assertEqual(str(caught.exception), "hold expired")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="reservation-hold",
        difficulty="medium",
        title="Expire holds and confirm reservations",
        description=(
            "book(..., hold=True) already creates a held booking with expires_at. Add "
            "EventService.expire_holds() which marks held bookings whose expires_at is <= now as "
            "status 'expired' and returns how many it expired. taken() and book() must not count "
            "expired holds toward capacity; calling taken() or book() should expire due holds first. "
            "confirm(booking_id) turns a still-valid hold into confirmed, sets paid_cents to "
            "total_cents, and clears expires_at. Confirming a non-hold raises ValueError('not held'). "
            "Confirming a hold that is already due (or already expired) raises ValueError('hold expired')."
        ),
        acceptance="holds occupy capacity until they expire; confirm and expire behave as specified; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _copy_booking(status_expr="booking.status"):
    return True


def _waitlist_promote() -> None:
    methods = '''
    def join_waitlist(self, event_id: int, email: str, quantity: int) -> WaitlistEntry:
        from src.models import WaitlistEntry
        self.get_event(event_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        now = self.clock.now()
        entry = WaitlistEntry(
            id=self.store.next_waitlist_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            created_at=now,
            status="waiting",
        )
        return self.store.create_waitlist(entry)

    def promote_waitlist(self, event_id: int) -> list[Booking]:
        from src.models import WaitlistEntry
        self.get_event(event_id)
        promoted: list[Booking] = []
        for entry in list(self.store.list_waitlist(event_id)):
            if entry.status != "waiting":
                continue
            remaining = self.get_event(event_id).capacity - self.taken(event_id)
            if entry.quantity > remaining:
                continue
            booking = self.book(event_id, entry.email, entry.quantity)
            self.store.save_waitlist(
                WaitlistEntry(
                    id=entry.id,
                    event_id=entry.event_id,
                    email=entry.email,
                    quantity=entry.quantity,
                    created_at=entry.created_at,
                    status="promoted",
                )
            )
            promoted.append(booking)
        return promoted
'''
    # patch cancel to promote after cancel
    cancel_end = '''        return self.store.save_booking(updated)
'''
    cancel_new = '''        saved = self.store.save_booking(updated)
        self.promote_waitlist(saved.event_id)
        return self.get_booking(saved.id)
'''
    # Only replace the last occurrence in cancel - the file's last return in cancel is the only "return self.store.save_booking(updated)" in cancel. There's maybe others? save_booking is only in cancel in fixture service.
    ref = append(SERVICE, methods)
    if ref.count("        return self.store.save_booking(updated)\n") != 1:
        raise RuntimeError("unexpected save_booking count")
    ref = replace_once(ref, "        return self.store.save_booking(updated)\n", cancel_new, "cancel")
    stub_methods = '''
    def join_waitlist(self, event_id: int, email: str, quantity: int) -> WaitlistEntry:
        from src.models import WaitlistEntry
        self.get_event(event_id)
        entry = WaitlistEntry(
            id=self.store.next_waitlist_id(),
            event_id=event_id,
            email=email,
            quantity=quantity,
            created_at=self.clock.now(),
            status="waiting",
        )
        return self.store.create_waitlist(entry)

    def promote_waitlist(self, event_id: int) -> list[Booking]:
        return []
'''
    stub = append(SERVICE, stub_methods)
    tests = PREAMBLE + '''
from src.models import WaitlistEntry

class TestWaitlistPromote(unittest.TestCase):
    def test_cancel_promotes_fifo_and_skips_too_large(self) -> None:
        service = _service()
        event = _event(service, capacity=5, price=100)
        first = service.book(event.id, "owner@example.com", 5)
        a = service.join_waitlist(event.id, "ada@example.com", 3)
        b = service.join_waitlist(event.id, "bob@example.com", 4)
        c = service.join_waitlist(event.id, "cia@example.com", 2)
        self.assertEqual(a.status, "waiting")
        service.cancel(first.id)
        # remaining 5: ada(3) fits, bob(4) does not, cia(2) fits in leftover 2
        self.assertEqual(service.get_waitlist_status(a.id) if hasattr(service, "get_waitlist_status") else service.store.get_waitlist(a.id).status, "promoted")
        self.assertEqual(service.store.get_waitlist(b.id).status, "waiting")
        self.assertEqual(service.store.get_waitlist(c.id).status, "promoted")
        emails = [row.email for row in service.list_bookings(event.id) if row.status == "confirmed"]
        self.assertEqual(sorted(emails), ["ada@example.com", "cia@example.com"])
        self.assertEqual(service.taken(event.id), 5)

    def test_rejects_bad_quantity(self) -> None:
        service = _service()
        event = _event(service)
        with self.assertRaises(ValueError):
            service.join_waitlist(event.id, "ada@example.com", 0)
        with self.assertRaises(ValueError):
            service.join_waitlist(event.id, "ada@example.com", True)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="waitlist-promote",
        difficulty="medium",
        title="Promote the waitlist when cancellations free seats",
        description=(
            "Add EventService.join_waitlist(event_id, email, quantity) -> WaitlistEntry with status "
            "'waiting'. quantity must be an int (not bool) >= 1, else ValueError('invalid quantity'). "
            "Add promote_waitlist(event_id) which walks waiting entries in FIFO order (store id / "
            "created order). If an entry's quantity fully fits in remaining capacity, create a "
            "confirmed booking for that email and mark the entry 'promoted'. If it does not fit, "
            "leave it waiting and keep going (skip, do not stop). cancel() must call promote_waitlist "
            "on the booking's event after the cancellation is saved."
        ),
        acceptance="cancellations promote fitting FIFO waiters and skip too-large ones; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )




def _coupon() -> None:
    pricing = '''"""Price quotes with stacked coupons."""

from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    coupons = [coupon] if coupon is not None else []
    return quote_stack(event, quantity, coupons, tax_bps=tax_bps)


def quote_stack(event: Event, quantity: int, coupons: list[Coupon], tax_bps: int = 0) -> int:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
        raise ValueError("invalid quantity")
    subtotal = event.price_cents * quantity
    original = subtotal
    seen_groups: set[str] = set()
    for coupon in coupons:
        if coupon.min_spend_cents and original < coupon.min_spend_cents:
            raise ValueError("coupon min spend")
        if coupon.usage_limit and coupon.used >= coupon.usage_limit:
            raise ValueError("coupon exhausted")
        if coupon.group and coupon.group in seen_groups:
            raise ValueError("coupon group conflict")
        if coupon.group:
            seen_groups.add(coupon.group)
        if coupon.kind == "percent":
            if coupon.amount < 0 or coupon.amount > 100:
                raise ValueError("invalid coupon")
            subtotal -= subtotal * coupon.amount // 100
        elif coupon.kind == "amount":
            if coupon.amount < 0:
                raise ValueError("invalid coupon")
            subtotal -= min(coupon.amount, subtotal)
        else:
            raise ValueError("invalid coupon")
    if subtotal < 0:
        subtotal = 0
    tax = subtotal * tax_bps // 10000
    return subtotal + tax
'''
    # patch book to honor coupon_code as comma-separated codes and increment used
    book_old = '''        total: int = quote(event, quantity)
        booking: Booking = Booking(
'''
    book_new = '''        coupons = self._coupons_from_code(coupon_code)
        total: int = quote_stack(event, quantity, coupons)
        for coupon in coupons:
            self.store.put_coupon(
                type(coupon)(
                    **{
                        **{f: getattr(coupon, f) for f in coupon.__dataclass_fields__},
                        "used": coupon.used + 1,
                    }
                )
            )
        booking: Booking = Booking(
'''
    helpers = '''
    def add_coupon(self, coupon: Coupon) -> Coupon:
        if self.store.get_coupon(coupon.code):
            raise ValueError("duplicate coupon")
        return self.store.put_coupon(coupon)

    def _coupons_from_code(self, coupon_code: str | None) -> list[Coupon]:
        if not coupon_code or not coupon_code.strip():
            return []
        found: list[Coupon] = []
        for raw in coupon_code.split(","):
            code = raw.strip()
            if not code:
                continue
            coupon = self.store.get_coupon(code)
            if coupon is None:
                raise ValueError("unknown coupon")
            found.append(coupon)
        return found
'''
    src = SERVICE
    # add imports
    src = replace_once(src, "from src.models import Booking, Event\n", "from src.models import Booking, Coupon, Event\n", "imports")
    src = replace_once(src, "from src.pricing import quote\n", "from src.pricing import quote, quote_stack\n", "pricing import")
    src = append(src, helpers)
    src = replace_once(src, book_old, book_new, "book total")
    stub_pricing = '''from __future__ import annotations

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    total = event.price_cents * quantity
    if coupon is not None and coupon.kind == "percent":
        total -= total * coupon.amount // 100
    elif coupon is not None:
        total -= coupon.amount
    return total


def quote_stack(event: Event, quantity: int, coupons: list[Coupon], tax_bps: int = 0) -> int:
    total = event.price_cents * quantity
    for coupon in coupons:
        if coupon.kind == "percent":
            total -= total * coupon.amount // 100
        else:
            total -= coupon.amount
    return total
'''
    stub = replace_once(SERVICE, "from src.models import Booking, Event\n", "from src.models import Booking, Coupon, Event\n", "i")
    stub = append(stub, '''
    def add_coupon(self, coupon: Coupon) -> Coupon:
        return self.store.put_coupon(coupon)
''')
    tests = PREAMBLE + '''
from src.models import Coupon
from src.pricing import quote_stack

class TestCouponStack(unittest.TestCase):
    def test_stack_different_groups_and_min_spend(self) -> None:
        service = _service()
        event = _event(service, price=1000, capacity=10)
        service.add_coupon(Coupon(code="P10", kind="percent", amount=10, group="percent"))
        service.add_coupon(Coupon(code="A100", kind="amount", amount=100, group="amount", min_spend_cents=1500))
        # 2 tickets = 2000, amount then? order is listed: P10 then A100
        # 2000 - 10% = 1800, then -100 = 1700. min spend 1500 ok.
        booking = service.book(event.id, "ada@example.com", 2, coupon_code="P10,A100")
        self.assertEqual(booking.total_cents, 1700)
        self.assertEqual(service.store.get_coupon("P10").used, 1)

    def test_group_conflict_exhausted_and_unknown(self) -> None:
        service = _service()
        event = _event(service, price=1000, capacity=10)
        service.add_coupon(Coupon(code="P10", kind="percent", amount=10, group="sale"))
        service.add_coupon(Coupon(code="P20", kind="percent", amount=20, group="sale"))
        service.add_coupon(Coupon(code="ONCE", kind="amount", amount=50, usage_limit=1))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1, coupon_code="P10,P20")
        self.assertEqual(str(caught.exception), "coupon group conflict")
        service.book(event.id, "ada@example.com", 1, coupon_code="ONCE")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1, coupon_code="ONCE")
        self.assertEqual(str(caught.exception), "coupon exhausted")
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "cia@example.com", 1, coupon_code="NOPE")
        self.assertEqual(str(caught.exception), "unknown coupon")
        cheap = _event(service, title="Cheap", slug="cheap", price=100, capacity=10)
        service.add_coupon(Coupon(code="BIG", kind="amount", amount=10, min_spend_cents=500))
        with self.assertRaises(ValueError) as caught:
            service.book(cheap.id, "ada@example.com", 1, coupon_code="BIG")
        self.assertEqual(str(caught.exception), "coupon min spend")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="coupon-stack",
        difficulty="medium",
        title="Stack coupons with groups, min spend, and usage limits",
        description=(
            "Add EventService.add_coupon(coupon) which stores a coupon and raises "
            "ValueError('duplicate coupon') when the code already exists. book(..., coupon_code=) "
            "accepts a comma-separated list of codes, looked up in that order. Unknown codes raise "
            "ValueError('unknown coupon'). Two coupons that share a non-empty group cannot be combined "
            "(ValueError('coupon group conflict')). A coupon with min_spend_cents only applies if the "
            "undiscounted subtotal (price * quantity) meets it, else ValueError('coupon min spend'). "
            "A coupon with usage_limit > 0 may be used that many times, then ValueError('coupon exhausted'). "
            "Apply discounts in listed order: percent takes amount percent of the current subtotal "
            "(integer division), amount subtracts cents but not below zero. Increment used after a "
            "successful booking. Put stacking math in src/pricing.py as quote_stack(event, quantity, coupons)."
        ),
        acceptance="stacking, group conflicts, min spend, and usage limits work; unittest passes",
        src_files=["src/service.py", "src/pricing.py"],
        tests=tests,
        reference={"src/service.py": src, "src/pricing.py": pricing},
        stub={"src/service.py": stub, "src/pricing.py": stub_pricing},
    )


def _refund() -> None:
    methods = '''
    def refund(self, booking_id: int) -> int:
        booking = self.get_booking(booking_id)
        if booking.status == "refunded":
            raise ValueError("already refunded")
        if booking.status != "confirmed":
            raise ValueError("not refundable")
        event = self.get_event(booking.event_id)
        now = self.clock.now()
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        starts = event.starts_at
        if starts.tzinfo is None:
            from datetime import timezone
            starts = starts.replace(tzinfo=timezone.utc)
        hours = (starts - now).total_seconds() / 3600
        if hours >= 24 * 7:
            cents = booking.paid_cents
        elif hours >= 48:
            cents = booking.paid_cents // 2
        else:
            cents = 0
        self.store.save_booking(
            type(booking)(
                **{**{f: getattr(booking, f) for f in booking.__dataclass_fields__}, "status": "refunded"}
            )
        )
        return cents
'''
    stub_methods = '''
    def refund(self, booking_id: int) -> int:
        booking = self.get_booking(booking_id)
        self.store.save_booking(
            type(booking)(
                **{**{f: getattr(booking, f) for f in booking.__dataclass_fields__}, "status": "cancelled"}
            )
        )
        return booking.paid_cents
'''
    tests = PREAMBLE + '''
class TestRefundRules(unittest.TestCase):
    def test_full_half_and_none(self) -> None:
        service = _service("2026-06-01T12:00:00+00:00")
        now = service.clock.now()
        far = _event(service, title="Far", slug="far", starts=now + timedelta(days=10), ends=now + timedelta(days=10, hours=2), price=1000)
        mid = _event(service, title="Mid", slug="mid", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=2), price=1000)
        soon = _event(service, title="Soon", slug="soon", starts=now + timedelta(hours=24), ends=now + timedelta(hours=26), price=1000)
        a = service.book(far.id, "ada@example.com", 2)
        b = service.book(mid.id, "ada@example.com", 2)
        c = service.book(soon.id, "ada@example.com", 2)
        self.assertEqual(service.refund(a.id), 2000)
        self.assertEqual(service.get_booking(a.id).status, "refunded")
        self.assertEqual(service.refund(b.id), 1000)
        self.assertEqual(service.refund(c.id), 0)
        self.assertEqual(service.get_booking(c.id).status, "refunded")
        with self.assertRaises(ValueError) as caught:
            service.refund(a.id)
        self.assertEqual(str(caught.exception), "already refunded")
        held = service.book(far.id, "bob@example.com", 1, hold=True)
        with self.assertRaises(ValueError) as caught:
            service.refund(held.id)
        self.assertEqual(str(caught.exception), "not refundable")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="refund-rules",
        difficulty="medium",
        title="Refund bookings on a 7-day / 48-hour schedule",
        description=(
            "Add EventService.refund(booking_id) -> int (cents returned). Only confirmed bookings are "
            "refundable; held or cancelled ones raise ValueError('not refundable'). A second refund "
            "raises ValueError('already refunded'). Compare clock.now() to the event starts_at: "
            "if at least 7 days remain, refund 100% of paid_cents; if at least 48 hours remain, refund "
            "50% using integer division; otherwise refund 0. Mark the booking status as 'refunded' even "
            "when the amount is 0. Leave paid_cents unchanged."
        ),
        acceptance="full, half, and zero refunds plus error cases pass unittest",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": append(SERVICE, methods)},
        stub={"src/service.py": append(SERVICE, stub_methods)},
    )


def _transfer() -> None:
    methods = '''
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
'''
    stub_methods = '''
    def transfer_booking(self, booking_id: int, to_email: str, ttl_seconds: int = 86400) -> Transfer:
        from datetime import timedelta
        from src.models import Transfer
        booking = self.get_booking(booking_id)
        now = self.clock.now()
        transfer = Transfer(
            id=self.store.next_transfer_id(),
            booking_id=booking.id,
            from_email=booking.email,
            to_email=to_email,
            status="pending",
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        # wrongly also changes the email immediately
        self.store.save_booking(
            type(booking)(
                **{**{f: getattr(booking, f) for f in booking.__dataclass_fields__}, "email": to_email}
            )
        )
        return self.store.create_transfer(transfer)

    def accept_transfer(self, transfer_id: int) -> Booking:
        transfer = self.store.get_transfer(transfer_id)
        if transfer is None:
            raise KeyError(transfer_id)
        return self.get_booking(transfer.booking_id)
'''
    tests = PREAMBLE + '''
class TestTicketTransfer(unittest.TestCase):
    def test_accept_changes_email_only_after_accept(self) -> None:
        service = _service()
        event = _event(service)
        booking = service.book(event.id, "ada@example.com", 1)
        pending = service.transfer_booking(booking.id, "bob@example.com", ttl_seconds=60)
        self.assertEqual(pending.status, "pending")
        self.assertEqual(service.get_booking(booking.id).email, "ada@example.com")
        accepted = service.accept_transfer(pending.id)
        self.assertEqual(accepted.email, "bob@example.com")
        self.assertEqual(service.store.get_transfer(pending.id).status, "accepted")
        with self.assertRaises(ValueError):
            service.accept_transfer(pending.id)

    def test_expiry_and_invalid(self) -> None:
        service = _service()
        event = _event(service)
        booking = service.book(event.id, "ada@example.com", 1)
        with self.assertRaises(ValueError) as caught:
            service.transfer_booking(booking.id, "ada@example.com")
        self.assertEqual(str(caught.exception), "invalid transfer")
        held = service.book(event.id, "cia@example.com", 1, hold=True)
        with self.assertRaises(ValueError) as caught:
            service.transfer_booking(held.id, "bob@example.com")
        self.assertEqual(str(caught.exception), "not transferable")
        pending = service.transfer_booking(booking.id, "bob@example.com", ttl_seconds=10)
        service.clock.advance(10)
        with self.assertRaises(ValueError) as caught:
            service.accept_transfer(pending.id)
        self.assertEqual(str(caught.exception), "transfer expired")
        self.assertEqual(service.store.get_transfer(pending.id).status, "expired")
        self.assertEqual(service.get_booking(booking.id).email, "ada@example.com")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="ticket-transfer",
        difficulty="medium",
        title="Transfer a confirmed booking after the recipient accepts",
        description=(
            "Add transfer_booking(booking_id, to_email, ttl_seconds=86400) -> Transfer with status "
            "'pending'. Only confirmed bookings can be transferred, else ValueError('not transferable'). "
            "Reject a blank destination or the same mailbox (strip, case-insensitive) with "
            "ValueError('invalid transfer'). Do not change the booking email until accept_transfer(id) "
            "is called. accept_transfer sets the booking email to to_email and the transfer status to "
            "'accepted'. A second accept raises ValueError('not pending'). If the transfer's expires_at "
            "is <= now, mark it 'expired', leave the booking unchanged, and raise ValueError('transfer expired')."
        ),
        acceptance="pending transfers change email only on accept; expiry and invalid cases work; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": append(SERVICE, methods)},
        stub={"src/service.py": append(SERVICE, stub_methods)},
    )


def _search() -> None:
    methods = '''
    def search_events(
        self,
        query: str = "",
        *,
        starts_from=None,
        starts_to=None,
        venue_id: str | None = None,
        published_only: bool = True,
    ) -> list[Event]:
        needle = (query or "").strip().casefold()
        found: list[Event] = []
        for event in self.store.list_events():
            if published_only and not event.published:
                continue
            if needle and needle not in event.title.casefold() and needle not in event.slug.casefold():
                continue
            start = event.starts_at
            if starts_from is not None and start < starts_from:
                continue
            if starts_to is not None and start >= starts_to:
                continue
            if venue_id is not None and event.venue_id != venue_id:
                continue
            found.append(event)
        found.sort(key=lambda event: (event.starts_at, event.id))
        return found
'''
    stub_methods = '''
    def search_events(self, query: str = "", **_: object) -> list[Event]:
        needle = (query or "").lower()
        return [event for event in self.store.list_events() if needle in event.title.lower()]
'''
    tests = PREAMBLE + '''
class TestSearchEvents(unittest.TestCase):
    def test_query_filters_and_order(self) -> None:
        service = _service()
        now = service.clock.now()
        late = _event(service, title="Jazz Night", slug="jazz-night", starts=now + timedelta(days=5), ends=now + timedelta(days=5, hours=2), venue="hall")
        early = _event(service, title="Jazz Brunch", slug="jazz-brunch", starts=now + timedelta(days=1), ends=now + timedelta(days=1, hours=2), venue="hall")
        hidden = _event(service, title="Jazz Secret", slug="jazz-secret", starts=now + timedelta(days=2), ends=now + timedelta(days=2, hours=2), venue="hall", published=False)
        other = _event(service, title="Rock Show", slug="rock", starts=now + timedelta(days=3), ends=now + timedelta(days=3, hours=2), venue="yard")
        rows = service.search_events("JAZZ")
        self.assertEqual([row.slug for row in rows], ["jazz-brunch", "jazz-night"])
        window = service.search_events("jazz", starts_from=now + timedelta(days=2), starts_to=now + timedelta(days=6))
        self.assertEqual([row.slug for row in window], ["jazz-night"])
        self.assertEqual([row.slug for row in service.search_events("jazz", published_only=False)], ["jazz-brunch", "jazz-secret", "jazz-night"])
        self.assertEqual([row.slug for row in service.search_events(venue_id="yard")], ["rock"])
        self.assertEqual(service.search_events("nope"), [])


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="search-events",
        difficulty="medium",
        title="Search events by text, window, and venue",
        description=(
            "Add EventService.search_events(query='', *, starts_from=None, starts_to=None, "
            "venue_id=None, published_only=True) -> list[Event]. An empty query matches every event; "
            "otherwise the casefolded query must be a substring of title or slug. published_only skips "
            "unpublished events when true. starts_from is inclusive and starts_to is exclusive on "
            "starts_at. venue_id, when given, must match exactly. Return matches sorted by starts_at "
            "then id."
        ),
        acceptance="text, date, venue, and published filters work and results are ordered; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": append(SERVICE, methods)},
        stub={"src/service.py": append(SERVICE, stub_methods)},
    )


def _recurring() -> None:
    ref = '''"""Expand simple recurring event windows."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def expand(start: datetime, end: datetime, rule: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    if end <= start:
        raise ValueError("invalid window")
    freq = str(rule.get("freq") or "")
    if freq not in {"daily", "weekly"}:
        raise ValueError("invalid rule")
    interval = int(rule.get("interval") or 1)
    if interval < 1:
        raise ValueError("invalid rule")
    count = rule.get("count")
    until = rule.get("until")
    if count is None and until is None:
        raise ValueError("invalid rule")
    if count is not None:
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise ValueError("invalid rule")
    span = end - start
    starts: list[datetime] = []
    if freq == "daily":
        cursor = start
        while True:
            if until is not None and cursor > until:
                break
            starts.append(cursor)
            if count is not None and len(starts) >= count:
                break
            cursor = cursor + timedelta(days=interval)
    else:
        weekdays = rule.get("byweekday")
        if weekdays is None:
            weekdays = [start.weekday()]
        wanted = {int(day) for day in weekdays}
        if not wanted or any(day < 0 or day > 6 for day in wanted):
            raise ValueError("invalid rule")
        cursor = start
        # include start only if its weekday is wanted
        guard = 0
        while True:
            if until is not None and cursor > until:
                break
            if cursor.weekday() in wanted and cursor >= start:
                starts.append(cursor)
                if count is not None and len(starts) >= count:
                    break
            cursor = cursor + timedelta(days=1)
            guard += 1
            if guard > 366 * 5:
                raise ValueError("invalid rule")
            # weekly interval: after completing a week, skip (interval-1) weeks?
            # Advance day by day but only keep dates whose week offset matches.
        # Recompute with interval
        starts = []
        cursor = start.date()
        origin = start.date()
        steps = 0
        while True:
            if until is not None and datetime.combine(cursor, start.timetz()) > until:
                break
            week_index = (cursor - origin).days // 7
            if cursor >= origin and cursor.weekday() in wanted and week_index % interval == 0:
                instant = datetime.combine(cursor, start.timetz())
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=start.tzinfo)
                if instant >= start and (until is None or instant <= until):
                    starts.append(instant)
                    if count is not None and len(starts) >= count:
                        break
            cursor = cursor + timedelta(days=1)
            steps += 1
            if steps > 366 * 5:
                break
    return [(moment, moment + span) for moment in starts]
'''
    stub = '''from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def expand(start: datetime, end: datetime, rule: dict[str, Any]) -> list[tuple[datetime, datetime]]:
    span = end - start
    count = int(rule.get("count") or 1)
    return [(start + timedelta(days=i), start + timedelta(days=i) + span) for i in range(count)]
'''
    tests = PREAMBLE + '''
from src.recurrence import expand

class TestRecurringExpand(unittest.TestCase):
    def test_daily_count_and_until(self) -> None:
        service = _service()
        start = service.clock.now() + timedelta(days=1)
        end = start + timedelta(hours=2)
        rows = expand(start, end, {"freq": "daily", "count": 3, "interval": 2})
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], (start, end))
        self.assertEqual(rows[1][0], start + timedelta(days=2))
        self.assertEqual(rows[2][0], start + timedelta(days=4))
        self.assertEqual(rows[1][1] - rows[1][0], timedelta(hours=2))
        capped = expand(start, end, {"freq": "daily", "until": start + timedelta(days=2)})
        self.assertEqual([row[0] for row in capped], [start, start + timedelta(days=1), start + timedelta(days=2)])

    def test_weekly_byweekday_and_rejects(self) -> None:
        service = _service()
        # 2026-06-01 is a Monday
        start = service.clock.now()
        end = start + timedelta(hours=1)
        rows = expand(start, end, {"freq": "weekly", "byweekday": [0, 2], "count": 4, "interval": 1})
        self.assertEqual([row[0].weekday() for row in rows], [0, 2, 0, 2])
        self.assertEqual((rows[1][0] - rows[0][0]).days, 2)
        with self.assertRaises(ValueError):
            expand(end, start, {"freq": "daily", "count": 1})
        with self.assertRaises(ValueError):
            expand(start, end, {"freq": "monthly", "count": 1})
        with self.assertRaises(ValueError):
            expand(start, end, {"freq": "daily"})


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="recurring-expand",
        difficulty="medium",
        title="Expand daily and weekly recurrence rules",
        description=(
            "Add src/recurrence.py with expand(start, end, rule) -> list[(start, end)]. The event "
            "length is end-start and is preserved on every occurrence. rule['freq'] is 'daily' or "
            "'weekly'; rule['interval'] defaults to 1 and must be >= 1. You must provide count (>= 1) "
            "and/or until (inclusive last start). If both are set, stop at whichever limit is hit first. "
            "Invalid windows or rules raise ValueError. Weekly uses rule['byweekday'] as Python weekday "
            "ints (Monday=0). When omitted, use the start weekday only. interval on weekly skips weeks "
            "(interval=2 means every other week from the start date). Occurrences may not start before "
            "the original start."
        ),
        acceptance="daily and weekly expansions honor count, until, and interval; unittest passes",
        src_files=["src/recurrence.py"],
        tests=tests,
        reference={"src/recurrence.py": ref},
        stub={"src/recurrence.py": stub},
    )


def _audit() -> None:
    old = '''        if updated.ends_at <= updated.starts_at:
            raise ValueError("invalid window")
        return self.store.save_event(updated)
'''
    new = '''        if updated.ends_at <= updated.starts_at:
            raise ValueError("invalid window")
        changes: list[tuple[str, object, object]] = []
        for key in allowed:
            before = getattr(event, key)
            after = getattr(updated, key)
            if before != after:
                changes.append((key, before, after))
        saved = self.store.save_event(updated)
        if changes:
            from src.models import AuditEntry
            self.store.add_audit(
                AuditEntry(
                    id=self.store.next_audit_id(),
                    event_id=saved.id,
                    at=self.clock.now(),
                    changes=tuple(changes),
                )
            )
        return saved
'''
    ref = replace_once(SERVICE, old, new, "update_event tail")
    stub = replace_once(
        SERVICE,
        "        return self.store.save_event(updated)\n",
        '''        saved = self.store.save_event(updated)
        from src.models import AuditEntry
        self.store.add_audit(AuditEntry(id=self.store.next_audit_id(), event_id=saved.id, at=self.clock.now(), changes=()))
        return saved
''',
        "stub audit",
    )
    tests = PREAMBLE + '''
class TestAuditFields(unittest.TestCase):
    def test_records_only_changed_fields(self) -> None:
        service = _service()
        event = _event(service, title="Gala", capacity=10, price=1000)
        service.update_event(event.id, title="Gala Night", capacity=12)
        rows = service.store.list_audit(event.id)
        self.assertEqual(len(rows), 1)
        changes = dict((name, (old, new)) for name, old, new in rows[0].changes)
        self.assertEqual(changes["title"], ("Gala", "Gala Night"))
        self.assertEqual(changes["capacity"], (10, 12))
        self.assertNotIn("price_cents", changes)
        self.assertNotIn("slug", changes)
        # no-op update writes nothing
        service.update_event(event.id, title="Gala Night")
        self.assertEqual(len(service.store.list_audit(event.id)), 1)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="audit-fields",
        difficulty="medium",
        title="Audit only the fields that actually changed",
        description=(
            "When update_event changes one or more fields, append an AuditEntry on the store with "
            "the event id, clock.now(), and changes as a tuple of (field, old, new) for every field "
            "that actually changed. Do not record unchanged fields. If nothing changed, write no audit "
            "row. Leave existing validation in place. Callers can read history with store.list_audit(event_id)."
        ),
        acceptance="audit rows include only real changes and skip no-ops; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _api() -> None:
    ref = '''"""Thin dict handlers around EventService, with HTTP-like status codes."""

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
'''
    stub = '''from __future__ import annotations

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
'''
    tests = PREAMBLE + '''
from src import api

class TestApiErrors(unittest.TestCase):
    def test_status_codes(self) -> None:
        service = _service()
        now = service.clock.now()
        created = api.create_event(
            service,
            {
                "title": "Gala",
                "starts_at": now + timedelta(days=2),
                "ends_at": now + timedelta(days=2, hours=2),
                "capacity": 1,
                "price_cents": 1000,
            },
        )
        self.assertTrue(created["ok"])
        self.assertEqual(created["status"], 200)
        event_id = created["event"].id
        booked = api.book(service, {"event_id": event_id, "email": "ada@example.com", "quantity": 1})
        self.assertEqual(booked["status"], 200)
        sold = api.book(service, {"event_id": event_id, "email": "bob@example.com", "quantity": 1})
        self.assertEqual(sold, {"ok": False, "error": "sold out", "status": 409})
        missing = api.get_event(service, 999)
        self.assertEqual(missing, {"ok": False, "error": "not found", "status": 404})
        missing_book = api.book(service, {"event_id": 999, "email": "ada@example.com", "quantity": 1})
        self.assertEqual(missing_book["status"], 404)
        self.assertEqual(missing_book["error"], "not found")
        bad = api.book(service, {"event_id": event_id, "email": "cia@example.com", "quantity": 0})
        self.assertEqual(bad["status"], 400)
        cancelled = api.cancel(service, booked["booking"].id)
        self.assertEqual(cancelled["status"], 200)
        again = api.cancel(service, booked["booking"].id)
        self.assertEqual(again["status"], 409)
        self.assertEqual(again["error"], "already cancelled")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="api-errors",
        difficulty="medium",
        title="Return HTTP-like status codes from API handlers",
        description=(
            "Update src/api.py so every handler returns a status field. Success is status 200 and ok "
            "True. Map errors: missing events or bookings -> status 404 and error 'not found'; "
            "sold out, already cancelled, schedule conflict, and idempotency conflict -> 409 with the "
            "original message; other ValueError/TypeError -> 400 with the original message. Keep the "
            "existing handler names create_event, book, get_event, and cancel."
        ),
        acceptance="200/400/404/409 are mapped correctly; unittest passes",
        src_files=["src/api.py"],
        tests=tests,
        reference={"src/api.py": ref},
        stub={"src/api.py": stub},
    )


def _waitlist_on_capacity() -> None:
    book_old = '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
'''
    # Need a waitlist kwarg on book(). Adding after member: bool = False.
    sig_old = '''        member: bool = False,
    ) -> Booking:
'''
    sig_new = '''        member: bool = False,
        waitlist: bool = False,
    ) -> Booking | WaitlistEntry:
'''
    book_new = '''        if self.taken(event_id) + quantity > event.capacity:
            if waitlist:
                from src.models import WaitlistEntry
                now = self.clock.now()
                entry = WaitlistEntry(
                    id=self.store.next_waitlist_id(),
                    event_id=event_id,
                    email=email,
                    quantity=quantity,
                    created_at=now,
                    status="waiting",
                )
                return self.store.create_waitlist(entry)
            raise ValueError("sold out")
'''
    src = SERVICE
    src = replace_once(src, "from src.models import Booking, Event\n", "from src.models import Booking, Event, WaitlistEntry\n", "imp")
    src = replace_once(src, sig_old, sig_new, "sig")
    src = replace_once(src, book_old, book_new, "sold out")
    stub = replace_once(SERVICE, "from src.models import Booking, Event\n", "from src.models import Booking, Event, WaitlistEntry\n", "imp")
    stub = replace_once(stub, sig_old, sig_new, "sig")
    # stub always waitlists even when seats remain if waitlist=True, or never waitlists
    stub_book = replace_once(
        stub,
        book_old,
        '''        if waitlist:
            from src.models import WaitlistEntry
            entry = WaitlistEntry(
                id=self.store.next_waitlist_id(),
                event_id=event_id,
                email=email,
                quantity=quantity,
                created_at=self.clock.now(),
                status="waiting",
            )
            return self.store.create_waitlist(entry)
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
''',
        "stub sold",
    )
    tests = PREAMBLE + '''
from src.models import Booking, WaitlistEntry

class TestWaitlistOnCapacity(unittest.TestCase):
    def test_waitlist_only_when_full(self) -> None:
        service = _service()
        event = _event(service, capacity=2)
        first = service.book(event.id, "ada@example.com", 1, waitlist=True)
        self.assertIsInstance(first, Booking)
        self.assertEqual(first.status, "confirmed")
        overflow = service.book(event.id, "bob@example.com", 2, waitlist=True)
        self.assertIsInstance(overflow, WaitlistEntry)
        self.assertEqual(overflow.status, "waiting")
        self.assertEqual(overflow.quantity, 2)
        self.assertEqual(service.taken(event.id), 1)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "cia@example.com", 2, waitlist=False)
        self.assertEqual(str(caught.exception), "sold out")
        leftover = service.book(event.id, "dan@example.com", 1, waitlist=True)
        self.assertIsInstance(leftover, Booking)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="waitlist-on-capacity",
        difficulty="medium",
        title="Fall back to the waitlist only when a book would sell out",
        description=(
            "Add a waitlist=False keyword argument to EventService.book. When the booking would exceed "
            "capacity and waitlist is True, do not raise; append a WaitlistEntry (status 'waiting') and "
            "return it instead of a Booking. When waitlist is False, keep raising ValueError('sold out'). "
            "If enough seats remain, always return a confirmed (or held) booking, even when waitlist is "
            "True. taken() must still count only active bookings, not waitlist entries."
        ),
        acceptance="waitlist is used only on overflow; leftover seats still book; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": src},
        stub={"src/service.py": stub_book},
    )
