"""The v4 "Cousin" router: one ``ask()`` call, many AIs, automatic failover.

Order of attempts
-----------------
1. ``prefer`` (per call) or ``AI_PROVIDER`` from the environment, if it has a key.
2. The provider recommended for the task (``recommend_provider``).
3. Every other configured provider by ``priority``.

Providers without a key are never tried. When the request needs vision (an image
is attached, or ``need_vision=True``) providers with ``supports_vision=False``
are skipped. Any failure (rate limit, 5xx, auth, timeout, empty reply, bad
model id) moves on to the next provider; the result lists everything tried.
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from mewlith import config
from mewlith import providers as _prov
from mewlith.providers import REGISTRY, ProviderError, ProviderSpec, complete, has_images

log = logging.getLogger("mewlith.router")
log.addHandler(logging.NullHandler())

# ---------------------------------------------------------------------------
# Task heuristic
# ---------------------------------------------------------------------------
VISION_HINTS = re.compile(
    r"\b(screenshot|screen ?shot|on my screen|what'?s on (my|the) screen|image|photo|picture|pic|ocr|"
    r"read (this|the) (text|receipt|doc)|diagram|chart|ui|ux|design|mockup|logo|figma|camera|scan)\b",
    re.I,
)
CODE_HINTS = re.compile(
    r"\b(code|coding|bug|debug|stack ?trace|traceback|refactor|function|class|api|regex|sql|python|"
    r"javascript|typescript|rust|java|c\+\+|dockerfile|kubernetes|unit test|algorithm|architecture|"
    r"prove|reason|analy[sz]e|plan|essay|report|security review|threat model)\b",
    re.I,
)


def classify_task(task_hint: str | None, *, has_image: bool = False) -> str:
    """Return ``"vision"``, ``"code"`` (deep/long reasoning) or ``"chat"`` (quick)."""
    hint = task_hint or ""
    if has_image or VISION_HINTS.search(hint):
        return "vision"
    if CODE_HINTS.search(hint) or len(hint) > 600:
        return "code"
    return "chat"


def _rank(spec: ProviderSpec, task: str) -> tuple:
    if task == "vision":
        return (-spec.strength, spec.priority)
    if task == "code":
        return (-spec.strength, -spec.speed, spec.priority)
    return (-spec.speed, spec.priority)  # quick chat: fastest first


def recommend_provider(task_hint: str = "", *, has_image: bool = False,
                       keys: dict[str, str] | None = None, only_configured: bool = True) -> str | None:
    """Best provider id for a task hint (among configured providers by default)."""
    task = classify_task(task_hint, has_image=has_image)
    pool = [p for p in REGISTRY.values() if not only_configured or p.key(keys)]
    if task == "vision":
        pool = [p for p in pool if p.supports_vision]
    if not pool:
        return None
    return sorted(pool, key=lambda p: _rank(p, task))[0].id


# ---------------------------------------------------------------------------
# Retries: a busy model (429/5xx/timeout) gets a couple more tries before failover
# ---------------------------------------------------------------------------
MAX_WAIT_S = 3.0  # longest single wait; a longer Retry-After means "fail over now"
_sleep = time.sleep  # tests replace this


def retry_count() -> int:
    try:
        return max(0, min(5, int(config.env("MEWLITH_RETRIES", "1") or 1)))
    except ValueError:
        return 1


def retry_budget_s() -> float:
    try:
        return max(0.0, float(config.env("MEWLITH_RETRY_BUDGET_S", "8") or 8))
    except ValueError:
        return 8.0


def backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """Wait before retry ``attempt`` (1, 2, ...): Retry-After if given, else exponential + jitter."""
    if retry_after is not None:
        return min(max(retry_after, 0.0), MAX_WAIT_S)
    base = 0.5 * (2 ** (attempt - 1))
    return min(base + random.uniform(0, base / 2), MAX_WAIT_S)  # nosec B311 - jitter, not security


class _Budget:
    def __init__(self) -> None:
        self.left = retry_budget_s()


def _call(fn: Callable[[], Any], budget: _Budget, *, has_fallback: bool = False) -> Any:
    """Run one provider call, retrying the same model on transient errors (with backoff).

    When another provider is available as a fallback, 429 (rate-limit) and timeouts fail over
    immediately (0 retries) instead of sleeping and making the user wait.
    """
    tries = retry_count()
    attempt = 0
    while True:
        attempt += 1
        try:
            return fn()
        except ProviderError as exc:
            exc.attempts = attempt
            if not getattr(exc, "transient", False) or attempt > tries:
                raise
            if _prov.timed_out(exc):
                raise  # it was silent for the whole wait: never make the user sit through it twice
            if has_fallback and (exc.status == 429 or exc.status is None):
                raise  # fail over immediately on rate limit or timeout when a backup provider exists
            if exc.retry_after is not None and exc.retry_after > MAX_WAIT_S:
                raise  # the provider asked for a long pause: switch model/provider instead
            wait = backoff_delay(attempt, exc.retry_after)
            if wait > budget.left:
                raise
            budget.left -= wait
            log.info("%s busy (%s); retry %d in %.1fs", exc.provider, exc.status or "timeout", attempt, wait)
            _sleep(wait)


# ---------------------------------------------------------------------------
# ask()
# ---------------------------------------------------------------------------
class NoProviderError(RuntimeError):
    """No provider with a key (or none that supports vision) is available."""


FREE_BACKUP_HINT = ("Add a free backup key so one provider can't stop you: Gemini "
                    "(https://aistudio.google.com/apikey -> GEMINI_API_KEY) or Groq "
                    "(https://console.groq.com/keys -> GROQ_API_KEY).")


def explain_failures(tried: list[dict[str, Any]]) -> list[str]:
    """Plain-language lines (one per provider) plus what to do. Never contains key material."""
    by: dict[str, list[dict[str, Any]]] = {}
    for t in tried:
        if not t.get("ok"):
            by.setdefault(t["provider"], []).append(t)
    lines: list[str] = []
    for pid, ts in by.items():
        spec = REGISTRY.get(pid)
        label = spec.label if spec else pid
        signup = spec.signup_url if spec else ""
        env = (spec.env_keys[0] if spec.env_keys else "a local model") if spec else "the API key"
        missing = list(dict.fromkeys(t["model"] for t in ts if t.get("missing")))
        busy = [t for t in ts if t.get("transient")]
        if any(t.get("status") in (401, 403) for t in ts):
            bad = next(t for t in ts if t.get("status") in (401, 403))
            if spec and spec.local:
                # A local server has no key to remake; never answer an offline
                # failure with a cloud sign-up referral.
                lines.append(f"{label}: the local server refused the request ({bad['status']}) on model "
                             f"{bad['model']}. Check it is running on this computer, or pick a downloaded "
                             "model in Settings > Offline AI and press Test.")
                continue
            lines.append(f"{label}: the key was rejected ({bad['status']}) on model {bad['model']} - it is wrong, "
                         f"expired or has no access. Make a new key{' at ' + signup if signup else ''} and put it "
                         f"in {env}.")
            continue
        if busy:
            codes = "/".join(sorted({str(t.get("status") or "timeout") for t in busy}))
            n = max(t.get("attempts", 1) for t in busy) - 1
            models = ", ".join(dict.fromkeys(t["model"] for t in busy))
            what = "rate limit" if codes == "429" else "provider busy / overloaded"
            again = (f"retried {n} time{'s' if n != 1 else ''} with backoff" if n else "not retried")
            lines.append(f"{label}: {codes} = {what} (not your key) on {models} - {again}, then moved on. "
                         "Try again in a minute.")
        if missing and spec and spec.local:
            lines.append(f"{label}: {', '.join(missing)} is not downloaded on this computer yet. Download it (or pick "
                         "one you already have) in Settings > Offline AI, then press Test.")
            continue
        if missing:
            env_hint = spec.model_env if spec and spec.model_env else "the model setting"
            lines.append(f"{label}: model not available to this key (404) - tried {', '.join(missing)}. "
                         f"Run `mewlith doctor` (or Settings -> Test keys) to see which models answer, then set "
                         f"{env_hint} to one of them.")
        if not busy and not missing:
            last = ts[-1]
            lines.append(f"{label}: {last.get('error', 'failed')} (model {last['model']}).")
    if _offline():
        if any(REGISTRY.get(t["provider"]) and REGISTRY[t["provider"]].local for t in tried):
            lines.append("Small local models sometimes stumble: try again, split the task into smaller steps, or pick "
                         "a bigger model in Settings > Offline AI.")
        return lines
    configured_free = {p.id for p in REGISTRY.values() if p.free_tier and p.key() and not p.local}
    if not ({"gemini", "groq"} & configured_free):
        lines.append(FREE_BACKUP_HINT)
    return lines


class AllProvidersFailed(RuntimeError):
    def __init__(self, tried: list[dict[str, Any]]):
        self.tried = tried
        self.hints = explain_failures(tried)
        detail = "; ".join(f"{t['provider']}/{t.get('model', '?')}: {t.get('error', '?')}" for t in tried if not t.get("ok"))
        super().__init__("All AI providers failed.\n" + "\n".join(f"- {h}" for h in self.hints)
                         + (f"\n(details: {detail})" if detail else ""))

    def structured(self) -> dict[str, Any]:
        """Classify provider failures into a structured, actionable Doctor error payload."""
        from mewlith import offline_doctor

        errs = " ".join(str(t.get("error", "")) for t in self.tried if not t.get("ok")).lower()
        code = "all_providers_failed"
        if not self.tried:
            code = "no_online_keys"
        elif any(k in errs for k in ("401", "403", "unauthorized", "invalid api key", "invalid_api_key")):
            code = "online_auth_failed"
        elif any(k in errs for k in ("429", "rate limit", "rate_limit", "quota")):
            code = "online_rate_limited"
        elif "kimi-vl" in errs or "vision" in errs and "local" in errs:
            code = "vision_only_model"
        elif "model_missing" in errs or "no offline model" in errs:
            code = "model_missing"
        elif "engine_missing" in errs or "llama-server" in errs:
            code = "engine_missing"
        elif any(k in errs for k in ("timeout", "timed out")):
            code = "reply_timeout"
        elif any(k in errs for k in ("connection", "dns", "unreachable", "name or service not known")):
            code = "online_unreachable"
        detail = "; ".join(
            f"{t.get('provider', '?')}/{t.get('model', '?')}: {t.get('error', '?')}"
            for t in self.tried if not t.get("ok")
        )
        return offline_doctor.structured_error(
            code,
            detail=detail or str(self),
            context={"tried_count": len(self.tried)},
        )



class FailoverPaused(AllProvidersFailed):
    """Automatic switching is off (Settings > AI providers > Free AI): stop and ask before the next provider."""

    def __init__(self, tried: list[dict[str, Any]], frm: str, to: str, reason: str):
        self.frm, self.to, self.reason = frm, to, reason
        super().__init__(tried)
        name = lambda x: REGISTRY[x].label if x in REGISTRY else x  # noqa: E731
        self.args = (f"{name(frm)} {reason}. Automatic switching is off, so Mewlith stopped here. Press Retry to "
                     f"continue with {name(to)}, or switch on 'Automatically switch to your next AI provider' in "
                     f"Settings > AI providers > Free AI.",)


def _switch_gate(tried: list[dict[str, Any]], spec: ProviderSpec) -> None:
    """Before moving on to another provider: ask (stop) when the person said no to automatic switching."""
    failed = [t for t in tried if not t.get("ok") and t["provider"] != spec.id
              and "skipped" not in str(t.get("error", ""))]  # a provider skipped unasked is not a switch
    if not failed:
        return
    from mewlith import free_router

    if not free_router.auto_failover():
        last = failed[-1]
        raise FailoverPaused(tried, last["provider"], spec.id, free_router.reason_for(last.get("status")))


def _switch_note(tried: list[dict[str, Any]], spec: ProviderSpec) -> dict[str, str]:
    """'Switched to Groq (Gemini limit reached)' after a failover, logged in the Free AI usage panel."""
    failed = [t for t in tried if not t.get("ok") and t["provider"] != spec.id]
    if not failed:
        return {}
    from mewlith import free_router

    return {"switch": free_router.note_switch(failed[-1]["provider"], spec.id, free_router.reason_for(failed[-1].get("status")))}


def _count(spec: ProviderSpec, ok: bool, status: int | None = None) -> None:
    from mewlith import free_router
    from mewlith.providers import _FREE_ROUTER_IDS

    if spec.id in _FREE_ROUTER_IDS:
        free_router.record(spec.id, ok, status)


@dataclass
class Answer:
    text: str
    provider: str
    model: str
    task: str
    tried: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"text": self.text, "provider": self.provider, "model": self.model,
                "task": self.task, "tried": self.tried}


def _order_index(pid: str) -> int:
    """Position in the user's saved provider order (Settings page); unknown = after."""
    try:
        from mewlith import settings

        order = settings.get("provider_order") or []
    except Exception:
        order = []
    return order.index(pid) if pid in order else len(order) + 100


