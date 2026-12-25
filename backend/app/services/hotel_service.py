from datetime import date, timedelta

from sqlalchemy import literal, select, union_all
from sqlalchemy.orm import Session

from app.db.models import BOOKING_CONFIRMED, Booking, RoomBlock, RoomType
from app.models.hotel import Room, HotelInfo


HOTEL = HotelInfo(
    name="The Grand Azure Resort",
    location="Goa, India",
    description=(
        "A premium beachfront resort offering comfortable "
        "accommodation, dining and recreational experiences."
    ),
    check_in_time="2:00 PM",
    check_out_time="11:00 AM",
    facilities=[
        "Swimming pool",
        "Free Wi-Fi",
        "Multi-cuisine restaurant",
        "Spa and wellness center",
        "Airport pickup",
        "Beach access",
        "Room service"
    ]
)


def get_hotel_info():
    return HOTEL


def _to_room(row: RoomType) -> Room:
    return Room(
        id=row.id,
        name=row.name,
        description=row.description,
        price_per_night=float(row.price_per_night),
        capacity=row.capacity,
        amenities=row.amenities,
    )


def get_all_rooms(session: Session) -> list[Room]:
    rows = session.scalars(select(RoomType).order_by(RoomType.id))
    return [_to_room(row) for row in rows]


def get_available_rooms(
    session: Session, check_in: date, check_out: date, guests: int
):
    if check_in >= check_out:
        raise ValueError("Check-out must be after check-in.")

    rows = session.scalars(
        select(RoomType)
        .where(RoomType.capacity >= guests)
        .order_by(RoomType.id)
    ).all()

    # One statement, so bookings and blocks come from the same snapshot.
    occupied = session.execute(
        union_all(
            select(
                Booking.room_type_id,
                Booking.check_in,
                Booking.check_out,
                literal(1).label("quantity"),
            ).where(
                Booking.status == BOOKING_CONFIRMED,
                Booking.check_in < check_out,
                Booking.check_out > check_in,
            ),
            select(
                RoomBlock.room_type_id,
                RoomBlock.check_in,
                RoomBlock.check_out,
                RoomBlock.quantity,
            ).where(
                RoomBlock.check_in < check_out,
                RoomBlock.check_out > check_in,
            ),
        )
    ).all()

    nights = [
        check_in + timedelta(days=offset)
        for offset in range((check_out - check_in).days)
    ]

    available_rooms = []

    for room in rows:
        # The busiest single night limits the whole stay.
        max_booked_quantity = max(
            sum(
                item.quantity
                for item in occupied
                if item.room_type_id == room.id
                and item.check_in <= night < item.check_out
            )
            for night in nights
        )

        available_quantity = room.total_rooms - max_booked_quantity

        if available_quantity > 0:
            available_rooms.append({
                "room": _to_room(room),
                "available_quantity": available_quantity,
            })

    return available_rooms
