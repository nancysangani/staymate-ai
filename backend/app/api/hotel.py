from sqlalchemy.orm import Session
from fastapi import APIRouter, HTTPException, Depends
from app.core.security import verify_webhook_token
from app.db.session import get_session

from app.models.hotel import AvailabilityRequest
from app.tools.hotel_tools import (
    hotel_information_tool,
    room_information_tool,
    room_availability_tool
)

router = APIRouter(
    prefix="/api/hotel",
    tags=["Hotel"],
    dependencies=[Depends(verify_webhook_token)],
)


@router.get("/info")
def hotel_info():
    return hotel_information_tool()


@router.get("/rooms")
def room_information(session: Session = Depends(get_session)):
    return room_information_tool(session)


@router.post("/rooms/availability")
def room_availability(
    request: AvailabilityRequest,
    session: Session = Depends(get_session),
):
    result = room_availability_tool(
        session,
        check_in=request.check_in.isoformat(),
        check_out=request.check_out.isoformat(),
        guests=request.guests
    )

    if not result["success"]:
        raise HTTPException(
            status_code=400,
            detail=result["error"]
        )

    return result