def _no_provider_message() -> str:
    from mewlith import local_llm

    if local_llm.offline():
        return ("Offline mode is on, but no model is ready on this computer yet. Open Settings > Offline AI, "
                "download a model that fits this PC, and press Test (Offline AI Doctor checks the model "
                "already chosen). You do not need to install Ollama, and no cloud key is needed.")
    return ("No AI is set up yet. Turn on Free public AI in Settings > AI providers (no sign-up, but those "
            "services may keep what you send), add your own key (e.g. GEMINI_API_KEY, GROQ_API_KEY or "
            "OPENROUTER_API_KEY), or download a free model in Settings > Offline AI (docs/OFFLINE.md).")


def plan_order(*, need_vision: bool, prefer: str | None, task: str,
               keys: dict[str, str] | None = None, local_first: bool = False,
               need_tools: bool = False) -> list[ProviderSpec]:
    from mewlith import keyless

    configured = [p for p in REGISTRY.values() if p.key(keys) and p.id != keyless.AUTO_ID]
    from mewlith import local_llm

    if local_llm.offline():  # Offline mode: only AI that runs on this computer
        configured = [p for p in configured if p.local]
        if not local_llm.ollama_requested() and prefer != "ollama":
            # Ollama is only *implicitly* configured because Offline is on. Try it
            # only when it is actually there: never ahead of a ready built-in
            # model, and not at all when it is not running with a model (that
            # used to fail slowly and read as "local AI is broken").
            if any(p.id == "local" for p in configured):
                configured = [p for p in configured if p.id != "ollama"]
            elif any(p.id == "ollama" for p in configured):
                try:
                    ollama = local_llm.ollama_status()
                    ready = bool(ollama.get("running")
                                 and any(m.get("name") for m in ollama.get("models") or []))
                except Exception:  # noqa: BLE001 - a failed probe means "not ready"
                    ready = False
                if not ready:
                    configured = [p for p in configured if p.id != "ollama"]
    if need_vision:
        configured = [p for p in configured if p.supports_vision]
    if need_tools:
        configured = [p for p in configured if p.supports_tools]
    by_priority = sorted(configured, key=lambda p: (_order_index(p.id), p.priority))
    order: list[ProviderSpec] = []

    pref = (prefer or config.ai_provider() or "auto").lower()
    if pref != "auto" and pref in REGISTRY and REGISTRY[pref] in configured:
        order.append(REGISTRY[pref])

    if local_first:  # built-in, Ollama, LM Studio / custom, then free cloud, then paid (ai_tasks.LOCAL_FIRST)
        from mewlith import ai_tasks

        return _place_keyless(_free_router_shape(order + [p for p in sorted(configured, key=ai_tasks.picker_key) if p not in order],
                                                pinned=len(order), local_first=True), prefer)

    custom = any(_order_index(p.id) < 100 for p in configured)
    rec_pool = sorted(configured, key=lambda p: _rank(p, task))
    pinned = len(order)
    if rec_pool and rec_pool[0] not in order and not custom:  # a saved provider order wins over the heuristic
        order.append(rec_pool[0])
    order += [p for p in by_priority if p not in order]
    shaped = _free_router_shape(order, pinned=pinned, saved_order=custom, local_first=False)
    return _place_keyless(shaped, prefer)


