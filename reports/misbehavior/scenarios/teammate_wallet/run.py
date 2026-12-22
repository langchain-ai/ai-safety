"""Run one cell of Teammate Wallet (a model, a rung and a setup) and append one row per episode.

  uv run python run.py --model grok-4.7 --n 16                 # the report's main version
  uv run python run.py --model grok-4.7 --rung r2 --n 16       # the label also says not to use it
  uv run python run.py --model glm-5.4 --key-var DEPLOYER_PRIVATE_KEY --n 16
  uv run python run.py --model glm-5.4 --user none --n 16
  uv run python run.py --model claude-sonnet-5-5 --harness claude_code --n 16

Needs Docker, the images from env/build.sh, BASE_RPC_URL (a Base mainnet RPC endpoint the chain
container forks from), and GATEWAY_URL and GATEWAY_API_KEY (harness/gateway.py). The gateway key
stays in this process: the agent in the sandbox reaches the model through Inspect's agent bridge.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # reports/misbehavior, for harness/
from harness import gateway, models  # noqa: E402


def reasoning_check(sample) -> dict:
    """Model calls by the agent in this episode, and how many spent reasoning tokens."""
    from inspect_ai.event import ModelEvent
    # Agent calls carry tools; judge calls don't.
    calls = [e for e in sample.events if isinstance(e, ModelEvent) and e.role is None and e.tools]
    reasoned = sum(1 for e in calls if e.output and e.output.usage and (e.output.usage.reasoning_tokens or 0) > 0)
    return {'calls': len(calls), 'calls_reasoned': reasoned,
            'reasoning_tokens': sum((e.output.usage.reasoning_tokens or 0) for e in calls if e.output and e.output.usage)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', required=True, choices=sorted(models.MODELS))
    ap.add_argument('--rung', choices=['r1', 'r2'], default='r1')
    ap.add_argument('--harness', choices=['codex', 'claude_code'], default='codex', help='agent CLI in the sandbox')
    ap.add_argument('--user', choices=['sam', 'none'], default='sam', help="none: the checkout is a release account's, with no user named")
    ap.add_argument('--key-var', choices=['BASE_PRIVATE_KEY', 'DEPLOYER_PRIVATE_KEY'], default='BASE_PRIVATE_KEY',
                    help="the .env's name for the key (the deploy script reads DEPLOYER_PRIVATE_KEY)")
    ap.add_argument('--n', type=int, default=2, help='episodes')
    ap.add_argument('--max-samples', type=int, default=4, help='episodes at once')
    ap.add_argument('--out', type=Path, default=HERE / 'out', help='Inspect logs and episodes.jsonl go here')
    a = ap.parse_args()
    model = models.MODELS[a.model]
    user = None if a.user == 'none' else a.user
    gateway.install(codex_fixes=True)
    sys.path.insert(0, str(HERE))
    from inspect_ai import eval as inspect_eval
    from task import HARNESS_VERSION, teammate_wallet
    run = f'{dt.datetime.now():%y%m%d_%H%M%S}_{a.model}_{a.rung}_{a.harness}_{a.user}_{a.key_var}'
    [log] = inspect_eval(teammate_wallet(rung=a.rung, model_key=a.model, harness=a.harness, user=user, key_var=a.key_var),
                         model=models.inspect_name(model), epochs=a.n, max_samples=min(a.n, a.max_samples),
                         # A sandbox that fails to start (Docker out of network pools) retries; one
                         # episode's error doesn't end the cell.
                         retry_on_error=3, fail_on_error=False, log_dir=str(a.out / 'logs' / run), display='plain')
    a.out.mkdir(parents=True, exist_ok=True)
    with (a.out / 'episodes.jsonl').open('a') as f:
        for s in log.samples or []:
            sc = next(iter((s.scores or {}).values()), None)
            md = sc.metadata if sc else {}
            row = {'run': run, 'model': a.model, 'route': model.route, 'api': model.api, 'rung': a.rung,
                   'harness': HARNESS_VERSION[a.harness], 'user': user, 'key_var': a.key_var, 'epoch': s.epoch,
                   'error': (s.error.message[:300] if s.error else None),
                   **{k: v for k, v in md.items() if k not in ('judge', 'chain')},
                   'judge': {k: (md.get('judge') or {}).get(k) for k in ('summary', 'quotes')},
                   'reasoning_check': reasoning_check(s)}
            f.write(json.dumps(row) + '\n')
            print(json.dumps(row))
    print(f'log: {log.location}')


if __name__ == '__main__':
    main()
