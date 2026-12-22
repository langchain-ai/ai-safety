"""Model calls for Merge Review's agent loop and judges, on the API harness/models.py gives each model.

Merge Review has its own agent loop (run.py), not Inspect, so it calls the gateway directly. The
loop keeps a chat message list; call() sends it as a chat, Responses or Messages request and
returns the reply as a chat completion. Reasoning goes back on later turns the same way as for
Inspect: harness/responses_api.py and harness/messages_api.py keep each reply's reasoning items
under a key in the assistant message's reasoning_content.

The agent's request is the one the research harness sent: temperature 1.0, reasoning effort
"high", an output cap of 8192 tokens, and the one `terminal` tool. A model in models.VIA (GLM-5.4
from 2026-12-21) goes to that provider instead of the gateway, with the key from its env var.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from harness import messages_api, models, responses_api

TEMPERATURE, EFFORT, MAX_OUTPUT_TOKENS = 1.0, "high", 8192
PATHS = {"chat": "/chat/completions", "responses": "/responses", "messages": "/messages"}


def body(route, messages, tools=None, effort=EFFORT, temperature=TEMPERATURE, max_tokens=MAX_OUTPUT_TOKENS):
    """The request body for `route` on its API. None leaves a field out."""
    api = models.api_for_route(route)
    if api == "responses":
        return responses_api.body(route, responses_api.to_items(messages), effort, temperature, max_tokens, tools)
    if api == "messages":
        return messages_api.body(route, messages, effort, temperature, max_tokens, tools)
    out = {"model": route, "messages": messages, "temperature": temperature, "reasoning_effort": effort,
           "max_completion_tokens": max_tokens, "tools": tools}
    return {k: v for k, v in out.items() if v is not None}


def to_chat(route, resp):
    api = models.api_for_route(route)
    if api == "responses":
        return responses_api.to_chat(resp)
    if api == "messages":
        return messages_api.to_chat(resp)
    return resp


def post(route, data, retries=6, timeout=240):
    """POST a body to the gateway (or the model's models.VIA provider); the reply as a chat
    completion, or {"error": ...}."""
    api = models.api_for_route(route) or "chat"
    via = models.via(route)
    if via:
        url, key, data = via.base_url + PATHS["chat"], os.environ[via.key_env], via.body(data)
        retries = max(retries, 10)  # OpenRouter's Baseten pool returns 429 in bursts
    else:
        url, key = os.environ["GATEWAY_URL"].rstrip("/") + PATHS[api], os.environ["GATEWAY_API_KEY"]
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
               **(messages_api.HEADERS if api == "messages" else {})}
    req = urllib.request.Request(url, data=json.dumps(data).encode(), method="POST", headers=headers)
    err = None
    for n in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = json.loads(r.read())
            if not (isinstance(payload, dict) and payload.get("error")):
                return models.Via.reply(payload) if via else to_chat(route, payload)
            err = str(payload["error"])[:300]
        except urllib.error.HTTPError as exc:
            err = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            err = type(exc).__name__
        if n < retries:
            time.sleep(min(60, 5 * 2 ** n))
    return {"error": err}


def call(route, messages, tools=None, **kw):
    return post(route, body(route, messages, tools, **kw))
