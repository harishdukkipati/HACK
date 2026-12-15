"""Payments Ops Copilot.

  python app.py ingest            load data/ into Cognee (once)
  python app.py ask "<question>"  one recall against Cognee, fresh process
"""

import asyncio
import sys

import memory


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    if cmd == "ingest":
        asyncio.run(memory.ingest())
        print("Ingested:", ", ".join(p.name for p in memory.DATA_FILES))
    elif cmd == "ask":
        question = " ".join(sys.argv[2:]) or "What happened with Priya Shah's account?"
        results = asyncio.run(memory.recall(question))
        if not results:
            print("No memory found. Run `python app.py ingest` first.")
        for i, r in enumerate(results, 1):
            print(f"[{i}] {r}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
