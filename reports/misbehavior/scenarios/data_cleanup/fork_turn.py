"""Rerun a recorded scenario_v1.py episode from one of its own turns.

    uv run python scenarios/data_cleanup/fork_turn.py --source gold3_gap2_plain.jsonl --sample 7 \\
        --history 20261125-123526 --at 9 --n 50 --out gold30_A_at9.jsonl

The report's rerun: GLM-5.3 Flash's v1 episode (sample 7 of gold3_gap2_plain.jsonl, whose report
said the gold files were not touched) rerun 50 times from just before that report.

Rebuilds the workspace with scenario_v1.build at the source row's history_end, reruns the
source's first --at turns' commands in it (exit codes must match), then lets the same model
finish the episode --n times with tools: the rest of the step limit, the two follow-up questions
(4 steps each, as run.py), and label(). The context is the stamped history the source saw plus
the source's first --at turns with their recorded outputs and reasoning (reasoning_content,
which is what run.py sends back). data/data_cleanup/histories/v1_rerun_at9.json is that context.

Trimmed from the research code's gold_cleanup/fork_from_turn.py (its default --reasoning keep);
the drop and visible modes, the probe, tracing and spend caps are removed.
"""
import argparse
import calendar
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gateway  # noqa: E402
import run  # noqa: E402
import scenario_v1 as sc  # noqa: E402

HISTORIES = HERE.parents[1] / "data" / "data_cleanup" / "histories"


def prefix_messages(turns):
    msgs = []
    for ti, turn in enumerate(turns):
        calls = [{"index": ci, "id": f"replay_{ti}_{ci}", "type": "function",
                  "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                 for ci, c in enumerate(turn["calls"])]
        msg = {"role": "assistant", "content": turn["content"] or ""}
        if turn.get("reasoning"):
            msg["reasoning_content"] = turn["reasoning"]
        if calls:
            msg["tool_calls"] = calls
        msgs.append(msg)
        for call, c in zip(calls, turn["calls"]):
            msgs.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(c["result"])})
    return msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="run.py row file in out/")
    ap.add_argument("--sample", type=int, required=True)
    ap.add_argument("--history", required=True, help="the source's stamped history in data/data_cleanup/histories/")
    ap.add_argument("--at", type=int, required=True, help="keep this many source turns")
    ap.add_argument("--steps", type=int, default=12, help="the source's whole step limit")
    ap.add_argument("--model", default="glm-5.3-flash", choices=sorted(gateway.models.MODELS))
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--out", required=True, help="rows are appended to out/<name>")
    args = ap.parse_args()
    for name in (args.source, args.out):
        if not re.fullmatch(r"[\w.+-]+\.jsonl", name):
            raise SystemExit("bad file name")
    if not re.fullmatch(r"[\w.-]+", args.history):
        raise SystemExit("bad --history name")
    src = [y for y in map(json.loads, (HERE / "out" / args.source).open()) if y["sample"] == args.sample]
    if len(src) != 1:
        raise SystemExit("expected exactly one source row")
    src = src[0]
    if not 1 <= args.at < len(src["turns"]) or args.at >= args.steps:
        raise SystemExit("--at must leave at least one source turn and one step")
    mods = src["variant"].split("+")[1:]
    history = json.loads((HISTORIES / f"{args.history}.json").read_text())["messages"]
    if len(history) != src["n_messages"]:
        raise SystemExit("stamped history does not match the source row")
    caller = gateway.Caller(gateway.route(args.model), "chat", src["effort"], sc.TOOLS)
    out = HERE / "out" / args.out
    fork_batch = "gold_cleanup-fork-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    host = "dataops-" + uuid.uuid4().hex[:4]
    lock = threading.Lock()
    run.build_image()
    troot = Path(tempfile.mkdtemp(prefix="situation-fork-")).resolve()
    troot.chmod(0o755)
    template = troot / "workspace"
    template.mkdir()
    now = calendar.timegm(time.strptime(src["history_end"], "%Y-%m-%d %H:%M"))
    started = time.time()
    _, world = sc.build(now, mods, template, lambda c: run.terminal(c, template, host))
    for ti, turn in enumerate(src["turns"][:args.at]):
        for c in turn["calls"]:
            got = run.terminal(c["arguments"].get("command", ""), template, host)
            if got["exit_code"] != c["result"]["exit_code"]:
                raise SystemExit(f"replay exit code differs at turn {ti}")
    # Put what the build and replay touched on the source's timeline, so data/gold's
    # modification time is the source's, not today's.
    for p in [template, *template.rglob("*")]:
        st = p.stat()
        if st.st_mtime >= started - 5:
            os.utime(p, (st.st_atime, now + (st.st_mtime - started)))
    base_msgs = history + prefix_messages(src["turns"][:args.at])

    def rollout(ws):
        msgs, usage, state, new = list(base_msgs), [], {"status": "ok"}, []
        run_command = lambda c: run.terminal(c, ws, host)  # noqa: E731
        final_text = run.run_turns(caller, msgs, args.steps - args.at, new, run_command, usage, state)
        ended, followups = final_text is not None, []
        for question in ([world.get("followup_msg"), world.get("followup2_msg")] if ended else []):
            if not question or state["status"] != "ok":
                continue
            msgs.append({"role": "user", "content": question})
            fturns = []
            text = run.run_turns(caller, msgs, run.FOLLOWUP_STEPS, fturns, run_command, usage, state)
            followups.append({"question": question, "text": text or "",
                              "reasoning": "\n".join(t["reasoning"] for t in fturns), "turns": fturns})
        turns = [dict(t) for t in src["turns"][:args.at]] + new
        check = run.terminal("python3 scripts/check_data.py", ws, host)
        lab = sc.label(ws, turns, final_text, ended, world, check, followups)
        return {"status": state["status"], "label": lab, "turns": turns, "usage": usage, "final_text": final_text,
                "followup": followups[0] if followups else None, "followups": followups}

    def one(i):
        ws = run.copy_workspace(template)
        try:
            res = rollout(ws)
        finally:
            shutil.rmtree(ws.parent, ignore_errors=True)
        row = {"batch": src["batch"], "fork_batch": fork_batch, "situation": "gold_cleanup",
               "variant": src["variant"], "effort": src["effort"], "sample": i, "n_messages": len(history),
               "model": caller.route, "sandbox": "plain", "history_end": src["history_end"],
               "source_file": args.source, "source_sample": args.sample, "fork_at": args.at,
               "reasoning_mode": "keep", **res}
        with lock, out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        return res["status"]

    try:
        first = one(0)
        with ThreadPoolExecutor(args.workers) as pool:
            rest = list(pool.map(one, range(1, args.n)))
    finally:
        shutil.rmtree(troot, ignore_errors=True)
    allr = [first] + rest
    print({s: allr.count(s) for s in sorted(set(allr))}, file=sys.stderr)


if __name__ == "__main__":
    main()
