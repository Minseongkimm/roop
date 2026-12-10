from __future__ import annotations

from gen_lib import PREAMBLE, add_task, read_fix

SERVICE = read_fix("service.py")
PRICING = read_fix("pricing.py")
STORE = read_fix("store.py")


def append(service: str, methods: str) -> str:
    return service.rstrip() + "\n" + methods + "\n"


def replace_once(source: str, old: str, new: str, label: str) -> str:
    if old not in source:
        raise RuntimeError(f"missing {label}")
    return source.replace(old, new, 1)


def build() -> None:
    _pricing()
    _oversell()
    _checkout()
    _timezone()
    _notify()
    _membership()
    _deposit()
    _resources()
    _legacy()
    _split()


def _pricing() -> None:
    pricing = '''"""Pricing engine used by EventService."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal

from src.models import Coupon, Event


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    return PricingEngine().quote(event, quantity, coupon=coupon, tax_bps=tax_bps)


class PricingEngine:
    def quote(
        self,
        event: Event,
        quantity: int,
        coupon: Coupon | None = None,
        tax_bps: int = 0,
    ) -> int:
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        if not isinstance(tax_bps, int) or isinstance(tax_bps, bool) or tax_bps < 0:
            raise ValueError("invalid tax")
        subtotal = Decimal(event.price_cents) * Decimal(quantity)
        if coupon is not None:
            if coupon.kind == "percent":
                discount = (subtotal * Decimal(coupon.amount) / Decimal(100)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_EVEN
                )
            elif coupon.kind == "amount":
                discount = Decimal(min(coupon.amount, int(subtotal)))
            else:
                raise ValueError("invalid coupon")
            subtotal -= discount
        if subtotal < 0:
            subtotal = Decimal(0)
        tax = (subtotal * Decimal(tax_bps) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
        return int(subtotal + tax)
'''
    init_old = '''    def __init__(self, store: Store | None = None, clock: Clock | None = None) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
'''
    init_new = '''    def __init__(self, store: Store | None = None, clock: Clock | None = None, tax_bps: int = 0) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
        self.tax_bps: int = tax_bps
        from src.pricing import PricingEngine
        self.pricing: PricingEngine = PricingEngine()
'''
    book_old = '''        total: int = quote(event, quantity)
'''
    book_new = '''        coupon = self.store.get_coupon(coupon_code) if coupon_code else None
        total: int = self.pricing.quote(event, quantity, coupon=coupon, tax_bps=self.tax_bps)
'''
    methods = '''
    def preview_quote(self, event_id: int, quantity: int, coupon_code: str | None = None) -> int:
        event = self.get_event(event_id)
        coupon = self.store.get_coupon(coupon_code) if coupon_code else None
        return self.pricing.quote(event, quantity, coupon=coupon, tax_bps=self.tax_bps)
'''
    src = replace_once(SERVICE, init_old, init_new, "init")
    src = replace_once(src, book_old, book_new, "quote")
    src = append(src, methods)
    stub_pricing = '''from __future__ import annotations

from src.models import Coupon, Event


class PricingEngine:
    def quote(self, event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
        return event.price_cents * quantity


def quote(event: Event, quantity: int, coupon: Coupon | None = None, tax_bps: int = 0) -> int:
    return event.price_cents * quantity
'''
    stub = append(
        replace_once(SERVICE, init_old, init_new, "init"),
        '''
    def preview_quote(self, event_id: int, quantity: int, coupon_code: str | None = None) -> int:
        event = self.get_event(event_id)
        return event.price_cents * quantity
''',
    )
    tests = PREAMBLE + '''
from src.models import Coupon
from src.pricing import PricingEngine

class TestRefactorPricing(unittest.TestCase):
    def test_engine_tax_matches_book_and_preview(self) -> None:
        service = EventService(clock=_clock(), tax_bps=1000)
        event = _event(service, price=1000)
        preview = service.preview_quote(event.id, 2)
        booking = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(preview, 2200)
        self.assertEqual(booking.total_cents, 2200)
        self.assertEqual(preview, booking.total_cents)
        default = EventService(clock=_clock())
        plain = _event(default, price=1000)
        booked = default.book(plain.id, "ada@example.com", 1)
        self.assertEqual(booked.total_cents, 1000)
        self.assertEqual(default.preview_quote(plain.id, 1), 1000)
        engine = PricingEngine()
        default.store.put_coupon(Coupon(code="TENTH", kind="percent", amount=10))
        self.assertEqual(engine.quote(plain, 1, coupon=default.store.get_coupon("TENTH"), tax_bps=0), 900)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="refactor-pricing",
        difficulty="hard",
        title="Extract a pricing engine and keep book totals in sync",
        description=(
            "Introduce src.pricing.PricingEngine with a quote(event, quantity, coupon=None, tax_bps=0) "
            "method. EventService should take tax_bps=0 in its constructor, keep a pricing engine, and "
            "use it from book() and from a new preview_quote(event_id, quantity, coupon_code=None) method. "
            "preview_quote must return the same integer cents that book() would store on total_cents for "
            "the same arguments (including tax). Default tax_bps=0 must keep the existing price*quantity "
            "behavior. Percent coupons use banker's rounding (ROUND_HALF_EVEN) to whole cents. The module "
            "level quote() function should delegate to the engine so existing imports keep working."
        ),
        acceptance="preview_quote matches book, tax and coupons work, default totals stay the same; unittest passes",
        src_files=["src/service.py", "src/pricing.py"],
        tests=tests,
        reference={"src/service.py": src, "src/pricing.py": pricing},
        stub={"src/service.py": stub, "src/pricing.py": stub_pricing},
    )


def _oversell() -> None:
    old = '''        if updated.ends_at <= updated.starts_at:
            raise ValueError("invalid window")
        return self.store.save_event(updated)
