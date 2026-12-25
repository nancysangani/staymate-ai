"""Seed the room categories and the simulated reservations."""

from datetime import date

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

room_types = sa.table(
    "room_types",
    sa.column("id", sa.String),
    sa.column("name", sa.String),
    sa.column("description", sa.String),
    sa.column("price_per_night", sa.Numeric),
    sa.column("capacity", sa.Integer),
    sa.column("total_rooms", sa.Integer),
    sa.column("amenities", JSONB),
)

room_blocks = sa.table(
    "room_blocks",
    sa.column("room_type_id", sa.String),
    sa.column("check_in", sa.Date),
    sa.column("check_out", sa.Date),
    sa.column("quantity", sa.Integer),
)


def upgrade() -> None:
    op.bulk_insert(
        room_types,
        [
            {
                "id": "ROOM001",
                "name": "Deluxe Room",
                "description": "Comfortable room with garden views.",
                "price_per_night": 4500,
                "capacity": 2,
                "total_rooms": 5,
                "amenities": ["Wi-Fi", "AC", "TV", "King-size bed"],
            },
            {
                "id": "ROOM002",
                "name": "Premium Sea View",
                "description": "Premium room with beautiful sea views.",
                "price_per_night": 7000,
                "capacity": 2,
                "total_rooms": 5,
                "amenities": ["Wi-Fi", "AC", "TV", "Balcony", "King-size bed"],
            },
            {
                "id": "ROOM003",
                "name": "Family Suite",
                "description": "Spacious suite suitable for families.",
                "price_per_night": 11000,
                "capacity": 4,
                "total_rooms": 5,
                "amenities": ["Wi-Fi", "AC", "TV", "Living area", "Two bedrooms"],
            },
        ],
    )
    op.bulk_insert(
        room_blocks,
        [
            {
                "room_type_id": "ROOM001",
                "check_in": date(2027, 1, 10),
                "check_out": date(2027, 1, 12),
                "quantity": 2,
            },
            {
                "room_type_id": "ROOM002",
                "check_in": date(2027, 1, 15),
                "check_out": date(2027, 1, 18),
                "quantity": 1,
            },
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM room_blocks")
    op.execute("DELETE FROM bookings")
    op.execute("DELETE FROM quotes")
    op.execute("DELETE FROM room_types")