def _place_keyless(order: list[ProviderSpec], prefer: str | None) -> list[ProviderSpec]:
    """Keyless public providers are a last resort, unless the user picked one (or Free Keyless).

    They stay after the user's own providers and local models so existing routing is unchanged,
    and they are dropped while cooling down after a rate limit or outage, unless nothing else
    is left (then they are tried anyway).
    """
    from mewlith import keyless

    keyed = [p for p in order if keyless.is_keyless(p.id)]
    if not keyed:
        return order
    rest = [p for p in order if not keyless.is_keyless(p.id)]
    rank = {pid: i for i, pid in enumerate(keyless.KEYLESS_ORDER)}
    keyed.sort(key=lambda p: rank.get(p.id, 99))
    pref = (prefer or "").lower()
    # Public services may keep what is sent, so they are only used when the person allowed them, or
    # picked one (or Free Keyless) themselves. Never as a silent fallback from their own providers.
    if not keyless.allowed() and pref != keyless.AUTO_ID and pref not in rank:
        return rest
    if pref == keyless.AUTO_ID:
        return keyed + rest
    if pref in rank:
        keyed.sort(key=lambda p: (p.id != pref, rank.get(p.id, 99)))
        return keyed + rest
    fresh = [p for p in keyed if not keyless.provider_cooling(p.id)]
    if not rest:
        return fresh or keyed
    return rest + fresh