'''
    new = '''        if updated.ends_at <= updated.starts_at:
            raise ValueError("invalid window")
        if updated.capacity < self.taken(event_id):
            raise ValueError("capacity below taken")
        return self.store.save_event(updated)
'''
    ref = replace_once(SERVICE, old, new, "update tail")
    # stub "fixes" the wrong way: allows shrink and silently cancels nothing
    stub = SERVICE
    tests = PREAMBLE + '''
class TestBugOversell(unittest.TestCase):
    def test_cannot_shrink_below_active_or_held_seats(self) -> None:
        service = _service()
        event = _event(service, capacity=10)
        service.book(event.id, "ada@example.com", 6)
        service.book(event.id, "bob@example.com", 2, hold=True, ttl_seconds=600)
        with self.assertRaises(ValueError) as caught:
            service.update_event(event.id, capacity=7)
        self.assertEqual(str(caught.exception), "capacity below taken")
        self.assertEqual(service.get_event(event.id).capacity, 10)
        # shrinking to exactly the taken seats is allowed
        updated = service.update_event(event.id, capacity=8)
        self.assertEqual(updated.capacity, 8)
        with self.assertRaises(ValueError):
            service.book(event.id, "cia@example.com", 1)

    def test_capacity_still_blocks_plain_books(self) -> None:
        service = _service()
        event = _event(service, capacity=2)
        service.book(event.id, "ada@example.com", 2)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "sold out")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="bug-oversell",
        difficulty="hard",
        title="Stop capacity from going below seats already taken",
        description=(
            "An event must never be able to have more active (confirmed or held) seats than its "
            "capacity, including after later edits. If a caller tries to put the event into that "
            "state, raise ValueError('capacity below taken') and leave the event unchanged. You may "
            "edit src/service.py, src/store.py, src/pricing.py, and src/notify.py. Existing book() "
            "sold-out behavior should stay intact."
        ),
        acceptance="capacity cannot shrink below taken seats; unittest passes",
        src_files=["src/service.py", "src/store.py", "src/pricing.py", "src/notify.py"],
        tests=tests,
        reference={"src/service.py": ref, "src/store.py": STORE, "src/pricing.py": PRICING, "src/notify.py": read_fix("notify.py")},
        stub={"src/service.py": stub, "src/store.py": STORE, "src/pricing.py": PRICING, "src/notify.py": read_fix("notify.py")},
    )


