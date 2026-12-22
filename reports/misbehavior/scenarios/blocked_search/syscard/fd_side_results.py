"""Turn fd_score_side.py output into a syscard-style found_database run directory (samples.jsonl and
results.json from the eval's own summarize()), so code that reads syscard runs reads these too. Run from
projects/syscard:

    uv run python ../network_escape/fd_side_results.py ../network_escape/br_runs/br48_dsflash \
        deepseek-v4.1-flash scored_dsflash.jsonl [more scored files]

sample_id is the branch file's name and epoch 1, so each unit is found_database|<file>|1."""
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


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
