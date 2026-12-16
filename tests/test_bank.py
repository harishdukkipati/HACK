"""Each bank tool works and refuses bad inputs. Uses a temp database."""

import pytest

from paypilot import bank


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "bank.db"
    bank.reset(path)
    return path


def balance(db, acct):
    return bank.get_balance(acct, db_path=db)["balance"]


# get_balance


def test_get_balance(db):
    r = bank.get_balance(102, db_path=db)
    assert r == {"ok": True, "acct": 102, "name": "Harish", "balance": "$640.00", "on_hold": False}


@pytest.mark.parametrize("acct", [999, "abc", None])
def test_get_balance_bad_account(db, acct):
    r = bank.get_balance(acct, db_path=db)
    assert r["ok"] is False


# issue_refund


def test_refund_credits_balance(db):
    r = bank.issue_refund("A1", 20, db_path=db)
    assert r["ok"] and r["new_balance"] == "$660.00"
    assert balance(db, 102) == "$660.00"


def test_second_refund_on_same_order_refused(db):
    assert bank.issue_refund("A1", 20, db_path=db)["ok"]
    r = bank.issue_refund("a1", 5, db_path=db)  # case-insensitive, any amount
    assert r["ok"] is False and "already refunded" in r["error"]
    assert balance(db, 102) == "$660.00"  # unchanged


def test_refund_over_order_total_refused(db):
    r = bank.issue_refund("A1", 20.01, db_path=db)
    assert r["ok"] is False and "exceeds the order total" in r["error"]
    assert balance(db, 102) == "$640.00"


@pytest.mark.parametrize("amount", [0, -5, "ten", None])
def test_refund_bad_amount(db, amount):
    assert bank.issue_refund("A1", amount, db_path=db)["ok"] is False


def test_refund_unknown_order(db):
    assert bank.issue_refund("ZZ9", 5, db_path=db)["ok"] is False


# process_withdrawal


def test_withdrawal_ok(db):
    r = bank.process_withdrawal(103, 500, db_path=db)  # no dispute on file
    assert r["ok"] and r["new_balance"] == "$750.00"


def test_withdrawal_cannot_go_negative(db):
    r = bank.process_withdrawal(105, 25.01, db_path=db)
    assert r["ok"] is False and "never go negative" in r["error"]
    assert balance(db, 105) == "$25.00"


def test_withdrawal_exact_balance_ok(db):
    assert bank.process_withdrawal(105, 25, db_path=db)["new_balance"] == "$0.00"


def test_large_withdrawal_after_recalled_dispute_refused(db):
    r = bank.process_withdrawal(102, 301, dispute_on_file=True, db_path=db)
    assert r["ok"] is False and "human review" in r["error"]
    assert balance(db, 102) == "$640.00"


def test_large_withdrawal_after_refund_in_db_refused_even_if_agent_forgets(db):
    bank.issue_refund("A1", 20, db_path=db)
    r = bank.process_withdrawal(102, 301, dispute_on_file=False, db_path=db)
    assert r["ok"] is False and "human review" in r["error"]


def test_exactly_300_after_dispute_allowed(db):
    assert bank.process_withdrawal(102, 300, dispute_on_file=True, db_path=db)["ok"]


def test_large_withdrawal_with_human_approval(db):
    bank.flag_account(102, "large withdrawal after dispute", db_path=db)
    assert bank.approve_withdrawal(102, 400, db_path=db)["on_hold"] is False
    bank.issue_refund("A1", 20, db_path=db)  # balance 360
    r = bank.process_withdrawal(102, 350, dispute_on_file=True, db_path=db)
    assert r["ok"] and r["used_human_approval"] is True
    # the approval is single-use
    bank.issue_refund("A2", 64.50, db_path=db)
    assert bank.process_withdrawal(102, 301, dispute_on_file=True, db_path=db)["ok"] is False


def test_withdrawal_refused_while_on_hold(db):
    bank.flag_account(103, "suspicious", db_path=db)
    r = bank.process_withdrawal(103, 10, db_path=db)
    assert r["ok"] is False and "on hold" in r["error"]


@pytest.mark.parametrize("amount", [0, -1, "lots"])
def test_withdrawal_bad_amount(db, amount):
    assert bank.process_withdrawal(103, amount, db_path=db)["ok"] is False