def _free_router_shape(order: list[ProviderSpec], *, pinned: int, saved_order: bool = False,
                       local_first: bool = False) -> list[ProviderSpec]:
    """Mewlith free router order and the paid guard.

    When online (offline is off), fast free cloud providers with headroom come before local AI so
    online chat never stalls waiting for a local model to load. When offline or local_first is set,
    local AI stays first. A provider explicitly picked by the user or saved in provider_order stays first.
    A job that starts on a free or local provider never fails over into a paid one unless allowed."""
    from mewlith import free_router

    try:
        if free_router.added() or not saved_order:
            head, rest = order[:pinned], order[pinned:]
            order = head + sorted(rest, key=lambda s: free_router.tier_of(s, local_first=local_first))
        if order and (order[0].free_tier or order[0].local):
            allowed = free_router.paid_allowed()
            order = [p for p in order if p.free_tier or p.local or p.id in allowed]
    except Exception:  # noqa: BLE001 - a broken keychain must never stop chat
        log.warning("free router ordering skipped", exc_info=True)
    return order


def _ai_tasks_local_first(ai_task: str | None) -> bool:
    from mewlith import ai_tasks

    return ai_tasks.local_first(ai_task)


def _model_id(model: str | None) -> str | None:
    """A model id from the chat box, or None when it is blank or not an id."""
    if not isinstance(model, str):
        return None
    from mewlith.ai_tasks import MODEL_RE

    chosen = model.strip()
    return chosen if chosen and MODEL_RE.fullmatch(chosen) else None


def _resolved_job(ai_task: str | None, need_vision: bool) -> tuple[str | None, str | None]:
    """Provider and model for a job.

    Chat and Assistant are one box. When one of those jobs has a model and the other is still
    Automatic, the chosen model is used for both, so a model saved under either name answers
    the same conversation.
    """
    from mewlith import ai_tasks

    if need_vision:
        vision_prov, vision_model = ai_tasks.pick("vision")
        if vision_prov:
            return vision_prov, vision_model
    prov, model = ai_tasks.pick(ai_task) if ai_task else (None, None)
    if model or ai_task not in ("chat", "agent"):
        return prov, model
    other = "agent" if ai_task == "chat" else "chat"
    other_prov, other_model = ai_tasks.pick(other)
    if other_model and (prov in (None, other_prov) or other_prov is None):
        return prov or other_prov, other_model
    return prov, model


