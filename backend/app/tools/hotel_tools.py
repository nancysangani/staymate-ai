from datetime import date

from sqlalchemy.orm import Session

from app.services.booking_policy import validate_stay
from app.services.hotel_service import (
    get_hotel_info,
    get_all_rooms,
    get_available_rooms
)


def hotel_information_tool():
    """
    Retrieves verified hotel information.
    """
    hotel = get_hotel_info()
    return hotel.model_dump()


def room_information_tool(session: Session):
    """
    Retrieves all available room categories and their prices.
    """
    return [
        room.model_dump()
        for room in get_all_rooms(session)
    ]


def room_availability_tool(
    session: Session,
    check_in: str,
    check_out: str,
    guests: int
):
    """
    Checks room availability for a requested date range.
    """
    try:
        start_date = date.fromisoformat(check_in)
        end_date = date.fromisoformat(check_out)
    except ValueError:
        return {"success": False, "error": "Dates must use the YYYY-MM-DD format."}
    else:
        date_error = validate_stay(start_date, end_date)
        if date_error:
            return {"success": False, "error": date_error}

        if not 1 <= guests <= 10:
            return {
                "success": False,
                "error": "Guest count must be between 1 and 10."
            }

        results = get_available_rooms(
            session,
            start_date,
            end_date,
            guests
        )

        return {
            "success": True,
            "check_in": check_in,
            "check_out": check_out,
            "guests": guests,
            "rooms": [
                {
                    "id": item["room"].id,
                    "name": item["room"].name,
                    "price_per_night": item["room"].price_per_night,
                    "available_quantity": item["available_quantity"]
                }
                for item in results
            ]
        }
