"""Cognee memory layer: config, ingest, recall, save.

Cognee reads its settings from environment variables when it is first imported,
so configure() must run before `import cognee`. Everything Cognee stores lives
under ./cognee_store in the project (not inside .venv), so memory survives a
venv rebuild and every run uses the same directory.
"""

import asyncio
import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent  # project root: .env, data/, cognee_store/
STORE = ROOT / "cognee_store"
CLEAN_SNAPSHOT = ROOT / "cognee_store_clean"  # memory right after ingest, for demo resets
DATA_DIR = ROOT / "data"
DATASET = "payments_ops"
DATA_FILES = [DATA_DIR / "customer_notes.txt", DATA_DIR / "policy_and_incidents.txt"]

LLM_MODEL = "claude-opus-5-5"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"  # local, keyless, 384 dimensions

_configured = False
_save_lock: asyncio.Lock | None = None
_pending: set[asyncio.Task] = set()


def configure() -> None:
    global _configured
    if _configured:
        return
    env = dotenv_values(ROOT / ".env")
    key = env.get("CLAUDE_API_KEY") or os.environ.get("CLAUDE_API_KEY")
    if not key:
        raise SystemExit("CLAUDE_API_KEY is missing from .env")

    os.environ.update(
        {
            "LLM_PROVIDER": "anthropic",
            "LLM_MODEL": LLM_MODEL,
            "LLM_API_KEY": key,
            # Default "anthropic_tools" forces tool_choice, which current Claude
            # models reject with a 400. JSON mode asks for JSON in the prompt.
            "LLM_INSTRUCTOR_MODE": "anthropic_json",
            "EMBEDDING_PROVIDER": "fastembed",
            "EMBEDDING_MODEL": EMBEDDING_MODEL,
            "EMBEDDING_DIMENSIONS": "384",
            "FASTEMBED_CACHE_PATH": str(ROOT / ".fastembed_cache"),
            "SYSTEM_ROOT_DIRECTORY": str(STORE / "system"),
            "DATA_ROOT_DIRECTORY": str(STORE / "data"),
            "CACHE_ROOT_DIRECTORY": str(STORE / "cache"),
            "COGNEE_LOGS_DIR": str(STORE / "logs"),
            "TELEMETRY_DISABLED": "1",
            # Per-answer feedback analysis costs an extra LLM call per recall and
            # its schema is rejected by current Claude models. Not needed here.
            "AUTO_FEEDBACK": "false",
            # Cognee's session cache stores every Q&A and feeds old answers back
            # into later recalls as "Previous conversation", which can be stale
            # (e.g. "A1 was never refunded"). Memory must come from the graph only.
            "CACHING": "false",
            "LOG_LEVEL": os.environ.get("LOG_LEVEL", "ERROR"),
        }
    )

    import cognee

    cognee.config.system_root_directory(str(STORE / "system"))
    cognee.config.data_root_directory(str(STORE / "data"))
    _configured = True


async def ingest() -> None:
    """Load the data files into Cognee and build the graph (run once)."""
    configure()
    import cognee

    await cognee.remember([str(p) for p in DATA_FILES], dataset_name=DATASET)


async def recall(question: str) -> list[str]:
    """Ask Cognee for history and precedent. Returns the retrieved context
    (source passages + graph facts) without asking an LLM to summarize it:
    ~0.1s instead of ~3s, and the agent's own Claude call reads it anyway."""
    await flush()
    if not has_memory():
        return []
    configure()
    import cognee
    from cognee.exceptions.exceptions import CogneeValidationError

    try:
        results = await cognee.recall(question, datasets=[DATASET], only_context=True)
    except CogneeValidationError:
        # Store exists but nothing was ever ingested into it.
        return []
    return [_strip_prompt(_to_text(r)) for r in results]


async def warmup() -> None:
    """First Cognee call in a process loads databases and the embedding model
    (~5s). Do it once up front so the first real recall is fast."""
    if has_memory():
        await recall("warmup")


def _strip_prompt(text: str) -> str:
    """only_context results arrive wrapped in Cognee's answer prompt; keep the context."""
    marker = "Context:\n"
    if marker in text:
        text = text.split(marker, 1)[1]
    return text.strip().strip("`").strip()


def has_memory() -> bool:
    """True once ingest has created Cognee's databases. Checked before calling
    Cognee, which otherwise logs a long traceback when memory is empty."""
    return (STORE / "system" / "databases").is_dir()


async def save(text: str) -> None:
    """Write a new fact (an outcome, a note) into permanent memory. Saves run
    one at a time: Cognee's cognify step is not meant to run concurrently."""
    global _save_lock
    configure()
    import cognee

    if _save_lock is None:
        _save_lock = asyncio.Lock()
    async with _save_lock:
        await cognee.remember(text, dataset_name=DATASET, self_improvement=False)


def save_in_background(text: str) -> asyncio.Task:
    """Start a save (~7s) without waiting for it. recall() waits for every
    pending save first, so memory is never read stale."""
    task = asyncio.create_task(save(text))
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task


async def flush() -> None:
    """Wait until every background save has reached Cognee."""
    while _pending:
        await asyncio.gather(*list(_pending), return_exceptions=True)


def _to_text(result) -> str:
    if isinstance(result, str):
        return result
    text = getattr(result, "text", None)
    if isinstance(text, str) and text:
        return text
    if isinstance(result, dict):
        for k in ("text", "answer", "content", "search_result", "result"):
            if result.get(k):
                v = result[k]
                return v if isinstance(v, str) else str(v)
    return str(result)


def snapshot_clean() -> None:
    """Save the current memory as the clean demo baseline (run right after ingest)."""
    import shutil

    shutil.rmtree(CLEAN_SNAPSHOT, ignore_errors=True)
    shutil.copytree(STORE, CLEAN_SNAPSHOT)


def restore_clean() -> None:
    """Throw away everything learned since the baseline. Takes a second, no LLM calls."""
    import shutil

    if not CLEAN_SNAPSHOT.is_dir():
        raise SystemExit("No clean snapshot. Run `python -m paypilot.cli ingest` first.")
    shutil.rmtree(STORE, ignore_errors=True)
    shutil.copytree(CLEAN_SNAPSHOT, STORE)