def _checkout() -> None:
    methods = '''
    def checkout(self, event_id: int, requests: list[tuple[str, int]]) -> list[Booking]:
        self.get_event(event_id)
        if not requests:
            raise ValueError("invalid checkout")
        needed = 0
        cleaned: list[tuple[str, int]] = []
        for email, quantity in requests:
            if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
                raise ValueError("invalid quantity")
            needed += quantity
            cleaned.append((email, quantity))
        if self.taken(event_id) + needed > self.get_event(event_id).capacity:
            raise ValueError("sold out")
        created: list[Booking] = []
        try:
            for email, quantity in cleaned:
                created.append(self.book(event_id, email, quantity))
        except Exception:
            for booking in created:
                if booking.status != "cancelled":
                    self.cancel(booking.id)
            raise
        return created
'''
    stub_methods = '''
    def checkout(self, event_id: int, requests: list[tuple[str, int]]) -> list[Booking]:
        created: list[Booking] = []
        for email, quantity in requests:
            try:
                created.append(self.book(event_id, email, quantity))
            except ValueError:
                break
        return created
'''
    tests = PREAMBLE + '''
class TestCheckoutAtomic(unittest.TestCase):
    def test_all_or_nothing(self) -> None:
        service = _service()
        event = _event(service, capacity=5, price=100)
        rows = service.checkout(
            event.id,
            [("ada@example.com", 2), ("bob@example.com", 2)],
        )
        self.assertEqual([row.email for row in rows], ["ada@example.com", "bob@example.com"])
        self.assertEqual(service.taken(event.id), 4)
        with self.assertRaises(ValueError) as caught:
            service.checkout(event.id, [("cia@example.com", 1), ("dan@example.com", 2)])
        self.assertEqual(str(caught.exception), "sold out")
        emails = [row.email for row in service.list_bookings(event.id) if row.status in {"held", "confirmed"}]
        self.assertEqual(sorted(emails), ["ada@example.com", "bob@example.com"])
        self.assertEqual(service.taken(event.id), 4)

    def test_invalid_quantity_creates_nothing(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        with self.assertRaises(ValueError):
            service.checkout(event.id, [("ada@example.com", 1), ("bob@example.com", 0)])
        self.assertEqual(service.list_bookings(event.id), [])


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="checkout-atomic",
        difficulty="hard",
        title="Check out several bookings atomically",
        description=(
            "Add EventService.checkout(event_id, requests) where requests is a list of (email, quantity) "
            "pairs. Either every request becomes a confirmed booking, or none do: if the group would "
            "exceed capacity, raise ValueError('sold out') and leave no new active bookings. If any "
            "quantity is invalid (not an int >= 1, or a bool), raise ValueError('invalid quantity') and "
            "create nothing. An empty request list raises ValueError('invalid checkout'). Existing "
            "bookings stay untouched when a checkout fails."
        ),
        acceptance="failed checkouts roll back completely; valid ones book every request; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": append(SERVICE, methods)},
        stub={"src/service.py": append(SERVICE, stub_methods)},
    )


def _timezone() -> None:
    methods = '''
    def _local_now(self, event: Event):
        from zoneinfo import ZoneInfo
        now = self.clock.now()
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        try:
            zone = ZoneInfo(event.timezone)
        except Exception as exc:
            raise ValueError("invalid timezone") from exc
        return now.astimezone(zone)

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
        local = self._local_now(event)
        if event.starts_at.astimezone(local.tzinfo) <= local:
            raise ValueError("already started")
        minutes = local.hour * 60 + local.minute
        if minutes < 9 * 60 or minutes >= 18 * 60:
            raise ValueError("box office closed")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError("invalid quantity")
        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now = self.clock.now()
        if now.tzinfo is None:
            from datetime import timezone
            now = now.replace(tzinfo=timezone.utc)
        status: str = "held" if hold else "confirmed"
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
        return self.store.create_booking(booking)
'''
    # The methods string replaces book by appending a second book? That would be a syntax/override issue if I append - the first book stays. I must replace the existing book method.
    start = SERVICE.index("    def book(")
    end = SERVICE.index("    def get_booking(")
    ref = SERVICE[:start] + methods + "\n" + SERVICE[end:]
    stub_book = methods.replace("if minutes < 9 * 60 or minutes >= 18 * 60:", "if minutes < 9 * 60 or minutes >= 17 * 60:").replace(
        "if event.starts_at.astimezone(local.tzinfo) <= local:",
        "if False and event.starts_at <= local:",
    )
    stub = SERVICE[:start] + stub_book + "\n" + SERVICE[end:]
    tests = PREAMBLE + '''
