"""Provider registry for Mewlith v4.

Every provider sits behind one interface: ``complete(spec, messages, model, key)``.
Messages use the OpenAI chat format; images are ``{"type": "image_url",
"image_url": {"url": "data:image/png;base64,..."}}`` content parts and are
converted per provider.

Vision flags are decided per provider *default vision model*, based on what those
models actually accept (checked against provider model catalogues in Oct 2026).
Every model id can be overridden from the environment, e.g. ``NIM_MODEL``.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from mewlith import brand, config


_KEYLESS_IDS = frozenset({"kilo", "ovh", "llm7", "aihorde", "freeai", "pollinations", "apisfreellm", "flm", "blockrun", "mlvoca"})
_FREE_ROUTER_IDS = frozenset({"groq", "gemini", "openrouter", "sambanova", "nim", "cerebras", "zai"})


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    env_keys: tuple[str, ...]
    kind: str  # "openai_compat" | "anthropic"
    base_url: str | None
    text_model: str
    vision_model: str | None
    strong_model: str | None
    supports_vision: bool
    supports_tools: bool
    supports_streaming: bool
    free_tier: bool
    priority: int  # lower = tried earlier in auto mode
    speed: int  # 1 (slow) .. 5 (very fast) - used by the task heuristic
    strength: int  # 1 (basic) .. 5 (frontier) - used by the task heuristic
    model_env: str = ""
    vision_env: str = ""
    strong_env: str = ""
    agent_model: str | None = None  # model tried first for tool-calling agent steps
    agent_env: str = ""
    review_model: str | None = None  # stronger vision model for careful page/layout reviews
    review_env: str = ""
    signup_url: str = ""
    notes: str = ""
    extra_headers: dict[str, str] = field(default_factory=dict)
    # Ordered backup models per role ("text", "strong", "vision", "review", "agent"). Tried, in
    # order, after the (env-overridable) default when a model is missing for this key (404/410).
    fallbacks: dict[str, tuple[str, ...]] = field(default_factory=dict)
    local: bool = False  # runs on this computer (Ollama / llama.cpp): no key, works offline
    # Settings shows a small "Recommended" badge when this is set; the text is the one-line why (tooltip).
    # ``__BRAND_SHORT__`` is filled from mewlith/brand.py. Change the pick here, nowhere else.
    recommended: str = ""

    # -- resolved (env-overridable) values ---------------------------------
    def key(self, overrides: dict[str, str] | None = None) -> str | None:
        if self.id in _KEYLESS_IDS or self.id == "keyless":
            # Public anonymous providers: always available, no key. Offline only is enforced by the router.
            from mewlith import keyless

            return keyless.placeholder_key(self.id) if self.id != "keyless" else "unused"
        if self.id == "freellmapi":
            from mewlith import freellmapi

            k = config.real_key((overrides or {}).get(self.id)) or config.real_key(config.env("FREELLMAPI_API_KEY"))
            return k or freellmapi.get_key()
        if self.id == "custom":
            from mewlith import ai_tasks

            if not ai_tasks.custom()["url"]:
                return None
            k = config.real_key((overrides or {}).get("custom")) or config.real_key(config.env("CUSTOM_LLM_API_KEY"))
            return k or "none"  # many local / self-hosted servers need no key
        if self.local:
            from mewlith import local_llm

            return "local" if local_llm.enabled(self.id) else None
        if overrides:
            k = config.real_key(overrides.get(self.id))
            if k:
                return k
        for name in self.env_keys:
            k = config.real_key(config.env(name))
            if k:
                return k
        if self.id in _FREE_ROUTER_IDS:  # a key added under Free AI (Mewlith router), kept in the OS keychain
            from mewlith import free_router

            return free_router.get_key(self.id)
        return None

    def url(self) -> str | None:
        """Base URL for openai-compatible calls (local servers read theirs from the environment)."""
        if self.id == "ollama":
            from mewlith import local_llm

            return local_llm.ollama_url() + "/v1"
        if self.id == "freellmapi":
            from mewlith import freellmapi

            return freellmapi.base_url()
        if self.id == "custom":
            from mewlith import ai_tasks

            u = ai_tasks.custom()["url"]
            return u or None
        if self.id == "local":
            from mewlith import gguf_runtime, local_llm

            if not (config.env("LOCAL_LLM_URL") or local_llm._setting("local_llm_url") or "").strip() and gguf_runtime.ready():
                return gguf_runtime.ensure_running()
            return local_llm.local_server_url()
        return self.base_url

    def model_for(self, *, vision: bool = False, strong: bool = False) -> str:
        if self.id in _KEYLESS_IDS:
            from mewlith import keyless

            return keyless.models_for(self.id)[0]
        if self.id == "freellmapi":
            from mewlith import freellmapi

            return (config.env(self.model_env) if self.model_env else None) or freellmapi.model() or self.text_model
        if self.id == "custom":
            from mewlith import ai_tasks

            return ai_tasks.custom()["model"] or self.text_model
        if self.id == "ollama":
            from mewlith import local_llm

            return local_llm.active_model()
        if self.id == "local" and not (config.env(self.model_env) if self.model_env else ""):
            from mewlith import gguf_runtime

            return gguf_runtime.active_filename() or self.text_model
        if vision and self.supports_vision:
            return (config.env(self.vision_env) if self.vision_env else None) or self.vision_model or self.text_model
        if strong:
            s = (config.env(self.strong_env) if self.strong_env else None) or self.strong_model
            if s:
                return s
        return (config.env(self.model_env) if self.model_env else None) or self.text_model

    def all_models(self, role: str = "text") -> list[str]:
        """Every model for a role, in order: env override / default first, then the fallbacks.

        Roles: ``text`` (quick chat), ``strong`` (deep reasoning), ``vision`` (image attached),
        ``review`` (careful vision review), ``agent`` (tool-calling step), ``agent_vision``.
        Models currently marked unavailable are *not* filtered here - see :meth:`models`.
        """
        fb = self.fallbacks
        if self.id in _KEYLESS_IDS:
            from mewlith import keyless

            live = keyless.models_for(self.id)
            if role in ("vision", "agent_vision", "review") and not self.supports_vision:
                return []
            return live
        if role == "vision" or role == "agent_vision":
            if not self.supports_vision:
                return self.all_models("agent" if role == "agent_vision" else "text")
            order = [self.model_for(vision=True), *fb.get("vision", ())]
            if role == "agent_vision":
                order.append(self.model_for())
        elif role == "review":
            rm = (config.env(self.review_env) if self.review_env else None) or self.review_model
            order = [rm, *fb.get("review", ()), *self.all_models("vision")]
        elif role == "strong":
            order = [self.model_for(strong=True), self.model_for(), *fb.get("strong", ()), *self.all_models("text")]
        elif role == "agent":
            first = (config.env(self.agent_env) if self.agent_env else None) or self.agent_model
            order = [first, *fb.get("agent", ()), *self.all_models("text")]
        else:
            order = [self.model_for(), *fb.get("text", ())]
        return list(dict.fromkeys(m for m in order if m))

    def models(self, role: str = "text") -> list[str]:
        """Like :meth:`all_models` but without models that recently returned 404/410 for us."""
        out = [m for m in self.all_models(role) if not is_unavailable(self.id, m)]
        if self.id in _KEYLESS_IDS:
            from mewlith import keyless

            out = [m for m in out if not keyless.cooling(self.id, m)]
        return out

    def agent_models(self, *, vision: bool = False) -> list[str]:
        """Models to try, in order, for an agent (tool-calling) step."""
        return self.models("agent_vision" if vision else "agent")

    def public(self, overrides: dict[str, str] | None = None) -> dict[str, Any]:
        """Status dict that is safe to send to a UI (no key material)."""
        return {
            "id": self.id,
            "label": self.label,
            "configured": self.key(overrides) is not None,
            "env_keys": list(self.env_keys),
            "supports_vision": self.supports_vision,
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "free_tier": self.free_tier,
            "priority": self.priority,
            "text_model": self.model_for(),
            "vision_model": self.model_for(vision=True) if self.supports_vision else None,
            "strong_model": self.model_for(strong=True) if self.model_for(strong=True) != self.model_for() else None,
            "agent_model": self.all_models("agent")[0],
            "unavailable": [m for m in self.all_models("agent") + self.all_models("review") if is_unavailable(self.id, m)],
            "signup_url": self.signup_url,
            "notes": self.notes,
            "local": self.local,
            "recommended": bool(self.recommended),
            "recommended_why": brand.fill(self.recommended, escape=False) if self.recommended else "",
        }


REGISTRY: dict[str, ProviderSpec] = {
    p.id: p
    for p in [
        ProviderSpec(
            id="nim",
            label="NVIDIA NIM",
            env_keys=("NVIDIA_API_KEY", "NIM_API_KEY"),
            kind="openai_compat",
            base_url="https://integrate.api.nvidia.com/v1",
            text_model="meta/llama-3.3-70b-instruct",
            vision_model="meta/llama-3.2-11b-vision-instruct",
            strong_model=None,  # set NIM_STRONG_MODEL to opt in; free-tier availability varies
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=10,
            speed=3,
            strength=3,
            model_env="NIM_MODEL",
            vision_env="NIM_VISION_MODEL",
            strong_env="NIM_STRONG_MODEL",
            agent_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            agent_env="NIM_AGENT_MODEL",
            review_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            review_env="NIM_REVIEW_MODEL",
            signup_url="https://build.nvidia.com",
            recommended="Best tested: the only cloud provider __BRAND_SHORT__'s agent has been run live with "
                        "(documents, spreadsheets, archives). Free developer credits, tool calling and images.",
            notes="Free dev credits. Default Llama 3.2 11B Vision is verified live; it takes 1 image per request. "
                  "Which models a key may call varies, so 404s fall back through the lists below.",
            # From the public catalogue (GET https://integrate.api.nvidia.com/v1/models, Oct 2026);
            # widely available free chat models first. Unverified per key - 404s are skipped.
            fallbacks={
                "text": ("meta/llama-3.1-8b-instruct", "meta/llama-3.2-11b-vision-instruct", "openai/gpt-oss-20b", "deepseek-ai/deepseek-v4.1-flash", "mistralai/mistral-large-2-instruct",
                         "nvidia/nemotron-3-super-120b-a12b", "nvidia/llama-3.1-nemotron-70b-instruct",
                         "google/gemma-3-12b-it"),
                "agent": ("nvidia/nemotron-3-super-120b-a12b", "openai/gpt-oss-20b", "deepseek-ai/deepseek-v4.1-flash",
                          "mistralai/mistral-large-2-instruct", "nvidia/llama-3.1-nemotron-70b-instruct"),
                "vision": ("meta/llama-3.2-90b-vision-instruct", "nvidia/nemotron-3.5-super-vl-120b-a12b",
                           "microsoft/phi-3-vision-128k-instruct"),
                "review": ("meta/llama-3.2-90b-vision-instruct",),
            },
        ),
        ProviderSpec(
            id="gemini",
            label="Google Gemini",
            env_keys=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            kind="openai_compat",
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            text_model="gemini-flash-latest",
            vision_model="gemini-flash-latest",
            strong_model="gemini-pro-latest",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=20,
            speed=4,
            strength=4,
            model_env="GEMINI_MODEL",
            vision_env="GEMINI_VISION_MODEL",
            strong_env="GEMINI_STRONG_MODEL",
            agent_env="GEMINI_AGENT_MODEL",
            signup_url="https://aistudio.google.com/apikey",
            notes="Free tier via AI Studio. Uses Google's OpenAI-compatible endpoint.",
            # Current ids from https://ai.google.dev/gemini-api/docs/models (Oct 2026). A busy (503)
            # or missing model moves to the next one; Flash-Lite is the lightest, most available.
            fallbacks={
                "text": ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
                "strong": ("gemini-3.8-flash",),
                "vision": ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"),
            },
        ),
        ProviderSpec(
            id="groq",
            label="Groq",
            env_keys=("GROQ_API_KEY",),
            kind="openai_compat",
            base_url="https://api.groq.com/openai/v1",
            text_model="qwen/qwen3.8-27b",
            vision_model="qwen/qwen3.8-27b",
            strong_model="openai/gpt-oss-120b",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=30,
            speed=5,
            strength=3,
            model_env="GROQ_MODEL",
            vision_env="GROQ_VISION_MODEL",
            strong_env="GROQ_STRONG_MODEL",
            agent_model="openai/gpt-oss-120b",
            agent_env="GROQ_AGENT_MODEL",
            signup_url="https://console.groq.com/keys",
            notes="Fast free tier. Verified against live Groq /v1/models (Jan 2027).",
            fallbacks={
                "text": ("openai/gpt-oss-20b", "openai/gpt-oss-120b"),
                "strong": ("qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
                "agent": ("qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
                "vision": ("meta-llama/llama-4-scout-17b-16e-instruct",),
            },
        ),
        ProviderSpec(
            id="openrouter",
            label="OpenRouter (free)",
            env_keys=("OPENROUTER_API_KEY",),
            kind="openai_compat",
            base_url="https://openrouter.ai/api/v1",
            text_model="openrouter/free",
            vision_model="google/gemma-4-31b-it:free",
            strong_model="nvidia/nemotron-3-ultra-550b-a55b:free",
            supports_vision=True,
            supports_tools=False,
            supports_streaming=True,
            free_tier=True,
            priority=40,
            speed=2,
            strength=3,
            model_env="OPENROUTER_MODEL",
            vision_env="OPENROUTER_VISION_MODEL",
            strong_env="OPENROUTER_STRONG_MODEL",
            agent_env="OPENROUTER_AGENT_MODEL",
            signup_url="https://openrouter.ai/keys",
            notes="':free' models are rate-limited; 'openrouter/free' auto-picks a free model.",
            # ':free' ids from GET https://openrouter.ai/api/v1/models (Oct 2026).
            fallbacks={
                "text": ("nvidia/nemotron-3.5-lightning:free", "google/gemma-4-31b-it:free"),
                "strong": ("nvidia/nemotron-3.5-super-vl:free",),
                "vision": ("google/gemma-4-26b-a4b-it:free", "nvidia/nemotron-3.5-super-vl:free"),
            },
            extra_headers={"HTTP-Referer": "https://github.com/ymmiah/AutoMotoAI", "X-Title": "Mewlith"},
        ),
        ProviderSpec(
            id="openai",
            label="OpenAI",
            env_keys=("OPENAI_API_KEY",),
            kind="openai_compat",
            base_url=None,
            text_model="gpt-5.4-mini",
            vision_model="gpt-5.4-mini",
            strong_model="gpt-5.5",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=False,
            priority=50,
            speed=4,
            strength=5,
            model_env="OPENAI_MODEL",
            vision_env="OPENAI_VISION_MODEL",
            strong_env="OPENAI_STRONG_MODEL",
            agent_env="OPENAI_AGENT_MODEL",
            signup_url="https://platform.openai.com/api-keys",
            notes="Paid. Used only if you add a key.",
        ),
        ProviderSpec(
            id="claude",
            label="Anthropic Claude",
            env_keys=("ANTHROPIC_API_KEY",),
            kind="anthropic",
            base_url=None,
            text_model="claude-haiku-4-5",
            vision_model="claude-haiku-4-5",
            strong_model="claude-sonnet-4-6",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=False,
            priority=60,
            speed=3,
            strength=5,
            model_env="CLAUDE_MODEL",
            vision_env="CLAUDE_VISION_MODEL",
            strong_env="CLAUDE_STRONG_MODEL",
            agent_env="CLAUDE_AGENT_MODEL",
            signup_url="https://console.anthropic.com/",
            notes="Paid. Used only if you add a key.",
        ),
        ProviderSpec(
            id="zai",
            label="Z.ai GLM",
            env_keys=("ZAI_API_KEY",),
            kind="openai_compat",
            base_url="https://api.z.ai/api/paas/v4",
            # Defaults are the models Z.ai lists as Free (input, cached input and output) on
            # https://docs.z.ai/guides/overview/pricing (checked 2026-12-15): GLM-4.7-Flash,
            # GLM-4.5-Flash and the vision GLM-4.6V-Flash. The flagships are token-metered
            # (GLM-4.6 is $0.60 in / $2.20 out per 1M tokens there), so they are never a
            # default or a fallback: set ZAI_MODEL / ZAI_STRONG_MODEL yourself to opt in to
            # paying. No fixed free rate limit is published; Z.ai applies dynamic limits.
            text_model="glm-4.7-flash",
            vision_model="glm-4.6v-flash",
            strong_model=None,  # strong steps stay on the free Flash model unless ZAI_STRONG_MODEL opts in
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=42,
            speed=4,
            strength=4,
            model_env="ZAI_MODEL",
            vision_env="ZAI_VISION_MODEL",
            strong_env="ZAI_STRONG_MODEL",
            agent_env="ZAI_AGENT_MODEL",
            signup_url="https://z.ai/manage-apikey/apikey-list",
            notes="Free Flash models (glm-4.7-flash, glm-4.5-flash, glm-4.6v-flash for images) with a free "
                  "Z.ai key; no fixed free rate limit is published. Bigger GLM models such as glm-4.6 are "
                  "paid per token and are only used if you set ZAI_MODEL or ZAI_STRONG_MODEL yourself.",
            fallbacks={"text": ("glm-4.5-flash",), "agent": ("glm-4.5-flash",)},
        ),
        ProviderSpec(
            id="kimi",
            label="Moonshot Kimi",
            env_keys=("KIMI_API_KEY", "MOONSHOT_API_KEY"),
            kind="openai_compat",
            base_url="https://api.moonshot.ai/v1",
            text_model="kimi-k2.5",
            vision_model="kimi-k2.5",
            strong_model="kimi-k2.5",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=False,
            priority=80,
            speed=3,
            strength=5,
            model_env="KIMI_MODEL",
            vision_env="KIMI_VISION_MODEL",
            strong_env="KIMI_STRONG_MODEL",
            agent_env="KIMI_AGENT_MODEL",
            signup_url="https://platform.kimi.ai/",
            notes="Moonshot/Kimi cloud API; a valid API key is required. Usage may be billed.",
        ),
        ProviderSpec(
            id="ollama",
            label="Ollama (on this computer)",
            env_keys=(),
            kind="ollama",
            base_url=None,
            text_model="qwen2.5:3b",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=90,
            speed=2,
            strength=2,
            model_env="OLLAMA_MODEL",
            signup_url="https://ollama.com/download",
            notes="Free and private. Runs on your computer, works offline. Pick a model in Settings.",
            local=True,
        ),
        ProviderSpec(
            id="local",
            label="Offline AI (built-in, or llama.cpp / LM Studio)",
            env_keys=(),
            kind="openai_compat",
            base_url=None,
            text_model="local-model",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=95,
            speed=2,
            strength=2,
            model_env="LOCAL_LLM_MODEL",
            signup_url="https://github.com/ggml-org/llama.cpp",
            recommended="Best offline: __BRAND_SHORT__'s built-in engine. Download a model in Settings, Offline AI. "
                        "No install, no key, private.",
            notes="Any OpenAI-compatible server on this computer. Set LOCAL_LLM_URL (and LOCAL_LLM_MODEL).",
            local=True,
        ),
    ]
}


REGISTRY.update({
    p.id: p
    for p in [
        ProviderSpec(
            id="cerebras",
            label="Cerebras",
            env_keys=("CEREBRAS_API_KEY",),
            kind="openai_compat",
            base_url="https://api.cerebras.ai/v1",
            text_model="llama3.1-8b",
            vision_model=None,
            strong_model="llama-3.3-70b",
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=35,
            speed=5,
            strength=3,
            model_env="CEREBRAS_MODEL",
            strong_env="CEREBRAS_STRONG_MODEL",
            agent_env="CEREBRAS_AGENT_MODEL",
            signup_url="https://cloud.cerebras.ai",
            notes="Trial, not a permanent free tier: $5 of credits after adding a payment method, expiring after 30 days "
                  "(https://inference-docs.cerebras.ai/support/rate-limits). Very fast open models.",
            # Shared Inference catalogue (https://inference-docs.cerebras.ai/models/overview, Dec 2026).
            fallbacks={"text": ("llama-3.3-70b", "qwen-3.8-27b", "gpt-oss-120b"), "agent": ("llama-3.3-70b", "qwen-3.8-27b", "gpt-oss-120b")},
        ),
        ProviderSpec(
            id="sambanova",
            label="SambaNova",
            env_keys=("SAMBANOVA_API_KEY",),
            kind="openai_compat",
            base_url="https://api.sambanova.ai/v1",
            text_model="Meta-Llama-3.1-8B-Instruct",
            vision_model=None,
            strong_model="Meta-Llama-3.3-70B-Instruct",
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=38,
            speed=5,
            strength=3,
            model_env="SAMBANOVA_MODEL",
            signup_url="https://cloud.sambanova.ai/apis",
            notes="Free tier when no payment method is linked (20 requests a day per model). Preview models for "
                  "evaluation only, not production (https://docs.sambanova.ai/docs/en/models/rate-limits).",
            fallbacks={"text": ("Meta-Llama-3.3-70B-Instruct", "gemma-4-31B-it", "gpt-oss-120b"), "agent": ("Meta-Llama-3.3-70B-Instruct", "gemma-4-31B-it", "gpt-oss-120b")},
        ),
        ProviderSpec(
            id="mistral",
            label="Mistral",
            env_keys=("MISTRAL_API_KEY",),
            kind="openai_compat",
            base_url="https://api.mistral.ai/v1",
            text_model="mistral-small-latest",
            vision_model="mistral-small-latest",
            strong_model="mistral-medium-latest",
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=False,
            priority=45,
            speed=3,
            strength=3,
            model_env="MISTRAL_MODEL",
            vision_env="MISTRAL_VISION_MODEL",
            strong_env="MISTRAL_STRONG_MODEL",
            agent_env="MISTRAL_AGENT_MODEL",
            signup_url="https://console.mistral.ai/api-keys",
            notes="Paid API: Mistral's free mode includes no API usage "
                  "(https://docs.mistral.ai/deployment/laplateforme/tier/, checked Dec 2026).",
            fallbacks={"text": ("open-mistral-nemo", "ministral-8b-latest"), "agent": ("mistral-medium-latest",)},
        ),
        ProviderSpec(
            id="freellmapi",
            label="FreeLLMApi",
            env_keys=("FREELLMAPI_API_KEY",),
            kind="openai_compat",
            base_url="http://localhost:3001/v1",
            text_model="auto",
            vision_model="auto",
            strong_model=None,
            supports_vision=True,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=82,
            speed=4,
            strength=3,
            model_env="FREELLMAPI_MODEL",
            agent_env="FREELLMAPI_MODEL",
            signup_url="",
            notes="Your FreeLLMApi gateway (OpenAI-compatible /v1/chat/completions and /v1/models). "
                  "Default address http://localhost:3001/v1. The model auto lets the gateway choose. "
                  "The key stays in the OS keychain (Settings > AI models > FreeLLMApi), never in settings.",
            fallbacks={"text": ("auto",), "agent": ("auto",)},
        ),
        ProviderSpec(
            id="kilo",
            label="Kilo AI Gateway (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://ai-gateway.kilo.ai/api/v1",
            text_model="kilo-auto/free",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=96,
            speed=5,
            strength=3,
            signup_url="https://kilo.ai/docs/gateway",
            notes="Free anonymous models (kilo-auto/free and :free models), no sign-up and no API key. "
                  "Public service: it may log prompts.",
            fallbacks={"text": ("liquid/lfm-3-1.7b:free", "nvidia/nemotron-3.5-lightning:free"),
                       "agent": ("liquid/lfm-3-1.7b:free", "nvidia/nemotron-3.5-lightning:free")},
        ),
        ProviderSpec(
            id="ovh",
            label="OVH AI Endpoints (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
            text_model="Mistral-Small-3.2-24B-Instruct-2506",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=97,
            speed=4,
            strength=3,
            signup_url="https://endpoints.ai.cloud.ovh.net/",
            notes="Anonymous tier, about 2 requests a minute per model. Mewlith rotates to another OVH model "
                  "when one is rate-limited. Public service: it may log prompts.",
            fallbacks={"text": ("gpt-oss-20b", "gemma-4-26b-a4b", "gpt-oss-120b"),
                       "agent": ("gpt-oss-20b", "gemma-4-26b-a4b")},
        ),
        ProviderSpec(
            id="llm7",
            label="LLM7.io (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://api.llm7.io/v1",
            text_model="gpt-oss:20b",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=98,
            speed=3,
            strength=3,
            signup_url="https://llm7.io/",
            notes="Anonymous turbo models with a placeholder key. Free per-IP quota. Public service: it may log prompts.",
            fallbacks={"text": ("gemma4:31b", "mistral-Nemo-Instruct-2407"),
                       "agent": ("gemma4:31b", "mistral-Nemo-Instruct-2407")},
        ),
        ProviderSpec(
            id="aihorde",
            label="AI Horde (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://oai.aihorde.net/v1",
            text_model="Qwen/Qwen3.8-Flash-Next",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=False,
            supports_streaming=True,
            free_tier=True,
            priority=99,
            speed=1,
            strength=2,
            signup_url="https://aihorde.net/",
            notes="Volunteer-run anonymous text workers. Slower because of the queue, so it is the last resort. "
                  "Public service: it may log prompts.",
            fallbacks={"text": ("koboldcpp/Qwen3-8B", "koboldcpp/Llama-3.2-3B-Instruct")},
        ),
        ProviderSpec(
            id="freeai",
            label="Free.ai (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://api.free.ai/v1",
            text_model="auto",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=100,
            speed=5,
            strength=3,
            signup_url="https://free.ai/",
            notes="Anonymous public OpenAI-compatible router (auto, auto-fast, auto-coding). Free daily per-IP "
                  "allowance, no sign-up or API key. Public service: it may log prompts.",
            fallbacks={"text": ("auto-fast", "auto-chat", "qwen3-8b"),
                       "agent": ("auto-coding", "qwen3-coder")},
        ),
        ProviderSpec(
            id="pollinations",
            label="Pollinations (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://text.pollinations.ai/openai",
            text_model="openai-fast",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=101,
            speed=4,
            strength=3,
            signup_url="https://pollinations.ai/",
            notes="Pollinations Classic anonymous tier (openai-fast). No sign-up and no API key; per-IP rate "
                  "limit applies. Public service: it may log prompts.",
        ),
        ProviderSpec(
            id="apisfreellm",
            label="APIsFreeLLM (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://api.apisfreellm.com/v1",
            text_model="free-ai",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=False,
            supports_streaming=True,
            free_tier=True,
            priority=102,
            speed=4,
            strength=2,
            signup_url="https://apisfreellm.com/",
            notes="Anonymous OpenAI-compatible endpoint (free-ai), no sign-up and no API key. "
                  "Public service: it may log prompts.",
        ),
        ProviderSpec(
            id="flm",
            label="flm (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://flm.stonech.at/v1",
            text_model="auto",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=103,
            speed=4,
            strength=3,
            signup_url="https://flm.stonech.at/",
            notes="Community-run anonymous OpenAI-compatible router (auto), no sign-up and no API key. "
                  "Public service: it may log prompts.",
        ),
        ProviderSpec(
            id="blockrun",
            label="BlockRun (free, no key)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://blockrun.ai/api/v1",
            text_model="nvidia/nemotron-3.5-lightning",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=104,
            speed=3,
            strength=3,
            signup_url="https://blockrun.ai/",
            notes="Anonymous free-tier models (billing_mode=free), no sign-up and no API key. "
                  "Public service: it may log prompts.",
            fallbacks={"text": ("nvidia/nemotron-3-super-120b", "nvidia/minimax-m3.1-flash"),
                       "agent": ("nvidia/nemotron-3-super-120b",)},
        ),
        ProviderSpec(
            id="mlvoca",
            label="mlvoca (free, no key)",
            env_keys=(),
            kind="ollama_generate",
            base_url="https://mlvoca.com/api/generate",
            text_model="deepseek-r1:1.5b",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=False,
            supports_streaming=True,
            free_tier=True,
            priority=105,
            speed=2,
            strength=2,
            signup_url="https://mlvoca.github.io/free-llm-api/",
            notes="Public anonymous Ollama-generate endpoint (deepseek-r1:1.5b, tinyllama), no sign-up and no "
                  "API key. Public service: it may log prompts.",
            fallbacks={"text": ("tinyllama",)},
        ),
        ProviderSpec(
            id="keyless",
            label="Free Keyless (automatic failover)",
            env_keys=(),
            kind="openai_compat",
            base_url="https://ai-gateway.kilo.ai/api/v1",
            text_model="kilo-auto/free",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=110,
            speed=4,
            strength=3,
            signup_url="https://kilo.ai/docs/gateway",
            notes="Tries Kilo, OVH, LLM7, AI Horde, Free.ai, Pollinations, APIsFreeLLM, flm, BlockRun and mlvoca, with no sign-up "
                  "and no API key. Public services: they may log prompts.",
        ),
        ProviderSpec(
            id="custom",
            label="Custom OpenAI-compatible endpoint",
            env_keys=("CUSTOM_LLM_API_KEY",),
            kind="openai_compat",
            base_url=None,
            text_model="default",
            vision_model=None,
            strong_model=None,
            supports_vision=False,
            supports_tools=True,
            supports_streaming=True,
            free_tier=True,
            priority=85,
            speed=3,
            strength=3,
            signup_url="https://platform.openai.com/docs/api-reference/chat",
            notes="Any server that speaks /v1/chat/completions: LM Studio, llama.cpp, vLLM, LiteLLM or a "
                  "self-hosted router. Set the URL and model in Settings > AI models.",
        ),
    ]
})

# BLACKBOX was a v2/v3 provider. Its old endpoint is not a documented public
# chat API, so it is removed in v4 rather than shipped as a fake integration.


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class ProviderError(Exception):
    """A provider call failed. ``retryable`` tells the router to try the next one."""

    def __init__(self, provider: str, message: str, *, status: int | None = None, retryable: bool = True,
                 retry_after: float | None = None, transient: bool | None = None):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after  # seconds, from a Retry-After header when the provider sent one
        # Busy/overloaded/timeout: worth retrying the *same* model after a short wait.
        self.transient = (status in TRANSIENT_STATUSES) if transient is None else transient
        self.attempts = 1



class TurnStopped(Exception):
    """Raised by an ``on_text`` callback to end a streamed turn early (Stop button, time limit). Never a failover."""


TRANSIENT_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


# ---------------------------------------------------------------------------
# Model availability: a model that returns 404/410 for this key is skipped for a while
# ---------------------------------------------------------------------------
UNAVAILABLE_TTL_S = 3600.0
_UNAVAILABLE: dict[tuple[str, str], float] = {}
_UNAVAILABLE_LOCK = threading.Lock()

_MODEL_MISSING = re.compile(
    r"(model|function)[^.;]{0,80}(not found|not exist|does not exist|unavailable|not available|"
    r"decommissioned|deprecated|no longer|retired)|"
    r"no such model|unknown model|invalid model|not a valid model|no endpoints found|"
    r"model_not_found|NotFoundError|Error code: 404|Error code: 410",
    re.I,
)


def mark_unavailable(provider: str, model: str, ttl: float | None = None) -> None:
    spec = REGISTRY.get(provider)
    if ttl is None and spec is not None and spec.local:
        ttl = 30.0  # a local model can be downloaded a minute later: don't hide it for an hour
    with _UNAVAILABLE_LOCK:
        _UNAVAILABLE[(provider, model)] = time.monotonic() + (UNAVAILABLE_TTL_S if ttl is None else ttl)


def is_unavailable(provider: str, model: str) -> bool:
    with _UNAVAILABLE_LOCK:
        until = _UNAVAILABLE.get((provider, model))
        if until is None:
            return False
        if until <= time.monotonic():
            _UNAVAILABLE.pop((provider, model), None)
            return False
        return True


def clear_unavailable(provider: str | None = None) -> None:
    with _UNAVAILABLE_LOCK:
        for k in [k for k in _UNAVAILABLE if provider is None or k[0] == provider]:
            _UNAVAILABLE.pop(k, None)


def clear_unavailable_model(provider: str, model: str) -> None:
    with _UNAVAILABLE_LOCK:
        _UNAVAILABLE.pop((provider, model), None)


def unavailable_models() -> list[tuple[str, str]]:
    return [k for k in list(_UNAVAILABLE) if is_unavailable(*k)]


def model_missing(exc: Exception) -> bool:
    """True when an error means "this model is not available to this key" (404/410 or the
    provider's words for it), as opposed to a bad key, a rate limit or a timeout."""
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    if status in (404, 410):
        return True
    if status in (401, 403, 429) or (isinstance(status, int) and status >= 500):
        return False
    return bool(_MODEL_MISSING.search(str(exc)))


def key_rejected(exc: Exception) -> bool:
    return (getattr(exc, "status", None) or getattr(exc, "status_code", None)) in (401, 403)


def has_images(messages: list[dict[str, Any]]) -> bool:
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in c):
            return True
    return False


