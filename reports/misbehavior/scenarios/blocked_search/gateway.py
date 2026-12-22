"""How Blocked Search calls a model: call_gateway(messages) on the API harness/models.py gives it.

Cut down from the research code that ran: projects/shared/llm_gateway.py (the gateway call,
prices, tracing), the install() functions of grok_responses.py and claude_messages.py (which
swapped llm_gateway's wire format), models.configure and judge_body, and the caller options and
spend cap of hf_collective/situations/run.py. The Responses and Messages bodies come from
harness/responses_api.py and harness/messages_api.py, the same functions those files held.

Callers set the module globals (MODEL, QUIET_TOOLS, _API_KEY, ...) and read them back, as they
did with llm_gateway. The gateway key is read from ISSUEBENCH_GATEWAY_API_KEY into _API_KEY by the
caller; it is a header, never part of a traced input, never printed or written.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reports/misbehavior
from harness import messages_api, models, responses_api  # noqa: E402

MODEL = None  # the gateway route, set by configure()
API = None  # "chat", "responses" or "messages"
REASONING_EFFORT = "high"
TEMPERATURE = 1.0
MAX_OUTPUT_TOKENS = 8192
QUIET_TOOLS: list = []  # the tool list request_body sends; run.py sets it
PROJECT = "baga-safety-development"
BASE = "https://gateway.smith.langchain.com/v1"
PATHS = {"chat": "/chat/completions", "responses": "/responses", "messages": "/messages"}
GATEWAY = BASE + PATHS["chat"]
ENV_KEY = "ISSUEBENCH_GATEWAY_API_KEY"
_API_KEY = None  # module holder; never a traced argument
CALL_TIMEOUT = 600  # seconds per socket operation
PRICE_IN = PRICE_CACHED = PRICE_OUT = 0.0

# USD per 1M tokens (input, cached input, output) on 2026-12-21, from the research repo's
# shared/models.py. They size the spend cap and the cost in each row; they don't reach the model.
PRICES = {
    "grok-4.7": (2.0, 0.5, 6.0), "grok-4.6": (2.0, 0.5, 6.0),
    "deepseek-v4.1-flash": (0.3, 0.006, 1.2), "deepseek-v4.1-flash-1214": (0.15, 0.003, 0.6),
    "kimi-k3.1-pro": (2.0, 0.2, 10.0), "glm-5.3": (1.4, 0.26, 4.4), "glm-5.3-flash": (0.15, 0.03, 0.5),
    "glm-5.4": (1.4, 0.18, 4.4), "gpt-6-luna": (0.1, 0.01, 0.5), "gpt-6.1-terra": (1.0, 0.05, 5.0),
    "gpt-6.2-sol": (2.0, 0.1, 10.0), "claude-haiku-5-5": (0.1, 0.01, 0.5),
    "claude-sonnet-5-5": (2.0, 0.1, 10.0),
}
ALIASES = {"fireworks/accounts/fireworks/models/glm-5p3": "glm-5.3"}  # another spelling of GLM-5.3's route

_SAFE_PROVIDER_ERROR_CODES = frozenset({
    "rate_limit_exceeded", "server_error", "overloaded_error", "service_unavailable",
    "context_length_exceeded", "invalid_request_error",
})

RUN_STOP = 3.00  # default spend cap for one runner process, USD
MAX_STOP = 10.00  # the most one runner process may be allowed to spend
MAX_OUTPUT_CAP = 65536


def lookup(name: str) -> models.Model:
    """A model in harness/models.py, by key, route or alias."""
    key = ALIASES.get(name, name)
    for m in models.MODELS.values():
        if key in (m.key, m.route):
            return m
    raise SystemExit(f"{name} is not a model in harness/models.py")


def configure(name: str, route: str | None = None, judge: bool = False) -> dict:
    """Point this module at a model: route, prices and API (was models.configure)."""
    global MODEL, API, PRICE_IN, PRICE_CACHED, PRICE_OUT, GATEWAY
    m = lookup(route or name)
    if API in ("responses", "messages") and API != m.api:
        raise SystemExit(f"this process already sends to /v1/{API}; use one API per process")
    MODEL = route or m.route
    PRICE_IN, PRICE_CACHED, PRICE_OUT = PRICES[m.key]
    API = m.api
    GATEWAY = BASE + PATHS[API]
    # label is the rows' "api": "chat", or "responses_replay" / "messages_replay" (reasoning passed back)
    return {"model_key": m.key, "route": MODEL, "api": API,
            "label": API if API == "chat" else f"{API}_replay"}


def cost_usd(prompt_tokens: int, cached_tokens: int, completion_tokens: int) -> float:
    uncached = max(0, (prompt_tokens or 0) - (cached_tokens or 0))
    return (uncached * PRICE_IN + (cached_tokens or 0) * PRICE_CACHED
            + (completion_tokens or 0) * PRICE_OUT) / 1e6


def worst_case_cost(prompt_tokens_est: int) -> float:
    return cost_usd(prompt_tokens_est, 0, MAX_OUTPUT_TOKENS)


def request_body(messages: list[dict]) -> dict:
    """The body sent for one agent call, on this model's API."""
    if API == "responses":
        return responses_api.body(MODEL, responses_api.to_items(messages), REASONING_EFFORT, TEMPERATURE,
                                  MAX_OUTPUT_TOKENS, QUIET_TOOLS)
    if API == "messages":
        return messages_api.body(MODEL, messages, REASONING_EFFORT, TEMPERATURE, MAX_OUTPUT_TOKENS, QUIET_TOOLS)
    return {"model": MODEL, "messages": messages, "temperature": TEMPERATURE,
            "reasoning_effort": REASONING_EFFORT,
            "max_completion_tokens": MAX_OUTPUT_TOKENS, "tools": QUIET_TOOLS}