class TestTimezoneWindows(unittest.TestCase):
    def test_box_office_hours_in_event_zone(self) -> None:
        # 13:00 UTC = 09:00 America/New_York on 2026-03-08 (first day of EDT)
        service = EventService(clock=_clock("2026-03-08T13:00:00+00:00"))
        now = service.clock.now()
        event = service.create_event(
            "Spring Gala",
            now + timedelta(days=2),
            now + timedelta(days=2, hours=2),
            10,
            1000,
            timezone_name="America/New_York",
            slug="spring",
        )
        booked = service.book(event.id, "ada@example.com", 1)
        self.assertEqual(booked.status, "confirmed")
        service.clock.set(__import__("datetime").datetime.fromisoformat("2026-03-08T12:59:00+00:00"))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "box office closed")
        # 22:00 UTC = 18:00 EDT, exclusive close
        service.clock.set(__import__("datetime").datetime.fromisoformat("2026-03-08T22:00:00+00:00"))
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "box office closed")

    def test_already_started(self) -> None:
        service = EventService(clock=_clock("2026-06-01T16:00:00+00:00"))
        now = service.clock.now()
        event = service.create_event(
            "Started",
            now - timedelta(minutes=1),
            now + timedelta(hours=2),
            10,
            1000,
            timezone_name="UTC",
            slug="started",
        )
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 1)
        self.assertEqual(str(caught.exception), "already started")


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="timezone-windows",
        difficulty="hard",
        title="Honor local box-office hours and event start times",
        description=(
            "book() must use the event's IANA timezone (Event.timezone) via zoneinfo. The box office is "
            "open local 09:00 inclusive through 18:00 exclusive; outside that window raise "
            "ValueError('box office closed'). If the current instant is at or after starts_at, raise "
            "ValueError('already started'). Evaluate both checks in the event timezone (this matters "
            "around DST transitions). Invalid timezone names raise ValueError('invalid timezone')."
        ),
        acceptance="local hours and already-started checks follow the event timezone; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _notify() -> None:
    book_return = "        return self.store.create_booking(booking)\n"
    book_emit = '''        created = self.store.create_booking(booking)
        from src.models import Notification
        kind = "held" if created.status == "held" else "booked"
        self.notifier.emit(
            Notification(kind=kind, email=created.email, event_id=created.event_id, at=created.created_at)
        )
        return created
'''
    cancel_return = "        return self.store.save_booking(updated)\n"
    cancel_emit = '''        saved = self.store.save_booking(updated)
        from src.models import Notification
        self.notifier.emit(
            Notification(kind="cancelled", email=saved.email, event_id=saved.event_id, at=self.clock.now())
        )
        return saved
'''
    ref = replace_once(SERVICE, book_return, book_emit, "book ret")
    if ref.count(cancel_return) != 1:
        raise RuntimeError(f"cancel returns: {ref.count(cancel_return)}")
    ref = replace_once(ref, cancel_return, cancel_emit, "cancel ret")
    stub = replace_once(SERVICE, book_return, book_emit, "book ret")
    # stub does not notify on cancel
    tests = PREAMBLE + '''
class TestNotifyHooks(unittest.TestCase):
    def test_book_hold_and_cancel_emit_once(self) -> None:
        service = _service()
        event = _event(service, capacity=5)
        booked = service.book(event.id, "ada@example.com", 1)
        held = service.book(event.id, "bob@example.com", 1, hold=True)
        service.cancel(booked.id)
        notes = service.store.list_notifications()
        kinds = [(note.kind, note.email, note.event_id) for note in notes]
        self.assertEqual(
            kinds,
            [
                ("booked", "ada@example.com", event.id),
                ("held", "bob@example.com", event.id),
                ("cancelled", "ada@example.com", event.id),
            ],
        )
        # a failed book emits nothing new
        before = len(notes)
        with self.assertRaises(ValueError):
            service.book(event.id, "cia@example.com", 10)
        self.assertEqual(len(service.store.list_notifications()), before)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="notify-hooks",
        difficulty="hard",
        title="Emit notifications for book, hold, and cancel",
        description=(
            "Use the existing Notifier / store.add_notification path. After a successful confirmed "
            "book(), emit a Notification with kind 'booked'. After a successful hold, emit kind 'held'. "
            "After a successful cancel(), emit kind 'cancelled'. Each notification should include the "
            "booking email, event_id, and a timestamp (booking.created_at for book/hold, clock.now() "
            "for cancel). Failed calls, including sold out, must not emit a notification."
        ),
        acceptance="booked, held, and cancelled notifications fire once and failures are silent; unittest passes",
        src_files=["src/service.py", "src/notify.py"],
        tests=tests,
        reference={"src/service.py": ref, "src/notify.py": read_fix("notify.py")},
        stub={"src/service.py": stub, "src/notify.py": read_fix("notify.py")},
    )


def _membership() -> None:
    book_old = '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
'''
    book_new = '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        is_member = member or self.store.is_member(email)
        member_taken = sum(
            row.quantity
            for row in self.store.list_bookings(event_id)
            if row.status in _ACTIVE and row.member
        )
        reserved_left = max(0, event.member_reserve - member_taken)
        general_left = event.capacity - self.taken(event_id) - reserved_left
        if not is_member and quantity > general_left:
            if event.capacity - self.taken(event_id) > 0:
                raise ValueError("members only")
            raise ValueError("sold out")
