"""Web UI server: python -m paypilot.server, then open http://127.0.0.1:8000

One process, one event loop: Cognee, the bank and the Claude tool loop all run
here. A "session" is one Agent with an empty message list, exactly like a new
`python -m paypilot.cli chat`; starting a new session is the fresh-start demo moment.
Chat replies stream as newline-delimited JSON events (the same events the CLI
prints), so the browser can show each tool call and memory hit as it happens.
"""

import asyncio
import json
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from paypilot import bank, memory
from paypilot.agent import Agent

STATIC = Path(__file__).resolve().parent / "static"
sessions: dict[str, Agent] = {}
NO_CACHE = {"Cache-Control": "no-store"}  # always serve the latest UI, never a stale copy


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not bank.DB_PATH.exists():
        bank.reset()
    await memory.warmup()
    yield
    await memory.flush()


app = FastAPI(lifespan=lifespan)


def bank_state(acct: int | None = None) -> dict:
    """What the signed-in customer may see: their own account and orders only.
    Other customers appear by name in the sign-in list, never with balances."""
    s = bank.snapshot()
    return {
        "customers": [{"acct": a["acct"], "name": a["name"]} for a in s["accounts"]],
        "accounts": [a for a in s["accounts"] if a["acct"] == acct],
        "orders": [o for o in s["orders"] if o["acct"] == acct],
        "memory_ready": memory.has_memory(),
    }


class NewSession(BaseModel):
    acct: int = 102
    use_memory: bool = True
    previous: str | None = None


class ChatIn(BaseModel):
    session_id: str
    message: str


class AccountIn(BaseModel):
    acct: int
    name: str
    balance: float
    note: str = ""


class OrderIn(BaseModel):
    order_id: str
    acct: int
    amount: float
    description: str = ""


class ApproveIn(BaseModel):
    acct: int
    amount: float


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html", headers=NO_CACHE)


@app.get("/intro")
async def intro():
    return FileResponse(STATIC / "intro.html", headers=NO_CACHE)


@app.get("/api/bank")
async def get_bank(acct: int = 102):
    return bank_state(acct)


@app.post("/api/session")
async def new_session(body: NewSession):
    if body.previous and body.previous in sessions:
        old = sessions.pop(body.previous)
        await old.flush()  # whatever the old session learned is in Cognee before we start
    sid = uuid.uuid4().hex[:8]
    try:
        agent = Agent(body.acct, use_memory=body.use_memory)
    except ValueError as e:
        raise HTTPException(400, str(e))
    sessions[sid] = agent
    return {"session_id": sid, "use_memory": body.use_memory, "acct": agent.acct, "name": agent.name}


@app.post("/api/chat")
async def chat(body: ChatIn):
    agent = sessions.get(body.session_id)
    if agent is None:
        raise HTTPException(404, "Session expired. Start a new session.")
    text = body.message.strip()[:2000]
    if not text:
        raise HTTPException(400, "Empty message.")

    queue: asyncio.Queue = asyncio.Queue()

    async def on_event(event: dict) -> None:
        await queue.put(event)
        if event["type"] in ("tool_result", "final", "memory_saved"):
            await queue.put({"type": "bank", "bank": bank_state(agent.acct)})

    async def run() -> None:
        try:
            await agent.send(text, on_event)
            await agent.flush()  # keep streaming until memory saves land
        except Exception as e:
            await queue.put({"type": "error", "text": f"{type(e).__name__}: {e}"})
        finally:
            await queue.put(None)

    task = asyncio.create_task(run())

    async def stream():
        while True:
            event = await queue.get()
            if event is None:
                break
            yield json.dumps(event, default=str) + "\n"
        await task

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/admin/account")
async def admin_account(body: AccountIn):
    r = bank.add_account(body.acct, body.name, body.balance)
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    fact = (
        f"{r['name']} (account {r['acct']}) opened an account today with an opening balance of {r['balance']}. "
        "New customer, no disputes or refunds on file."
    )
    if body.note.strip():
        fact += f" Onboarding note: {body.note.strip()[:300]}"
    memory.save_in_background(fact)  # new customers get a first line of history
    return {**r, "memory_fact": fact}


@app.post("/api/admin/order")
async def admin_order(body: OrderIn):
    r = bank.add_order(body.order_id, body.acct, body.amount, body.description)
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/admin/approve")
async def admin_approve(body: ApproveIn):
    r = bank.approve_withdrawal(body.acct, body.amount)
    if not r["ok"]:
        raise HTTPException(400, r["error"])
    return r


@app.post("/api/admin/reset-demo")
async def reset_demo():
    for agent in sessions.values():
        await agent.flush()
    await memory.flush()
    sessions.clear()
    bank.reset()
    memory.restore_clean()
    # Cognee keeps its database files open, and an open file still reads the
    # old (deleted) data after the swap. Restart this process so Cognee opens
    # the clean baseline. The page waits for the server to come back.
    asyncio.get_running_loop().call_later(0.5, _restart)
    return {"ok": True, "restarting": True}


def _restart() -> None:
    sys.stdout.flush()
    sys.stderr.flush()
    os.chdir(memory.ROOT)
    os.execv(sys.executable, [sys.executable, "-m", "paypilot.server"])


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