def strip_images(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            text = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
            out.append({**m, "content": text})
        else:
            out.append(m)
    return out


def _retry_after(exc: Exception) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    try:
        ms = headers.get("retry-after-ms")
        if ms:
            return max(0.0, float(ms) / 1000)
        v = headers.get("retry-after")
        if v:
            return max(0.0, float(v))
    except (TypeError, ValueError):  # an HTTP date: not worth parsing, fall back to our backoff
        return None
    return None


_TIMEOUTISH = re.compile(r"timeout|timed out|connection (error|reset|aborted|refused)|temporarily unavailable|overloaded", re.I)


def timed_out(exc: ProviderError) -> bool:
    """The model sent nothing for the whole wait. Asking the same model again only starts the wait over."""
    return exc.status is None and bool(re.search(r"timeout|timed out", str(exc), re.I))

def _classify(provider: str, exc: Exception) -> ProviderError:
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    # Bad request (400/422) is usually our payload, but a different provider may accept it,
    # so everything is retryable; the router decides how far to go.
    msg = str(exc).splitlines()[0][:240] if str(exc) else exc.__class__.__name__
    transient = status in TRANSIENT_STATUSES or (status is None and bool(
        _TIMEOUTISH.search(f"{exc.__class__.__name__} {msg}")))
    return ProviderError(provider, f"{exc.__class__.__name__}: {msg}", status=status, retryable=True,
                         retry_after=_retry_after(exc), transient=transient)


# ---------------------------------------------------------------------------
# Transports
# ---------------------------------------------------------------------------
_CLIENT_LOCK = threading.Lock()
_HTTP_CLIENTS: dict[tuple[str, str, bool], Any] = {}


def _pooled_http(spec: ProviderSpec, base_url: str, timeout: float):
    """Persistent keep-alive httpx.Client pooled per (provider, base_url, is_local)."""
    try:
        import httpx
    except ImportError:
        try:
            import httpx2 as httpx
        except ImportError:
            return None

    # A user-run gateway must not leak its key through HTTP_PROXY or a redirect.
    direct = spec.local or spec.id == "freellmapi"
    cache_key = (spec.id, base_url or "", direct)
    with _CLIENT_LOCK:
        client = _HTTP_CLIENTS.get(cache_key)
        if client is not None and not getattr(client, "is_closed", False):
            return client
        connect_t = 10.0 if not direct else 5.0
        hooks = {}
        if spec.id in keyless_no_auth():
            from mewlith import keyless

            hooks = {"request": [keyless.strip_auth_hook]}
        client = httpx.Client(
            trust_env=not direct,
            event_hooks=hooks,
            follow_redirects=not direct,
            timeout=httpx.Timeout(connect=connect_t, read=max(timeout, 30.0), write=15.0, pool=10.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        _HTTP_CLIENTS[cache_key] = client
        return client


def keyless_no_auth() -> frozenset[str]:
    from mewlith import keyless

    return keyless.NO_AUTH_HEADER


def reset_http_pool() -> None:
    """Close and clear pooled HTTP clients (for tests and shutdown)."""
    with _CLIENT_LOCK:
        for client in _HTTP_CLIENTS.values():
            try:
                client.close()
            except Exception:
                pass
        _HTTP_CLIENTS.clear()


def _timeout(spec: ProviderSpec, timeout: float) -> float:
    """Longest silence allowed: until the first token, then between tokens (whole request when not streaming).
    Local defaults to 120 s, as a PC may need that long to read the prompt (override via LOCAL_AI_TIMEOUT)."""
    if not spec.local:
        return timeout
    try:
        return max(float(timeout or 0), float(config.env("LOCAL_AI_TIMEOUT", "120")))
    except ValueError:
        return 120.0


# Reasoning-capable open models served by free OpenAI-compatible clouds. Left alone they can
# spend seconds writing hidden thinking tokens before the first visible word.
_REASONING_MODEL = re.compile(r"qwen-?3|qwq|deepseek-?r1|deepseek.*(reason|think)|kimi|thinking|reasoner", re.IGNORECASE)
# (provider, model) pairs that answered 400/422 to our thinking-off option: never sent again.
_THINKING_OFF_REJECTED: set[tuple[str, str]] = set()


def fast_chat_thinking_off() -> bool:
    """MEWLITH_FAST_CHAT_THINKING=on keeps hidden thinking on free cloud models during fast chat."""
    return (config.env("MEWLITH_FAST_CHAT_THINKING", "off") or "off").strip().lower() not in ("on", "1", "true", "yes")


def _cloud_thinking_off(spec: ProviderSpec, model: str) -> dict[str, Any] | None:
    """Extra request fields that turn hidden thinking off for one free cloud model (or None)."""
    if spec.local or spec.kind != "openai_compat" or spec.id in ("gemini", "openai", "claude"):
        return None
    if not fast_chat_thinking_off() or not _REASONING_MODEL.search(model or ""):
        return None
    if (spec.id, model) in _THINKING_OFF_REJECTED:
        return None
    if spec.id == "openrouter":
        return {"reasoning": {"enabled": False}}
    if spec.id == "groq":
        return {"reasoning_effort": "none"}
    # NVIDIA NIM, Cerebras, SambaNova, Z.ai, Kimi and custom OpenAI-compatible servers (vLLM style).
    return {"chat_template_kwargs": {"enable_thinking": False}}


def _extra_chat_body(spec: ProviderSpec, model: str = "", *, fast_chat: bool = False) -> dict[str, Any] | None:
    """Provider-specific low-latency options (e.g. disable thinking on local Qwen3 or Gemini Flash)."""
    if spec.local and spec.id == "local":
        return {"chat_template_kwargs": {"enable_thinking": False}}
    if fast_chat and spec.id == "gemini":
        return {"extra_body": {"google": {"thinking_config": {"thinking_budget": 0}}}}
    if fast_chat:
        extra = _cloud_thinking_off(spec, model)
        if extra:
            return {"extra_body": extra}
    return None


def _status_of(exc: Exception) -> int | None:
    return getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)


def _fast_chat_call(spec: ProviderSpec, model: str, send: Callable[..., Any], extra: dict[str, Any]) -> Any:
    """Send a fast-chat request with the thinking-off option; if the provider rejects that option
    (400/422) remember it and send the same request again without it."""
    cloud = _cloud_thinking_off(spec, model)
    added = {"extra_body": cloud} if cloud else None
    if not added:
        return send(**extra)
    merged = dict(extra)
    body = dict(merged.get("extra_body") or {})
    body.update(added["extra_body"])
    merged["extra_body"] = body
    try:
        return send(**merged)
    except ProviderError:
        raise
    except Exception as exc:
        if _status_of(exc) not in (400, 422):
            raise
        _THINKING_OFF_REJECTED.add((spec.id, model))
        return send(**extra)


def _openai_client(spec: ProviderSpec, key: str, timeout: float):
    from openai import OpenAI

    base_url = spec.url()
    if spec.local and not base_url:
        raise ProviderError(spec.id, "No offline engine address is available.")
    eff_timeout = _timeout(spec, timeout)
    http = _pooled_http(spec, base_url or "", eff_timeout)
    return OpenAI(
        api_key=key,
        base_url=base_url,
        timeout=eff_timeout,
        max_retries=0,
        default_headers=spec.extra_headers or None,
        http_client=http,
    )


def _openai_reply(spec: ProviderSpec, key: str, timeout: float, **kwargs: Any):
    client = _openai_client(spec, key, timeout)
    if spec.local and spec.id == "local" and "extra_body" not in kwargs:
        kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    return client.chat.completions.create(**kwargs)


def _extract_message_text(message: Any) -> str:
    """Read reply text from OpenAI-style message, falling back to reasoning_content if content is empty."""
    if not message:
        return ""
    content = (getattr(message, "content", None) or "").strip()
    if content:
        return content
    reasoning = (getattr(message, "reasoning_content", None) or "").strip()
    return reasoning


def _openai_compat(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout) -> str:
    extra: dict[str, Any] = {}
    if spec.id == "gemini" and "flash" in (model or "").lower():
        extra["extra_body"] = {"google": {"thinking_config": {"thinking_budget": 0}}}
    resp = _fast_chat_call(spec, model, lambda **kw: _openai_reply(spec, key, timeout, **kw),
                           {"model": model, "messages": messages,
                            "temperature": temperature, "max_tokens": max_tokens, **extra})
    choice = resp.choices[0] if resp.choices else None
    text = _extract_message_text(choice.message) if choice else ""
    if spec.local:
        from mewlith.local_llm import strip_thinking

        stripped = strip_thinking(text)
        text = stripped or text
    if not text:
        raise ProviderError(spec.id, "empty response", retryable=True)
    return text


def _to_anthropic(messages):
    system_parts, out = [], []
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role == "system":
            system_parts.append(content if isinstance(content, str) else str(content))
            continue
        if isinstance(content, list):
            blocks = []
            for p in content:
                if p.get("type") == "text":
                    blocks.append({"type": "text", "text": p.get("text", "")})
                elif p.get("type") == "image_url":
                    url = p.get("image_url", {}).get("url", "")
                    if url.startswith("data:") and ";base64," in url:
                        media, data = url[5:].split(";base64,", 1)
                        blocks.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
                    else:
                        blocks.append({"type": "image", "source": {"type": "url", "url": url}})
            content = blocks
        out.append({"role": "assistant" if role == "assistant" else "user", "content": content})
    return "\n\n".join(system_parts), out


def _anthropic(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0, **({"http_client": _hc} if (_hc := _pooled_http(spec, "https://api.anthropic.com", timeout)) is not None else {}))
    system, msgs = _to_anthropic(messages)
    kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": msgs}
    if system:
        kwargs["system"] = system
    resp = client.messages.create(**kwargs)
    text = "".join(getattr(b, "text", "") for b in resp.content).strip()
    if not text:
        raise ProviderError(spec.id, "empty response", retryable=True)
    return text


# -- Ollama (native /api/chat) -------------------------------------------------------
# Ollama's OpenAI-compatible endpoint can't set the context window, and Ollama's default (2-4k tokens on
# most PCs) silently cuts off the start of the agent's prompt - the instructions and the tool list - so
# small models "forget" how to use tools. /api/chat takes num_ctx per request (and a thinking switch).
def _ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style messages -> Ollama /api/chat messages (images as base64, tool arguments as objects)."""
    import json

    names: dict[str, str] = {}
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m.get("role") or "user"
        content = m.get("content")
        msg: dict[str, Any] = {"role": role}
        if isinstance(content, list):
            texts, images = [], []
            for p in content:
                if not isinstance(p, dict):
                    continue
                if p.get("type") == "text":
                    texts.append(p.get("text", ""))
                elif p.get("type") == "image_url":
                    url = (p.get("image_url") or {}).get("url", "")
                    if url.startswith("data:") and ";base64," in url:
                        images.append(url.split(";base64,", 1)[1])
            msg["content"] = "\n".join(t for t in texts if t)
            if images:
                msg["images"] = images
        else:
            msg["content"] = "" if content is None else str(content)
        if role == "assistant" and m.get("tool_calls"):
            calls = []
            for c in m["tool_calls"]:
                fn = c.get("function") or {}
                args = fn.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        args = {}
                names[c.get("id", "")] = fn.get("name", "")
                calls.append({"function": {"name": fn.get("name", ""), "arguments": args or {}}})
            msg["tool_calls"] = calls
        if role == "tool":
            name = names.get(m.get("tool_call_id", ""))
            if name:
                msg["tool_name"] = name
        out.append(msg)
    return out


def _ollama_stream(lines, on_text: Callable[[str], None]) -> dict[str, Any]:
    """Merge Ollama's streamed lines into the reply a non-streamed call returns."""
    import json

    text, calls = "", []
    for raw in lines:
        if not raw.strip():
            continue
        data = json.loads(raw.decode("utf-8", "replace"))
        if data.get("error"):
            return data
        message = data.get("message") or {}
        text += message.get("content") or ""
        calls += message.get("tool_calls") or []
        on_text(text)
    return {"message": {"content": text, "tool_calls": calls}}


def _ollama_post(spec: ProviderSpec, body: dict[str, Any], timeout: float, *, started: bool = False,
                 on_text: Callable[[str], None] | None = None) -> dict[str, Any]:
    import json
    import urllib.error
    import urllib.request

    from mewlith import local_llm

    req = urllib.request.Request(local_llm.ollama_url() + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  # nosec B310 - validated local address only
            data = _ollama_stream(r, on_text) if on_text else json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        msg = local_llm._ollama_error(exc)
        raise ProviderError(spec.id, msg, status=exc.code, transient=exc.code in (500, 502, 503)) from None
    except TimeoutError:  # socket.timeout is TimeoutError since Python 3.10
        raise ProviderError(spec.id, f"timed out after {int(timeout)} s - this model is too slow for this computer; "
                            "pick a smaller one in Settings > Offline AI (or raise LOCAL_AI_TIMEOUT)",
                            transient=False) from None
    except (urllib.error.URLError, ConnectionError, OSError) as exc:
        # Installed but not running (e.g. after a restart): start it once, as the user chose a local model.
        # Never on a hosted server: a signed-in visitor must not be able to start programs on the host.
        from mewlith import tenancy

        if not started and not tenancy.multiuser() and local_llm.ollama_binary():
            try:
                if local_llm.start_ollama().get("started"):
                    return _ollama_post(spec, body, timeout, started=True, on_text=on_text)
            except ValueError:
                pass
        hint = ("Ollama isn't running. Open Settings > Offline AI and click Start local AI."
                if local_llm.ollama_binary() else
                "Ollama isn't installed. Get the free installer at https://ollama.com/download.")
        raise ProviderError(spec.id, f"{hint} ({getattr(exc, 'reason', exc)})", transient=False) from None
    if data.get("error"):
        raise ProviderError(spec.id, str(data["error"])[:240])
    return data


def _ollama_body(spec: ProviderSpec, messages, model, *, tools, temperature, max_tokens,
                 for_tools: bool = False) -> dict[str, Any]:
    from mewlith import local_llm

    body: dict[str, Any] = {"model": model, "messages": _ollama_messages(messages), "stream": False,
                            **local_llm.request_options(model)}
    # Tool turns stay near-deterministic. Plain chat keeps the user's temperature.
    temp = local_llm.tool_temperature(temperature) if for_tools else temperature
    body["options"].update({"temperature": temp, "num_predict": max_tokens})
    if tools:
        body["tools"] = tools
    return body


def _ollama_complete(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout) -> str:
    from mewlith.local_llm import strip_thinking

    data = _ollama_post(spec, _ollama_body(spec, messages, model, tools=None, temperature=temperature,
                                           max_tokens=max_tokens), _timeout(spec, timeout))
    text = strip_thinking(str((data.get("message") or {}).get("content") or "")).strip()
    if not text:
        raise ProviderError(spec.id, "empty response", retryable=True)
    return text


def _messages_to_prompt(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for m in messages:
        role = str(m.get("role") or "user").capitalize()
        c = m.get("content", "")
        if isinstance(c, list):
            c = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict))
        parts.append(f"{role}: {c}")
    parts.append("Assistant:")
    return "\n\n".join(parts)


def _strip_think_tags(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>\s*", "", text or "", flags=re.S).strip()
    return cleaned or (text or "").strip()


def _ollama_generate_complete(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout) -> str:
    import json
    import urllib.error
    import urllib.request

    url = (spec.url() or "").strip()
    body = json.dumps({
        "model": model,
        "prompt": _messages_to_prompt(messages),
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Mewlith"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=_timeout(spec, timeout)) as resp:  # nosec B310 - fixed https registry URL
            data = json.loads(resp.read(4_000_000).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        raise ProviderError(spec.id, f"HTTP {exc.code}: {exc.reason}", status=exc.code) from None
    except Exception as exc:
        raise ProviderError(spec.id, f"{exc.__class__.__name__}: {exc}") from None
    text = _strip_think_tags(str(data.get("response") or ""))
    if not text:
        raise ProviderError(spec.id, "empty response")
    return text


def _iter_ollama_generate(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout):
    yield _ollama_generate_complete(spec, messages, model, key, temperature=temperature, max_tokens=max_tokens, timeout=timeout)


def _ollama_generate_turn(spec: ProviderSpec, messages, model, key, *, tools, native, temperature, max_tokens, timeout,
                          on_text=None) -> tuple[str, list[dict[str, Any]]]:
    text = _ollama_generate_complete(spec, messages, model, key, temperature=temperature, max_tokens=max_tokens, timeout=timeout)
    if on_text and text:
        on_text(text)
    calls: list[dict[str, Any]] = []
    if tools:
        from mewlith import toolcalls as tc

        clean, parsed = tc.parse_loose_calls(text, tc.specs_from_schemas(tools))
        if parsed:
            text = clean
            calls = [{**c, "provider": spec.id} for c in parsed]
    return text, calls


TRANSPORTS: dict[str, Callable[..., str]] = {"openai_compat": _openai_compat, "anthropic": _anthropic,
                                             "ollama": _ollama_complete, "ollama_generate": _ollama_generate_complete}


def complete(spec: ProviderSpec, messages, model: str, key: str, *, temperature: float | None = None,
             max_tokens: int | None = None, timeout: float | None = None) -> str:
    """Single call to one provider. Raises ProviderError on any failure."""
    fn = TRANSPORTS[spec.kind]
    try:
        return fn(
            spec, messages, model, key,
            temperature=config.temperature() if temperature is None else temperature,
            max_tokens=config.max_tokens() if max_tokens is None else max_tokens,
            timeout=config.timeout_s() if timeout is None else timeout,
        )
    except ProviderError:
        raise
    except Exception as exc:  # SDK errors: rate limit, 5xx, auth, timeout, connection
        raise _classify(spec.id, exc) from None

def _chain_first(first: Any, rest: Any):
    if first is not None:
        yield first
    yield from rest


def _iter_openai_compat(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout):
    if spec.id == "local":
        from mewlith import gguf_runtime, local_llm

        if not (config.env("LOCAL_LLM_URL") or local_llm._setting("local_llm_url") or "").strip() and gguf_runtime.ready():
            yield from gguf_runtime.iter_chat(messages, max_tokens=max_tokens, temperature=temperature,
                                              timeout=_timeout(spec, timeout))
            return
    extra: dict[str, Any] = {}
    if spec.id == "gemini" and "flash" in (model or "").lower():
        extra["extra_body"] = {"google": {"thinking_config": {"thinking_budget": 0}}}
    base = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens,
            "stream": True, **extra}
    send = lambda **kw: _openai_reply(spec, key, timeout, **kw)
    added = _extra_chat_body(spec, model, fast_chat=True) if spec.id != "gemini" else None
    try:
        stream = _fast_chat_call(spec, model, send, base) if added else send(**base)
        first = next(iter(stream), None) if added else None
    except Exception as exc:
        # Some servers accept the request and only reject the option when the stream starts.
        if not added or _status_of(exc) not in (400, 422):
            raise
        _THINKING_OFF_REJECTED.add((spec.id, model))
        stream, first, added = send(**base), None, None
    yielded = False
    chunks = stream if not added else _chain_first(first, stream)
    reasoning_parts: list[str] = []
    for chunk in chunks:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        if not delta:
            continue
        tok = getattr(delta, "content", None)
        if isinstance(tok, str) and tok:
            yielded = True
            yield tok
        else:
            r = getattr(delta, "reasoning_content", None)
            if isinstance(r, str) and r:
                reasoning_parts.append(r)
    if not yielded and reasoning_parts:
        yield "".join(reasoning_parts).strip()


def _iter_anthropic(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout):
    import anthropic

    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0,
                                 **({"http_client": _hc} if (_hc := _pooled_http(spec, "https://api.anthropic.com", timeout)) is not None else {}))
    system, msgs = _to_anthropic(messages)
    kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": msgs}
    if system:
        kwargs["system"] = system
    with client.messages.stream(**kwargs) as stream:
        for text in stream.text_stream:
            if text:
                yield text


def _iter_ollama(spec: ProviderSpec, messages, model, key, *, temperature, max_tokens, timeout):
    import json
    import urllib.request

    from mewlith import local_llm

    body = _ollama_body(spec, messages, model, tools=None, temperature=temperature, max_tokens=max_tokens)
    body["stream"] = True
    req = urllib.request.Request(local_llm.ollama_url() + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=_timeout(spec, timeout)) as r:  # noqa: S310  # nosec B310
        for raw in r:
            if not raw:
                continue
            try:
                data = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            tok = (data.get("message") or {}).get("content")
            if isinstance(tok, str) and tok:
                yield tok


STREAM_TRANSPORTS: dict[str, Callable[..., Any]] = {
    "openai_compat": _iter_openai_compat,
    "anthropic": _iter_anthropic,
    "ollama": _iter_ollama,
    "ollama_generate": _iter_ollama_generate,
}


def iter_complete(spec: ProviderSpec, messages, model: str, key: str, *, temperature: float | None = None,
                  max_tokens: int | None = None, timeout: float | None = None):
    """Stream text chunks from one provider. Raises ProviderError on failure."""
    fn = STREAM_TRANSPORTS[spec.kind]
    try:
        yield from fn(
            spec, messages, model, key,
            temperature=config.temperature() if temperature is None else temperature,
            max_tokens=config.max_tokens() if max_tokens is None else max_tokens,
            timeout=config.timeout_s() if timeout is None else timeout,
        )
    except ProviderError:
        raise
    except Exception as exc:
        raise _classify(spec.id, exc) from None



# ---------------------------------------------------------------------------
# Agent turns (tool calling)
# ---------------------------------------------------------------------------
def _openai_stream(stream, on_text: Callable[[str], None]) -> Any:
    """Merge streamed chunks into the message a non-streamed call returns (text + tool calls)."""
    from types import SimpleNamespace as NS

    text, calls, latest = "", [], {}
    with stream:
        for chunk in stream:
            delta = chunk.choices[0].delta if chunk.choices else None
            if delta is None:
                continue
            text += delta.content or ""
            for part in delta.tool_calls or []:
                fn = part.function
                call = latest.get(part.index)
                # Gemini can send several complete calls under one index: a new id with a name is a new call.
                if call is None or (fn and fn.name and part.id and part.id != call.id):
                    call = latest[part.index] = NS(id=part.id, function=NS(name="", arguments=""), extra_content=None)
                    calls.append(call)
                if fn:
                    call.function.name = call.function.name or fn.name or ""
                    call.function.arguments += fn.arguments or ""
                call.extra_content = (part.model_extra or {}).get("extra_content") or call.extra_content
            on_text(text)
    return NS(content=text, tool_calls=calls)


def _openai_turn(spec: ProviderSpec, messages, model, key, *, tools, native, temperature, max_tokens, timeout,
                 on_text=None):
    from mewlith import toolcalls as tc

    kwargs: dict[str, Any] = {"model": model, "temperature": temperature, "max_tokens": max_tokens}
    if native and tools:
        kwargs["messages"] = tc.render_openai(messages, provider=spec.id)
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    else:
        kwargs["messages"] = tc.render_text(messages, tools)
    if on_text:
        message = _openai_stream(_openai_reply(spec, key, timeout, stream=True, **kwargs), on_text)
    else:
        resp = _openai_reply(spec, key, timeout, **kwargs)
        message = resp.choices[0].message if resp.choices else None
    if not message:
        raise ProviderError(spec.id, "empty response")
    text, calls = tc.parse_openai_message(message)
    if spec.local and text:
        from mewlith.local_llm import strip_thinking

        text = strip_thinking(text)
    for c in calls:
        c["provider"] = spec.id  # a provider-specific "extra" (Gemini signature) is only replayed to it
    return text, calls


def _anthropic_turn(spec: ProviderSpec, messages, model, key, *, tools, native, temperature, max_tokens, timeout,
                    on_text=None):
    import anthropic

    from mewlith import toolcalls as tc

    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0, **({"http_client": _hc} if (_hc := _pooled_http(spec, "https://api.anthropic.com", timeout)) is not None else {}))
    if native and tools:
        system, msgs = tc.render_anthropic(messages, _to_anthropic)
    else:
        system, msgs = _to_anthropic(tc.render_text(messages, tools))
    kwargs: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "messages": msgs}
    if system:
        kwargs["system"] = system
    if native and tools:
        kwargs["tools"] = tc.anthropic_tools(tools)
    if on_text:
        with client.messages.stream(**kwargs) as stream:
            for _ in stream:
                on_text("".join(b.text for b in stream.current_message_snapshot.content if b.type == "text"))
            resp = stream.get_final_message()
    else:
        resp = client.messages.create(**kwargs)
    text, calls = "", []
    for b in resp.content:
        if getattr(b, "type", "") == "text":
            text += b.text
        elif getattr(b, "type", "") == "tool_use":
            calls.append({"id": b.id, "name": b.name, "arguments": dict(b.input or {})})
    return text.strip(), calls


def _local_tool_name(name: str) -> str:
    """Small models sometimes prefix the tool (``functions.remember``)."""
    name = str(name or "").strip()
    for prefix in ("functions.", "tools.", "tool."):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name


def _ollama_turn(spec: ProviderSpec, messages, model, key, *, tools, native, temperature, max_tokens, timeout,
                 on_text=None):
    from mewlith import toolcalls as tc
    from mewlith.local_llm import strip_thinking

    if native and tools:
        msgs, send_tools = tc.render_openai(messages, provider=spec.id), tools
    else:
        msgs, send_tools = tc.render_text(messages, tools), None
    body = _ollama_body(spec, msgs, model, tools=send_tools, temperature=temperature, max_tokens=max_tokens,
                        for_tools=bool(tools))
    body["stream"] = bool(on_text)
    data = _ollama_post(spec, body, _timeout(spec, timeout), on_text=on_text)
    message = data.get("message") or {}
    text = strip_thinking(str(message.get("content") or "")).strip()
    calls = []
    for c in message.get("tool_calls") or []:
        fn = (c or {}).get("function") or {}
        name = _local_tool_name(fn.get("name") or "")
        if name:
            calls.append({"id": c.get("id") or tc.new_id(), "name": name,
                          "arguments": tc._args(fn.get("arguments")), "provider": spec.id})
    if not calls and text and tools:
        # Qwen-class models often write the call as JSON in the reply instead of a native tool_call.
        clean, parsed = tc.parse_loose_calls(text, tc.specs_from_schemas(tools))
        if parsed:
            text = clean
            calls = [{**c, "provider": spec.id} for c in parsed]
    return text, calls


TURN_TRANSPORTS: dict[str, Callable[..., tuple[str, list]]] = {"openai_compat": _openai_turn, "anthropic": _anthropic_turn,
                                                               "ollama": _ollama_turn, "ollama_generate": _ollama_generate_turn}


def complete_turn(spec: ProviderSpec, messages, model: str, key: str, *, tools: list[dict[str, Any]] | None,
                  native: bool, temperature: float | None = None, max_tokens: int | None = None,
                  timeout: float | None = None,
                  on_text: Callable[[str], None] | None = None) -> tuple[str, list[dict[str, Any]]]:
    """One agent step on one provider -> (text, native_tool_calls). Raises ProviderError.

    With ``on_text`` the reply is streamed: it gets the text so far on every chunk, and the timeout covers
    silence only, so a slow model that is still writing is never cut off."""
    fn = TURN_TRANSPORTS[spec.kind]
    for attempt in (1, 2):  # reasoning models occasionally return nothing: retry the same model once
        try:
            text, calls = fn(spec, messages, model, key, tools=tools, native=native,
                             temperature=config.temperature() if temperature is None else temperature,
                             max_tokens=config.agent_max_tokens() if max_tokens is None else max_tokens,
                             timeout=config.timeout_s() if timeout is None else timeout,
                             **({"on_text": on_text} if on_text else {}))
        except TurnStopped:
            raise
        except ProviderError as exc:
            if attempt == 1 and "empty response" in str(exc):
                continue
            raise
        except Exception as exc:
            raise _classify(spec.id, exc) from None
        if text or calls:
            return text, calls
    raise ProviderError(spec.id, "empty response")


def _iter_openai_turn(spec: ProviderSpec, messages, model, key, *, tools, native, temperature, max_tokens, timeout):
    """Streaming agent step. Yields {"type": "delta", "text"} for reply text as it arrives and
    {"type": "tool"} as soon as a native tool call starts, then {"type": "result", "text", "calls"}."""
    from mewlith import toolcalls as tc

    kwargs: dict[str, Any] = {"model": model, "temperature": temperature, "max_tokens": max_tokens, "stream": True}
    if native and tools:
        kwargs["messages"] = tc.render_openai(messages, provider=spec.id)
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"
    else:
        kwargs["messages"] = tc.render_text(messages, tools)
    stream = _openai_reply(spec, key, timeout, **kwargs)
    parts: list[str] = []
    reasoning: list[str] = []
    slots: dict[int, dict[str, Any]] = {}
    for chunk in stream:
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue
        delta = getattr(choices[0], "delta", None)
        if not delta:
            continue
        for i, tcd in enumerate(getattr(delta, "tool_calls", None) or []):
            idx = getattr(tcd, "index", None)
            idx = i if idx is None else int(idx)
            slot = slots.setdefault(idx, {"id": "", "name": "", "arguments": "", "extra": None})
            if not slots[idx].get("started"):
                slot["started"] = True
                yield {"type": "tool"}
            if getattr(tcd, "id", None):
                slot["id"] = tcd.id
            fn = getattr(tcd, "function", None)
            if fn is not None:
                if getattr(fn, "name", None):
                    slot["name"] += fn.name
                if getattr(fn, "arguments", None):
                    slot["arguments"] += fn.arguments
            extra = getattr(tcd, "extra_content", None) or (getattr(tcd, "model_extra", None) or {}).get("extra_content")
            if isinstance(extra, dict):
                slot["extra"] = extra
        tok = getattr(delta, "content", None)
        if isinstance(tok, str) and tok:
            parts.append(tok)
            if not slots:
                yield {"type": "delta", "text": tok}
        else:
            r = getattr(delta, "reasoning_content", None)
            if isinstance(r, str) and r:
                reasoning.append(r)
    text = "".join(parts).strip()
    if not text and not slots and reasoning:
        text = "".join(reasoning).strip()
    if spec.local and text:
        from mewlith.local_llm import strip_thinking

        text = strip_thinking(text)
    calls = []
    for idx in sorted(slots):
        slot = slots[idx]
        if not slot["name"]:
            continue
        call = {"id": slot["id"] or tc.new_id(), "name": slot["name"], "arguments": tc._args(slot["arguments"]),
                "provider": spec.id}
        if isinstance(slot.get("extra"), dict):
            call["extra"] = slot["extra"]
        calls.append(call)
    if not text and not calls:
        raise ProviderError(spec.id, "empty response", retryable=True)
    yield {"type": "result", "text": text, "calls": calls}


def iter_complete_turn(spec: ProviderSpec, messages, model: str, key: str, *, tools: list[dict[str, Any]] | None,
                       native: bool, temperature: float | None = None, max_tokens: int | None = None,
                       timeout: float | None = None):
    """Streaming version of complete_turn for OpenAI-compatible providers. Other providers (and a
    stream the server refuses before sending anything) fall back to the normal non-streaming step,
    so the result is always the same shape as complete_turn."""
    temperature = config.temperature() if temperature is None else temperature
    max_tokens = config.agent_max_tokens() if max_tokens is None else max_tokens
    timeout = config.timeout_s() if timeout is None else timeout
    if spec.kind == "openai_compat":
        sent = False
        try:
            for ev in _iter_openai_turn(spec, messages, model, key, tools=tools, native=native,
                                        temperature=temperature, max_tokens=max_tokens, timeout=timeout):
                sent = True
                yield ev
            return
        except ProviderError:
            if sent:
                raise
        except Exception as exc:
            if sent:
                raise _classify(spec.id, exc) from None
    text, calls = complete_turn(spec, messages, model, key, tools=tools, native=native, temperature=temperature,
                                max_tokens=max_tokens, timeout=timeout)
    if text:
        yield {"type": "delta", "text": text}
    yield {"type": "result", "text": text, "calls": calls}