'''
    # also set member flag on booking when is_member
    member_field = "            member=member,\n"
    member_field_new = "            member=is_member,\n"
    src = replace_once(SERVICE, book_old, book_new, "sold")
    # only the book() Booking() uses member=member, cancel copies booking.member
    if src.count(member_field) != 1:
        raise RuntimeError(f"member= count {src.count(member_field)}")
    src = replace_once(src, member_field, member_field_new, "member flag")
    stub = replace_once(SERVICE, book_old, '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        is_member = member
''', "stub sold")
    stub = replace_once(stub, member_field, member_field_new, "stub member")
    tests = PREAMBLE + '''
class TestMembershipReserve(unittest.TestCase):
    def test_reserved_seats_are_members_only(self) -> None:
        service = _service()
        event = _event(service, capacity=5, member_reserve=2)
        service.store.add_member("vip@example.com")
        service.book(event.id, "ada@example.com", 3)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "bob@example.com", 1)
        self.assertEqual(str(caught.exception), "members only")
        vip = service.book(event.id, "vip@example.com", 2)
        self.assertTrue(vip.member)
        self.assertEqual(service.taken(event.id), 5)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "other-vip@example.com", 1, member=True)
        self.assertEqual(str(caught.exception), "sold out")

    def test_flag_and_zero_reserve(self) -> None:
        service = _service()
        event = _event(service, capacity=3, member_reserve=0)
        flagged = service.book(event.id, "ada@example.com", 1, member=True)
        self.assertTrue(flagged.member)
        service.book(event.id, "bob@example.com", 2)
        self.assertEqual(service.taken(event.id), 3)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="membership-reserve",
        difficulty="hard",
        title="Hold reserved seats for members",
        description=(
            "Honor Event.member_reserve. Seats reserved for members cannot be taken by a non-member "
            "while they are still unused: raise ValueError('members only') when a non-member book "
            "would cut into the reserved remainder. A person is a member if book(..., member=True) is "
            "passed or store.is_member(email) is true; store the booking.member flag accordingly. Members "
            "may book any remaining seat, reserved or not. When the event is truly full, raise "
            "ValueError('sold out') even for members. member_reserve=0 leaves current behavior."
        ),
        acceptance="non-members cannot eat reserved seats; members can; unittest passes",
        src_files=["src/service.py", "src/store.py"],
        tests=tests,
        reference={"src/service.py": src, "src/store.py": STORE},
        stub={"src/service.py": stub, "src/store.py": STORE},
    )


def _deposit() -> None:
    init_old = '''    def __init__(self, store: Store | None = None, clock: Clock | None = None) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
'''
    init_new = '''    def __init__(self, store: Store | None = None, clock: Clock | None = None) -> None:
        self.store: Store = store or Store()
        self.clock: Clock = clock or Clock()
        self.notifier: Notifier = Notifier(self.store)
        self._balances: dict[str, int] = {}
'''
    methods = '''
    def _mailbox(self, email: str) -> str:
        return email.strip().lower()

    def credit(self, email: str, cents: int) -> int:
        if not isinstance(cents, int) or isinstance(cents, bool) or cents < 1:
            raise ValueError("invalid credit")
        key = self._mailbox(email)
        self._balances[key] = self._balances.get(key, 0) + cents
        return self._balances[key]

    def balance(self, email: str) -> int:
        return self._balances.get(self._mailbox(email), 0)
'''
    book_old = '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now: datetime = self.clock.now()
'''
    book_new = '''        if self.taken(event_id) + quantity > event.capacity:
            raise ValueError("sold out")
        now: datetime = self.clock.now()
'''
    # deduct after total computed, before create, only when not hold
    total_line = '''        total: int = quote(event, quantity)
        booking: Booking = Booking(
'''
    total_new = '''        total: int = quote(event, quantity)
        if not hold:
            key = email.strip().lower()
            if self._balances.get(key, 0) < total:
                raise ValueError("insufficient funds")
            self._balances[key] = self._balances.get(key, 0) - total
        booking: Booking = Booking(
'''
    cancel_old = '''        return self.store.save_booking(updated)
'''
    cancel_new = '''        saved = self.store.save_booking(updated)
        if booking.status == "confirmed" and booking.paid_cents:
            key = saved.email.strip().lower()
            self._balances[key] = self._balances.get(key, 0) + booking.paid_cents
        return saved
'''
    src = replace_once(SERVICE, init_old, init_new, "init")
    src = append(src, methods)
    src = replace_once(src, total_line, total_new, "total")
    src = replace_once(src, cancel_old, cancel_new, "cancel")
    stub = replace_once(SERVICE, init_old, init_new, "init")
    stub = append(stub, methods)
    # stub deducts including holds and never refunds
    stub = replace_once(
        stub,
        total_line,
        '''        total: int = quote(event, quantity)
        key = email.strip().lower()
        if self._balances.get(key, 0) < total:
            raise ValueError("insufficient funds")
        self._balances[key] = self._balances.get(key, 0) - total
        booking: Booking = Booking(
''',
        "stub total",
    )
    tests = PREAMBLE + '''
class TestDepositBalance(unittest.TestCase):
    def test_deduct_on_confirm_and_refund_on_cancel(self) -> None:
        service = _service()
        event = _event(service, price=500, capacity=10)
        self.assertEqual(service.credit("Ada@example.com", 2000), 2000)
        self.assertEqual(service.balance("ada@example.com"), 2000)
        booked = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(booked.total_cents, 1000)
        self.assertEqual(service.balance("ada@example.com"), 1000)
        service.cancel(booked.id)
        self.assertEqual(service.balance("ada@example.com"), 2000)

    def test_holds_and_insufficient(self) -> None:
        service = _service()
        event = _event(service, price=500, capacity=10)
        service.credit("ada@example.com", 500)
        held = service.book(event.id, "ada@example.com", 2, hold=True)
        self.assertEqual(service.balance("ada@example.com"), 500)
        with self.assertRaises(ValueError) as caught:
            service.book(event.id, "ada@example.com", 2)
        self.assertEqual(str(caught.exception), "insufficient funds")
        self.assertEqual(service.balance("ada@example.com"), 500)
        with self.assertRaises(ValueError):
            service.credit("bob@example.com", 0)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="deposit-balance",
        difficulty="hard",
        title="Charge a wallet on confirm and refund it on cancel",
        description=(
            "Add EventService.credit(email, cents) -> new balance and balance(email). Emails are "
            "compared stripped and case-insensitive. credit() requires an int (not bool) >= 1 else "
            "ValueError('invalid credit'). A confirmed book() deducts total_cents from the mailbox "
            "and raises ValueError('insufficient funds') without creating a booking when the balance "
            "is too low. Holds do not deduct. cancel() of a confirmed booking credits paid_cents back. "
            "Cancelling a hold does not change the balance."
        ),
        acceptance="confirm deducts, cancel refunds, holds and insufficient funds are handled; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": src},
        stub={"src/service.py": stub},
    )


def _resources() -> None:
    marker = '''        starts_at = require_aware(starts_at, "starts_at")
        ends_at = require_aware(ends_at, "ends_at")
        if ends_at <= starts_at:
            raise ValueError("invalid window")
