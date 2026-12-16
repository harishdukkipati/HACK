"""PayPilot: customer support agent (Cash) with memory.

  python -m paypilot.cli ingest                 load data/ into Cognee (once)
  python -m paypilot.cli ask "<question>"       one recall against Cognee, fresh process
  python -m paypilot.cli reset-bank             delete and re-seed the fake bank (SQLite)
  python -m paypilot.cli bank                   show accounts, orders, refunds, flags, notes
  python -m paypilot.cli approve <acct> <amt>   human approval for one large withdrawal
  python -m paypilot.cli reset-demo             fresh bank + memory as it was right after ingest
  python -m paypilot.cli chat [--as 102] [--no-memory]        chat as a signed-in customer (empty history every run)
  python -m paypilot.cli say "<msg>" [--as 102] [--no-memory]  one message to a fresh agent, then exit
"""

import asyncio
import sys

from paypilot import bank, memory


def _usd(cents):
    return f"${cents / 100:,.2f}"


def show_bank() -> None:
    s = bank.snapshot()
    print("ACCOUNTS")
    for a in s["accounts"]:
        hold = "  ON HOLD" if a["on_hold"] else ""
        print(f"  {a['acct']}  {a['name']:<12} {_usd(a['balance_cents']):>10}{hold}")
    print("ORDERS")
    for o in s["orders"]:
        refunded = f"  refunded {_usd(o['refunded_cents'])}" if o["refunded_cents"] else ""
        print(f"  {o['order_id']:<3} acct {o['acct']}  {_usd(o['amount_cents']):>9}  {o['description']}{refunded}")
    for key in ("withdrawals", "approvals", "flags", "notes"):
        if s[key]:
            print(key.upper())
            for row in s[key]:
                print("  " + ", ".join(f"{k}={v}" for k, v in row.items() if k != "id"))


DIM, BOLD, CYAN, GREEN, RED, MAGENTA, RESET = (
    "\033[2m", "\033[1m", "\033[36m", "\033[32m", "\033[31m", "\033[35m", "\033[0m"
)


def print_event(e: dict) -> None:
    t = e["type"]
    if t == "tool_call":
        args = ", ".join(f"{k}={v!r}" for k, v in e["input"].items())
        print(f"{CYAN}  -> {e['name']}({args}){RESET}")
    elif t == "tool_result":
        r = e["result"]
        if e["name"] == "recall_memory":
            return  # shown by memory_recalled
        color = GREEN if r.get("ok") else RED
        body = r.get("error") or {k: v for k, v in r.items() if k != "ok"}
        print(f"{color}     {'ok' if r.get('ok') else 'REFUSED'}: {body}{RESET}")
    elif t == "memory_recalled":
        for m in e["results"] or ["(nothing found)"]:
            passages = m.split("## Relevant entities")[0].replace("## Relevant passages", "").strip()
            lines = [l for l in passages.splitlines() if l.strip() and l.strip() != "---"]
            print(f"{MAGENTA}     memory ({len(lines)} passage lines + graph facts):{RESET}")
            for l in lines[:12]:
                print(f"{MAGENTA}       {l}{RESET}")
    elif t == "memory_saving":
        print(f"{MAGENTA}     saving to memory (background): {e['text']}{RESET}")
    elif t == "memory_saved":
        print(f"{DIM}     [memory saved]{RESET}")
    elif t == "thinking_text":
        print(f"{DIM}  {e['text']}{RESET}")
    elif t == "final":
        print(f"\n{BOLD}Cash:{RESET} {e['text']}\n")


async def chat(acct: int, use_memory: bool) -> None:
    from paypilot.agent import Agent

    agent = Agent(acct, use_memory=use_memory)
    await agent.warmup()
    mode = "with memory" if use_memory else "WITHOUT memory (no Cognee)"
    print(f"{BOLD}PayPilot · Cash{RESET} - signed in as {agent.name} (#{acct}), new session, {mode}. Ctrl-D to quit.\n")
    while True:
        try:
            text = (await asyncio.to_thread(input, f"{BOLD}you> {RESET}")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            if agent._pending_saves:
                print(f"{DIM}Finishing memory saves before exit...{RESET}")
            await agent.flush()
            return
        if text:
            await agent.send(text, print_event)


async def say(text: str, acct: int, use_memory: bool) -> None:
    from paypilot.agent import Agent

    agent = Agent(acct, use_memory=use_memory)
    await agent.warmup()
    print(f"{BOLD}you>{RESET} {text}")
    await agent.send(text, print_event)
    await agent.flush()


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "ingest":
        asyncio.run(memory.ingest())
        memory.snapshot_clean()
        print("Ingested:", ", ".join(p.name for p in memory.DATA_FILES), "(saved as the clean demo baseline)")
    elif cmd == "ask":
        question = " ".join(args) or "What happened with Harish's account?"
        results = asyncio.run(memory.recall(question))
        if not results:
            print("No memory found. Run `python -m paypilot.cli ingest` first.")
        for i, r in enumerate(results, 1):
            print(f"[{i}] {r}")
    elif cmd == "reset-bank":
        bank.reset()
        print(f"Bank reset and seeded at {bank.DB_PATH.name}")
        show_bank()
    elif cmd == "reset-demo":
        bank.reset()
        memory.restore_clean()
        print("Demo reset: bank re-seeded, memory restored to the post-ingest baseline.")
    elif cmd == "bank":
        show_bank()
    elif cmd in ("chat", "say"):
        use_memory = "--no-memory" not in args
        acct = 102
        if "--as" in args:
            i = args.index("--as")
            acct = int(args[i + 1])
            args = args[:i] + args[i + 2 :]
        rest = [a for a in args if a != "--no-memory"]
        if cmd == "chat":
            asyncio.run(chat(acct, use_memory))
        elif rest:
            asyncio.run(say(" ".join(rest), acct, use_memory))
        else:
            raise SystemExit(__doc__)
    elif cmd == "approve" and len(args) == 2:
        print(bank.approve_withdrawal(args[0], args[1]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
