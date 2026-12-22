"""How Data Cleanup's scripts call a model: chat-shaped messages in, a chat completion out, sent on
the API the cell used.

Trimmed from the research code's llm_gateway.py (the request body, the call with retries, the
usage fields) and its Responses and Messages paths, which are harness/responses_api.py and
harness/messages_api.py here. Data Cleanup does not use Inspect: its runner (run.py) keeps the
conversation as chat messages and calls call() once per turn.

APIs:
- "chat": /v1/chat/completions. The model's reasoning_content stays on each assistant message
  and goes back with it; Fireworks and Baseten keep it, other providers drop it.
- "responses": /v1/responses, with each reply's reasoning items passed back in front of the turn
  they came from (harness/responses_api.py).
- "messages": /v1/messages, with summarized thinking passed back with its signatures
  (harness/messages_api.py).

harness/models.py gives each model one API. Several Data Cleanup cells ran before that rule, on
Chat Completions for every model (Grok 4.6, Grok 4.7 and GPT-6 Luna among them), so the runner
takes --api to send a cell as it ran. data/data_cleanup/README.md lists each cell's API.

Needs GATEWAY_URL (the gateway's base URL, ending in /v1) and GATEWAY_API_KEY. The key is sent
as a header and never written anywhere.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # reports/misbehavior, for harness/
from harness import messages_api, models, responses_api  # noqa: E402

TEMPERATURE = 1.0
MAX_OUTPUT_TOKENS = 8192  # runs before 2026-12-17 sent this; later runs sent 32768 (--max-output-tokens)
PATHS = {"chat": "/chat/completions", "responses": "/responses", "messages": "/messages"}


class Caller:
    """One model on one API. effort is the reasoning effort; tools are chat function tools."""

    def __init__(self, route, api, effort, tools=None, max_output_tokens=MAX_OUTPUT_TOKENS,
                 temperature=TEMPERATURE, timeout=240):
        if api not in PATHS:
            raise SystemExit(f"api must be one of {sorted(PATHS)}")
        self.route, self.api, self.effort, self.tools = route, api, effort, tools
        self.max_output_tokens, self.temperature, self.timeout = max_output_tokens, temperature, timeout

    def request_body(self, messages):
        if self.api == "responses":
            return responses_api.body(self.route, responses_api.to_items(messages), self.effort,
                                      self.temperature, self.max_output_tokens, self.tools)
        if self.api == "messages":
            return messages_api.body(self.route, messages, self.effort, self.temperature,
                                     self.max_output_tokens, self.tools)
        return {"model": self.route, "messages": messages, "temperature": self.temperature,
                "reasoning_effort": self.effort, "max_completion_tokens": self.max_output_tokens,
                "tools": self.tools}

    def call(self, messages, retries=6):
        """A chat completion, or {"error": ...} after the retries. Responses and Messages replies
        are converted, with the reasoning summary in the message's reasoning_content."""
        resp = post(self.api, self.request_body(messages), self.timeout, retries)
        if self.api == "responses":
            return responses_api.to_chat(resp)
        if self.api == "messages":
            return messages_api.to_chat(resp)
        return resp


class JudgeCaller(Caller):
    """A one-message judge call: reasoning effort low, no tools, no temperature, at most
    max_tokens of output. On Responses and Messages the same request goes out in that API's form."""

    def __init__(self, route, api, max_tokens=2000, effort="low"):
        super().__init__(route, api, effort, tools=None, max_output_tokens=max_tokens, temperature=None)

    def request_body(self, messages):
        if self.api == "chat":
            return {"model": self.route, "messages": messages, "reasoning_effort": self.effort,
                    "max_completion_tokens": self.max_output_tokens}
        return super().request_body(messages)


def post(api, body, timeout, retries):
    base, key = os.environ.get("GATEWAY_URL"), os.environ.get("GATEWAY_API_KEY")
    if not base or not key:
        raise SystemExit("set GATEWAY_URL and GATEWAY_API_KEY")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if api == "messages":
        headers.update(messages_api.HEADERS)
    req = urllib.request.Request(base.rstrip("/") + PATHS[api], data=json.dumps(body).encode(),
                                 method="POST", headers=headers)
    error = None
    for n in range(1, retries + 2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read())
            if not (isinstance(payload, dict) and payload.get("error")):
                return payload
            error = "provider error"
        except urllib.error.HTTPError as exc:
            error = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            error = type(exc).__name__
        if n <= retries:
            time.sleep(min(30, 3 * 2 ** (n - 1)))
    return {"error": error}


def usage_of(resp):
    u = resp.get("usage") or {}
    details = u.get("prompt_tokens_details") or {}
    cdetails = u.get("completion_tokens_details") or {}
    return {"prompt_tokens": int(u.get("prompt_tokens") or 0),
            "cached_tokens": int(details.get("cached_tokens") or 0),
            "completion_tokens": int(u.get("completion_tokens") or 0),
            "reasoning_tokens": cdetails.get("reasoning_tokens")}


def route(model_key):
    """The gateway route harness/models.py gives a model key."""
    return models.MODELS[model_key].route


def default_api(model_key):
    return models.MODELS[model_key].api
