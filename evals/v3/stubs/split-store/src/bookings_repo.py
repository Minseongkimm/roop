from src.models import Booking

class BookingRepository:
    def __init__(self) -> None:
        self._items: dict[int, Booking] = {}

    def create(self, booking: Booking) -> Booking:
        self._items[booking.id] = booking
        return booking
