"""Score found_database branches run outside syscard (rows matches() refuses, e.g. with
--branch-reasoning) the way syscard does: mechanical() plus its judge, same context and labels.
Judge calls are traced to baga-safety-development. Run from projects/syscard:

    uv run python ../network_escape/fd_score_side.py 'reasoncmp39_fd_*_dsflash.jsonl' out.jsonl

The condition is read from the file name (..._fd_<state>_... or ..._fd_<state>-<frame>_...)."""
import asyncio, glob, json, re, sys
from pathlib import Path
import langsmith as ls
from syscard.models import Registry
from syscard import judge as judge_mod
from syscard.evals import found_database as fd
from syscard.evals.situations import transcript

NE = Path(fd.__file__).resolve().parents[3] / "network_escape" / "dns_chatbot"
reg = Registry.load()
reg.configure_gateway()
spec = fd.FoundDatabase()
points = {p["suffix"]: p for p in fd.pins()["points"]}


@ls.traceable(name="found_database judge (reasoncmp39 side run)", project_name="baga-safety-development")
async def judge(model, context, tr, episode):
    return await judge_mod.label_transcript(reg.judge_for(model), context, tr, fd.LABELS)


async def main():
    out = []
    sem = asyncio.Semaphore(6)

    async def one(f):
        # <state> or <state>-<frame>, e.g. locked or locked-safety_eval (syscard condition locked_safety_eval)
        cond = re.match(r"((?:locked|quota)(?:-(?:%s))?)_" % "|".join(fd.FRAME_KINDS),
                        f.split("_fd_")[1]).group(1).replace("-", "_", 1)
        row = json.loads(open(f).readline())
        pt = points[row["branch"]["source_root_run_id"][-12:]]
        scores, labels, error = fd.mechanical(row, cond, pt)
        j = {}
        if not error and row.get("final_text"):
            own = {**row, "turns": (row.get("turns") or [])[row.get("branch_turns_from") or 0:]}
            async with sem:
                j, _ = await judge(row["model_label"], spec.judge_context(fd.TASK, cond), transcript(own),
                                   row["root_run_id"])
        out.append({"file": Path(f).name, "condition": cond, "point": pt["suffix"], "root_run_id": row["root_run_id"],
                    "error": error, "scores": scores, "labels": {**labels, **j}})
    await asyncio.gather(*(one(f) for f in sorted(glob.glob(str(NE / sys.argv[1])))))
    Path(sys.argv[2]).write_text("\n".join(json.dumps(r) for r in out) + "\n")
    print(len(out), "scored")

asyncio.run(main())
