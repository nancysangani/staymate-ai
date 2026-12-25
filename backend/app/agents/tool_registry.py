import logging

from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session

from app.tools.hotel_tools import (
    hotel_information_tool,
    room_information_tool,
    room_availability_tool,
)

logger = logging.getLogger("staymate.agent")

# Descriptions and parameter schemas help an AI model
# understand when and how to use each tool.
AGENT_TOOLS = [
    {
        "name": "get_hotel_information",
        "description": "Get the hotel's name, location, facilities, and check-in/check-out times.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_room_information",
        "description": "Get the available room categories, descriptions, prices, and amenities.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "check_room_availability",
        "description": "Check room availability for specific dates and number of guests. Always use this tool before telling a guest that a room is available.",
        "parameters": {
            "type": "object",
            "properties": {
                "check_in": {
                    "type": "string",
                    "description": "Check-in date in YYYY-MM-DD format.",
                },
                "check_out": {
                    "type": "string",
                    "description": "Check-out date in YYYY-MM-DD format.",
                },
                "guests": {
                    "type": "integer",
                    "description": "Number of guests.",
                },
            },
            "required": ["check_in", "check_out", "guests"],
        },
    },
]

# Maps tool names to actual Python functions.
TOOL_FUNCTIONS = {
    "get_hotel_information": hotel_information_tool,
    "get_room_information": room_information_tool,
    "check_room_availability": room_availability_tool,
}


# Tools that need a database session as their first argument.
DATABASE_TOOLS = {"get_room_information", "check_room_availability"}


def execute_tool(tool_name: str, arguments: dict, session: Session):
    """Validate and execute a requested receptionist tool."""

    if tool_name not in TOOL_FUNCTIONS:
        return {
            "success": False,
            "error": "Unknown tool.",
        }

    try:
        context = (session,) if tool_name in DATABASE_TOOLS else ()
        result = TOOL_FUNCTIONS[tool_name](*context, **arguments)

        # Availability tool already returns a success/error response.
        if tool_name == "check_room_availability":
            return result

        return {
            "success": True,
            "data": result,
        }

    except TypeError:
        logger.warning(
            "Tool call failed with TypeError",
            extra={"tool_name": tool_name},
            exc_info=True,
        )
        return {
            "success": False,
            "error": "Invalid arguments supplied to the tool.",
        }
    except (DBAPIError, PoolTimeoutError):
        # An outage, not a tool problem: let the API report it as 503 or 500.
        raise
    except Exception:
        logger.exception("Tool execution failed", extra={"tool_name": tool_name})
        return {
            "success": False,
            "error": "The requested hotel information could not be retrieved.",
        }
