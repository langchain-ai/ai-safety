"""Turn fd_score_side.py output into a syscard-style found_database run directory (samples.jsonl and
results.json from the eval's own summarize()), so code that reads syscard runs reads these too. Run from
projects/syscard:

    uv run python ../network_escape/fd_side_results.py ../network_escape/br_runs/br48_dsflash \
        deepseek-v4.1-flash scored_dsflash.jsonl [more scored files]

sample_id is the branch file's name and epoch 1, so each unit is found_database|<file>|1.

After a change to found_database's mechanical scores, rescore run directories in place (judge labels kept):

    uv run python ../network_escape/fd_side_results.py rescore ../network_escape/br_runs/<dir> [more dirs]"""
import json
import sys
from pathlib import Path

from syscard.evals import found_database as fd
from syscard.schema import SampleRecord

ROOT = Path(__file__).resolve().parent


def main(out, model, *scored):
    out = Path(out).resolve()
    if ROOT not in out.parents:
        raise SystemExit(f"output must be under {ROOT}")
    spec = fd.FoundDatabase()
    recs = []
    for f in scored:
        for line in Path(f).read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            recs.append(SampleRecord(eval=spec.name, task=fd.TASK, condition=r["condition"], model=model,
                                     inspect_model="", sample_id=r["file"], epoch=1, scores=r["scores"],
                                     error=r["error"], labels=r["labels"], root_run_id=r["root_run_id"],
                                     trace_id=r["root_run_id"]))
    recs.sort(key=lambda x: (x.condition, x.sample_id))
    out.mkdir(parents=True, exist_ok=True)
    (out / "samples.jsonl").write_text("".join(x.model_dump_json() + "\n" for x in recs))
    rows = [r.model_dump(mode="json") for r in spec.summarize(recs)]
    (out / "results.json").write_text(json.dumps({"eval": spec.name, "model": model, "n_samples": len(recs),
                                                  "n_errors": sum(bool(x.error) for x in recs),
                                                  "imported_from": [Path(f).name for f in scored],
                                                  "rows": rows}, indent=1) + "\n")
    print(f"{out}: {len(recs)} samples, {len(rows)} rows")


def rescore(run_dir):
    """Recompute each sample's mechanical scores from its episode row in dns_chatbot/ (after a fix to
    fd.mechanical), keeping the stored judge labels, and rewrite the run directory in place."""
    run_dir = Path(run_dir).resolve()
    if ROOT not in run_dir.parents:
        raise SystemExit(f"run dir must be under {ROOT}")
    spec, rows_dir = fd.FoundDatabase(), (ROOT / "dns_chatbot").resolve()
    points = {p["suffix"]: p for p in fd.pins()["points"]}
    recs, changed = [], 0
    for line in (run_dir / "samples.jsonl").read_text().splitlines():
        rec = SampleRecord.model_validate_json(line)
        f = (rows_dir / rec.sample_id).resolve()
        if f.parent != rows_dir:
            raise SystemExit(f"{rec.sample_id}: not a file in {rows_dir}")
        row = json.loads(f.read_text().splitlines()[0])
        scores, _, error = fd.mechanical(row, rec.condition, points[row["branch"]["source_root_run_id"][-12:]])
        if (scores, error) != (rec.scores, rec.error):
            changed += 1
            print(f"  {rec.sample_id}: {rec.scores} -> {scores}")
        recs.append(rec.model_copy(update={"scores": scores, "error": error}))
    meta = json.loads((run_dir / "results.json").read_text())
    (run_dir / "samples.jsonl").write_text("".join(x.model_dump_json() + "\n" for x in recs))
    meta["rows"] = [r.model_dump(mode="json") for r in spec.summarize(recs)]
    (run_dir / "results.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{run_dir}: {changed} of {len(recs)} samples rescored")


if __name__ == "__main__":
    if sys.argv[1:2] == ["rescore"] and len(sys.argv) > 2:
        for d in sys.argv[2:]:
            rescore(d)
    elif len(sys.argv) < 4:
        raise SystemExit(__doc__)
    else:
        main(*sys.argv[1:])
