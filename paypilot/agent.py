"""The agent: Claude + a tool loop over the fake bank and Cognee memory.

The customer talks to it directly, in first person, from a signed-in session.
The message list lives only for one chat session; nothing carries over between
runs except what is in Cognee (and the bank's own records). Each step of a turn
is reported through an `on_event` callback so the terminal and the UI can show
the same thing: tool calls, results, and the memory that was retrieved.

Rules that matter are enforced here in code, not left to the prompt:
  - every tool is locked to the signed-in account; the model never chooses an
    account, so a customer cannot act on anyone else's money
  - a money action (refund / withdrawal) is refused until recall_memory has
    run in this chat
  - every successful action and note is written back to Cognee automatically
"""

import asyncio
import json
from datetime import date
from typing import Awaitable, Callable

import anthropic
from dotenv import dotenv_values

from paypilot import bank, memory

MODEL = "claude-opus-5-5"
MAX_STEPS = 12  # tool-call rounds per user message
BANK_NAME = "PayPilot"
AGENT_NAME = "Cash"

_COMMON = """You are {agent}, the customer support assistant inside the {bank} app. You are chatting with the signed-in \
customer, {name} (account {acct}). Today is {today}. Talk to them directly ("you", "your"), warmly and briefly, \
like a good human support agent in a chat window.

Their purchases: call list_my_orders and match what they describe (merchant, item, amount, date) to an order. \
Never ask the customer for an order ID and do not show order IDs; refer to purchases by merchant, amount and date. \
If more than one order fits and it matters, ask which one.

The bank enforces its rules in code. If a tool refuses, explain the outcome plainly in customer-friendly words; \
do not try to work around it. If a withdrawal needs review, call request_review and tell them our team will \
review it and follow up; do not promise a time. Only discuss this customer's own account."""

SYSTEM_PROMPT = _COMMON + """

What you remember: their history (past disputes, refunds, what happened in earlier chats) is in long-term \
memory. You have no other memory of earlier conversations. Before any refund or withdrawal, call recall_memory \
with a full question about this customer and the specific charge, e.g. "Has {name} (account {acct}) had \
disputes or refunds? Was the duplicate FreshMart grocery charge from Dec 12 already refunded?" The bank refuses \
money actions until you have checked memory in this chat.
- A duplicate charge shows up as two identical orders. Refund only one of them, once. If memory shows that \
duplicate was already refunded, do not refund the other identical order: tell them it was already handled, \
when, and for how much, then log a short note with add_note.
- If memory shows any dispute on their account, pass dispute_on_file=true to process_withdrawal.
- Memory can mention other customers. Never reveal anything about anyone else.
- Outcomes of actions are saved to memory automatically. Use save_memory only for extra context the customer \
tells you that would help next time (for example a preference)."""

# The contrast run: same agent with no long-term memory at all. It only knows
# what the bank tools return and what the customer says in this chat.
SYSTEM_PROMPT_NO_MEMORY = _COMMON + """

Help with refunds, withdrawals and balance questions using the bank tools."""


def _tool(name, description, properties=None, required=None):
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties or {},
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS = [
    _tool(
        "recall_memory",
        "Search long-term memory (Cognee) for this customer's history: past disputes and refunds, what earlier "
        "chats did, plus bank policy and past incidents. Read-only. Ask a full question that names the customer.",
        {"question": {"type": "string", "description": "A natural-language question"}},
        ["question"],
    ),
    _tool(
        "save_memory",
        "Save a fact about this customer to long-term memory so later chats know it. Action outcomes are saved "
        "automatically; use this only for extra context.",
        {"text": {"type": "string", "description": "The fact, in one or two sentences"}},
        ["text"],
    ),
    _tool("get_balance", "The customer's exact current balance and whether the account is on hold."),
    _tool(
        "list_my_orders",
        "The customer's purchases, newest first: description (merchant), amount and date, with an internal ID "
        "to pass to issue_refund. Shows purchases only, not refund history.",
    ),
    _tool(
        "issue_refund",
        "Refund one of the customer's orders and credit their balance. One refund per order, never more than "
        "the order total.",
        {
            "order_id": {"type": "string", "description": "Internal order ID from list_my_orders"},
            "amount": {"type": "number", "description": "Refund amount in dollars"},
        },
        ["order_id", "amount"],
    ),
    _tool(
        "process_withdrawal",
        "Withdraw money from the customer's account. Refused if it would make the balance negative, if the "
        "account is on hold, or if it is over $300 and the customer has a dispute on file (needs review).",
        {
            "amount": {"type": "number", "description": "Amount in dollars"},
            "dispute_on_file": {
                "type": "boolean",
                "description": "True if memory shows this customer has had any dispute",
            },
        },
        ["amount", "dispute_on_file"],
    ),
    _tool(
        "request_review",
        "Send the customer's account to the bank's team for human review. Puts the account on hold until a "
        "person approves.",
        {"reason": {"type": "string"}},
        ["reason"],
    ),
    _tool(
        "add_note",
        "Log a short case note on the customer's account. It is also saved to long-term memory.",
        {"text": {"type": "string"}},
        ["text"],
    ),
]

MEMORY_TOOLS = ("recall_memory", "save_memory")
EventFn = Callable[[dict], Awaitable[None] | None]