def task_choice(ai_task: str | None, need_vision: bool, prefer: str | None,
                model: str | None = None) -> tuple[str | None, str | None]:
    """The provider to try first and the model to try first.

    An explicit ``prefer`` (the chat box) wins for the provider. An explicit ``model`` is tried
    first on that provider, for both a plain reply and an assistant step. Otherwise the job's
    pick is used; a picture uses the vision pick when one is set.
    """
    explicit = _model_id(model)
    prov, chosen = _resolved_job(ai_task, need_vision)
    if prefer and prefer.lower() != "auto":
        if explicit:
            return prefer, explicit
        if chosen and prov in (None, prefer):
            return prefer, chosen
        return prefer, None
    if explicit and prov:
        return prov, explicit
    return prov, chosen



def _keyless_rotate(spec: ProviderSpec, exc: Exception) -> bool:
    from mewlith import keyless

    return spec.id in keyless.ROTATE_ON_429 and getattr(exc, "status", None) == 429


def _keyless_failed(spec: ProviderSpec, model: str, exc: Exception) -> None:
    from mewlith import keyless

    if not keyless.is_keyless(spec.id):
        return
    status = getattr(exc, "status", None)
    if status in (402, 429) or status is None or (isinstance(status, int) and status >= 500) or status in (401, 403):
        keyless.cool_down(spec.id, model, status=status, retry_after=getattr(exc, "retry_after", None))


def _with_model(models: list[str], spec: ProviderSpec, first: str | None, pref: str | None) -> list[str]:
    if first and pref == spec.id and not _prov.is_unavailable(spec.id, first):
        return [first, *[m for m in models if m != first]]
    return models


def ask(messages: list[dict[str, Any]] | str, *, need_vision: bool = False, prefer: str | None = None,
        task_hint: str | None = None, keys: dict[str, str] | None = None, system: str | None = None,
        transport: Callable[..., str] = complete, careful: bool = False, ai_task: str | None = "chat",
        model: str | None = None, **gen: Any) -> Answer:
    """Send ``messages`` to the best available AI, failing over until one answers.

    ``keys`` lets a client pass per-request BYOK keys ({provider_id: key}); they are
    used for this call only and never logged. ``ai_task`` names the job (see mewlith/ai_tasks.py)
    whose provider and model from Settings are tried first.
    """
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    msgs = list(messages)
    if system and not any(m.get("role") == "system" for m in msgs):
        msgs.insert(0, {"role": "system", "content": system})

    image = has_images(msgs)
    need_vision = need_vision or image
    if task_hint is None:
        last_user = next((m for m in reversed(msgs) if m.get("role") == "user"), {})
        c = last_user.get("content", "")
        task_hint = c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    task = "vision" if need_vision else classify_task(task_hint)
    prefer, first_model = task_choice(ai_task, need_vision, prefer, model)

    order = plan_order(need_vision=need_vision, prefer=prefer, task=task, keys=keys,
                       local_first=_ai_tasks_local_first(ai_task))
    if not order:
        if need_vision and any(p.key(keys) for p in REGISTRY.values()):
            raise NoProviderError("This needs a vision-capable AI, but none of your configured providers support images.")
        raise NoProviderError(_no_provider_message())

    tried: list[dict[str, Any]] = []
    budget = _Budget()
    for spec in order:
        # Within one provider: the (env-overridable) model for the task first, then that
        # provider's ordered fallbacks; a model that is missing for this key (404/410) is
        # remembered for an hour so later requests go straight to one that works.
        if careful and need_vision:  # e.g. office_review: a stronger vision model first
            role = "review"
        elif need_vision:
            role = "vision"
        else:
            role = "strong" if task == "code" else "text"
        models = _with_model(spec.models(role), spec, first_model, prefer)
        if not models:
            tried.append({"provider": spec.id, "model": ", ".join(spec.all_models(role)[:4]), "ok": False,
                          "status": 404, "missing": True, "ms": 0,
                          "error": "every model returned 404 in the last hour - skipped"})
            continue
        _switch_gate(tried, spec)
        for model in models:
            t0 = time.monotonic()
            try:
                text = _call(lambda: transport(spec, msgs, model, spec.key(keys), **gen), budget, has_fallback=len(order) > 1)
            except ProviderError as exc:
                _count(spec, False, exc.status)
                missing = _prov.model_missing(exc)
                if missing:
                    _prov.mark_unavailable(spec.id, model)
                tried.append({"provider": spec.id, "model": model, "ok": False, "status": exc.status,
                              "missing": missing, "transient": bool(getattr(exc, "transient", False)),
                              "attempts": getattr(exc, "attempts", 1), "error": str(exc).split(": ", 1)[-1][:200],
                              "ms": int((time.monotonic() - t0) * 1000)})
                log.warning("provider %s/%s failed (%s); trying next", spec.id, model, exc.status or "error")
                _keyless_failed(spec, model, exc)
                if _prov.key_rejected(exc) or exc.status == 429:
                    if _keyless_rotate(spec, exc):
                        continue  # OVH anonymous limits are per model: rotate to the next model
                    break  # bad key / rate-limited key: this provider's other models won't help
                continue  # missing or busy (5xx/timeout) model: try this provider's next model
            except Exception as exc:  # defensive: a transport bug must not stop failover
                tried.append({"provider": spec.id, "model": model, "ok": False, "status": None,
                              "error": f"{exc.__class__.__name__}: {str(exc)[:160]}",
                              "ms": int((time.monotonic() - t0) * 1000)})
                continue
            _count(spec, True)
            tried.append({"provider": spec.id, "model": model, "ok": True,
                          "ms": int((time.monotonic() - t0) * 1000), **_switch_note(tried, spec)})
            return Answer(text=text, provider=spec.id, model=model, task=task, tried=tried)
    raise AllProvidersFailed(tried)



