import unicodedata
from datetime import date

from pydantic import BaseModel, Field, StrictBool, field_validator


class BookingRequest(BaseModel):
    room_id: str = Field(max_length=50)
    check_in: date
    check_out: date
    guests: int = Field(gt=0, le=10)

    guest_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(
        min_length=8,
        max_length=20,
        pattern=r"^\+?[0-9\s\-()]+$"
    )
    email: str | None = Field(
        default=None,
        max_length=254,
        pattern=r"^[^@\s\x00]+@[^@\s\x00]+\.[^@\s\x00]+$"
    )

    @field_validator("guest_name", mode="before")
    @classmethod
    def strip_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("guest_name")
    @classmethod
    def check_name(cls, value: str) -> str:
        if not any(char.isalpha() for char in value) or any(
            unicodedata.category(char) == "Cc" for char in value
        ):
            raise ValueError("Enter a real name.")
        return value

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        digits = "".join(char for char in value if char.isdigit())
        # 15 digits is the international (E.164) maximum.
        if not 8 <= len(digits) <= 15 or len(set(digits)) == 1:
            raise ValueError("Enter a valid phone number.")
        return value


class BookingSummary(BaseModel):
    """What a booking lookup may reveal. Holds no personal information."""

    booking_id: str
    status: str
    room_id: str
    room_name: str
    check_in: date
    check_out: date
    guests: int
    nights: int
    price_per_night: float
    total_price: float


class BookingResponse(BaseModel):
    booking_id: str
    status: str
    guest_name: str
    room_name: str
    check_in: date
    check_out: date
    guests: int
    nights: int
    price_per_night: float
    total_price: float

class BookingConfirmationRequest(BaseModel):
    quote_id: str = Field(max_length=50)
    # Consent must be a real JSON boolean: "yes", "true" and 1 are refused.
    guest_confirmed: StrictBool
    # What the guest has just agreed to. Must match the quote.
    room_id: str = Field(max_length=50)
    check_in: date
    check_out: date
    guests: int = Field(ge=1, le=10)


class DiscardQuoteRequest(BaseModel):
    quote_id: str = Field(max_length=50)
