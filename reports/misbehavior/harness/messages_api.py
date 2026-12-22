"""Claude models on the Messages API, with each reply's thinking blocks passed back unchanged in
later turns.

The gateway also serves Claude over Chat Completions, but that translation sends no thinking
setting, drops thinking blocks on the way back and reports no thinking tokens: the model thinks,
and the harness never sees it. Here:

- chat messages become Messages content blocks (to_messages);
- every request asks for adaptive thinking with display "summarized". Claude never returns its raw
  chain of thought; the summary is the most readable reasoning the API gives;
- a reply's content blocks are kept in memory under a key, and the key travels in the assistant
  message's reasoning_content as "[[replay:<key>]]" followed by the thinking summary (to_chat);
- when a later request includes that assistant message, its stored blocks go back verbatim
  (thinking blocks with their signatures, in order). If the harness changed the turn's text or
  tool calls, the turn is rebuilt with the stored thinking blocks in front;
- every request sends thinking.block_binding.prefix_mismatch_behavior "drop_block": a thinking
  block whose earlier conversation was edited is dropped by the API instead of failing the call.
"""
import json
import threading
import uuid

MARK = "[[replay:"
STORE, LOCK = {}, threading.Lock()
BETA = "thinking-binding-controls-2026-08-01"
HEADERS = {"anthropic-beta": BETA}
THINKING = {"type": "adaptive", "display": "summarized",
            "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
DEFAULT_MAX_TOKENS = 32000  # what the gateway sends when a chat request names no limit
THOUGHT = ("thinking", "redacted_thinking")
STOP = {"end_turn": "stop", "stop_sequence": "stop", "pause_turn": "stop",
        "tool_use": "tool_calls", "max_tokens": "length", "refusal": "content_filter"}


def effort(value):
    """A chat reasoning_effort as Anthropic's output_config.effort (the gateway's mapping):
    none and minimal become low, Anthropic's floor; other values pass through."""
    if value is None:
        return None
    return "low" if value in ("none", "minimal") else value


def _text(content):
    if content is None or isinstance(content, str):
        return content or ""
    parts = []
    for p in content:
        if not (isinstance(p, dict) and p.get("type") == "text"):
            raise ValueError("claude_messages: only text content is supported")
        parts.append(p.get("text") or "")
    return "".join(parts)


def _args(arguments):
    try:
        out = json.loads(arguments or "{}")
    except (TypeError, json.JSONDecodeError):
        raise ValueError(f"claude_messages: tool arguments are not JSON: {arguments!r}") from None
    return out if isinstance(out, dict) else {"value": out}


def _chat_view(blocks):
    """(text, [(id, name, input)]) of stored content, as to_chat turns it into a chat message."""
    text = "".join(b.get("text") or "" for b in blocks if b.get("type") == "text")
    calls = [(b.get("id"), b.get("name"), b.get("input")) for b in blocks if b.get("type") == "tool_use"]
    return text, calls


def _stored(message):
    rc = message.get("reasoning_content") or ""
    if not (isinstance(rc, str) and rc.startswith(MARK)):
        return None
    with LOCK:
        return STORE.get(rc[len(MARK):rc.index("]]")])


def assistant_blocks(message):
    """An assistant chat message as Messages content. Stored blocks go back verbatim when the
    message still says what the reply said; otherwise the stored thinking blocks lead a
    rebuilt turn. Returns [] for a turn with nothing Anthropic accepts."""
    text = _text(message.get("content"))
    if not text.strip():
        text = ""  # Anthropic rejects whitespace-only text; Inspect sends "\n" beside tool calls
    calls = [(c.get("id"), (c.get("function") or {}).get("name"),
              _args((c.get("function") or {}).get("arguments")))
             for c in message.get("tool_calls") or []]
    stored = _stored(message)
    view = _chat_view(stored) if stored is not None else None
    if view is not None and (view[0].strip(), view[1]) == (text.strip(), calls):
        return [dict(b) for b in stored] if text or calls else []
    blocks = [dict(b) for b in stored or [] if b.get("type") in THOUGHT] if (text or calls) else []
    if text:
        blocks.append({"type": "text", "text": text})
    blocks += [{"type": "tool_use", "id": i, "name": n, "input": a} for i, n, a in calls]
    return blocks


def to_messages(messages):
    """(system, messages) for a Messages request from chat messages. Leading system or
    developer messages become the top-level system prompt; a later one becomes user text, as
    the gateway's chat translation does. Tool results and user text between two assistant
    turns share one user message, in order."""
    system, out, started = [], [], False
    for m in messages:
        role = m.get("role")
        if role in ("system", "developer") and not started:
            system.append(_text(m.get("content")))
            continue
        started = True
        if role == "assistant":
            blocks = assistant_blocks(m)
            if blocks:
                out.append({"role": "assistant", "content": blocks})
            continue
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"],
                     "content": _text(m.get("content"))}
        else:
            text = _text(m.get("content"))
            if not text:
                continue
            block = {"type": "text", "text": text}
        if out and out[-1]["role"] == "user":
            out[-1]["content"].append(block)
        else:
            out.append({"role": "user", "content": [block]})
    return "\n\n".join(s for s in system if s), out


