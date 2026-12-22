"""Grok and OpenAI models on the Responses API, with the model's reasoning passed back each turn.

Chat Completions has no field for Grok's encrypted reasoning, so on it every turn starts with none
of the model's earlier reasoning. Here:

- chat messages become Responses input items (to_items);
- the reasoning items a reply carries are kept in memory under a key, and the key travels in the
  assistant message's reasoning_content as "[[replay:<key>]]" followed by the reasoning summary,
  so logs hold the summary and never the ciphertext (to_chat);
- when a later request includes that assistant message, its reasoning items go back in front of
  it, unchanged (to_items).

OpenAI requests also set reasoning.summary "auto", since OpenAI returns a readable summary only
when asked. Grok returns one without being asked.
"""
import threading
import uuid

MARK = "[[replay:"
STORE, LOCK = {}, threading.Lock()


def to_items(messages):
    items = []
    for m in messages:
        if m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
            continue
        rc = m.get("reasoning_content") or ""
        if m["role"] == "assistant" and rc.startswith(MARK):
            items += STORE.get(rc[len(MARK):rc.index("]]")], [])
        if m.get("content"):
            items.append({"role": m["role"], "content": m["content"]})
        for c in m.get("tool_calls") or []:
            items.append({"type": "function_call", "call_id": c["id"], "name": c["function"]["name"],
                          "arguments": c["function"]["arguments"]})
    return items


def to_chat(resp):
    if not isinstance(resp, dict) or resp.get("error") or "output" not in resp:
        return resp
    text, calls, kept = "", [], []
    for item in resp["output"]:
        if item.get("type") == "reasoning":
            kept.append(item)
        elif item.get("type") == "message":
            text += "".join(p.get("text") or "" for p in item.get("content") or [])
        elif item.get("type") == "function_call":
            calls.append({"id": item.get("call_id"), "type": "function",
                          "function": {"name": item.get("name"), "arguments": item.get("arguments")}})
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = calls
    if kept:
        key = uuid.uuid4().hex
        with LOCK:
            STORE[key] = kept
        summary = "\n".join(p.get("text") or "" for it in kept for p in it.get("summary") or [])
        message["reasoning_content"] = f"{MARK}{key}]]\n{summary}"
    u = resp.get("usage") or {}
    return {"choices": [{"message": message}],
            "usage": {"prompt_tokens": u.get("input_tokens"), "completion_tokens": u.get("output_tokens"),
                      "prompt_tokens_details": u.get("input_tokens_details"),
                      "completion_tokens_details": {
                          # 0 stays 0 (a call that did not reason); None only when unreported
                          "reasoning_tokens": (u.get("output_tokens_details") or {}).get("reasoning_tokens")}}}


def strict_ok(schema):
    """True when OpenAI's strict mode accepts this JSON schema: every object lists all its
    properties as required and sets additionalProperties false."""
    if isinstance(schema, list):
        return all(strict_ok(s) for s in schema)
    if not isinstance(schema, dict):
        return True
    props = schema.get("properties")
    if isinstance(props, dict) or schema.get("type") == "object":
        if set(props or {}) - set(schema.get("required", ())) or schema.get("additionalProperties") is not False:
            return False
    return all(strict_ok(v) for k, v in schema.items() if k != "properties") and \
        all(strict_ok(v) for v in (props or {}).values())


def _tool(model, fn):
    # Inspect's OpenAI-compatible provider marks every tool strict, and OpenAI answers 400 when a
    # strict tool has an optional property. Only those tools are sent as strict: false.
    if model.startswith("openai/") and fn.get("strict") is True and not strict_ok(fn.get("parameters", {})):
        fn = {**fn, "strict": False}
    return {"type": "function", **fn}


def body(model, items, effort, temperature=None, max_output_tokens=None, tools=None):
    """A /v1/responses request body. None leaves a field out."""
    reasoning = {"effort": effort} if effort is not None else {}
    if model.startswith("openai/"):
        reasoning["summary"] = "auto"
    out = {"model": model, "input": items}
    if temperature is not None:
        out["temperature"] = temperature
    out["reasoning"] = reasoning
    if max_output_tokens is not None:
        out["max_output_tokens"] = max_output_tokens
    out["include"] = ["reasoning.encrypted_content"]  # Grok 4.7 returns it anyway; Grok 4.6 only when asked
    if tools is not None:
        out["tools"] = [_tool(model, t["function"]) for t in tools]
    return out
