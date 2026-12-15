"""Payments Ops Copilot.

  python app.py ingest                 load data/ into Cognee (once)
  python app.py ask "<question>"       one recall against Cognee, fresh process
  python app.py reset-bank             delete and re-seed the fake bank (SQLite)
  python app.py bank                   show accounts, orders, refunds, flags, notes
  python app.py approve <acct> <amt>   human approval for one large withdrawal
"""

import asyncio
import sys

import bank
import memory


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


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "ingest":
        asyncio.run(memory.ingest())
        print("Ingested:", ", ".join(p.name for p in memory.DATA_FILES))
    elif cmd == "ask":
        question = " ".join(args) or "What happened with Priya Shah's account?"
        results = asyncio.run(memory.recall(question))
        if not results:
            print("No memory found. Run `python app.py ingest` first.")
        for i, r in enumerate(results, 1):
            print(f"[{i}] {r}")
    elif cmd == "reset-bank":
        bank.reset()
        print(f"Bank reset and seeded at {bank.DB_PATH.name}")
        show_bank()
    elif cmd == "bank":
        show_bank()
    elif cmd == "approve" and len(args) == 2:
        print(bank.approve_withdrawal(args[0], args[1]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
