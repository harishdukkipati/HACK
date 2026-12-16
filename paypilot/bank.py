"""Fake bank: exact numbers in SQLite, rules enforced here in code.

Money is stored as integer cents. Every tool returns a dict: {"ok": True, ...}
on success or {"ok": False, "error": "..."} when a rule refuses the action, so
the agent can read the refusal and explain it.

Rules (the agent cannot talk its way past these):
  issue_refund        one refund per order; amount > 0 and <= order total
  process_withdrawal  balance can never go negative; accounts on hold cannot
                      withdraw; over $300 with a dispute on file needs a human
                      approval recorded with `python -m paypilot.cli approve`
  flag_account        always allowed (puts the account on hold)
  add_note            always allowed
"""

import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "bank.db"  # project root

LARGE_WITHDRAWAL_CENTS = 300_00

SEED_ACCOUNTS = [
    (102, "Harish", 640_00),
    (103, "Marcus Lee", 1250_00),
    (104, "Dana Ortiz", 90_00),
    (105, "Sam Patel", 25_00),
]

SEED_ORDERS = [
    # (order_id, acct, cents, description, placed_on). Order IDs are internal:
    # customers describe purchases in their own words and the agent matches them.
    ("A0", 102, 20_00, "Weekly grocery order, FreshMart", "2026-12-12"),
    ("A1", 102, 20_00, "Weekly grocery order, FreshMart", "2026-12-12"),  # the duplicate charge
    ("A2", 102, 64_50, "Weekly grocery order, FreshMart", "2026-12-05"),
    ("A3", 102, 18_99, "Movie tickets", "2026-12-10"),
    ("B2", 103, 899_00, "Laptop, electronics store", "2026-12-02"),
    ("B3", 103, 129_99, "Wireless headphones", "2026-12-09"),
    ("C1", 104, 45_00, "Home goods", "2026-12-03"),
    ("D1", 105, 12_00, "Coffee subscription", "2026-12-01"),
]

SCHEMA = """
CREATE TABLE accounts (
    acct INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0),
    on_hold INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    acct INTEGER NOT NULL REFERENCES accounts(acct),
    amount_cents INTEGER NOT NULL,
    description TEXT NOT NULL,
    placed_on TEXT NOT NULL
);
CREATE TABLE refunds (
    order_id TEXT PRIMARY KEY REFERENCES orders(order_id),  -- one refund per order
    amount_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE withdrawals (
    id INTEGER PRIMARY KEY,
    acct INTEGER NOT NULL REFERENCES accounts(acct),
    amount_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE approvals (
    id INTEGER PRIMARY KEY,
    acct INTEGER NOT NULL REFERENCES accounts(acct),
    amount_cents INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE flags (
    id INTEGER PRIMARY KEY,
    acct INTEGER NOT NULL REFERENCES accounts(acct),
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY,
    acct INTEGER NOT NULL REFERENCES accounts(acct),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class BankError(Exception):
    """A rule refused the action. The message is shown to the agent."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cents(amount) -> int:
    try:
        value = round(float(amount) * 100)
    except (TypeError, ValueError):
        raise BankError(f"Amount {amount!r} is not a number.")
    if value <= 0:
        raise BankError("Amount must be greater than zero.")
    return value


def _dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    if not path.exists():
        raise BankError(f"Bank database not found at {path}. Run `python -m paypilot.cli reset-bank`.")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _account(conn: sqlite3.Connection, acct) -> sqlite3.Row:
    try:
        acct = int(acct)
    except (TypeError, ValueError):
        raise BankError(f"Account {acct!r} is not a valid account number.")
    row = conn.execute("SELECT * FROM accounts WHERE acct = ?", (acct,)).fetchone()
    if row is None:
        raise BankError(f"Account {acct} does not exist.")
    return row


def _tool(fn):
    """Turn BankError into {"ok": False, "error": ...}; commit on success only."""

    def wrapper(*args, db_path: Path | None = None, **kwargs):
        try:
            with _connect(db_path) as conn:  # commits on success, rolls back on error
                return {"ok": True, **fn(conn, *args, **kwargs)}
        except BankError as e:
            return {"ok": False, "error": str(e)}

    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


def reset(db_path: Path | None = None) -> None:
    """Delete and re-seed the bank from the plan's appendix."""
    path = db_path or DB_PATH
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    with conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO accounts (acct, name, balance_cents) VALUES (?, ?, ?)", SEED_ACCOUNTS)
        conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", SEED_ORDERS)
    conn.close()


# ---- tools -----------------------------------------------------------------


@_tool
def get_balance(conn, acct):
    """Exact balance and status for one account."""
    row = _account(conn, acct)
    return {
        "acct": row["acct"],
        "name": row["name"],
        "balance": _dollars(row["balance_cents"]),
        "on_hold": bool(row["on_hold"]),
    }


