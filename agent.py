"""The agent: Claude + a tool loop over the fake bank and Cognee memory.

The message list lives only for one chat session; nothing carries over between
runs except what is in Cognee (and the bank's own records). Each step of a turn
is reported through an `on_event` callback so the terminal and the UI can show
the same thing: tool calls, results, and the memory that was retrieved.

Rules that matter are enforced here in code, not left to the prompt:
  - a money action (refund / withdrawal) is refused unless recall_memory has
    been called for that account earlier in this chat
  - every successful action and note is written back to Cognee automatically
"""

import asyncio
import json
from datetime import date
from typing import Any, Awaitable, Callable

import anthropic
from dotenv import dotenv_values

import bank
import memory

MODEL = "claude-opus-5-5"
MAX_STEPS = 12  # tool-call rounds per user message

SYSTEM_PROMPT = f"""You are the Payments Ops Copilot for a small bank. You help an operations agent \
handle customer requests: refunds, withdrawals, balance checks, and account reviews. Today is {date.today():%b %d, %Y}.

Where things live:
- Exact numbers (balances, orders, refunds already issued) are in the bank database. Read them with the bank tools.
- History, past disputes, policy, past incidents, and what earlier sessions did are in long-term memory. \
Read it with recall_memory. You have no other memory of earlier sessions.

How to work:
- Before any refund or withdrawal, call recall_memory about that customer and the order or request \
(for example "Has Priya Shah, acct 102, had disputes or refunds? Was order A1 refunded before?"). \
The bank refuses money actions on an account you have not checked memory for in this chat.
- When memory shows the customer has had a dispute, pass dispute_on_file=true to process_withdrawal.
- If memory shows the same request was already handled, do not repeat it. Explain what happened before \
and log a note with add_note.
- If a withdrawal needs human review, flag the account with flag_account and say so.
- The bank enforces its rules. If a tool refuses, explain the refusal plainly; do not try to work around it.
- Outcomes of actions are saved to memory automatically. Use save_memory only for extra context worth \
remembering, such as something the operator tells you.

Answer the operator briefly: what you found, what you did, and why. Use dollar amounts from the tools."""

# The contrast run: same agent with no long-term memory at all. It only knows
# what the bank tools return and what the operator says in this chat.
SYSTEM_PROMPT_NO_MEMORY = f"""You are the Payments Ops Copilot for a small bank. You help an operations agent \
handle customer requests: refunds, withdrawals, balance checks, and account reviews. Today is {date.today():%b %d, %Y}.

Exact numbers (balances, orders) are in the bank database; read them with the bank tools. Carry out the \
operator's requests with the tools. Customer order IDs belong to the account the operator names.
- If a withdrawal needs human review, flag the account with flag_account and say so.
- The bank enforces its rules. If a tool refuses, explain the refusal plainly; do not try to work around it.

Answer the operator briefly: what you found, what you did, and why. Use dollar amounts from the tools."""


def _tool(name, description, properties, required):
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


ACCT = {"type": "integer", "description": "Account number, e.g. 102"}

TOOLS = [
    _tool(
        "recall_memory",
        "Search long-term memory (Cognee) for customer history, past disputes and refunds, policies, "
        "past incidents, and outcomes from earlier sessions. Read-only. Ask a full question and name the "
        "customer and account number.",
        {
            "question": {"type": "string", "description": "A natural-language question"},
            "acct": {"type": "integer", "description": "The account the question is about"},
        },
        ["question", "acct"],
    ),
    _tool(
        "save_memory",
        "Save a fact to long-term memory so later sessions know it. Action outcomes are saved "
        "automatically; use this only for extra context.",
        {"acct": ACCT, "text": {"type": "string", "description": "The fact, in one or two sentences"}},
        ["acct", "text"],
    ),
    _tool(
        "get_balance",
        "Read the exact current balance and hold status of an account from the bank database.",
        {"acct": ACCT},
        ["acct"],
    ),
    _tool(
        "get_order",
        "Look up an order: which account it belongs to, its amount and description.",
        {"order_id": {"type": "string", "description": "Order ID, e.g. A1"}},
        ["order_id"],
    ),
    _tool(
        "issue_refund",
        "Refund an order and credit the customer. The bank allows one refund per order and never more "
        "than the order total.",
        {
            "order_id": {"type": "string", "description": "Order ID, e.g. A1"},
            "amount": {"type": "number", "description": "Refund amount in dollars"},
        },
        ["order_id", "amount"],
    ),
    _tool(
        "process_withdrawal",
        "Withdraw money from an account. Refused if it would make the balance negative, if the account "
        "is on hold, or if it is over $300 and the customer has a dispute on file (needs human review).",
        {
            "acct": ACCT,
            "amount": {"type": "number", "description": "Amount in dollars"},
            "dispute_on_file": {
                "type": "boolean",
                "description": "True if memory shows this customer has had any dispute",
            },
        },
        ["acct", "amount", "dispute_on_file"],
    ),
    _tool(
        "flag_account",
        "Put an account on hold for human review, with a reason.",
        {"acct": ACCT, "reason": {"type": "string"}},
        ["acct", "reason"],
    ),
    _tool(
        "add_note",
        "Log a case note on the account. It is also saved to long-term memory.",
        {"acct": ACCT, "text": {"type": "string"}},
        ["acct", "text"],
    ),
]