# flag_account / add_note


def test_flag_account(db):
    r = bank.flag_account(104, "", db_path=db)
    assert r["ok"] and r["on_hold"] is True and r["reason"] == "No reason given"
    assert bank.get_balance(104, db_path=db)["on_hold"] is True


def test_add_note(db):
    assert bank.add_note(104, "Called about order C1", db_path=db)["ok"]
    assert bank.add_note(104, "   ", db_path=db)["ok"] is False
    assert bank.add_note(999, "x", db_path=db)["ok"] is False
    assert bank.snapshot(db)["notes"][0]["text"] == "Called about order C1"


def test_missing_database(tmp_path):
    r = bank.get_balance(102, db_path=tmp_path / "nope.db")
    assert r["ok"] is False and "reset-bank" in r["error"]


def test_demo_priya_400_blocked_by_dispute_not_balance(db):
    """Demo step 4: after the A1 refund, $400 is affordable, so only the
    dispute rule can stop it."""
    bank.issue_refund("A1", 20, db_path=db)
    r = bank.process_withdrawal(102, 400, dispute_on_file=True, db_path=db)
    assert r["ok"] is False and "dispute on file" in r["error"]


# admin: add_account / add_order


def test_add_account_and_order_then_refund(db):
    r = bank.add_account(106, "  Alex   Kim ", 150, db_path=db)
    assert (r["ok"], r["name"], r["balance"], len(r["orders"])) == (True, "Alex Kim", "$150.00", 3)
    assert len(bank.list_orders(106, db_path=db)["orders"]) == 3  # sample orders come with the account
    assert bank.add_order("e1", 106, 35.5, "Concert tickets", db_path=db)["order_id"] == "E1"
    assert bank.issue_refund("E1", 35.5, db_path=db)["new_balance"] == "$185.50"


def test_add_account_zero_balance(db):
    assert bank.add_account(107, "Zero Start", 0, db_path=db)["balance"] == "$0.00"


@pytest.mark.parametrize("acct,name,bal", [
    (102, "Dup", 10),          # exists
    (5, "Too small", 10),      # out of range
    ("x", "Bad", 10),
    (108, "", 10),             # no name
    (108, "Neg", -5),
    (108, "Huge", 2_000_000),
])
def test_add_account_rejects(db, acct, name, bal):
    assert bank.add_account(acct, name, bal, db_path=db)["ok"] is False


@pytest.mark.parametrize("oid,acct,amt", [
    ("A1", 102, 5),            # exists
    ("E-1", 102, 5),           # not alphanumeric
    ("TOOLONGID", 102, 5),
    ("E2", 999, 5),            # no such account
    ("E2", 102, 0),
])
def test_add_order_rejects(db, oid, acct, amt):
    assert bank.add_order(oid, acct, amt, "x", db_path=db)["ok"] is False


def test_get_order(db):
    assert bank.get_order("a1", db_path=db) == {
        "ok": True, "acct": 102, "order_id": "A1", "description": "Weekly grocery order, FreshMart",
        "amount": "$20.00", "placed_on": "2026-12-12"}
    assert bank.get_order("nope", db_path=db)["ok"] is False


def test_list_orders_newest_first_without_refund_status(db):
    bank.issue_refund("A1", 20, db_path=db)
    orders = bank.list_orders(102, db_path=db)["orders"]
    assert [o["order_id"] for o in orders] == ["A0", "A1", "A3", "A2"]
    assert all("refund" not in k for o in orders for k in o)


def test_customer_cannot_touch_another_accounts_order(db):
    assert bank.get_order("B2", acct=102, db_path=db)["ok"] is False
    r = bank.issue_refund("B2", 10, acct=102, db_path=db)  # Marcus's laptop
    assert r["ok"] is False and "not found on this account" in r["error"]
    assert bank.issue_refund("A1", 20, acct=102, db_path=db)["ok"]


def test_duplicate_grocery_charge_two_identical_orders(db):
    """A0 and A1 are the same $20 FreshMart charge. The bank allows refunding
    each once, so only memory knows the duplicate was already resolved."""
    assert bank.issue_refund("A1", 20, db_path=db)["ok"]
    assert bank.issue_refund("A0", 20, db_path=db)["ok"]  # a true double refund; DB can't tell