def _order_row(conn, order_id, acct=None) -> sqlite3.Row:
    """Fetch an order. With `acct`, the order must belong to that account: a
    signed-in customer can never touch someone else's order."""
    order_id = str(order_id).strip().upper()
    order = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if order is None or (acct is not None and order["acct"] != int(acct)):
        raise BankError(f"Order {order_id} was not found on this account.")
    return order


def _order_dict(order) -> dict:
    return {
        "order_id": order["order_id"],
        "description": order["description"],
        "amount": _dollars(order["amount_cents"]),
        "placed_on": order["placed_on"],
    }


@_tool
def get_order(conn, order_id, acct=None):
    """Order details. Refund history is not shown here; it lives in the refund
    ledger that issue_refund guards, and in memory."""
    order = _order_row(conn, order_id, acct)
    return {"acct": order["acct"], **_order_dict(order)}


@_tool
def list_orders(conn, acct):
    """An account's purchases, newest first, so the agent can match what the
    customer describes ("my groceries last week") to an order. No refund status."""
    row = _account(conn, acct)
    orders = conn.execute(
        "SELECT * FROM orders WHERE acct = ? ORDER BY placed_on DESC, order_id", (row["acct"],)
    ).fetchall()
    return {"acct": row["acct"], "orders": [_order_dict(o) for o in orders]}


@_tool
def issue_refund(conn, order_id, amount, acct=None):
    """Refund an order and credit the customer's balance. With `acct`, the
    order must belong to that account."""
    cents = _cents(amount)
    order = _order_row(conn, order_id, acct)
    order_id = order["order_id"]
    prior = conn.execute("SELECT * FROM refunds WHERE order_id = ?", (order_id,)).fetchone()
    if prior is not None:
        raise BankError(
            f"Refund refused: order {order_id} was already refunded "
            f"{_dollars(prior['amount_cents'])} on {prior['created_at']}. One refund per order."
        )
    if cents > order["amount_cents"]:
        raise BankError(
            f"Refund refused: {_dollars(cents)} exceeds the order total of {_dollars(order['amount_cents'])}."
        )
    conn.execute("INSERT INTO refunds VALUES (?, ?, ?)", (order_id, cents, _now()))
    conn.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE acct = ?", (cents, order["acct"]))
    new_balance = conn.execute("SELECT balance_cents FROM accounts WHERE acct = ?", (order["acct"],)).fetchone()[0]
    return {
        "order_id": order_id,
        "acct": order["acct"],
        "description": order["description"],
        "placed_on": order["placed_on"],
        "refunded": _dollars(cents),
        "new_balance": _dollars(new_balance),
    }


@_tool
def process_withdrawal(conn, acct, amount, dispute_on_file=False):
    """Withdraw money. dispute_on_file is what the agent recalled from memory;
    a refund recorded in this database also counts as a dispute."""
    row = _account(conn, acct)
    cents = _cents(amount)
    if row["on_hold"]:
        raise BankError(f"Withdrawal refused: account {row['acct']} is on hold for human review.")
    if cents > row["balance_cents"]:
        raise BankError(
            f"Withdrawal refused: {_dollars(cents)} exceeds the balance of {_dollars(row['balance_cents'])}. "
            "Balances can never go negative."
        )
    refunded_here = conn.execute(
        "SELECT 1 FROM refunds r JOIN orders o USING (order_id) WHERE o.acct = ? LIMIT 1", (row["acct"],)
    ).fetchone()
    has_dispute = bool(dispute_on_file) or refunded_here is not None
    approval = None
    if cents > LARGE_WITHDRAWAL_CENTS and has_dispute:
        approval = conn.execute(
            "SELECT * FROM approvals WHERE acct = ? AND amount_cents >= ? AND used = 0 ORDER BY id LIMIT 1",
            (row["acct"], cents),
        ).fetchone()
        if approval is None:
            raise BankError(
                f"Withdrawal refused: {_dollars(cents)} is over {_dollars(LARGE_WITHDRAWAL_CENTS)} and account "
                f"{row['acct']} has a dispute on file. Needs human review: flag the account."
            )
        conn.execute("UPDATE approvals SET used = 1 WHERE id = ?", (approval["id"],))
    conn.execute(
        "INSERT INTO withdrawals (acct, amount_cents, created_at) VALUES (?, ?, ?)", (row["acct"], cents, _now())
    )
    conn.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE acct = ?", (cents, row["acct"]))
    return {
        "acct": row["acct"],
        "withdrawn": _dollars(cents),
        "new_balance": _dollars(row["balance_cents"] - cents),
        "used_human_approval": approval is not None,
    }


@_tool
def flag_account(conn, acct, reason):
    """Put an account on hold for human review. Always allowed."""
    row = _account(conn, acct)
    reason = str(reason or "").strip() or "No reason given"
    conn.execute("UPDATE accounts SET on_hold = 1 WHERE acct = ?", (row["acct"],))
    conn.execute("INSERT INTO flags (acct, reason, created_at) VALUES (?, ?, ?)", (row["acct"], reason, _now()))
    return {"acct": row["acct"], "on_hold": True, "reason": reason}