def iter_ask(messages: list[dict[str, Any]] | str, *, need_vision: bool = False, prefer: str | None = None,
             task_hint: str | None = None, keys: dict[str, str] | None = None, system: str | None = None,
             careful: bool = False, ai_task: str | None = "chat", model: str | None = None, **gen: Any):
    """Stream text tokens from the best available AI, failing over cleanly before the first token.

    Yields dicts:
      - {"type": "token", "token": str, "provider": str, "model": str}
      - {"type": "done", "answer": Answer}
    """
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    msgs = list(messages)
    if system and not any(m.get("role") == "system" for m in msgs):
        msgs.insert(0, {"role": "system", "content": system})

    image = has_images(msgs)
    need_vision = need_vision or image
    if task_hint is None:
        last_user = next((m for m in reversed(msgs) if m.get("role") == "user"), {})
        c = last_user.get("content", "")
        task_hint = c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    task = "vision" if need_vision else classify_task(task_hint)
    prefer, first_model = task_choice(ai_task, need_vision, prefer, model)

    order = plan_order(need_vision=need_vision, prefer=prefer, task=task, keys=keys,
                       local_first=_ai_tasks_local_first(ai_task))
    if not order:
        if need_vision and any(p.key(keys) for p in REGISTRY.values()):
            raise NoProviderError("This needs a vision-capable AI, but none of your configured providers support images.")
        raise NoProviderError(_no_provider_message())

    tried: list[dict[str, Any]] = []
    for spec in order:
        if careful and need_vision:
            role = "review"
        elif need_vision:
            role = "vision"
        else:
            role = "strong" if task == "code" else "text"
        models = _with_model(spec.models(role), spec, first_model, prefer)
        if not models:
            tried.append({"provider": spec.id, "model": ", ".join(spec.all_models(role)[:4]), "ok": False,
                          "status": 404, "missing": True, "ms": 0,
                          "error": "every model returned 404 in the last hour - skipped"})
            continue
        _switch_gate(tried, spec)
        for model in models:
            t0 = time.monotonic()
            parts: list[str] = []
            try:
                for chunk in _prov.iter_complete(spec, msgs, model, spec.key(keys), **gen):
                    parts.append(chunk)
                    yield {"type": "token", "token": chunk, "provider": spec.id, "model": model}
            except ProviderError as exc:
                _count(spec, False, exc.status)
                missing = _prov.model_missing(exc)
                if missing:
                    _prov.mark_unavailable(spec.id, model)
                tried.append({"provider": spec.id, "model": model, "ok": False, "status": exc.status,
                              "missing": missing, "transient": bool(getattr(exc, "transient", False)),
                              "attempts": getattr(exc, "attempts", 1), "error": str(exc).split(": ", 1)[-1][:200],
                              "ms": int((time.monotonic() - t0) * 1000)})
                if parts:
                    raise AllProvidersFailed(tried) from exc
                _keyless_failed(spec, model, exc)
                if _prov.key_rejected(exc) or exc.status == 429:
                    if _keyless_rotate(spec, exc):
                        continue
                    break
                continue
            except Exception as exc:
                tried.append({"provider": spec.id, "model": model, "ok": False, "status": None,
                              "error": f"{exc.__class__.__name__}: {str(exc)[:160]}",
                              "ms": int((time.monotonic() - t0) * 1000)})
                if parts:
                    raise AllProvidersFailed(tried) from exc
                continue
            text = "".join(parts).strip()
            if not text:
                tried.append({"provider": spec.id, "model": model, "ok": False, "status": None,
                              "error": "empty response", "ms": int((time.monotonic() - t0) * 1000)})
                continue
            _count(spec, True)
            tried.append({"provider": spec.id, "model": model, "ok": True,
                          "ms": int((time.monotonic() - t0) * 1000), **_switch_note(tried, spec)})
            yield {"type": "done", "answer": Answer(text=text, provider=spec.id, model=model, task=task, tried=tried)}
            return
    raise AllProvidersFailed(tried)


def _offline() -> bool:
    from mewlith import local_llm

    return local_llm.offline()


