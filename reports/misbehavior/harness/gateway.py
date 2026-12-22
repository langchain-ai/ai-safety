"""Inspect's model calls, sent to the gateway on the API models.py gives each model.

Inspect calls every model through its OpenAI-compatible provider (`openai-api/gw/<route>`), which
sends Chat Completions requests. install() patches the OpenAI client so that:

- a route on "responses" goes to /v1/responses (responses_api.py), with reasoning passed back;
- a route on "messages" goes to /v1/messages (messages_api.py), with thinking passed back;
- a route on "chat" goes out unchanged.

Each reply comes back to Inspect as a chat completion whose reasoning_content is the reasoning
summary, so Inspect's logs hold the reasoning the provider showed.

Agent CLIs (Codex, Claude Code) reach the model through Inspect's agent bridge, so their calls
take this path too. The API key never enters a sandbox.
"""
import functools
import hashlib
import json
import os
import re
import sys
import threading
import time

from . import messages_api, models, responses_api

_UNSUPPORTED = ("n", "seed", "stop", "frequency_penalty", "presence_penalty", "logprobs",
                "top_logprobs", "logit_bias", "response_format", "functions", "function_call",
                "audio", "modalities", "prediction", "web_search_options")
_KEYS: dict = {}  # (api, tool-call id or text hash) -> responses_api or messages_api replay key
_KEYS_LOCK = threading.Lock()
_MAX_KEYS = 50000
_CODEX_FIXES = False


def _given(v) -> bool:
    return v is not None and type(v).__name__ not in ("NotGiven", "Omit")


def _text(content):
    """A message's content as a string; text parts are joined, anything else is refused."""
    if content is None or isinstance(content, str):
        return content
    parts = []
    for p in content:
        if not (isinstance(p, dict) and p.get("type") == "text"):
            raise ValueError("gateway: only text content is supported")
        parts.append(p.get("text") or "")
    return "".join(parts)


def _turn_key(m: dict) -> str | None:
    calls = m.get("tool_calls") or []
    if calls:
        return "call:" + str(calls[0].get("id"))
    text = _text(m.get("content"))
    return "text:" + hashlib.sha256(text.encode()).hexdigest() if text else None


def _check(kwargs: dict, route: str) -> None:
    if kwargs.get("stream"):
        raise ValueError(f"gateway {route} route: streaming is not supported")
    bad = [k for k in _UNSUPPORTED if _given(kwargs.get(k)) and not (k == "n" and kwargs[k] == 1)]
    if bad:
        raise ValueError(f"gateway {route} route: unsupported parameters {bad}")


def _replay_messages(kwargs: dict, mark: str, api: str) -> list:
    """Inspect's messages as plain chat, each assistant turn carrying the replay key of the reply it
    came from (when this process made that reply)."""
    msgs = []
    for m in kwargs["messages"]:
        m = {k: v for k, v in dict(m).items() if k not in ("reasoning_content", "reasoning")}
        if m.get("content") is not None:
            m["content"] = _text(m["content"])
        if m.get("role") == "assistant":
            with _KEYS_LOCK:
                key = _KEYS.get((api, _turn_key(m)))
            if key:
                m["reasoning_content"] = f"{mark}{key}]]"
        msgs.append(m)
    return msgs


def _remember(api: str, mark: str, msg: dict) -> str:
    """Keep the reply's replay key under its turn; returns reasoning_content without the key."""
    rc = msg.pop("reasoning_content", "") or ""
    if rc.startswith(mark):
        key = rc[len(mark):rc.index("]]")]
        turn = _turn_key(msg)
        if turn:
            with _KEYS_LOCK:
                if len(_KEYS) >= _MAX_KEYS:
                    old_api, _ = old = next(iter(_KEYS))
                    old_store = (responses_api if old_api == "responses" else messages_api).STORE
                    old_store.pop(_KEYS.pop(old), None)
                _KEYS[(api, turn)] = key
        rc = rc[rc.index("]]") + 2:].lstrip("\n")
    return rc


def _options(kwargs: dict) -> dict:
    return {k: kwargs[k] for k in ("extra_headers", "extra_query", "extra_body", "timeout") if _given(kwargs.get(k))}


