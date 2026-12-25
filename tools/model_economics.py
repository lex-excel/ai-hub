"""Pure request-policy and conservative quote helpers; never send an API call."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

# Current model aliases accepted by DeepSeek docs; historical pricing names
# are intentionally not accepted for new requests.
FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
CURRENT = {FLASH: FLASH, "deepseek-v4-flash": FLASH,
           "deepseek-v4-flash-vision-exp": FLASH, PRO: PRO}


def api_model(name: str) -> str:
    key = (name or "").strip().lower()
    if key.startswith("deepseek/"):
        key = key.split("/", 1)[1]
    if key not in CURRENT:
        raise ValueError("unknown or historical DeepSeek model alias")
    return CURRENT[key]


def thinking_body(mode: str) -> dict:
    if mode == "none":
        return {"thinking": {"type": "disabled"}}
    if mode == "low":
        return {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}
    if mode in ("medium", "high"):
        return {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}
    raise ValueError("unsupported reasoning mode; max is not allowed")


def policy(model: str, task_class: str, weight: str = "", effort: str = "low",
           reason: str = "") -> dict:
    canonical = api_model(model)
    if effort not in ("low", "medium", "high"):
        raise ValueError("unsupported effort")
    simple = task_class in ("read", "extraction", "bulk") and weight != "heavy"
    if canonical == PRO and (task_class not in ("review", "architecture", "diagnostics") or weight != "heavy" or not reason.strip()):
        raise ValueError("Pro requires complex non-light work and explicit evidence")
    if effort in ("medium", "high") and (simple or weight == "light" or not reason.strip()):
        raise ValueError("DeepSeek medium/high maps to high; explicit complex justification required")
    mode = "none" if simple and canonical == FLASH else effort
    body = thinking_body(mode)
    return {"api_model": canonical, "desired_mode": mode,
            "desired_body": body, "named_variant": "aihub-" + ("high" if mode == "medium" else mode),
            # Existing OpenCode variants are requested effort, not proof of JSON.
            "legacy_variant": "low" if mode in ("none", "low") else "high",
            "provider_payload_verified": False,
            "transport_status": "variant body requires verified OpenCode configuration; direct HTTP not enabled"}


def bounded_http_payload(model: str, prompt: str, *, max_tokens: int,
                         task_class: str, weight: str = "", effort: str = "low",
                         reason: str = "") -> dict:
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 8192:
        raise ValueError("explicit max_tokens 1..8192 required")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("empty prompt")
    decision = policy(model, task_class, weight, effort, reason)
    return {"model": decision["api_model"], "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens, **decision["desired_body"]}


def peak_hold_usd(model: str, input_bound: int, output_bound: int, prices: dict) -> Decimal:
    # No cache or time discount assumed; output bound includes reasoning tokens.
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (input_bound, output_bound)):
        raise ValueError("nonnegative integer token bounds required")
    canonical = api_model(model)
    table = prices.get(canonical) or {}
    if table.get("currency") != "USD":
        raise ValueError("trusted USD price required")
    try:
        i, o = Decimal(str(table["input"])), Decimal(str(table["output"]))
    except (InvalidOperation, KeyError) as error:
        raise ValueError("unknown tariff") from error
    if not all(v.is_finite() and v > 0 for v in (i, o)):
        raise ValueError("unknown tariff")
    return (i * input_bound + o * output_bound) / Decimal(1_000_000)
