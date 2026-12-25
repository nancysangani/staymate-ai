"""Initial schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "room_types",
        sa.Column("id", sa.String(50), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("price_per_night", sa.Numeric(10, 2), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("total_rooms", sa.Integer(), nullable=False),
        sa.Column("amenities", JSONB(), nullable=False),
        sa.CheckConstraint("price_per_night > 0", name=op.f("ck_room_types_price_positive")),
        sa.CheckConstraint("capacity > 0", name=op.f("ck_room_types_capacity_positive")),
        sa.CheckConstraint(
            "total_rooms >= 0", name=op.f("ck_room_types_total_rooms_not_negative")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_room_types")),
        sa.UniqueConstraint("name", name=op.f("uq_room_types_name")),
    )

    op.create_table(
        "quotes",
        sa.Column("id", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("room_type_id", sa.String(50), nullable=False),
        sa.Column("check_in", sa.Date(), nullable=False),
        sa.Column("check_out", sa.Date(), nullable=False),
        sa.Column("guests", sa.Integer(), nullable=False),
        sa.Column("guest_name", sa.String(100), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("price_per_night", sa.Numeric(10, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'consumed', 'expired', 'price_changed')",
            name=op.f("ck_quotes_status_valid"),
        ),
        sa.CheckConstraint("check_out > check_in", name=op.f("ck_quotes_dates_ordered")),
        sa.CheckConstraint("guests > 0", name=op.f("ck_quotes_guests_positive")),
        sa.CheckConstraint("price_per_night > 0", name=op.f("ck_quotes_price_positive")),
        sa.ForeignKeyConstraint(
            ["room_type_id"], ["room_types.id"], name=op.f("fk_quotes_room_type_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quotes")),
    )

    op.create_table(
        "bookings",
        sa.Column("id", sa.String(50), nullable=False),
        sa.Column("quote_id", sa.String(50), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("room_type_id", sa.String(50), nullable=False),
        sa.Column("check_in", sa.Date(), nullable=False),
        sa.Column("check_out", sa.Date(), nullable=False),
        sa.Column("guests", sa.Integer(), nullable=False),
        sa.Column("guest_name", sa.String(100), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("price_per_night", sa.Numeric(10, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('confirmed')", name=op.f("ck_bookings_status_valid")),
        sa.ForeignKeyConstraint(
            ["quote_id"],
            ["quotes.id"],
            name=op.f("fk_bookings_quote_id"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("quote_id", name=op.f("uq_bookings_quote_id")),
        sa.CheckConstraint("check_out > check_in", name=op.f("ck_bookings_dates_ordered")),
        sa.CheckConstraint("guests > 0", name=op.f("ck_bookings_guests_positive")),
        sa.CheckConstraint("price_per_night > 0", name=op.f("ck_bookings_price_positive")),
        sa.ForeignKeyConstraint(
            ["room_type_id"], ["room_types.id"], name=op.f("fk_bookings_room_type_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bookings")),
    )
    op.create_index(
        "ix_bookings_availability", "bookings", ["room_type_id", "check_in", "check_out"]
    )

    op.create_table(
        "room_blocks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("room_type_id", sa.String(50), nullable=False),
        sa.Column("check_in", sa.Date(), nullable=False),
        sa.Column("check_out", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("check_out > check_in", name=op.f("ck_room_blocks_dates_ordered")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_room_blocks_quantity_positive")),
        sa.ForeignKeyConstraint(
            ["room_type_id"], ["room_types.id"], name=op.f("fk_room_blocks_room_type_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_room_blocks")),
    )
    op.create_index(
        "ix_room_blocks_availability",
        "room_blocks",
        ["room_type_id", "check_in", "check_out"],
    )


def downgrade() -> None:
    # Deletes all data, including confirmed bookings.
    op.drop_table("room_blocks")
    op.drop_table("bookings")
    op.drop_table("quotes")
    op.drop_table("room_types")