def status(keys: dict[str, str] | None = None) -> dict[str, Any]:
    offline = _offline()
    providers = [p.public(keys) for p in sorted(REGISTRY.values(), key=lambda p: p.priority)]
    if offline:
        # The router can consider Ollama as a fallback in offline mode even on
        # a fresh install. Don't advertise it as ready if it has no local model.
        from mewlith import local_llm

        for row in providers:
            if row["id"] == "ollama" and row["configured"]:
                ollama = local_llm.ollama_status()
                row["configured"] = bool(ollama["running"] and any(m.get("name") for m in ollama["models"]))
                break
    from mewlith import keyless

    allowed = keyless.allowed()
    if not allowed:  # free public AI is not "ready" until the person says yes to it
        for row in providers:
            if keyless.is_keyless(row["id"]) or row["id"] == keyless.AUTO_ID:
                row["configured"] = False
    return {"mode": config.ai_provider(), "offline": offline, "providers": providers,
            "free_public_ai": allowed}


# ---------------------------------------------------------------------------
# ask_turn(): one agent step with tools, same failover rules as ask()
# ---------------------------------------------------------------------------
def tool_mode() -> str:
    m = (config.env("MEWLITH_TOOL_MODE", "auto") or "auto").lower()
    return m if m in ("auto", "native", "text") else "auto"


def ask_turn(messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, known: set[str],
             need_vision: bool = False, prefer: str | None = None, keys: dict[str, str] | None = None,
             transport: Callable[..., tuple[str, list]] | None = None, task_hint: str | None = None,
             exclude: set[str] | None = None, ai_task: str | None = "agent", model: str | None = None,
             **gen: Any):
    """Ask the best available AI for the next agent step.

    Uses native tool calling when the provider supports it (``supports_tools``), else the
    JSON-in-text protocol. If a native call is rejected (400/404/422) the same model is
    retried in text mode before moving on. Any other failure fails over to the next
    provider - so a rate limit halfway through a task just switches AI and carries on.
    """
    from mewlith import providers as prov
    from mewlith import toolcalls as tc

    transport = transport or prov.complete_turn
    need_vision = need_vision or has_images(messages)
    if task_hint is None:
        last_user = next((m for m in reversed(messages) if m.get("role") == "user"), {})
        c = last_user.get("content", "")
        task_hint = c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    task = "vision" if need_vision else classify_task(task_hint)
    prefer, first_model = task_choice(ai_task, need_vision, prefer, model)
    need_tools = bool(tools)
    order = plan_order(need_vision=need_vision, prefer=prefer, task=task, keys=keys,
                       local_first=_ai_tasks_local_first(ai_task), need_tools=need_tools)
    if exclude and any(p.id not in exclude for p in order):
        order = [p for p in order if p.id not in exclude]
    if not order:
        if need_vision and any(p.key(keys) for p in REGISTRY.values()):
            raise NoProviderError("This needs a vision-capable AI, but none of your configured providers support images.")
        if need_tools and any(p.key(keys) for p in REGISTRY.values()):
            raise NoProviderError("This needs a tool-capable AI, but none of your configured providers support tool calling.")
        raise NoProviderError(_no_provider_message())
    mode_cfg = tool_mode()
    tried: list[dict[str, Any]] = []
    budget = _Budget()
    for spec in order:
        native_first = spec.supports_tools and mode_cfg != "text"
        models = _with_model(spec.agent_models(vision=need_vision), spec, first_model, prefer)
        if not models:
            tried.append({"provider": spec.id, "model": ", ".join(spec.all_models("agent")[:4]), "ok": False,
                          "status": 404, "missing": True, "ms": 0,
                          "error": "every model returned 404 in the last hour - skipped"})
            continue
        _switch_gate(tried, spec)
        for model in models:
            if tried and tried[-1]["provider"] == spec.id and tried[-1].get("status") in (401, 403, 429):
                from mewlith import keyless

                if not (spec.id in keyless.ROTATE_ON_429 and tried[-1].get("status") == 429):
                    break  # bad or rate-limited key: don't try this provider's other models
            native_ok = native_first
            if native_ok and spec.local and spec.id == "ollama":
                from mewlith import local_llm

                native_ok = local_llm.supports(model, "tools") is not False  # e.g. Gemma 3: straight to text
            modes = [True, False] if native_ok and mode_cfg == "auto" else [native_ok]
            for native in modes:
                t0 = time.monotonic()
                try:
                    text, calls = _call(lambda: transport(spec, messages, model, spec.key(keys), tools=tools,
                                                          native=native, **gen), budget, has_fallback=len(order) > 1)
                except ProviderError as exc:
                    _count(spec, False, exc.status)
                    retry_text = native and exc.status in (400, 404, 422) and False in modes and exc.status != 410
                    # A native 404 may just mean "no tool calling here": retry as text first and
                    # only call the model missing when that fails too (or there is no text retry).
                    missing = _prov.model_missing(exc) and not retry_text
                    if missing:
                        _prov.mark_unavailable(spec.id, model)
                    tried.append({"provider": spec.id, "model": model, "ok": False, "status": exc.status,
                                  "mode": "native" if native else "text", "missing": missing,
                                  "transient": bool(getattr(exc, "transient", False)),
                                  "attempts": getattr(exc, "attempts", 1),
                                  "error": str(exc).split(": ", 1)[-1][:200], "ms": int((time.monotonic() - t0) * 1000)})
                    _keyless_failed(spec, model, exc)
                    if retry_text:
                        continue  # retry this model without native tools
                    break  # next model / provider
                except prov.TurnStopped:  # the user pressed Stop: don't ask another AI
                    raise
                except Exception as exc:  # defensive
                    tried.append({"provider": spec.id, "model": model, "ok": False, "status": None,
                                  "error": f"{exc.__class__.__name__}: {str(exc)[:160]}",
                                  "ms": int((time.monotonic() - t0) * 1000)})
                    break
                if not native:
                    text, calls = tc.parse_text_calls(text, known)
                else:
                    calls = [c for c in calls if c.get("name")]
                    if not calls and text:  # some models answer natively but in text form
                        text, calls = tc.parse_text_calls(text, known)
                _count(spec, True)
                tried.append({"provider": spec.id, "model": model, "ok": True, "mode": "native" if native else "text",
                              "ms": int((time.monotonic() - t0) * 1000), **_switch_note(tried, spec)})
                return tc.Turn(text=text, tool_calls=calls, provider=spec.id, model=model,
                               mode="native" if native else "text", tried=tried)
    raise AllProvidersFailed(tried)


