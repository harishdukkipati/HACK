"""Each bank tool works and refuses bad inputs. Uses a temp database."""

import pytest

import bank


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
    assert r == {"ok": True, "acct": 102, "name": "Priya Shah", "balance": "$640.00", "on_hold": False}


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
