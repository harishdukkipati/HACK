# Payments Ops Copilot (Agentic AI Hackathon 2.0, Dec 15 2026)
- Full plan: ~/Downloads/Agentic AI Hackathon Plan.pdf — read it before starting work.
- Idea: terminal agent for a fake bank. Exact numbers (balances, orders) live in SQLite; history, precedent and corrections live in Cognee. Rules are enforced in tool code, never only in the prompt.
- Must-haves: two data files ingested into Cognee, runtime recall_memory tool, memory survives a fresh run, built with Entire plus one decision checkpoint, memory is load-bearing (no double refund).

## Setup (done)
- Python 3.12 venv at .venv with cognee 1.6.13, openai, python-dotenv. Rebuild the venv if the folder moves (it stores absolute paths).
- Entire CLI 0.14.1 enabled with Claude Code hooks. Do all build work in tracked sessions started in this folder.
- Set Cognee's storage directory to a folder inside the project; by default it stores data inside .venv and gets lost when the venv is rebuilt.

## LLM access
- .env has AISA_API_KEY (never print or commit it). AIsa is OpenAI-compatible at https://api.aisa.one/v1, with Claude models (e.g. claude-sonnet-5-5, claude-haiku-5-5) and embeddings (text-embedding-3-small).
- BLOCKER as of setup: every model call returns 402 "requires a paid balance" even though the account shows $51 of credit. Confirm it's fixed with one tiny call before building the Cognee or agent steps.

## Git
- Repo is local only so far. Entire pushes session transcripts with the code, so the GitHub repo should be private unless the judges require it to be public. Ask before pushing.