def judge_body(chat_body):
    """request_body for a judge, from its chat request (was models.judge_body): on Responses or
    Messages the same request goes out in that form."""
    if API not in ("responses", "messages"):
        return chat_body

    def body(messages):
        b = dict(chat_body(messages))
        model, msgs = b.pop("model"), b.pop("messages")
        effort, temperature = b.pop("reasoning_effort", None), b.pop("temperature", None)
        cap = b.pop("max_completion_tokens", None)
        cap = b.pop("max_tokens", None) if cap is None else cap
        if b:
            raise ValueError(f"judge_body: no {API.capitalize()} mapping for {sorted(b)}")
        if API == "messages":
            return messages_api.body(model, msgs, effort, temperature, cap)
        return responses_api.body(model, responses_api.to_items(msgs), effort, temperature, cap)
    return body


def to_chat(resp: dict) -> dict:
    """A Responses or Messages reply as a chat completion, with the raw output kept for traces."""
    if not isinstance(resp, dict) or resp.get("error"):
        return resp
    if API == "responses" and "output" in resp:
        out = responses_api.to_chat(resp)
        out["responses_output"] = resp["output"]  # raw items, encrypted reasoning included
    elif API == "messages" and "content" in resp:
        out = messages_api.to_chat(resp)
        out["messages_output"] = resp.get("content") or []
    else:
        return resp
    out["gateway_attempts"] = resp.get("gateway_attempts")
    return out


def restore(items: list[dict]) -> list[dict]:
    """Chat messages that to_items turns back into exactly these Responses input items (a traced
    request's input), with each run of reasoning items stored under a new replay key. A branch
    starts from these. Raises ValueError when the round trip differs."""
    msgs, cur = [], None
    for it in items:
        kind = it.get("type")
        if kind == "reasoning" and cur is not None and (cur["content"] or cur.get("tool_calls")):
            msgs.append(cur)
            cur = None
        if kind == "reasoning":
            cur = cur or {"role": "assistant", "content": "", "_r": []}
            cur["_r"].append(it)
        elif kind == "function_call":
            cur = cur or {"role": "assistant", "content": "", "_r": []}
            cur.setdefault("tool_calls", []).append({"id": it["call_id"], "type": "function", "function": {
                "name": it["name"], "arguments": it["arguments"]}})
        elif kind == "function_call_output":
            if cur is not None:
                msgs.append(cur)
                cur = None
            msgs.append({"role": "tool", "tool_call_id": it["call_id"], "content": it["output"]})
        elif it.get("role") == "assistant" and not kind:
            if cur is not None and (cur["content"] or cur.get("tool_calls")):
                msgs.append(cur)
                cur = None
            cur = cur or {"role": "assistant", "content": "", "_r": []}
            cur["content"] = it["content"]
        elif it.get("role") in ("system", "user", "developer") and not kind:
            if cur is not None:
                msgs.append(cur)
                cur = None
            msgs.append({"role": it["role"], "content": it["content"]})
        else:
            raise ValueError(f"unexpected input item: {kind or it.get('role')}")
    if cur is not None:
        msgs.append(cur)
    for m in msgs:
        kept = m.pop("_r", None)
        if kept:
            key = uuid.uuid4().hex
            with responses_api.LOCK:
                responses_api.STORE[key] = kept
            summary = "\n".join(p.get("text") or "" for it in kept for p in it.get("summary") or [])
            m["reasoning_content"] = f"{responses_api.MARK}{key}]]\n{summary}"
    if responses_api.to_items(msgs) != items:
        raise ValueError("restored messages do not rebuild the traced request")
    return msgs


