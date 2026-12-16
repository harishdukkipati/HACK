# PayPilot, formerly Payments Ops Copilot (Agentic AI Hackathon 2.0, Dec 15 2026)
- Full plan: ~/Downloads/Agentic AI Hackathon Plan.pdf — read it before starting work.
- Idea: terminal agent for a fake bank. Exact numbers (balances, orders) live in SQLite; history, precedent and corrections live in Cognee. Rules are enforced in tool code, never only in the prompt.
- Must-haves: two data files ingested into Cognee, runtime recall_memory tool, memory survives a fresh run, built with Entire plus one decision checkpoint, memory is load-bearing (no double refund).

## Layout
- Code lives in the `paypilot/` package (agent, bank, memory, server, cli, static/); run it as modules from the project root: `python -m paypilot.server`, `python -m paypilot.cli ...`.
- Runtime state stays at the project root (gitignored): .env, bank.db, cognee_store/, cognee_store_clean/, .fastembed_cache/. memory.ROOT and bank.DB_PATH point there.
- docs/ holds the demo script and voiceover text; demo/ holds the final video, voiceover clips (1.mp3-12.mp3) and make_demo_video.py.

## Setup (done)
- Python 3.12 venv at .venv; install with `pip install -r requirements.txt`. Rebuild the venv if the folder moves (it stores absolute paths).
- Entire CLI 0.14.1 enabled with Claude Code hooks. Do all build work in tracked sessions started in this folder.
- Cognee storage lives in ./cognee_store (set in memory.py, gitignored), not inside .venv. The embedding model cache is ./.fastembed_cache.

## Memory layer (memory.py)
- `memory.configure()` sets Cognee's env vars and must run before `import cognee`. ingest / recall / save all call it.
- LLM: Anthropic direct via CLAUDE_API_KEY, model claude-opus-5-5. Needs the cognee[anthropic,instructor] extras.
- LLM_INSTRUCTOR_MODE=anthropic_json is required: Cognee's default anthropic_tools mode forces tool_choice, which current Claude models reject with a 400.
- AUTO_FEEDBACK=false: per-recall feedback analysis adds an LLM call and its schema is rejected by Claude (falls back, but noisy).
- Embeddings: local fastembed BAAI/bge-small-en-v1.5 (384 dims), no key. Changing the embedding model means wiping cognee_store and re-ingesting.
- `python -m paypilot.cli ingest` loads data/ into dataset payments_ops (~30s). `python -m paypilot.cli ask "..."` runs one recall in a fresh process. Re-running ingest skips already-indexed content.

## Fake bank (bank.py)
- SQLite at ./bank.db (gitignored), money in integer cents. `python -m paypilot.cli reset-bank` re-seeds; `python -m paypilot.cli bank` shows state; tests in tests/ (`python -m pytest -q tests`).
- Tools return {"ok": True, ...} or {"ok": False, "error": ...}; rules live in the tool code, never only in the prompt.
- Customer 102 is Harish (renamed from the plan's Priya at the user's request). Decision: 102 starts at $640, not the plan's $340. With $340, the demo's $400 withdrawal after the A1 refund ($360) failed on insufficient funds, so the dispute rule never showed. At $640 only the dispute memory blocks it.
- process_withdrawal treats a dispute as on file if the agent recalled one (dispute_on_file=True) or a refund exists in the DB for that account. Approval for large post-dispute withdrawals is human-only (`python -m paypilot.cli approve <acct> <amt>`), never an agent tool.

## Agent (agent.py)
- Manual async tool loop on the Messages API (claude-opus-5-5, effort medium, server-side refusal fallback). Async so Cognee and Claude share one event loop. Messages reset every run; only Cognee and the bank carry state.
- Every step goes through an on_event callback (tool_call, tool_result, memory_recalled, memory_saved, final) so the CLI and the UI render the same stream.
- Enforced in code: refunds/withdrawals are refused unless recall_memory ran for that account in this chat; successful actions, flags and notes are auto-saved to Cognee.
- `--no-memory` drops recall/save tools and uses a memory-free prompt. Contrast: on a fresh bank it lets Harish's $400 withdrawal through (doesn't know the Nov 18 dispute); with memory it flags the account.
- Speed: recall uses only_context=True (raw passages + graph facts, ~0.1s, no LLM); saves run in the background (one at a time, ~7s each) and recall_memory waits for pending saves first; warmup() preloads Cognee (~5s) at chat start. The rest of a turn is the Opus tool loop itself.
- CACHING=false in memory.py: Cognee's session cache replayed old Q&A as "Previous conversation" context, which can be stale. Do not re-enable it; never put a lookup cache in front of memory either.
- `python -m paypilot.cli reset-demo` re-seeds the bank and restores memory from cognee_store_clean (snapshot taken by ingest). Always run it before rehearsing.

## Customer-facing (first person)
- The chat is the customer's own app: Agent(acct) is locked to the signed-in account; tools take no account argument, and bank.issue_refund/get_order(acct=...) refuse orders from other accounts.
- Customers describe purchases in words; list_my_orders gives merchant/amount/date (no refund status) and the agent matches. Order IDs are internal and never shown.
- Harish's duplicate charge is two identical $20 FreshMart orders (A0, A1) on Dec 12. The bank would allow refunding each once, so only memory knows the duplicate was already resolved.
- New accounts (+ Open a customer account) come with 3 sample orders incl. a duplicate Luigi's dinner charge; no manual order entry.
- Known gap: recall returns context for all customers; the prompt forbids revealing others, but it is not enforced in code.

## Web UI (server.py + static/index.html)
- `python -m paypilot.server`, open http://127.0.0.1:8000. FastAPI, one event loop shared by Cognee, the bank and the agent. /api/chat streams the agent's on_event events as NDJSON; the page renders bank (left), chat (middle), trace of memory + tools (right).
- Reset demo restarts the server process (os.execv): Cognee keeps its DB files open, so swapping cognee_store under a live process keeps serving the old, deleted data. The page polls until the server is back.
- New session = new Agent with empty messages (the fresh-start demo). Memory toggle starts a new session with or without Cognee. Reset demo = reset-demo.
- Admin-only (UI forms, never agent tools): add_account (also writes an onboarding fact to Cognee), add_order, approve_withdrawal.
- get_order (agent tool) shows owner/amount/description but not refund status on purpose: refund history lives in the ledger that issue_refund guards, and in memory.
- memory.save_in_background / memory.flush: one global save queue; recall always flushes first.

## LLM access
- .env has CLAUDE_API_KEY and AISA_API_KEY (never print or commit either).
- AIsa model calls return 402 "requires a paid balance", so AIsa is not used for models. Its data APIs (merchant lookup, currency conversion, risk news) are an end-of-day bonus tool idea.

## Git
- Repo is local only so far. Entire pushes session transcripts with the code, so the GitHub repo should be private unless the judges require it to be public. Ask before pushing.
