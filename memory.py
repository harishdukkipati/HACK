"""Cognee memory layer: config, ingest, recall, save.

Cognee reads its settings from environment variables when it is first imported,
so configure() must run before `import cognee`. Everything Cognee stores lives
under ./cognee_store in the project (not inside .venv), so memory survives a
venv rebuild and every run uses the same directory.
"""

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
STORE = ROOT / "cognee_store"
CLEAN_SNAPSHOT = ROOT / "cognee_store_clean"  # memory right after ingest, for demo resets
DATA_DIR = ROOT / "data"
DATASET = "payments_ops"
DATA_FILES = [DATA_DIR / "customer_notes.txt", DATA_DIR / "policy_and_incidents.txt"]

LLM_MODEL = "claude-opus-5-5"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"  # local, keyless, 384 dimensions

_configured = False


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
    """Ask Cognee for history and precedent. Returns plain-text results."""
    if not has_memory():
        return []
    configure()
    import cognee
    from cognee.exceptions.exceptions import CogneeValidationError

    try:
        results = await cognee.recall(question, datasets=[DATASET])
    except CogneeValidationError:
        # Store exists but nothing was ever ingested into it.
        return []
    return [_to_text(r) for r in results]


def has_memory() -> bool:
    """True once ingest has created Cognee's databases. Checked before calling
    Cognee, which otherwise logs a long traceback when memory is empty."""
    return (STORE / "system" / "databases").is_dir()


async def save(text: str) -> None:
    """Write a new fact (an outcome, a note) into permanent memory."""
    configure()
    import cognee

    await cognee.remember(text, dataset_name=DATASET, self_improvement=False)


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
        raise SystemExit("No clean snapshot. Run `python app.py ingest` first.")
    shutil.rmtree(STORE, ignore_errors=True)
    shutil.copytree(CLEAN_SNAPSHOT, STORE)
