from pydantic import BaseModel, Field
from datetime import date


class Room(BaseModel):
    id: str
    name: str
    description: str
    price_per_night: float = Field(gt=0)
    capacity: int = Field(gt=0)
    amenities: list[str]


class AvailabilityRequest(BaseModel):
    check_in: date
    check_out: date
    guests: int = Field(gt=0, le=10)


class HotelInfo(BaseModel):
    name: str
    location: str
    description: str
    check_in_time: str
    check_out_time: str
    facilities: list[str]
