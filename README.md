# PayPilot

**A payments support agent that remembers.** Built for Agentic AI Hackathon 2.0 (Dec 15, 2026), track: Agents With Memory, Powered by Cognee and Entire.

Support desks and AI agents forget between conversations. A customer complains twice and gets refunded twice. A customer with a dispute on file asks for a big withdrawal, and nobody remembers the dispute. PayPilot's support agent, **Cash**, starts every chat with an empty history, and only long-term memory carries over.

| Layer | Holds | Why |
|---|---|---|
| **SQLite** (`bank.py`) | Balances, purchases, refunds already issued | Exact numbers, the source of truth for money |
| **Cognee** (`memory.py`) | Customer history, disputes, policy, incidents, what earlier chats did | Context and precedent that survive a restart |
| **Tool code** (`bank.py`, `agent.py`) | One refund per order, no negative balances, human review for >$300 after a dispute, customers locked to their own account | Rules the model cannot talk its way past |

## What the demo shows
1. **Refund:** "I got charged twice at FreshMart." Cash matches the two identical $20 charges, checks memory, refunds one, and saves that to Cognee.
2. **Fresh start:** in a new session with an empty chat history, the same complaint is declined: only memory knows that duplicate was already resolved (the bank would allow refunding the other identical charge).
3. **Risky withdrawal:** $500 after a past dispute is refused by the code rule, and the account goes to human review.
4. **A different customer:** Marcus (clean history) withdraws $600 straight away. Same request, opposite outcome, because the memory is different.
5. **Memory off:** the same agent without Cognee approves the risky withdrawal.

## Run it
```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo "CLAUDE_API_KEY=sk-ant-..." > .env
python app.py ingest          # load data/ into Cognee (~30s, once)
python server.py              # http://127.0.0.1:8000  (intro at /intro)
```
Terminal version: `python app.py chat [--as 102] [--no-memory]`. Tests: `python -m pytest -q tests`.

## How it works
- **Agent** (`agent.py`): Claude (`claude-opus-5-5`) with a manual async tool loop. Tools: `recall_memory`, `save_memory`, `get_balance`, `list_my_orders`, `issue_refund`, `process_withdrawal`, `request_review`, `add_note`. Every tool is locked to the signed-in account in code, money actions are refused until memory has been checked, and every outcome is written back to Cognee.
- **Memory** (`memory.py`): Cognee with Claude for graph extraction and local fastembed embeddings. Recall returns the retrieved passages and graph facts directly (~0.1s). Saves run in the background, and every recall waits for them, so memory is never read stale.
- **UI** (`server.py`, `static/`): FastAPI streams each agent step live: the account panel (left), customer chat (middle), and a trace of every memory lookup, tool call and save (right).

## Built with Entire
Every build session was tracked with [Entire](https://entire.dev); checkpoints are pushed under `refs/entire/checkpoints/`. One real decision:
```bash
entire checkpoint explain 01M9XRREKAJ5ZQ9JE1AXJG54XW
```
I wanted to cache memory lookups for speed. Measuring showed a cache would serve stale memory, which is exactly the double-refund bug, and it exposed Cognee's built-in session cache replaying old answers. So no cache: lookups were made fast by returning retrieved context directly (3s → 0.1s).

All data is fictional.