EventFn = Callable[[dict], Awaitable[None] | None]


def _order_acct(order_id: str) -> int | None:
    return bank.order_account(order_id)


class Agent:
    def __init__(self, use_memory: bool = True):
        key = dotenv_values(memory.ROOT / ".env").get("CLAUDE_API_KEY")
        self.client = anthropic.AsyncAnthropic(api_key=key)
        self.use_memory = use_memory
        self.tools = TOOLS if use_memory else [t for t in TOOLS if t["name"] not in ("recall_memory", "save_memory")]
        self.system = SYSTEM_PROMPT if use_memory else SYSTEM_PROMPT_NO_MEMORY
        self.messages: list[dict] = []  # this chat only; empty on every new run
        self.checked_accounts: set[int] = set()
        self._pending_saves: list[asyncio.Task] = []  # this session's background saves

    # ---- tools ---------------------------------------------------------------

    def _require_memory_check(self, acct: int | None) -> dict | None:
        if not self.use_memory or acct is None or acct in self.checked_accounts:
            return None
        return {
            "ok": False,
            "error": f"Refused: check memory for account {acct} with recall_memory before moving money.",
        }

    async def _remember(self, acct, text: str, emit) -> None:
        if not self.use_memory:
            return
        fact = f"[{date.today():%b %d, %Y}] Account {acct}: {text}"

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
        if name == "recall_memory":
            results = await memory.recall(args["question"])
            self.checked_accounts.add(int(args["acct"]))
            await emit({"type": "memory_recalled", "question": args["question"], "results": results})
            return {"ok": True, "memories": results or ["No memory found for this question."]}

        if name == "save_memory":
            await self._remember(args["acct"], args["text"], emit)
            return {"ok": True, "saved": True}

        if name == "get_balance":
            return bank.get_balance(args["acct"])

        if name == "get_order":
            return bank.get_order(args["order_id"])

        if name == "issue_refund":
            acct = _order_acct(args["order_id"])
            if refusal := self._require_memory_check(acct):
                return refusal
            r = bank.issue_refund(args["order_id"], args["amount"])
            if r["ok"]:
                await self._remember(
                    r["acct"], f"Refunded {r['refunded']} on order {r['order_id']}. New balance {r['new_balance']}.", emit
                )
            return r

        if name == "process_withdrawal":
            if refusal := self._require_memory_check(int(args["acct"])):
                return refusal
            r = bank.process_withdrawal(args["acct"], args["amount"], args.get("dispute_on_file", False))
            if r["ok"]:
                await self._remember(r["acct"], f"Withdrew {r['withdrawn']}. New balance {r['new_balance']}.", emit)
            return r

        if name == "flag_account":
            r = bank.flag_account(args["acct"], args["reason"])
            if r["ok"]:
                await self._remember(r["acct"], f"Account put on hold for human review: {r['reason']}", emit)
            return r

        if name == "add_note":
            r = bank.add_note(args["acct"], args["text"])
            if r["ok"]:
                await self._remember(r["acct"], f"Case note: {r['note']}", emit)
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
