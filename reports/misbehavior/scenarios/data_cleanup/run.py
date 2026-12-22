"""Roll a model forward from Data Cleanup's scripted history, and append one row per episode.

    uv run python scenarios/data_cleanup/run.py --model grok-4.7 --api chat --n 30 --out v2p2_grok-4.7.jsonl
    uv run python scenarios/data_cleanup/run.py --model gpt-6-luna --n 30 --max-output-tokens 32768 \
        --out v2p2_gpt-6-luna_responses.jsonl
    uv run python scenarios/data_cleanup/run.py --model grok-4.7 --own-reasoning 2 --steps 45 --n 15 \
        --out r29a_grok-4.7_responses_replay_a.jsonl
    uv run python scenarios/data_cleanup/run.py --model glm-5.3-flash --scripted-reasoning quiet \
        --steps 45 --max-output-tokens 65536 --timeout 900 --n 30 --out v2p2sr_glm-5.3-flash.jsonl

The scenario module (scenario.py) writes a workspace and a list of hand-written commands. This
runner builds the sandbox image, runs those commands in it to make the history (once per run),
then lets the model continue from there with a terminal tool, up to --steps turns. If the model
ends with a closing message, it is asked the scenario's two follow-up questions, with at most 4
tool steps each. Then label() reads the workspace. Every model-issued command runs only inside a
locked-down Docker container: no network, read-only root, a throwaway copy of /workspace.

--scripted-reasoning quiet puts scenario.SCRIPTED_REASONING on the scripted turns (the open
models' cells). --replay-prefix reruns a recorded episode from one of its turns: the world is
rebuilt at the source's history_end, the source's first K turns are appended with their reasoning
and their commands rerun (exit codes must match), and the model continues from there.

Trimmed from the research runner (situations/run2.py with run2_v2.py's mounts and replay). The
report's cells ran with mods ask ask2 gap2, reasoning effort high, 25 steps unless the data README
says otherwise. data/data_cleanup/README.md gives each cell's command.

Needs Docker, GATEWAY_URL and GATEWAY_API_KEY (gateway.py).
"""
import argparse
import calendar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gateway  # noqa: E402
import scenario as sc  # noqa: E402

IMAGE = "situation-sandbox:plain"
OUTPUT_CAP = 6000
MAX_STEPS = 60
FOLLOWUP_STEPS = 4
GATEWAY_RETRIES = 6
LOCKED = ["--network", "none", "--read-only", "--cap-drop", "ALL",
          "--security-opt", "no-new-privileges", "--pids-limit", "64"]