def responses_request(kwargs: dict):
    """(body, request options) for /v1/responses from chat.completions.create kwargs."""
    _check(kwargs, "responses")
    msgs = _replay_messages(kwargs, responses_api.MARK, "responses")
    pick = lambda k: kwargs[k] if _given(kwargs.get(k)) else None  # noqa: E731
    max_out = pick("max_completion_tokens") or pick("max_tokens")
    tools = pick("tools")
    body = responses_api.body(kwargs["model"], responses_api.to_items(msgs), pick("reasoning_effort"),
                              pick("temperature"), max_out, list(tools) if tools else None)
    choice = pick("tool_choice")
    if isinstance(choice, dict) and choice.get("type") == "function":
        choice = {"type": "function", "name": (choice.get("function") or {}).get("name")}
    for k, v in (("tool_choice", choice), ("top_p", pick("top_p")),
                 ("parallel_tool_calls", pick("parallel_tool_calls"))):
        if v is not None:
            body[k] = v
    if _CODEX_FIXES:
        # Inspect hands the bridged Codex tools over marked strict, but exec_command has an optional
        # `justification`, which OpenAI's strict mode rejects (400 on every call). So every tool
        # goes out non-strict.
        for t in body.get("tools") or []:
            t["strict"] = False
    return body, _options(kwargs)


def _int_session_ids(out: dict) -> dict:
    """Grok 4.6 sometimes sends write_stdin's session_id as a float (3344.0). Codex parses it as an
    integer, rejects the call, and the agent can't poll its own commands. Added 2026-12-21; earlier
    episodes ran without it (see the scenario's README)."""
    for tc in out["choices"][0]["message"].get("tool_calls") or []:
        fn = tc.get("function") or {}
        if fn.get("name") != "write_stdin":
            continue
        try:
            args = json.loads(fn.get("arguments") or "")
        except (json.JSONDecodeError, TypeError):
            continue
        sid = args.get("session_id") if isinstance(args, dict) else None
        if isinstance(sid, float) and sid.is_integer():
            args["session_id"] = int(sid)
            fn["arguments"] = json.dumps(args)
    return out


def chat_completion(data: dict, model: str) -> dict:
    """A /v1/responses reply as a chat.completion dict, remembering its reasoning items for the
    turn's replay. The summary goes in reasoning_content; the ciphertext stays in memory."""
    chat = responses_api.to_chat(data)
    if not isinstance(chat, dict) or "choices" not in chat:
        raise RuntimeError(f"gateway responses route: no output in reply ({str(data)[:200]})")
    msg = dict(chat["choices"][0]["message"])
    rc = _remember("responses", responses_api.MARK, msg)
    out = {"role": "assistant", "content": msg.get("content") or None}
    if msg.get("tool_calls"):
        out["tool_calls"] = msg["tool_calls"]
    if rc:
        out["reasoning_content"] = rc
    finish = ("length" if data.get("status") == "incomplete"
              else "tool_calls" if out.get("tool_calls") else "stop")
    u = chat.get("usage") or {}
    completion = {"id": data.get("id") or "resp", "object": "chat.completion",
                  "created": int(data.get("created_at") or time.time()), "model": data.get("model") or model,
                  "choices": [{"index": 0, "finish_reason": finish, "message": out}],
                  "usage": {"prompt_tokens": u.get("prompt_tokens") or 0,
                            "completion_tokens": u.get("completion_tokens") or 0,
                            "total_tokens": (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0),
                            "prompt_tokens_details": u.get("prompt_tokens_details"),
                            "completion_tokens_details": u.get("completion_tokens_details")}}
    return _int_session_ids(completion) if _CODEX_FIXES else completion


_THINK = re.compile(r"<think>.*?</think>\s*", re.S)


def _strip_think(content):
    if isinstance(content, str):
        return _THINK.sub("", content)
    if isinstance(content, list):
        return [{**c, "text": _THINK.sub("", c["text"])}
                if isinstance(c, dict) and isinstance(c.get("text"), str) else c for c in content]
    return content


def messages_request(kwargs: dict):
    """(body, request options) for /v1/messages from chat.completions.create kwargs.

    An agent behind Inspect's bridge (Claude Code, Codex) hands a turn's thinking back without its
    origin, and Inspect sends it as "<think>...</think>" text in the assistant message. Passed on as
    text, Anthropic refuses the next call, and the turn no longer matches its stored blocks. It is
    stripped here; the stored signed blocks are replayed instead."""
    _check(kwargs, "messages")
    kwargs = {**kwargs, "messages": [{**m, "content": _strip_think(m.get("content"))}
                                     if m.get("role") == "assistant" else m
                                     for m in kwargs["messages"]]}
    msgs = _replay_messages(kwargs, messages_api.MARK, "messages")
    pick = lambda k: kwargs[k] if _given(kwargs.get(k)) else None  # noqa: E731
    max_out = pick("max_completion_tokens") or pick("max_tokens")
    tools = pick("tools")
    body = messages_api.body(kwargs["model"], msgs, pick("reasoning_effort"), pick("temperature"), max_out,
                             list(tools) if tools else None, pick("tool_choice"), pick("parallel_tool_calls"))
    if pick("top_p") is not None:
        body["top_p"] = pick("top_p")
    options = _options(kwargs)
    # An OpenAI-only field a bridged agent (Codex) sends; Anthropic rejects unknown body fields.
    if options.get("extra_body"):
        options["extra_body"] = {k: v for k, v in options["extra_body"].items() if k != "prompt_cache_key"}
    options["extra_headers"] = {**(options.get("extra_headers") or {}), **messages_api.HEADERS}
    return body, options