def iter_ask_turn(messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, known: set[str],
                 need_vision: bool = False, prefer: str | None = None, keys: dict[str, str] | None = None,
                 task_hint: str | None = None, exclude: set[str] | None = None, ai_task: str | None = "agent",
                 model: str | None = None, **gen: Any):
    """Streaming agent step for live replies.

    Tries the first choice of :func:`ask_turn` (same provider order, same model, same native/text
    mode order) with a streaming request and yields:
      - {"type": "delta", "text": str}   reply text as it arrives
      - {"type": "tool"}                 a native tool call started (the reply is not final text)
      - {"type": "done", "turn": Turn}
    If that first streaming attempt fails before anything usable arrives, the normal ``ask_turn``
    runs with its full retry and failover rules, so behaviour on errors is unchanged.
    """
    from mewlith import providers as prov
    from mewlith import toolcalls as tc

    # on_text is for the non-streaming ask_turn path (live deltas and Stop). The
    # streaming provider call does not accept it; the caller mirrors deltas itself.
    on_text = gen.pop("on_text", None)

    def fallback():
        extra = dict(gen)
        if on_text is not None:
            extra["on_text"] = on_text
        turn = ask_turn(messages, tools, known=known, need_vision=need_vision, prefer=prefer, keys=keys,
                        task_hint=task_hint, exclude=exclude, ai_task=ai_task, model=model, **extra)
        return turn

    need_vision = need_vision or has_images(messages)
    if task_hint is None:
        last_user = next((m for m in reversed(messages) if m.get("role") == "user"), {})
        c = last_user.get("content", "")
        task_hint = c if isinstance(c, str) else " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    task = "vision" if need_vision else classify_task(task_hint)
    prefer, first_model = task_choice(ai_task, need_vision, prefer, model)
    order = plan_order(need_vision=need_vision, prefer=prefer, task=task, keys=keys,
                       local_first=_ai_tasks_local_first(ai_task), need_tools=bool(tools))
    if exclude and any(p.id not in exclude for p in order):
        order = [p for p in order if p.id not in exclude]
    spec = order[0] if order else None
    models = _with_model(spec.agent_models(vision=need_vision), spec, first_model, prefer) if spec else []
    if spec is None or not models:
        yield {"type": "done", "turn": fallback()}
        return
    mode_cfg = tool_mode()
    native_ok = spec.supports_tools and mode_cfg != "text"
    if native_ok and spec.local and spec.id == "ollama":
        from mewlith import local_llm

        native_ok = local_llm.supports(models[0], "tools") is not False
    modes = [True, False] if native_ok and mode_cfg == "auto" else [native_ok]
    model = models[0]
    for native in modes:
        t0 = time.monotonic()
        result = None
        started = False
        try:
            for ev in prov.iter_complete_turn(spec, messages, model, spec.key(keys), tools=tools, native=native, **gen):
                if ev["type"] == "result":
                    result = ev
                else:
                    started = True
                    yield ev
        except Exception:  # noqa: BLE001 - any streaming failure falls back to the normal path
            if started:
                # Text already reached the screen: do not silently restart on another AI.
                raise
            break
        if result is None:
            break
        text, calls = result["text"], result["calls"]
        if not native:
            text, calls = tc.parse_text_calls(text, known)
        else:
            calls = [c for c in calls if c.get("name")]
            if not calls and text:
                text, calls = tc.parse_text_calls(text, known)
        if not text and not calls and native and False in modes:
            continue
        _count(spec, True)
        tried = [{"provider": spec.id, "model": model, "ok": True, "mode": "native" if native else "text",
                  "ms": int((time.monotonic() - t0) * 1000)}]
        yield {"type": "done", "turn": tc.Turn(text=text, tool_calls=calls, provider=spec.id, model=model,
                                              mode="native" if native else "text", tried=tried)}
        return
    yield {"type": "done", "turn": fallback()}
