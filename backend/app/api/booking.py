from sqlalchemy.orm import Session
from fastapi import APIRouter, HTTPException, Depends
from app.core.security import limit_confirmations, verify_webhook_token
from app.db.session import get_session

from app.models.booking import (
    BookingRequest,
    BookingConfirmationRequest,
    DiscardQuoteRequest,
)
from app.tools.booking_tools import (
    preview_booking_tool,
    confirm_booking_tool,
    discard_quote_tool,
    booking_lookup_tool,
)

router = APIRouter(
  prefix="/api/bookings",
  tags=["Bookings"],
  dependencies=[Depends(verify_webhook_token)],
)

@router.post("/preview")
def preview_reservation(
    request: BookingRequest,
    session: Session = Depends(get_session),
):
    result = preview_booking_tool(
        session,
        room_id=request.room_id,
        check_in=request.check_in.isoformat(),
        check_out=request.check_out.isoformat(),
        guests=request.guests,
        guest_name=request.guest_name,
        phone=request.phone,
        email=request.email,
    )

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["error"])

    return result


@router.post("/confirm", dependencies=[Depends(limit_confirmations)])
def confirm_reservation(
    request: BookingConfirmationRequest,
    session: Session = Depends(get_session),
):
    result = confirm_booking_tool(
        session,
        quote_id=request.quote_id,
        guest_confirmed=request.guest_confirmed,
        room_id=request.room_id,
        check_in=request.check_in,
        check_out=request.check_out,
        guests=request.guests,
    )

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["error"])

    return result["booking"]


@router.post("/quotes/discard")
def discard_reservation_quote(
    request: DiscardQuoteRequest,
    session: Session = Depends(get_session),
):
    result = discard_quote_tool(session, request.quote_id)

    if not result["success"]:
        raise HTTPException(status_code=404, detail=result["error"])

    return result


@router.get("/{booking_id}")
def get_reservation(
    booking_id: str,
    session: Session = Depends(get_session),
):
    result = booking_lookup_tool(session, booking_id)

    if not result["success"]:
        raise HTTPException(status_code=404, detail=result["error"])

    return result["booking"]