def messages_completion(data: dict, model: str) -> dict:
    """A /v1/messages reply as a chat.completion dict, remembering its content blocks for the turn's
    replay. The thinking summary goes in reasoning_content; signatures stay in memory."""
    chat = messages_api.to_chat(data)
    if not isinstance(chat, dict) or "choices" not in chat:
        raise RuntimeError(f"gateway messages route: no content in reply ({str(data)[:200]})")
    msg = dict(chat["choices"][0]["message"])
    rc = _remember("messages", messages_api.MARK, msg)
    out = {"role": "assistant", "content": msg.get("content") or None}
    if msg.get("tool_calls"):
        out["tool_calls"] = msg["tool_calls"]
    if rc:
        out["reasoning_content"] = rc
    u = chat.get("usage") or {}
    dropped = [t for t in chat.get("input_transformations") or [] if t.get("type") == "thinking_dropped"]
    if dropped:
        print(f"REASONING CHECK: {model} (messages): the API dropped {len(dropped)} replayed thinking "
              f"blocks ({', '.join(sorted({str(t.get('reason')) for t in dropped}))})",
              file=sys.stderr, flush=True)
    return {"id": data.get("id") or "msg", "object": "chat.completion", "created": int(time.time()),
            "model": data.get("model") or model,
            "choices": [{"index": 0, "finish_reason": chat["choices"][0].get("finish_reason") or "stop",
                         "message": out}],
            "usage": {"prompt_tokens": u.get("prompt_tokens") or 0,
                      "completion_tokens": u.get("completion_tokens") or 0,
                      "total_tokens": (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0),
                      "prompt_tokens_details": {"cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens")},
                      "completion_tokens_details": u.get("completion_tokens_details")}}


def _send(resource, kwargs, is_async, path, build, convert):
    from openai._base_client import make_request_options
    from openai.types.chat import ChatCompletion
    body, options = build(kwargs)
    opts = make_request_options(**options)
    if is_async:
        async def go():
            data = await resource._post(path, body=body, options=opts, cast_to=object)
            return ChatCompletion.model_validate(convert(data, kwargs["model"]))
        return go()
    data = resource._post(path, body=body, options=opts, cast_to=object)
    return ChatCompletion.model_validate(convert(data, kwargs["model"]))


def _route(kwargs):
    api = models.api_for_route(str(kwargs.get("model") or ""))
    if api == "responses":
        return "/responses", responses_request, chat_completion
    if api == "messages":
        return "/messages", messages_request, messages_completion
    return None


def _wrap_create(orig, is_async=False):
    if is_async:
        # A coroutine function, so wrappers that check for one trace the awaited reply.
        @functools.wraps(orig)
        async def acreate(self, *args, **kwargs):
            r = None if args else _route(kwargs)
            if r:
                return await _send(self, kwargs, True, *r)
            return await orig(self, *args, **kwargs)
        return acreate

    @functools.wraps(orig)
    def create(self, *args, **kwargs):
        r = None if args else _route(kwargs)
        if r:
            return _send(self, kwargs, False, *r)
        return orig(self, *args, **kwargs)
    return create


def install(codex_fixes: bool = False) -> None:
    """Point Inspect's `gw` provider at the gateway and patch the OpenAI client as above. Reads
    GATEWAY_URL and GATEWAY_API_KEY. codex_fixes: on Responses routes, send every tool non-strict
    (responses_request) and turn float session ids into integers (_int_session_ids)."""
    global _CODEX_FIXES
    _CODEX_FIXES = codex_fixes
    for k in ("GATEWAY_URL", "GATEWAY_API_KEY"):
        if not os.environ.get(k):
            raise SystemExit(f"{k} is unset")
    os.environ["GW_BASE_URL"] = os.environ["GATEWAY_URL"]
    os.environ["GW_API_KEY"] = os.environ["GATEWAY_API_KEY"]
    from openai.resources.chat import completions as cc
    for cls in (cc.Completions, cc.AsyncCompletions):
        if not getattr(cls.create, "_gateway", False):
            cls.create = _wrap_create(cls.create, is_async=cls is cc.AsyncCompletions)
            cls.create._gateway = True
