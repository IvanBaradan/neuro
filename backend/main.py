import asyncio
from typing import AsyncIterator

import os
import sys
import asyncio

# Windows: selector loop нужен Playwright для запуска браузера
if sys.platform.startswith("win"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse
from starlette.staticfiles import StaticFiles

from agent import Agent, TaskRegistry
from schemas import Event, TaskRequest, TaskResponse

app = FastAPI(title="AI Browser Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

registry = TaskRegistry()
os.makedirs("artifacts", exist_ok=True)

# Раздача артефактов (скриншоты)
app.mount("/artifacts", StaticFiles(directory="artifacts"), name="artifacts")


@app.post("/api/tasks", response_model=TaskResponse)
async def create_task(req: TaskRequest) -> TaskResponse:
    agent = Agent(goal=req.goal)
    registry.add(agent.task_id)
    # Запускаем агент в фоне через SSE
    app.state.latest_agent = agent
    return TaskResponse(task_id=agent.task_id)


async def event_stream(agent: Agent) -> AsyncIterator[dict]:
    async for ev in agent.run():
        yield {"event": ev.type, "data": ev.model_dump_json()}
    # Закрываем поток
    yield {"event": "close", "data": "{}"}


@app.get("/api/tasks/{task_id}/events")
async def get_events(task_id: str):
    agent = getattr(app.state, "latest_agent", None)
    if agent is None or agent.task_id != task_id:
        raise HTTPException(status_code=404, detail="task not found")
    return EventSourceResponse(event_stream(agent))


@app.get("/health")
async def health():
    return {"status": "ok"}