@_tool
def add_note(conn, acct, text):
    """Log a case note on the account. Always allowed. (The agent layer also
    saves the note to Cognee so later runs remember it.)"""
    row = _account(conn, acct)
    text = str(text or "").strip()
    if not text:
        raise BankError("Note text is empty.")
    conn.execute("INSERT INTO notes (acct, text, created_at) VALUES (?, ?, ?)", (row["acct"], text, _now()))
    return {"acct": row["acct"], "note": text}


def order_account(order_id, db_path: Path | None = None) -> int | None:
    """Which account an order belongs to, or None if the order does not exist."""
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT acct FROM orders WHERE order_id = ?", (str(order_id).strip().upper(),)
        ).fetchone()
    return row[0] if row else None


# ---- human-only actions (CLI, never exposed to the agent) -------------------


@_tool
def approve_withdrawal(conn, acct, amount):
    """A human approves one large withdrawal up to `amount`, and lifts the hold."""
    row = _account(conn, acct)
    cents = _cents(amount)
    conn.execute(
        "INSERT INTO approvals (acct, amount_cents, created_at) VALUES (?, ?, ?)", (row["acct"], cents, _now())
    )
    conn.execute("UPDATE accounts SET on_hold = 0 WHERE acct = ?", (row["acct"],))
    return {"acct": row["acct"], "approved_up_to": _dollars(cents), "on_hold": False}


@_tool
def add_account(conn, acct, name, balance):
    """Admin: open a new account. Not an agent tool."""
    try:
        acct = int(acct)
    except (TypeError, ValueError):
        raise BankError(f"Account {acct!r} is not a valid account number.")
    if not 100 <= acct <= 99999:
        raise BankError("Account number must be between 100 and 99999.")
    name = " ".join(str(name or "").split())
    if not name or len(name) > 60:
        raise BankError("Name is required (60 characters max).")
    cents = 0 if str(balance).strip() in ("0", "0.0", "0.00") else _cents(balance)
    if cents > 1_000_000_00:
        raise BankError("Opening balance is capped at $1,000,000 in this demo.")
    if conn.execute("SELECT 1 FROM accounts WHERE acct = ?", (acct,)).fetchone():
        raise BankError(f"Account {acct} already exists.")
    conn.execute("INSERT INTO accounts (acct, name, balance_cents) VALUES (?, ?, ?)", (acct, name, cents))
    today = date.today()
    samples = [
        (f"{acct}A", 15_99, "Streaming subscription", today - timedelta(days=6)),
        (f"{acct}B", 48_20, "Dinner, Luigi's Trattoria", today - timedelta(days=2)),
        (f"{acct}C", 48_20, "Dinner, Luigi's Trattoria", today - timedelta(days=2)),  # a duplicate to dispute
    ]
    conn.executemany(
        "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
        [(oid, acct, c, d, day.isoformat()) for oid, c, d, day in samples],
    )
    return {
        "acct": acct,
        "name": name,
        "balance": _dollars(cents),
        "orders": [f"{d} {_dollars(c)} on {day:%b %d}" for _, c, d, day in samples],
    }


@_tool
def add_order(conn, order_id, acct, amount, description, placed_on=None):
    """Admin: record a purchase (an order the customer may later dispute). Not an agent tool."""
    order_id = str(order_id or "").strip().upper()
    if not (1 <= len(order_id) <= 8 and order_id.isalnum()):
        raise BankError("Order ID must be 1-8 letters or digits, e.g. E1.")
    row = _account(conn, acct)
    cents = _cents(amount)
    description = " ".join(str(description or "").split())[:80] or "Purchase"
    if conn.execute("SELECT 1 FROM orders WHERE order_id = ?", (order_id,)).fetchone():
        raise BankError(f"Order {order_id} already exists.")
    placed_on = placed_on or date.today().isoformat()
    conn.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", (order_id, row["acct"], cents, description, placed_on))
    return {"order_id": order_id, "acct": row["acct"], "amount": _dollars(cents), "description": description}


def snapshot(db_path: Path | None = None) -> dict:
    """Everything in the bank, for `python -m paypilot.cli bank`."""
    with _connect(db_path) as conn:
        q = lambda sql: [dict(r) for r in conn.execute(sql)]
        return {
            "accounts": q("SELECT acct, name, balance_cents, on_hold FROM accounts ORDER BY acct"),
            "orders": q(
                "SELECT o.order_id, o.acct, o.amount_cents, o.description, o.placed_on, r.amount_cents AS refunded_cents "
                "FROM orders o LEFT JOIN refunds r USING (order_id) ORDER BY o.acct, o.placed_on DESC, o.order_id"
            ),
            "withdrawals": q("SELECT * FROM withdrawals ORDER BY id"),
            "approvals": q("SELECT * FROM approvals ORDER BY id"),
            "flags": q("SELECT * FROM flags ORDER BY id"),
            "notes": q("SELECT * FROM notes ORDER BY id"),
        }
