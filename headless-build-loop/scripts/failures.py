"""Why did an agent call fail, and what follows from it: wait, ask the person, or count a round."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

WAIT, PERSON, WORK = "wait", "person", "work"
WAIT_ERRORS = {"rate_limit", "overloaded", "server_error"}
PERSON_ERRORS = {"authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error",
                 "model_not_found", "cloud_credential_error", "credits_required"}
MODEL_IN_LIMIT = re.compile(r"opus|sonnet|haiku|fable", re.I)
MIN_PAUSE_S = 60
MAX_PAUSE_S = 30 * 60
DEFERRED = "a hook of the project put off the call"


@dataclass(frozen=True)
class Failure:
    kind: str                      # WAIT, PERSON or WORK
    reason: str
    resets_at: float | None = None
    one_model: bool = False        # the limit is for the model, not for the whole account


def events(stdout: str) -> list[dict]:
    """The JSON events of Claude's stream output; empty for a tool that prints text."""
    out = []
    for line in stdout.splitlines():
        if line.startswith("{"):
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(ev, dict) and "type" in ev:
                out.append(ev)
    return out


def classify(res: dict, wait_patterns=(), person_patterns=()) -> Failure | None:
    """None when the call succeeded. Only how the call ended counts, never what it recovered from."""
    evs = events(res["stdout"])
    if evs:
        return _claude(res, evs, wait_patterns, person_patterns)
    if res["code"] == 0:
        return None
    # An answer is never searched: without stderr, a failed call's stdout is its error message.
    text = res["stderr"] if res["stderr"].strip() else res["stdout"]
    return _by_pattern(text, wait_patterns, person_patterns) or Failure(WORK, f"exit {res['code']}: {_last_line(text)}")


def _by_pattern(text: str, wait_patterns, person_patterns) -> Failure | None:
    for patterns, kind in ((person_patterns, PERSON), (wait_patterns, WAIT)):
        if any(re.search(p, text, re.I) for p in patterns or ()):
            return Failure(kind, _last_line(text))
    return None


def _claude(res: dict, evs: list[dict], wait_patterns, person_patterns) -> Failure | None:
    result = next((e for e in reversed(evs) if e["type"] == "result"), None)
    if result and result.get("stop_reason") == "tool_deferred":  # by a hook of the project; nobody will resume it
        call = result.get("deferred_tool_use") or {}
        return Failure(WORK, f"{DEFERRED} {call.get('name')} {json.dumps(call.get('input'), ensure_ascii=False)[:300]}")
    if result and not result.get("is_error") and res["code"] == 0:
        return None
    subtype = str((result or {}).get("subtype") or "")
    if subtype.startswith("error_max"):  # turns or budget: the agent worked until its own limit
        return Failure(WORK, subtype)
    last: Failure | None = None
    for ev in evs:
        kind, sub = ev["type"], ev.get("subtype")
        if kind == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            if info.get("status") == "rejected":
                if info.get("errorCode") == "credits_required":
                    last = Failure(PERSON, "credits_required")
                else:
                    limit = str(info.get("rateLimitType") or "")
                    last = Failure(WAIT, f"usage limit {limit}".strip(), info.get("resetsAt"),
                                   bool(MODEL_IN_LIMIT.search(limit)))
        elif kind == "system" and sub == "api_retry":
            if ev.get("error_status") is None:
                last = Failure(WAIT, "no connection")
            else:
                last = _by_name(str(ev.get("error") or ""), last) or last
        elif kind == "assistant":
            # A normal message means that whatever went wrong before was overcome.
            last = _by_name(str(ev["error"]), last) if ev.get("error") else None
    if last:
        return last
    text = str((result or {}).get("result") or subtype or res["stderr"] or "no result")
    return _by_pattern(text, wait_patterns, person_patterns) or Failure(WORK, _last_line(text))


def _by_name(name: str, last: Failure | None) -> Failure | None:
    if name in PERSON_ERRORS:
        return Failure(PERSON, name)
    if name in WAIT_ERRORS:  # keep the reset time that a limit event reported just before
        return last if last and last.kind == WAIT and last.resets_at else Failure(WAIT, name)
    return None


def _last_line(text: str) -> str:
    lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
    return lines[-1][:500] if lines else "no message"


# --------------------------------------------------------------------------- waiting

def scope(provider: str, model: str | None, failure: Failure) -> str:
    return f"{provider}/{model}" if failure.one_model and model else provider


def blocks(waiting_scope: str, provider: str, model: str | None) -> bool:
    return waiting_scope in (provider, f"{provider}/{model}")


class Waits:
    """Which providers are waited for, kept in the loop's state: scope -> until, tries, paused_s."""

    def __init__(self, data: dict, max_wait_s: float):
        self.data, self.max_wait_s = data, max_wait_s

    def add(self, scope_: str, failure: Failure, now: float) -> bool:
        """Plan the next try. False when the longest wait is used up, and the person has to look."""
        w = self.data.setdefault(scope_, {"tries": 0, "paused_s": 0})
        w["reason"] = failure.reason
        if failure.resets_at and failure.resets_at > now:
            # A clock time without a maximum: a weekly limit is simply a long wait.
            w.update(until=max(failure.resets_at, now + MIN_PAUSE_S), known=True, tries=0, paused_s=0)
            return True
        if w["paused_s"] >= self.max_wait_s:
            del self.data[scope_]
            return False
        pause = min(MIN_PAUSE_S * 2 ** w["tries"], MAX_PAUSE_S)
        w.update(until=now + pause, known=False, tries=w["tries"] + 1, paused_s=w["paused_s"] + pause)
        return True

    def succeeded(self, provider: str, model: str | None) -> None:
        for key in (provider, f"{provider}/{model}"):
            self.data.pop(key, None)

    def until(self, roles: list[tuple[str, str | None]], now: float) -> float | None:
        """When a step that needs these (provider, model) roles may go on; None for now."""
        times = [w["until"] for s, w in self.data.items() if w["until"] > now
                 and any(blocks(s, p, m) for p, m in roles)]
        return max(times) if times else None