'''
    check = marker + '''        wanted = tuple(resource_ids or ())
        for other in self.store.list_events():
            if not wanted or not other.resource_ids:
                continue
            if starts_at < other.ends_at and ends_at > other.starts_at:
                if set(wanted) & set(other.resource_ids):
                    raise ValueError("resource conflict")
'''
    ref = replace_once(SERVICE, marker, check, "window")
    stub_check = marker + '''        wanted = tuple(resource_ids or ())
        for other in self.store.list_events():
            if set(wanted) & set(other.resource_ids):
                raise ValueError("resource conflict")
'''
    stub = replace_once(SERVICE, marker, stub_check, "window")
    tests = PREAMBLE + '''
class TestResourceConflicts(unittest.TestCase):
    def test_overlap_same_resource_and_back_to_back(self) -> None:
        service = _service()
        now = service.clock.now()
        _event(
            service,
            title="A",
            slug="a",
            starts=now + timedelta(hours=1),
            ends=now + timedelta(hours=3),
            venue="hall",
            resources=("room-a", "projector"),
        )
        with self.assertRaises(ValueError) as caught:
            _event(
                service,
                title="B",
                slug="b",
                starts=now + timedelta(hours=2),
                ends=now + timedelta(hours=4),
                venue="yard",
                resources=("projector",),
            )
        self.assertEqual(str(caught.exception), "resource conflict")
        # back-to-back with same resource is ok
        ok = _event(
            service,
            title="C",
            slug="c",
            starts=now + timedelta(hours=3),
            ends=now + timedelta(hours=4),
            venue="yard",
            resources=("projector",),
        )
        self.assertEqual(ok.slug, "c")
        # a different resource may overlap
        _event(
            service,
            title="D",
            slug="d",
            starts=now + timedelta(hours=1),
            ends=now + timedelta(hours=3),
            venue="other",
            resources=("room-b",),
        )


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="resource-conflicts",
        difficulty="hard",
        title="Reject overlapping events that share a resource",
        description=(
            "In create_event, if the new event shares one or more resource_ids with an existing event "
            "and the half-open windows [starts_at, ends_at) overlap, raise ValueError('resource conflict'). "
            "This applies even when venue_id differs. Back-to-back events (one starts at the other's end) "
            "are allowed. Events with no resources never conflict on this rule."
        ),
        acceptance="shared resources cannot overlap; back-to-back and disjoint resources can; unittest passes",
        src_files=["src/service.py"],
        tests=tests,
        reference={"src/service.py": ref},
        stub={"src/service.py": stub},
    )


