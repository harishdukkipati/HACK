# Payments Ops Copilot (Agentic AI Hackathon 2.0, Dec 15 2026)
- Full plan: ~/Downloads/Agentic AI Hackathon Plan.pdf — read it before starting work.
- Idea: terminal agent for a fake bank. Exact numbers (balances, orders) live in SQLite; history, precedent and corrections live in Cognee. Rules are enforced in tool code, never only in the prompt.
- Must-haves: two data files ingested into Cognee, runtime recall_memory tool, memory survives a fresh run, built with Entire plus one decision checkpoint, memory is load-bearing (no double refund).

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
- `python app.py ingest` loads data/ into dataset payments_ops (~30s). `python app.py ask "..."` runs one recall in a fresh process. Re-running ingest skips already-indexed content.

## LLM access
- .env has CLAUDE_API_KEY and AISA_API_KEY (never print or commit either).
- AIsa model calls return 402 "requires a paid balance", so AIsa is not used for models. Its data APIs (merchant lookup, currency conversion, risk news) are an end-of-day bonus tool idea.

## Git
- Repo is local only so far. Entire pushes session transcripts with the code, so the GitHub repo should be private unless the judges require it to be public. Ask before pushing.