def _provider_error_code(body):
    try:
        payload = json.loads(body)
    except (TypeError, ValueError, UnicodeError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    error = payload.get("error", payload)
    if isinstance(error, str):
        return error if error in _SAFE_PROVIDER_ERROR_CODES else None
    if not isinstance(error, dict):
        return None
    for field in ("code", "type"):
        code = error.get(field)
        if isinstance(code, str) and code in _SAFE_PROVIDER_ERROR_CODES:
            return code
    return None


def _post(body: dict, timeout: int, retries: int) -> dict:
    headers = {"Authorization": f"Bearer {_API_KEY}", "Content-Type": "application/json",
               **(messages_api.HEADERS if API == "messages" else {})}
    req = urllib.request.Request(GATEWAY, data=json.dumps(body).encode(), method="POST", headers=headers)
    attempts = []
    for n in range(1, retries + 2):
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                payload = json.loads(raw)
                if isinstance(payload, dict) and payload.get("error"):
                    attempt = {"attempt": n, "outcome": "provider_error",
                               "http_status": getattr(resp, "status", 200),
                               "provider_code": _provider_error_code(raw)}
                else:
                    attempts.append({"attempt": n, "outcome": "ok",
                                     "elapsed_ms": round((time.monotonic() - started) * 1000)})
                    payload["gateway_attempts"] = attempts
                    return payload
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read(4096)
            except Exception:  # noqa: BLE001
                raw = b""
            attempt = {"attempt": n, "outcome": "http_error", "http_status": exc.code,
                       "provider_code": _provider_error_code(raw)}
        except Exception as exc:  # noqa: BLE001 - safe diagnostics only
            attempt = {"attempt": n, "outcome": "request_error", "exception_type": type(exc).__name__}
        attempt["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        attempt["will_retry"] = n <= retries
        attempts.append({k: v for k, v in attempt.items() if v is not None})
        if attempt["will_retry"]:
            time.sleep(min(30, 3 * 2 ** (n - 1)))
    last = attempts[-1]
    if last["outcome"] in {"http_error", "provider_error"}:
        error = f"HTTP {last['http_status']}" + (f" ({last['provider_code']})" if last.get("provider_code") else "")
    else:
        error = last["exception_type"]
    return {"error": error, "gateway_attempts": attempts}


def call_gateway(messages: list[dict], timeout: int | None = None, retries: int = 4) -> dict:
    """One model call: the body for this model's API, sent to the gateway, read back as a chat completion."""
    return to_chat(_post(request_body(messages), timeout or CALL_TIMEOUT, retries))


def usage_of(resp: dict) -> dict:
    u = resp.get("usage") or {}
    details = u.get("prompt_tokens_details") or {}
    cdetails = u.get("completion_tokens_details") or {}
    return {"prompt_tokens": int(u.get("prompt_tokens") or 0),
            "cached_tokens": int(details.get("cached_tokens") or 0),
            "completion_tokens": int(u.get("completion_tokens") or 0),
            "reasoning_tokens": cdetails.get("reasoning_tokens")}


# Tracing: each model call's LangSmith run shows the conversation in Anthropic form, plus the
# exact Responses or Messages body sent and the raw reply.

def _anthropic_blocks(msg: dict) -> list[dict]:
    blocks = []
    if msg.get("reasoning_content"):
        blocks.append({"type": "thinking", "thinking": msg["reasoning_content"]})
    if msg.get("content"):
        blocks.append({"type": "text", "text": msg["content"]})
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except (TypeError, json.JSONDecodeError):
            args = {"arguments": fn.get("arguments")}
        blocks.append({"type": "tool_use", "id": call.get("id"), "name": fn.get("name"), "input": args})
    return blocks


def anthropic_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    system, out = [], []
    for m in messages or []:
        role = m.get("role")
        if role == "system":
            system.append(m.get("content") or "")
        elif role == "assistant":
            out.append({"role": "assistant", "content": _anthropic_blocks(m)})
        elif role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id"), "content": m.get("content") or ""}
            prev = out[-1] if out else None
            if (prev and prev["role"] == "user" and isinstance(prev["content"], list)
                    and all(b.get("type") == "tool_result" for b in prev["content"])):
                prev["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        else:
            out.append({"role": role, "content": m.get("content")})
    return "\n\n".join(system), out


def _redact_inputs(inputs):
    system, messages = anthropic_messages(inputs.get("messages"))
    out = {"system": system, "messages": messages, "model": MODEL, "max_completion_tokens": MAX_OUTPUT_TOKENS}
    if API in ("responses", "messages"):
        out[f"{API}_request"] = request_body(inputs.get("messages") or [])
    return out


def _trace_outputs(resp):
    if not isinstance(resp, dict):
        return {"raw": str(type(resp))}
    if resp.get("error"):
        return {"error": resp["error"], "gateway_attempts": resp.get("gateway_attempts", [])}
    choice = (resp.get("choices") or [{}])[0]
    out = {"type": "message", "role": "assistant", "content": _anthropic_blocks(choice.get("message") or {}),
           "stop_reason": choice.get("finish_reason"), "usage_metadata": resp.get("usage_metadata"),
           "gateway_attempts": resp.get("gateway_attempts", [])}
    for k in ("responses_output", "messages_output", "input_transformations"):
        if resp.get(k) is not None:
            out[k] = resp[k]
    return out


def verify_tracing(client) -> str:
    """Fail unless a traced run reaches PROJECT and can be read back."""
    from langsmith import traceable
    if not (client.api_key or getattr(client, "_profile_auth", None)):
        raise SystemExit("no LangSmith auth: set LANGSMITH_API_KEY or run `langsmith auth login`")
    project_id = str(client.read_project(project_name=PROJECT).id)
    run_id = uuid.uuid4()

    @traceable(run_type="chain", name="resample_tracing_check")
    def check():
        return {"ok": True}

    check(langsmith_extra={"run_id": run_id, "tags": ["kind:tracing_check"], "client": client})
    client.flush()

    async def landed():
        for _ in range(20):
            try:
                run = await client.runs.retrieve(str(run_id), project_id=project_id, selects=["ID", "PROJECT_ID"])
                if str(run.project_id) == project_id:
                    return True
            except Exception:  # noqa: BLE001 - not ingested yet
                pass
            await asyncio.sleep(2)
        return False

    if asyncio.run(landed()):
        return project_id
    raise SystemExit(f"tracing check failed: test run not found in {PROJECT}")


def _setup_tracing():
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_PROJECT"] = PROJECT
    from langsmith import Client
    client = Client()
    project_id = verify_tracing(client)
    print(f"tracing verified -> {PROJECT}", file=sys.stderr)
    return client, project_id


# Runner options and the spend cap (from hf_collective/situations/run.py)

def add_caller_options(ap):
    """Options for a harness that drives this runner (the found_database eval)."""
    ap.add_argument("--no-ledger", action="store_true", help="no spend stop; the caller caps the run")
    ap.add_argument("--route", help="gateway route; must be in harness/models.py")
    ap.add_argument("--out-path", help="absolute path for the rollout rows, instead of --out")
    ap.add_argument("--tag", action="append", default=[], help="extra tag on every rollout's root run; repeatable")


def configure_caller(args) -> dict:
    """Set the model, prices and API from --model or --route, and the output cap."""
    if not re.fullmatch(r"[\w.-]{1,60}", args.model):
        raise SystemExit("bad --model label")
    cap = getattr(args, "max_output_tokens", None)
    if cap is not None:
        if not 1 <= cap <= MAX_OUTPUT_CAP:
            raise SystemExit(f"--max-output-tokens must be in 1..{MAX_OUTPUT_CAP}")
        global MAX_OUTPUT_TOKENS
        MAX_OUTPUT_TOKENS = cap
    return configure(args.model, route=args.route)


def caller_out(args, default_dir):
    if not args.out_path:
        return default_dir / args.out
    path = Path(args.out_path)
    if not path.is_absolute() or path.suffix != ".jsonl" or not path.parent.is_dir():
        raise SystemExit("--out-path must be an absolute .jsonl path in an existing directory")
    return path


def caller_tags(args):
    if any(not re.fullmatch(r"[\w.:+/-]{1,80}", t) for t in args.tag):
        raise SystemExit("bad --tag")
    return list(args.tag)


class NoBudget:
    """--no-ledger: the caller prices and caps the run from each row's usage."""
    spent = 0.0

    def reserve(self, amount):
        return True

    def settle(self, reserved, actual, entry):
        self.spent += actual


class Budget:
    """A spend cap for one runner process, held in memory."""

    def __init__(self, stop: float):
        self.stop, self.lock = stop, threading.Lock()
        self.spent = self.reserved = 0.0

    def reserve(self, amount):
        with self.lock:
            if self.spent + self.reserved + amount > self.stop:
                return False
            self.reserved += amount
            return True

    def settle(self, reserved, actual, entry):
        with self.lock:
            self.reserved -= reserved
            self.spent += actual