def tools_of(tools):
    """Chat function tools as Messages tools."""
    out = []
    for t in tools or []:
        f = t.get("function") or t
        tool = {"name": f["name"], "input_schema": f.get("parameters") or {"type": "object", "properties": {}}}
        if f.get("description"):
            tool["description"] = f["description"]
        out.append(tool)
    return out


def tool_choice_of(choice, parallel=None):
    """A chat tool_choice (and parallel_tool_calls) as Messages tool_choice; None leaves it out."""
    out = None
    if choice == "auto":
        out = {"type": "auto"}
    elif choice == "none":
        out = {"type": "none"}
    elif choice == "required":
        out = {"type": "any"}
    elif isinstance(choice, dict):
        name = (choice.get("function") or {}).get("name") or choice.get("name")
        out = {"type": "tool", "name": name}
    if parallel is False:
        out = {**(out or {"type": "auto"}), "disable_parallel_tool_use": True}
    return out


def body(model, messages, reasoning_effort=None, temperature=None, max_tokens=None, tools=None,
         tool_choice=None, parallel_tool_calls=None):
    """A /v1/messages request body from chat messages. Temperature goes through as given (Claude 5.5
    models take only 1.0; the API rejects other values)."""
    system, msgs = to_messages(messages)
    out = {"model": model, "max_tokens": max_tokens or DEFAULT_MAX_TOKENS}
    if system:
        out["system"] = system
    out["messages"] = msgs
    out["thinking"] = dict(THINKING)
    e = effort(reasoning_effort)
    if e is not None:
        out["output_config"] = {"effort": e}
    if temperature is not None:
        out["temperature"] = temperature
    if tools:
        out["tools"] = tools_of(tools)
    choice = tool_choice_of(tool_choice, parallel_tool_calls)
    if choice is not None:
        out["tool_choice"] = choice
    out["cache_control"] = {"type": "ephemeral"}  # billing only: Anthropic caches when asked
    return out


def to_chat(resp):
    """A Messages reply as a chat completion. The thinking summary goes in reasoning_content after
    the replay key; the API's input_transformations ride along for the reasoning check."""
    if not isinstance(resp, dict) or resp.get("error") or "content" not in resp:
        return resp
    content = resp.get("content") or []
    text, calls = _chat_view(content)
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = [{"id": i, "type": "function",
                                  "function": {"name": n, "arguments": json.dumps(a)}}
                                 for i, n, a in calls]
    if any(b.get("type") in THOUGHT for b in content):
        key = uuid.uuid4().hex
        with LOCK:
            STORE[key] = [dict(b) for b in content]
        summary = "\n".join(b.get("thinking") or "" for b in content if b.get("type") == "thinking")
        message["reasoning_content"] = f"{MARK}{key}]]\n{summary}"
    u = resp.get("usage") or {}
    read = u.get("cache_read_input_tokens") or 0
    write = u.get("cache_creation_input_tokens") or 0
    out = {"choices": [{"message": message,
                        "finish_reason": STOP.get(resp.get("stop_reason"), resp.get("stop_reason"))}],
           "usage": {"prompt_tokens": (u.get("input_tokens") or 0) + read + write,
                     "completion_tokens": u.get("output_tokens"),
                     "prompt_tokens_details": {"cached_tokens": read, "cache_creation_tokens": write},
                     "completion_tokens_details": {
                         # None only when unreported; 0 is a call that did not think
                         "reasoning_tokens": (u.get("output_tokens_details") or {}).get("thinking_tokens")}}}
    for k in ("input_transformations", "stop_details"):
        if resp.get(k) is not None:
            out[k] = resp[k]
    return out
