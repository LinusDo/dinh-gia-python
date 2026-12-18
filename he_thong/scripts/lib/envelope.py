"""The JSON every tool prints: {status, data, error, next, fix, meta}."""
import hashlib
import json
import math

from lib import config


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def envelope(status, data=None, error=None, next_hint=None, fix=None):
    body = {"status": status, "data": data, "meta": {"tool_version": config.VERSION}}
    if error:
        body["error"] = error
    if next_hint:
        body["next"] = next_hint
    if fix:
        body["fix"] = fix
    body["meta"]["output_hash"] = digest(data)[:16]
    return body


def tidy(value):
    """Rounds what a tool hands back: a whole number from 100 up, four decimals below."""
    if isinstance(value, float):
        return value if math.isnan(value) else round(value) if abs(value) >= 100 else round(value, 4)
    if isinstance(value, dict):
        return {k: tidy(v) for k, v in value.items()}
    if isinstance(value, list):
        return [tidy(v) for v in value]
    return value


def ok(data, next_hint=None, fix=None):
    return envelope("ok", tidy(data), next_hint=next_hint, fix=fix)


def raw_ok(data, next_hint=None, fix=None):
    """ok without rounding: prices and FA values stay as the tool wrote them."""
    return envelope("ok", data, next_hint=next_hint, fix=fix)


def refuse(field, reason):
    return envelope("refused", None, error={"code": "INPUT_MISSING",
                                            "message": f"THIẾU ĐẦU VÀO: {field} — {reason}. Không suy diễn."})


def fail(code, message, fix=None):
    return envelope("error", None, error={"code": code, "message": message}, fix=fix)
