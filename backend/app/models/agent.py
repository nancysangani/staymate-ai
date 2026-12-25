
from pydantic import BaseModel, Field


class ToolExecutionRequest(BaseModel):
    tool_name: str
    arguments: dict = Field(default_factory=dict)