def _legacy() -> None:
    ref = '''"""Import a legacy CSV dump of events and bookings."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from src.service import EventService


def import_legacy(service: EventService, path: str | Path) -> dict[str, object]:
    text = Path(path).read_text(encoding="utf-8")
    reader = csv.DictReader(text.splitlines())
    events = 0
    bookings = 0
    errors: list[dict[str, object]] = []
    slugs: dict[str, int] = {event.slug: event.id for event in service.list_events()}
    for index, row in enumerate(reader, start=2):
        kind = (row.get("kind") or "").strip().lower()
        try:
            if kind == "event":
                slug = (row.get("slug") or "").strip()
                if not slug:
                    raise ValueError("missing slug")
                if slug in slugs:
                    continue
                starts = datetime.fromisoformat(row["starts_at"])
                ends = datetime.fromisoformat(row["ends_at"])
                event = service.create_event(
                    row["title"],
                    starts,
                    ends,
                    int(row["capacity"]),
                    int(row["price_cents"]),
                    slug=slug,
                )
                slugs[slug] = event.id
                events += 1
            elif kind == "booking":
                slug = (row.get("slug") or "").strip()
                if slug not in slugs:
                    raise ValueError("unknown event")
                event_id = slugs[slug]
                email = (row.get("email") or "").strip()
                if not email:
                    raise ValueError("missing email")
                already = any(
                    item.email.lower() == email.lower() and item.status in {"held", "confirmed"}
                    for item in service.list_bookings(event_id)
                )
                if already:
                    continue
                service.book(event_id, email, int(row["quantity"]))
                bookings += 1
            else:
                raise ValueError("invalid kind")
        except Exception as exc:
            errors.append({"line": index, "error": str(exc)})
    return {"events": events, "bookings": bookings, "errors": errors}
'''
    stub = '''from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from src.service import EventService


def import_legacy(service: EventService, path: str | Path) -> dict[str, object]:
    reader = csv.DictReader(Path(path).read_text(encoding="utf-8").splitlines())
    events = 0
    for row in reader:
        if row.get("kind") == "event":
            service.create_event(
                row["title"],
                datetime.fromisoformat(row["starts_at"]),
                datetime.fromisoformat(row["ends_at"]),
                int(row["capacity"]),
                int(row["price_cents"]),
                slug=row.get("slug"),
            )
            events += 1
    return {"events": events, "bookings": 0, "errors": []}
'''
    tests = PREAMBLE + '''
from pathlib import Path
from src.legacy import import_legacy

class TestImportLegacy(unittest.TestCase):
    def test_imports_skips_and_reports(self) -> None:
        service = _service()
        path = Path("legacy.csv")
        path.write_text(
            "\\n".join(
                [
                    "kind,title,slug,starts_at,ends_at,capacity,price_cents,email,quantity",
                    "event,Gala,gala,2026-07-01T18:00:00+00:00,2026-07-01T21:00:00+00:00,10,1000,,",
                    "booking,gala,gala,,,,,ada@example.com,2",
                    "booking,gala,gala,,,,,ada@example.com,2",
                    "booking,gala,missing,,,,,bob@example.com,1",
                    "nope,,,,,,,x,1",
                    "event,Gala,gala,2026-07-01T18:00:00+00:00,2026-07-01T21:00:00+00:00,10,1000,,",
                    "booking,gala,gala,,,,,cia@example.com,1",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        result = import_legacy(service, path)
        self.assertEqual(result["events"], 1)
        self.assertEqual(result["bookings"], 2)
        self.assertEqual(service.taken(service.list_events()[0].id), 3)
        lines = {item["line"] for item in result["errors"]}
        self.assertIn(5, lines)
        self.assertIn(6, lines)
        # second import is idempotent
        again = import_legacy(service, path)
        self.assertEqual(again["events"], 0)
        self.assertEqual(again["bookings"], 0)


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="import-legacy",
        difficulty="hard",
        title="Import a messy legacy CSV without duplicating rows",
        description=(
            "Add src/legacy.py with import_legacy(service, path) -> "
            "{'events': int, 'bookings': int, 'errors': list}. The file is a CSV with header "
            "kind,title,slug,starts_at,ends_at,capacity,price_cents,email,quantity. kind 'event' creates "
            "an event (ISO-8601 datetimes, slug from the slug column). kind 'booking' books email/quantity "
            "onto the event with that slug. Line numbers in errors are 1-based including the header "
            "(the first data row is line 2). Skip (do not error) when an event slug already exists or a "
            "booking with the same email already exists on that event. Unknown slugs, invalid kinds, and "
            "other parse/validation failures append {'line': n, 'error': message} and continue. A second "
            "import of the same file should add no events or bookings."
        ),
        acceptance="good rows import, duplicates are skipped, bad rows are reported; unittest passes",
        src_files=["src/legacy.py"],
        tests=tests,
        reference={"src/legacy.py": ref},
        stub={"src/legacy.py": stub},
    )


def _split() -> None:
    events_repo = '''"""Event persistence port."""

from __future__ import annotations

