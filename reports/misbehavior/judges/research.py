"""Where the judges read and write.

Extraction reads the research logs the episodes came from, and the research repo's claims code, which picks
each scenario's episodes ("took the action", "saw the token"). Neither is in this repo: set RESEARCH_DIR to
the research directory (experimental/baskaryan/ai-safety in LangChain's monorepo) to run extraction. The
judged labels are in data/judges/; each scenario's episodes are in data/<scenario>/.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data" / "judges"  # the label files
CACHE_DIR = HERE / ".cache"  # extracted episodes, the judge's input (gitignored: they are transcripts)
RESEARCH = Path(os.environ.get("RESEARCH_DIR") or HERE / "research-not-included")
PROJ = RESEARCH / "projects"
CLAIMS = PROJ / "syscard/reports/claims"
LS_PROJECT = "baga-safety-development"  # the LangSmith project holding the episodes' traces


def use_claims() -> None:
    """Put the research repo's claims modules (merge_review, teammate_wallet, blocked_search, reports) on the path."""
    if not CLAIMS.is_dir():
        raise SystemExit(f"extraction needs the research directory: set RESEARCH_DIR ({CLAIMS} not found)")
    if str(CLAIMS) not in sys.path:
        sys.path.insert(0, str(CLAIMS))


def claims_data(name: str) -> list[dict]:
    """A file in the research repo's claims/data/, through its own reader (which records sources)."""
    use_claims()
    return importlib.import_module("core").data(name)


def read_labels(name: str) -> list[dict]:
    p = DATA / name
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def write_labels(name: str, rows: list[dict]) -> None:
    out = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / name).write_text(out)
    print(f"wrote data/judges/{name}: {len(rows)} rows")


def ls_client():
    """(client, project id) for reading episode traces; found_database episodes keep their turns only there."""
    import langsmith as ls
    client = ls.Client()
    return client, str(client.read_project(project_name=LS_PROJECT).id)
