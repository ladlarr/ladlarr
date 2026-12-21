"""robots.txt per RFC 9309.

Python's ``urllib.robotparser`` does not understand ``*`` or ``$`` in paths
and uses first-match rather than longest-match, so ``Disallow: /*?`` (which
Bon Appétit uses) would be read as a literal path and never match. This is a
small, complete implementation instead.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

AGENT_TOKEN = "ladlarr"


@dataclass(frozen=True)
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern[str]

    @property
    def length(self) -> int:
        return len(self.pattern)


@dataclass
class RobotsPolicy:
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None
    # rules | allow_all | disallow_all
    mode: str = "rules"
    reason: str = ""

    def allowed(self, url: str) -> bool:
        if self.mode == "allow_all":
            return True
        parts = urlsplit(url)
        path = _normalise(parts.path or "/") + (("?" + parts.query) if parts.query else "")
        if parts.path == "/robots.txt":
            return True
        if self.mode == "disallow_all":
            return False
        best: Rule | None = None
        for rule in self.rules:
            if not rule.regex.match(path):
                continue
            if best is None or rule.length > best.length or (rule.length == best.length and rule.allow and not best.allow):
                best = rule
        return True if best is None else best.allow


def _normalise(path: str) -> str:
    # Compare decoded paths so /caf%C3%A9 and /café match the same rule.
    return unquote(path)


def _compile(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(_normalise(piece)) for piece in body.split("*"))
    return re.compile(regex + ("$" if anchored else ""))


def parse(text: str, agent: str = AGENT_TOKEN) -> RobotsPolicy:
    groups: list[tuple[set[str], list[Rule], float | None]] = []
    agents: set[str] = set()
    rules: list[Rule] = []
    delay: float | None = None
    in_rules = False

    def close() -> None:
        if agents:
            groups.append((set(agents), list(rules), delay))

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if in_rules:
                close()
                agents, rules, delay, in_rules = set(), [], None, False
            agents.add(value.lower())
        elif key in ("allow", "disallow"):
            in_rules = True
            if not agents:
                continue
            if value == "":
                continue  # "Disallow:" with no path allows everything
            if not value.startswith("/") and not value.startswith("*"):
                value = "/" + value
            rules.append(Rule(allow=(key == "allow"), pattern=value, regex=_compile(value)))
        elif key == "crawl-delay":
            in_rules = True
            try:
                delay = float(value)
            except ValueError:
                pass
    close()

    agent = agent.lower()
    mine = [g for g in groups if agent in g[0]]
    chosen = mine or [g for g in groups if "*" in g[0]]
    policy = RobotsPolicy()
    for _, group_rules, group_delay in chosen:
        policy.rules.extend(group_rules)
        if group_delay is not None:
            policy.crawl_delay = max(policy.crawl_delay or 0.0, group_delay)
    return policy


def from_response(status: int, text: str) -> RobotsPolicy:
    """Turn a robots.txt fetch result into a policy.

    RFC 9309: a 4xx means there are no rules, 5xx or no answer means assume
    everything is disallowed. Ladlarr is stricter on 401/403: a site that
    refuses to show us its robots.txt is not a site we should be fetching.
    """
    if 200 <= status < 300:
        return parse(text)
    if status in (401, 403):
        return RobotsPolicy(mode="disallow_all", reason=f"robots.txt answered {status}")
    if 400 <= status < 500:
        return RobotsPolicy(mode="allow_all", reason=f"robots.txt answered {status} (no rules)")
    return RobotsPolicy(mode="disallow_all", reason=f"robots.txt unavailable ({status or 'no response'})")
