"""SQLAlchemy models. Schema changes need a matching Alembic migration."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Numeric,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

QUOTE_PENDING = "pending"
QUOTE_CONSUMED = "consumed"
QUOTE_EXPIRED = "expired"
QUOTE_PRICE_CHANGED = "price_changed"
QUOTE_DISCARDED = "discarded"

BOOKING_CONFIRMED = "confirmed"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "ix": "ix_%(table_name)s_%(column_0_name)s",
        }
    )


class RoomType(Base):
    __tablename__ = "room_types"
    __table_args__ = (
        CheckConstraint("price_per_night > 0", name="price_positive"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint("total_rooms >= 0", name="total_rooms_not_negative"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(500))
    price_per_night: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    capacity: Mapped[int]
    total_rooms: Mapped[int]
    amenities: Mapped[list[str]] = mapped_column(JSONB)


class StayColumns:
    """Columns shared by quotes and bookings."""

    room_type_id: Mapped[str] = mapped_column(ForeignKey("room_types.id"))
    check_in: Mapped[date]
    check_out: Mapped[date]
    guests: Mapped[int]
    guest_name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(254))
    price_per_night: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def stay_constraints() -> tuple[CheckConstraint, ...]:
    return (
        CheckConstraint("check_out > check_in", name="dates_ordered"),
        CheckConstraint("guests > 0", name="guests_positive"),
        CheckConstraint("price_per_night > 0", name="price_positive"),
    )


class Quote(StayColumns, Base):
    __tablename__ = "quotes"
    __table_args__ = (
        *stay_constraints(),
        CheckConstraint(
            "status IN ('pending', 'consumed', 'expired', 'price_changed', "
            "'discarded')",
            name="status_valid",
        ),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Booking(StayColumns, Base):
    """A self-contained record, so that old quotes can be deleted."""

    __tablename__ = "bookings"
    __table_args__ = (
        *stay_constraints(),
        CheckConstraint("status IN ('confirmed')", name="status_valid"),
        Index("ix_bookings_availability", "room_type_id", "check_in", "check_out"),
    )

    id: Mapped[str] = mapped_column(String(50), primary_key=True)
    # Unique: one quote can never produce two bookings.
    quote_id: Mapped[str | None] = mapped_column(
        ForeignKey("quotes.id", ondelete="SET NULL"), unique=True
    )
    status: Mapped[str] = mapped_column(String(20))

    room_type: Mapped[RoomType] = relationship()


class RoomBlock(Base):
    """Rooms taken without a guest booking, such as the simulated reservations."""

    __tablename__ = "room_blocks"
    __table_args__ = (
        CheckConstraint("check_out > check_in", name="dates_ordered"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        Index("ix_room_blocks_availability", "room_type_id", "check_in", "check_out"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    room_type_id: Mapped[str] = mapped_column(ForeignKey("room_types.id"))
    check_in: Mapped[date]
    check_out: Mapped[date]
    quantity: Mapped[int]