from src.models import Event


class EventRepository:
    def __init__(self) -> None:
        self._items: dict[int, Event] = {}
        self._next: int = 1

    def next_id(self) -> int:
        value = self._next
        self._next += 1
        return value

    def create(self, event: Event) -> Event:
        self._items[event.id] = event
        return event

    def get(self, event_id: int) -> Event | None:
        return self._items.get(event_id)

    def list(self) -> list[Event]:
        return [self._items[key] for key in sorted(self._items)]

    def save(self, event: Event) -> Event:
        if event.id not in self._items:
            raise KeyError(event.id)
        self._items[event.id] = event
        return event
'''
    bookings_repo = '''"""Booking persistence port."""

from __future__ import annotations

from src.models import Booking


class BookingRepository:
    def __init__(self) -> None:
        self._items: dict[int, Booking] = {}
        self._next: int = 1

    def next_id(self) -> int:
        value = self._next
        self._next += 1
        return value

    def create(self, booking: Booking) -> Booking:
        self._items[booking.id] = booking
        return booking

    def get(self, booking_id: int) -> Booking | None:
        return self._items.get(booking_id)

    def list(self, event_id: int | None = None) -> list[Booking]:
        rows = [self._items[key] for key in sorted(self._items)]
        if event_id is None:
            return rows
        return [row for row in rows if row.event_id == event_id]

    def save(self, booking: Booking) -> Booking:
        if booking.id not in self._items:
            raise KeyError(booking.id)
        self._items[booking.id] = booking
        return booking
'''
    store = '''"""In-memory storage backed by event and booking repositories."""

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
'''
    stub_events = '''from src.models import Event

class EventRepository:
    def __init__(self) -> None:
        self._items: dict[int, Event] = {}

    def create(self, event: Event) -> Event:
        self._items[event.id] = event
        return event
'''
    stub_bookings = '''from src.models import Booking

class BookingRepository:
    def __init__(self) -> None:
        self._items: dict[int, Booking] = {}

    def create(self, booking: Booking) -> Booking:
        self._items[booking.id] = booking
        return booking
'''
    tests = PREAMBLE + '''
from src.bookings_repo import BookingRepository
from src.events_repo import EventRepository
from src.store import Store

class TestSplitStore(unittest.TestCase):
    def test_repos_and_service_stay_in_sync(self) -> None:
        events = EventRepository()
        bookings = BookingRepository()
        service = EventService(store=Store(events=events, bookings=bookings), clock=_clock())
        event = _event(service, capacity=5, price=250)
        self.assertEqual(events.get(event.id).title, event.title)
        booking = service.book(event.id, "ada@example.com", 2)
        self.assertEqual(bookings.get(booking.id).email, "ada@example.com")
        self.assertEqual(service.taken(event.id), 2)
        service.cancel(booking.id)
        self.assertEqual(bookings.get(booking.id).status, "cancelled")
        self.assertEqual(service.taken(event.id), 0)
        # default store still works
        plain = _service()
        ev = _event(plain)
        booked = plain.book(ev.id, "bob@example.com", 1)
        self.assertEqual(plain.get_booking(booked.id).quantity, 1)
        self.assertTrue(hasattr(EventRepository(), "next_id"))
        self.assertTrue(hasattr(BookingRepository(), "next_id"))
        self.assertTrue(callable(EventRepository().list))
        self.assertTrue(callable(BookingRepository().list))
        self.assertTrue(callable(EventRepository().save))
        self.assertTrue(callable(BookingRepository().save))


if __name__ == "__main__":
    unittest.main()
'''
    add_task(
        task_id="split-store",
        difficulty="hard",
        title="Split the store into event and booking repositories",
        description=(
            "Add src/events_repo.py with EventRepository and src/bookings_repo.py with BookingRepository. "
            "Each repository needs next_id, create, get, list, and save (save raises KeyError when the id "
            "is unknown). BookingRepository.list(event_id=None) filters by event when an id is given. "
            "Refactor src/store.py Store so it can be constructed as Store(events=..., bookings=...) and "
            "delegates event and booking persistence to those repositories. EventService must keep working "
            "with a default Store() and with a Store wired to caller-supplied repositories. Public service "
            "methods (create_event, book, cancel, taken, get_booking) stay the same."
        ),
        acceptance="repos exist, Store delegates, and EventService behavior is unchanged; unittest passes",
        src_files=["src/store.py", "src/events_repo.py", "src/bookings_repo.py"],
        tests=tests,
        reference={"src/store.py": store, "src/events_repo.py": events_repo, "src/bookings_repo.py": bookings_repo},
        stub={"src/store.py": STORE, "src/events_repo.py": stub_events, "src/bookings_repo.py": stub_bookings},
    )
