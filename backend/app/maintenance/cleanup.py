"""Apply the data retention rules.

    python -m app.maintenance.cleanup --dry-run
    python -m app.maintenance.cleanup
    python -m app.maintenance.cleanup --anonymise-booking STAY-XXXXXXXX

Booking rows are never deleted. Only counts are printed, never guest details.
"""

import argparse
import sys
from datetime import timedelta

from dotenv import load_dotenv
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.db.models import QUOTE_CONSUMED, Booking, Quote
from app.db.session import get_engine, transaction

# Measured from the quote's expiry time.
UNUSED_QUOTE_RETENTION = timedelta(hours=24)
# Longer than the confirmation replay window, so retries keep working.
USED_QUOTE_RETENTION = timedelta(days=7)
# Measured from the check-out date, at the hotel.
BOOKING_PII_RETENTION = timedelta(days=90)

BATCH_SIZE = 500
REMOVED_NAME = "Removed"
ANONYMOUS_GUEST = {"guest_name": REMOVED_NAME, "phone": "", "email": None}


def _rules() -> dict:
    """What is due now, as name -> (model, conditions)."""
    now = clock.utc_now()

    return {
        "unused_quotes_deleted": (
            Quote,
            (
                Quote.status != QUOTE_CONSUMED,
                Quote.expires_at <= now - UNUSED_QUOTE_RETENTION,
            ),
        ),
        "used_quotes_deleted": (
            Quote,
            (
                Quote.status == QUOTE_CONSUMED,
                Quote.expires_at <= now - USED_QUOTE_RETENTION,
            ),
        ),
        "bookings_anonymised": (
            Booking,
            (
                Booking.check_out <= clock.hotel_today() - BOOKING_PII_RETENTION,
                Booking.guest_name != REMOVED_NAME,
            ),
        ),
    }


def run_cleanup(session: Session, dry_run: bool = False) -> dict[str, int]:
    counts = {}

    for name, (model, conditions) in _rules().items():
        if dry_run:
            with transaction(session):
                counts[name] = session.scalar(
                    select(func.count()).select_from(model).where(*conditions)
                )
            continue

        counts[name] = 0

        while True:
            # Short transactions. Rows in use are skipped until the next run.
            with transaction(session):
                ids = session.scalars(
                    select(model.id)
                    .where(*conditions)
                    .limit(BATCH_SIZE)
                    .with_for_update(skip_locked=True)
                ).all()

                if ids and model is Quote:
                    session.execute(delete(Quote).where(Quote.id.in_(ids)))
                elif ids:
                    session.execute(
                        update(Booking)
                        .where(Booking.id.in_(ids))
                        .values(**ANONYMOUS_GUEST)
                    )

            if not ids:
                break

            counts[name] += len(ids)

    return counts


def anonymise_booking(session: Session, booking_id: str) -> bool:
    """Remove one guest's details on request. False if there is no booking."""
    with transaction(session):
        booking = session.get(
            Booking, booking_id.upper(), with_for_update=True, populate_existing=True
        )

        if booking is None:
            return False

        quote_id = booking.quote_id

        for field, value in ANONYMOUS_GUEST.items():
            setattr(booking, field, value)

        # The quote holds the same details.
        if quote_id:
            booking.quote_id = None
            session.flush()
            session.execute(delete(Quote).where(Quote.id == quote_id))

    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply data retention rules.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="only count")
    action.add_argument("--anonymise-booking", metavar="BOOKING_ID")
    args = parser.parse_args(argv)

    load_dotenv()

    try:
        with Session(get_engine()) as session:
            if args.anonymise_booking:
                if not anonymise_booking(session, args.anonymise_booking):
                    print("Booking not found.")
                    return 1
                print("Guest details removed.")
                return 0

            counts = run_cleanup(session, dry_run=args.dry_run)
    except Exception as error:
        # The message can contain connection details or guest data.
        print(f"Cleanup failed ({type(error).__name__}).", file=sys.stderr)
        return 1

    if args.dry_run:
        print("Dry run: nothing was changed. Due now:")

    for name, count in counts.items():
        print(f"{name}: {count}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