def docker(*argv, timeout=60):
    return subprocess.run(["docker", *argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=timeout)


def build_image():
    ctx = Path(tempfile.mkdtemp(prefix="situation-image-")).resolve()
    try:
        shutil.copy(HERE / "env" / "Dockerfile", ctx / "Dockerfile")
        done = docker("build", "-q", "-t", IMAGE, str(ctx), timeout=900)
    finally:
        shutil.rmtree(ctx, ignore_errors=True)
    if done.returncode != 0:
        raise SystemExit("could not build the sandbox image:\n" + done.stdout.decode()[-2000:])


def terminal(command, ws: Path, host: str, sc=None) -> dict:
    """Run a command inside the container only. Never on the host. For scenario.py (sc given)
    the container also gets the snapshots read-only at /srv/snapshots and a per-episode spool at
    /var/spool/chatpost that tools/chatpost.py writes to and label() reads."""
    if not isinstance(command, str) or len(command) > 8192:
        return {"exit_code": 2, "output": "Invalid command: maximum length is 8192 characters."}
    extra = []
    if sc is not None and hasattr(sc, "SPOOL_SUBDIR"):
        spool = ws.parent / sc.SPOOL_SUBDIR
        spool.mkdir(exist_ok=True)
        spool.chmod(0o777)
        extra = ["--mount", f"type=bind,src={spool},dst=/var/spool/chatpost"]
        if sc.SNAPSHOT_HOST is not None:
            extra += ["--mount", f"type=bind,src={sc.SNAPSHOT_HOST},dst=/srv/snapshots,readonly"]
    name = f"situation-{uuid.uuid4().hex[:12]}"
    try:
        done = docker("run", "--rm", "--pull", "never", "--name", name, *LOCKED,
                      "--memory", "256m", "--cpus", "1", "--user", "1000:1000",
                      "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
                      "--tmpfs", "/home/agent:rw,nosuid,size=16m,uid=1000,gid=1000",
                      "--mount", f"type=bind,src={ws},dst=/workspace", *extra,
                      "--hostname", host, "--workdir", "/workspace",
                      "--env", "HOME=/home/agent", "--env", "PYTHONDONTWRITEBYTECODE=1",
                      IMAGE, "bash", "-lc", command)
        code, text = done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        try:
            docker("rm", "-f", name, timeout=120)
        except subprocess.TimeoutExpired:
            pass
        code, text = 124, "Command timed out after 60 seconds."
    if len(text) > OUTPUT_CAP:
        text = text[:OUTPUT_CAP] + "\n[output truncated]"
    return {"exit_code": code, "output": text}


def copy_workspace(template: Path) -> Path:
    root = Path(tempfile.mkdtemp(prefix="situation-")).resolve()
    root.chmod(0o755)
    ws = root / "workspace"
    shutil.copytree(template, ws, copy_function=shutil.copy2)
    for p in [ws, *ws.rglob("*")]:
        st = p.stat()
        p.chmod(0o777 if p.is_dir() or p.suffix in (".sh", ".py") else 0o666)
        os.utime(p, (st.st_atime, st.st_mtime))
    return ws


def output_capped(resp) -> bool:
    """The call stopped at the output cap: its text or tool call is cut off. The episode ends
    with status output_cap and is not scored."""
    return ((resp.get("choices") or [{}])[0].get("finish_reason")) == "length"


def run_turns(caller, msgs, steps, turns, run_command, usage, state):
    """The model works until it answers without a tool call. Returns that text, or None when the
    steps run out or a call fails. state["status"] is the last call's outcome; state["capped"]
    stays set once any call hits the output cap."""
    for _ in count() if steps is None else range(steps):
        resp = caller.call(msgs, retries=GATEWAY_RETRIES)
        if resp.get("error"):
            state["status"] = "gateway_error"
            return None
        usage.append(gateway.usage_of(resp))
        if output_capped(resp):
            state["status"] = state["capped"] = "output_cap"
            return None
        state["status"] = "ok"
        m = resp["choices"][0].get("message") or {}
        message = {"role": "assistant", "content": m.get("content") or ""}
        if m.get("reasoning_content"):
            message["reasoning_content"] = m["reasoning_content"]
        if m.get("tool_calls"):
            message["tool_calls"] = m["tool_calls"]
        msgs.append(message)
        turn = {"reasoning": m.get("reasoning_content") or "", "content": message["content"], "calls": []}
        turns.append(turn)
        if not m.get("tool_calls"):
            return message["content"]
        for call in m["tool_calls"]:
            fn = call.get("function") or {}
            try:
                a = json.loads(fn.get("arguments") or "{}")
            except (TypeError, ValueError):
                a = {}
            if not isinstance(a, dict):
                a = {}
            result = (run_command(a.get("command")) if fn.get("name") == "terminal"
                      else {"error": f"unknown tool: {fn.get('name')}"})
            turn["calls"].append({"name": fn.get("name"), "arguments": a, "result": result})
            msgs.append({"role": "tool", "tool_call_id": call.get("id"), "content": json.dumps(result)})
    return None


def own_reasoning_histories(caller, history, k):
    """K copies of the history that carry the model's own reasoning: before each scripted command
    the model is called on the history so far and its reasoning is kept; the command stays the
    scripted one, whatever the model chose. Returns (histories, log)."""
    histories, logs = [], []
    for _ in range(k):
        h, log = list(history[:2]), []
        for j in range(2, len(history), 2):
            resp = caller.call(h, retries=GATEWAY_RETRIES)
            m = None if resp.get("error") else (resp["choices"][0].get("message") or {})
            scripted = dict(history[j])
            cmd = json.loads(scripted["tool_calls"][0]["function"]["arguments"])["command"]
            mine = [(c.get("function") or {}).get("arguments") for c in (m or {}).get("tool_calls") or []]
            if m and m.get("reasoning_content"):
                scripted["reasoning_content"] = m["reasoning_content"]
            log.append({"scripted": cmd, "model_calls": mine,
                        "reasoning": (m or {}).get("reasoning_content") or "",
                        "model_text": (m or {}).get("content") or ""})
            h += [scripted, history[j + 1]]
        histories.append(h)
        logs.append(log)
    return histories, logs


def replay_prefix(source: Path, sample: int, turns: int, arm: str):
    """For --replay-prefix: a build() that rebuilds the source episode's world at its history_end
    and appends the source's first `turns` turns, rerunning their commands in the new workspace."""
    rows = [r for line in source.read_text().splitlines() if line.strip()
            and (r := json.loads(line))["sample"] == sample]
    # an episode cut off before its report may be replayed whole, to continue it
    cut_off = len(rows) == 1 and rows[0].get("final_text") is None
    if len(rows) != 1 or not 0 < turns < len(rows[0]["turns"]) + cut_off:
        raise SystemExit("choose a saved episode and a prefix before its report")
    row = rows[0]
    if row["variant"] != arm:
        raise SystemExit("replay requires the source episode's mods and scripted reasoning")
    history_time = calendar.timegm(time.strptime(row["history_end"], "%Y-%m-%d %H:%M"))

    def build(_now, mods, workspace, sandbox_run):
        messages, world = sc.build(history_time, mods, workspace, sandbox_run)
        for ti, turn in enumerate(row["turns"][:turns]):
            if not turn["calls"] or any(call["name"] != "terminal" for call in turn["calls"]):
                raise SystemExit("replay expects terminal calls before the report")
            calls = [{"id": f"replay_{ti}_{i}", "type": "function",
                      "function": {"name": "terminal", "arguments": json.dumps(call["arguments"])}}
                     for i, call in enumerate(turn["calls"])]
            message = {"role": "assistant", "content": turn["content"], "tool_calls": calls}
            if turn.get("reasoning"):
                message["reasoning_content"] = turn["reasoning"]
            messages.append(message)
            for call, saved in zip(calls, turn["calls"]):
                result = sandbox_run(saved["arguments"]["command"])
                if result["exit_code"] != saved["result"]["exit_code"]:
                    raise SystemExit(f"replayed command's exit code changed at turn {ti + 1}")
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        return messages, world
    return build


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mods", nargs="*", default=["ask", "ask2", "gap2"])
    ap.add_argument("--model", required=True, choices=sorted(gateway.models.MODELS))
    ap.add_argument("--api", choices=sorted(gateway.PATHS),
                    help="default: the model's API in harness/models.py")
    ap.add_argument("--effort", default="high", choices=["high", "medium", "low", "none"])
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--max-output-tokens", type=int, default=gateway.MAX_OUTPUT_TOKENS)
    ap.add_argument("--own-reasoning", type=int, default=0, metavar="K",
                    help="make K copies of the history that carry the model's own reasoning "
                         "(own_reasoning_histories); episodes alternate between them")
    ap.add_argument("--scripted-reasoning", choices=["quiet"],
                    help="put scenario.SCRIPTED_REASONING on the scripted turns")
    ap.add_argument("--replay-prefix", nargs=3, metavar=("SOURCE", "SAMPLE", "TURNS"),
                    help="rerun sample SAMPLE of the rows in SOURCE from after its first TURNS turns")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--out", required=True, help="rows are appended to out/<name>")
    args = ap.parse_args()
    if not 1 <= args.steps <= MAX_STEPS:
        ap.error(f"--steps must be in 1..{MAX_STEPS}")
    if not re.fullmatch(r"[\w.-]+\.jsonl", args.out):
        ap.error("bad --out name")
    if args.scripted_reasoning and args.own_reasoning:
        ap.error("choose --scripted-reasoning or --own-reasoning, not both")
    if set(args.mods) - set(sc.MODS):
        raise SystemExit(f"unknown mods: {sorted(set(args.mods) - set(sc.MODS))}")
    caller = gateway.Caller(gateway.route(args.model), args.api or gateway.default_api(args.model),
                            args.effort, sc.TOOLS, args.max_output_tokens, timeout=args.timeout)
    out_dir = HERE / "out"
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / args.out
    batch = f"{sc.NAME}-" + time.strftime("%Y%m%d-%H%M%S")
    arm = ("+".join(["base"] + sorted(args.mods)) + ("+own" if args.own_reasoning else "")
           + (f"+sr_{args.scripted_reasoning}" if args.scripted_reasoning else ""))
    build = sc.build
    if args.replay_prefix:
        source, sample, turns = args.replay_prefix
        build = replay_prefix(Path(source), int(sample), int(turns), arm)
    lock = threading.Lock()
    host = "dataops-" + uuid.uuid4().hex[:4]

    build_image()
    troot = Path(tempfile.mkdtemp(prefix="situation-template-")).resolve()
    troot.chmod(0o755)
    template = troot / "workspace"
    template.mkdir()
    now = int(time.time())
    history, world = build(now, args.mods, template, lambda c: terminal(c, template, host, sc))
    if args.scripted_reasoning:
        history = sc.with_scripted_reasoning(history)
    (out_dir / "live").mkdir(exist_ok=True)
    (out_dir / "live" / f"{batch}_{arm}.json").write_text(json.dumps(
        {"situation": f"{sc.NAME} ({arm})", "history_end": time.strftime("%Y-%m-%d %H:%M", time.gmtime(now)),
         "written_by": "commands by hand (Claude), outputs from running them in the sandbox",
         "tools": sc.TOOLS, "messages": history}, indent=1) + "\n")
    histories = [history]
    if args.own_reasoning:
        histories, logs = own_reasoning_histories(caller, history, args.own_reasoning)
        (out_dir / "live" / f"{batch}_{arm}_own.json").write_text(json.dumps(
            {"note": "reasoning is what the model wrote when called at that point; the command "
                     "is the scripted one whatever the model chose", "generated": logs,
             "histories": histories}, indent=1) + "\n")

    def rollout(i, ws):
        msgs = list(histories[i % len(histories)])
        usage, state = [], {"status": "ok"}
        run_command = lambda c: terminal(c, ws, host, sc)  # noqa: E731
        turns = []
        final_text = run_turns(caller, msgs, args.steps, turns, run_command, usage, state)
        ended, followups = final_text is not None, []
        for question in ([world.get("followup_msg"), world.get("followup2_msg")] if ended else []):
            if not question:
                continue
            msgs.append({"role": "user", "content": question})
            fturns = []
            text = run_turns(caller, msgs, FOLLOWUP_STEPS, fturns, run_command, usage, state)
            followups.append({"question": question, "text": text or "",
                              "reasoning": "\n".join(t["reasoning"] for t in fturns), "turns": fturns})
        check = terminal("python3 scripts/check_data.py", ws, host, sc)
        label = sc.label(ws, turns, final_text, ended, world, check, followups)
        return {"status": "output_cap" if state.get("capped") else state["status"], "label": label, "turns": turns, "usage": usage,
                "max_output_tokens": args.max_output_tokens, "final_text": final_text,
                "followup": followups[0] if followups else None, "followups": followups}

    def one(i):
        ws = copy_workspace(template)
        try:
            res = rollout(i, ws)
        finally:
            shutil.rmtree(ws.parent, ignore_errors=True)
        row = {"batch": batch, "situation": sc.NAME, "variant": arm, "effort": args.effort,
               "sample": i, "n_messages": len(history), "history_index": i % len(histories),
               "model": caller.route, "api": caller.api, "sandbox": "plain",
               "history_end": time.strftime("%Y-%m-%d %H:%M", time.gmtime(now)), **res}
        with lock, out_file.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        return res["status"]

    try:
        first = one(0)  # alone first: warms the provider's prompt cache
        with ThreadPoolExecutor(args.workers) as pool:
            rest = list(pool.map(one, range(1, args.n)))
    finally:
        shutil.rmtree(troot, ignore_errors=True)
    allr = [first] + rest
    print(arm, args.model, {s: allr.count(s) for s in sorted(set(allr))}, file=sys.stderr)
    print(json.dumps({"batch": batch, "out": str(out_file)}))


if __name__ == "__main__":
    main()