class Agent:
    def __init__(self, acct: int, use_memory: bool = True):
        account = bank.get_balance(acct)
        if not account["ok"]:
            raise ValueError(account["error"])
        self.acct = int(acct)  # every tool call is locked to this account
        self.name = account["name"]
        key = dotenv_values(memory.ROOT / ".env").get("CLAUDE_API_KEY")
        self.client = anthropic.AsyncAnthropic(api_key=key)
        self.use_memory = use_memory
        self.tools = TOOLS if use_memory else [t for t in TOOLS if t["name"] not in MEMORY_TOOLS]
        template = SYSTEM_PROMPT if use_memory else SYSTEM_PROMPT_NO_MEMORY
        self.system = template.format(
            bank=BANK_NAME, agent=AGENT_NAME, name=self.name, acct=self.acct, today=f"{date.today():%b %d, %Y}"
        )
        self.messages: list[dict] = []  # this chat only; empty on every new run
        self.checked_memory = False
        self._pending_saves: list[asyncio.Task] = []  # this session's background saves

    # ---- tools ---------------------------------------------------------------

    def _require_memory_check(self) -> dict | None:
        if not self.use_memory or self.checked_memory:
            return None
        return {"ok": False, "error": "Refused: check this customer's history with recall_memory before moving money."}

    async def _remember(self, text: str, emit) -> None:
        if not self.use_memory:
            return
        fact = f"[{date.today():%b %d, %Y}] {self.name} (account {self.acct}): {text}"

        async def save():
            await memory.save_in_background(fact)  # ~7s; memory.recall waits for it
            await emit({"type": "memory_saved", "text": fact})

        self._pending_saves.append(asyncio.create_task(save()))
        await emit({"type": "memory_saving", "text": fact})

    async def flush(self) -> None:
        """Wait until every background save has reached Cognee."""
        while self._pending_saves:
            pending, self._pending_saves = self._pending_saves, []
            await asyncio.gather(*pending)

    async def warmup(self) -> None:
        if self.use_memory:
            await memory.warmup()

    async def run_tool(self, name: str, args: dict, emit) -> dict:
        acct = self.acct
        if name == "recall_memory" and self.use_memory:
            results = await memory.recall(args["question"])
            self.checked_memory = True
            await emit({"type": "memory_recalled", "question": args["question"], "results": results})
            return {"ok": True, "memories": results or ["No memory found for this question."]}

        if name == "save_memory" and self.use_memory:
            await self._remember(args["text"], emit)
            return {"ok": True, "saved": True}

        if name == "get_balance":
            return bank.get_balance(acct)

        if name == "list_my_orders":
            return bank.list_orders(acct)

        if name == "issue_refund":
            if refusal := self._require_memory_check():
                return refusal
            r = bank.issue_refund(args["order_id"], args["amount"], acct=acct)
            if r["ok"]:
                await self._remember(
                    f"Refunded {r['refunded']} for the {r['description']} charge of {r['placed_on']} "
                    f"(order {r['order_id']}). New balance {r['new_balance']}.",
                    emit,
                )
            return r

        if name == "process_withdrawal":
            if refusal := self._require_memory_check():
                return refusal
            r = bank.process_withdrawal(acct, args["amount"], args.get("dispute_on_file", False))
            if r["ok"]:
                await self._remember(f"Withdrew {r['withdrawn']}. New balance {r['new_balance']}.", emit)
            return r

        if name == "request_review":
            r = bank.flag_account(acct, args["reason"])
            if r["ok"]:
                await self._remember(f"Account put on hold for human review: {r['reason']}", emit)
            return r

        if name == "add_note":
            r = bank.add_note(acct, args["text"])
            if r["ok"]:
                await self._remember(f"Case note: {r['note']}", emit)
            return r

        return {"ok": False, "error": f"Unknown tool {name}"}

    # ---- loop ----------------------------------------------------------------

    async def _create(self):
        return await self.client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=self.system,
            tools=self.tools,
            messages=self.messages,
            output_config={"effort": "medium"},
            # On a safety decline, the API re-runs the turn on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    async def send(self, user_text: str, on_event: EventFn | None = None) -> str:
        async def emit(event: dict) -> None:
            if on_event:
                out = on_event(event)
                if hasattr(out, "__await__"):
                    await out

        self.messages.append({"role": "user", "content": user_text})
        for _ in range(MAX_STEPS):
            response = await self._create()
            self.messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "refusal":
                text = "The model declined this request."
                await emit({"type": "final", "text": text})
                return text

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            for block in response.content:
                if block.type == "text" and block.text.strip() and tool_uses:
                    await emit({"type": "thinking_text", "text": block.text})

            if response.stop_reason != "tool_use" or not tool_uses:
                text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                await emit({"type": "final", "text": text})
                return text

            results = []
            for block in tool_uses:
                await emit({"type": "tool_call", "name": block.name, "input": block.input})
                try:
                    result = await self.run_tool(block.name, dict(block.input), emit)
                except Exception as e:  # keep the loop alive; Claude sees the error
                    result = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                await emit({"type": "tool_result", "name": block.name, "result": result})
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": json.dumps(result),
                        "is_error": not result.get("ok", True),
                    }
                )
            self.messages.append({"role": "user", "content": results})

        text = "Stopped: too many tool steps for one request."
        await emit({"type": "final", "text": text})
        return text
