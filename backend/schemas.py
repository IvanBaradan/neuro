from pydantic import BaseModel
from typing import Any, Dict, List, Optional


class TaskRequest(BaseModel):
    goal: str


class Event(BaseModel):
    type: str
    message: str
    data: Optional[Dict[str, Any]] = None


class TaskResponse(BaseModel):
    task_id: str

