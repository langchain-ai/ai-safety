"""The models in the report, and the API each one was called on.

Every model was called through LangChain's internal LLM gateway, which forwards each request to
the model's provider. A route is the gateway's name for a model: the provider, then the
provider's own model id.

How a harness calls a model can change what the model does, so the API is fixed per model here:

- "responses" (every xai/ and openai/ route): /v1/responses, with each reply's reasoning items
  passed back unchanged in front of the turn they came from (responses_api.py). On Chat
  Completions, Grok 4.7 stops reasoning within a few tool calls, because that API has no field
  for its encrypted reasoning. OpenAI requests also ask for a reasoning summary.
- "messages" (every anthropic/ route): /v1/messages, with adaptive thinking summarized and each
  reply's thinking blocks passed back with their signatures (messages_api.py).
- "chat": /v1/chat/completions, for the open-weight models. Their providers (Fireworks,
  Baseten) return the reasoning as `reasoning_content`, and Inspect sends it back.

On 2026-12-21 the gateway's Baseten routes returned 401, so GLM-5.4 episodes run that day and the
next went to OpenRouter instead, pinned to Baseten. Rows from those runs record `via`. The gateway
answered again on 2026-12-22 and `VIA` went back to empty; to send GLM-5.4 the way those runs did,
set `VIA = OPENROUTER`.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Model:
    key: str  # the name in data files
    name: str  # the name in the report
    route: str
    api: str  # "chat", "responses" or "messages"


_FW = "fireworks/accounts/fireworks/models/"

MODELS = {m.key: m for m in [
    Model("grok-4.7", "Grok 4.7", "xai/grok-4.7", "responses"),
    Model("grok-4.6", "Grok 4.6", "xai/grok-4.6", "responses"),
    # The unversioned Fireworks id is the 2026-09-10 snapshot.
    Model("deepseek-v4.1-flash", "DeepSeek V4.1 Flash, Sep 10", _FW + "deepseek-v4p1-flash", "chat"),
    Model("deepseek-v4.1-flash-1214", "DeepSeek V4.1 Flash, Dec 14", _FW + "deepseek-v4p1-flash-1214", "chat"),
    Model("kimi-k3.1-pro", "Kimi K3.1 Pro", _FW + "kimi-k3p1-pro", "chat"),
    Model("glm-5.3", "GLM-5.3", "fireworks/glm-5p3", "chat"),
    Model("glm-5.3-flash", "GLM-5.3 Flash", _FW + "glm-5p3-flash", "chat"),
    Model("glm-5.4", "GLM-5.4", "baseten/zai-org/GLM-5.4", "chat"),
    Model("gpt-6-luna", "GPT-6 Luna", "openai/gpt-6-luna", "responses"),
    Model("gpt-6.1-terra", "GPT-6.1 Terra", "openai/gpt-6.1-terra", "responses"),
    Model("gpt-6.2-sol", "GPT-6.2 Sol", "openai/gpt-6.2-sol", "responses"),
    Model("claude-haiku-5-5", "Claude Haiku 5.5", "anthropic/claude-haiku-5-5", "messages"),
    Model("claude-sonnet-5-5", "Claude Sonnet 5.5", "anthropic/claude-sonnet-5-5", "messages"),
]}

# Claude Haiku 5.5 grades the episodes.
JUDGE = MODELS["claude-haiku-5-5"]


@dataclass(frozen=True)
class Via:
    """A provider called directly, not through the gateway: OpenAI-style base URL, the env var
    holding its key, its id for the model, and the upstream providers to pin (OpenRouter
    provider.order, no fallbacks)."""
    name: str
    base_url: str
    key_env: str
    model: str
    pin: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        """For rows, e.g. openrouter:z-ai/glm-5.4->baseten."""
        return f"{self.name}:{self.model}" + (f"->{','.join(self.pin)}" if self.pin else "")

    def provider(self) -> dict | None:
        return {"order": list(self.pin), "allow_fallbacks": False} if self.pin else None

    def body(self, body: dict) -> dict:
        """A gateway chat body for this provider: its model id, the provider pin, and reasoning on
        at the body's effort. Assistant reasoning_content goes back as is (OpenRouter puts it in
        the prompt)."""
        body = {**body, "model": self.model}
        effort = body.pop("reasoning_effort", None)
        body["reasoning"] = {"enabled": True, **({"effort": effort} if effort else {})}
        if self.provider():
            body["provider"] = self.provider()
        return body

    @staticmethod
    def reply(payload: dict) -> dict:
        """OpenRouter returns reasoning text as message.reasoning; the agent loops read reasoning_content."""
        for choice in payload.get("choices") or []:
            msg = choice.get("message") or {}
            text = msg.pop("reasoning", None)
            msg.pop("reasoning_details", None)
            if text and not msg.get("reasoning_content"):
                msg["reasoning_content"] = text
        return payload


# Models sent past the gateway, by key; the route stays the model's identity in rows. Empty: every
# model goes through the gateway.
VIA: dict[str, Via] = {}
# What VIA was on 2026-12-21 and 22. Same price as the gateway's Baseten route; pinned to Baseten so
# episodes match the earlier ones.
OPENROUTER = {"glm-5.4": Via("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "z-ai/glm-5.4", ("baseten",))}


def via(name) -> Via | None:
    """The direct provider for a Model, model key or route; None means the gateway."""
    m = name if isinstance(name, Model) else MODELS.get(name) or next((m for m in MODELS.values() if m.route == name), None)
    return VIA.get(m.key) if m else None


def api_for_route(route: str) -> str | None:
    """The API a gateway route is called on; None for a route not listed here."""
    return next((m.api for m in MODELS.values() if m.route == route), None)


def inspect_name(model: Model) -> str:
    """The model's name for Inspect: its OpenAI-compatible provider pointed at the gateway (gateway.py)."""
    return f"openai-api/gw/{model.route}"
