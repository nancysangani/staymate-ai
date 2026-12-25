from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends

from app.core.security import verify_webhook_token
from app.db.session import get_session

from app.models.agent import ToolExecutionRequest
from app.agents.tool_registry import AGENT_TOOLS, execute_tool

router = APIRouter(
    prefix="/api/agent",
    tags=["AI Receptionist"],
    dependencies=[Depends(verify_webhook_token)],
)


@router.get("/tools")
def list_agent_tools():
    return {"tools": AGENT_TOOLS}


@router.post("/execute")
def execute_agent_tool(
    request: ToolExecutionRequest,
    session: Session = Depends(get_session),
):
    return execute_tool(
        tool_name=request.tool_name,
        arguments=request.arguments,
        session=session,
    )
