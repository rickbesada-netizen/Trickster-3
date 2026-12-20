"""Reusable, user-configured website QA plans for Trickster 3.

This module stores test definitions only. It deliberately does not simulate
views, autoplay media, rotate identities, or interact with engagement counters.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    return Path(base) / "Trickster3" if base else Path.home() / ".config" / "Trickster3"


def _path() -> Path:
    return _root() / "site-qa-plans.json"


def _origin(value: str) -> str:
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Enter a valid website URL.")
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Website URLs must use http:// or https://.")
    if parsed.username or parsed.password:
        raise ValueError("Website URLs cannot contain embedded credentials.")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Website URL contains an invalid port.") from exc
    default = 443 if parsed.scheme == "https" else 80
    netloc = host if port in (None, default) else f"{host}:{port}"
    return urlunsplit((parsed.scheme.lower(), netloc, "", "", ""))


def validate_plan(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("A site QA plan must be an object.")
    name = str(data.get("name", "")).strip()
    if not name or len(name) > 100:
        raise ValueError("Plan name is required and must be 100 characters or fewer.")
    start_url = str(data.get("start_url", "")).strip()
    origin = _origin(start_url)
    origins = data.get("allowed_origins", [origin])
    if not isinstance(origins, list) or not 1 <= len(origins) <= 20:
        raise ValueError("Choose between 1 and 20 allowed website origins.")
    normalized = sorted({_origin(item) for item in origins})
    if origin not in normalized:
        raise ValueError("The start URL must belong to an allowed origin.")
    steps = data.get("steps", [])
    if not isinstance(steps, list) or len(steps) > 100:
        raise ValueError("A plan can contain up to 100 QA steps.")
    clean_steps = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object.")
        kind = step.get("kind")
        if kind not in {"navigate", "wait", "wait_for_selector", "assert_text", "assert_url"}:
            raise ValueError(f"Step {index} uses an unsupported QA action.")
        item = {"kind": kind}
        if kind == "navigate":
            target = str(step.get("url", "")).strip()
            if _origin(target) not in normalized:
                raise ValueError(f"Step {index} navigates outside the allowed origins.")
            item["url"] = target
        elif kind == "wait":
            seconds = step.get("seconds", 1)
            if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds <= 60:
                raise ValueError(f"Step {index} wait must be between 0 and 60 seconds.")
            item["seconds"] = float(seconds)
        elif kind == "wait_for_selector":
            selector = str(step.get("selector", "")).strip()
            timeout = step.get("timeout_seconds", 10)
            if not selector or len(selector) > 500:
                raise ValueError(f"Step {index} needs a CSS selector of 1–500 characters.")
            if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 120:
                raise ValueError(f"Step {index} selector timeout must be 1–120 seconds.")
            item.update(selector=selector, timeout_seconds=timeout)
        elif kind == "assert_text":
            expected = str(step.get("text", ""))
            if not expected.strip() or len(expected) > 2000:
                raise ValueError(f"Step {index} needs expected text of 1–2000 characters.")
            item["text"] = expected
        elif kind == "assert_url":
            pattern = str(step.get("pattern", ""))
            if not pattern or len(pattern) > 500:
                raise ValueError(f"Step {index} needs a URL pattern of 1–500 characters.")
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"Step {index} has an invalid URL pattern.") from exc
            item["pattern"] = pattern
        clean_steps.append(item)
    return {
        "name": name,
        "start_url": start_url,
        "allowed_origins": normalized,
        "steps": clean_steps,
        "enabled": bool(data.get("enabled", True)),
    }


def list_plans() -> list[dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        plans = data.get("plans", []) if isinstance(data, dict) else []
        return [row for row in plans if isinstance(row, dict)]
    except (OSError, ValueError, TypeError):
        return []


def _write(plans: list[dict]) -> None:
    _root().mkdir(parents=True, exist_ok=True)
    target = _path()
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({"schema_version": 1, "plans": plans}, indent=2), encoding="utf-8")
    temporary.replace(target)


def save_plan(data: dict, plan_id: str | None = None) -> dict:
    plan = validate_plan(data)
    plans = list_plans()
    if plan_id:
        for index, current in enumerate(plans):
            if current.get("id") == plan_id:
                plan["id"] = plan_id
                plan["created_at"] = current.get("created_at")
                plans[index] = plan
                _write(plans)
                return plan
        raise KeyError("Site QA plan not found.")
    plan["id"] = uuid.uuid4().hex
    from datetime import datetime, timezone
    plan["created_at"] = datetime.now(timezone.utc).isoformat()
    plans.append(plan)
    _write(plans)
    return plan


def delete_plan(plan_id: str) -> None:
    plans = list_plans()
    remaining = [row for row in plans if row.get("id") != plan_id]
    if len(remaining) == len(plans):
        raise KeyError("Site QA plan not found.")
    _write(remaining)
