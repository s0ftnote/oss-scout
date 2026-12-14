"""Short-lived interests inferred from user-led learning conversations."""

import re
from datetime import timedelta

from nanobot.cron.session_turns import CRON_TRIGGER_META
from nanobot.triggers.local_session_turns import LOCAL_TRIGGER_META

from .data import now, read, save


def load(root, *, prune=False):
    state = read(root / "learning.json", {"enabled": True, "topics": {}})
    cutoff = str(now().date() - timedelta(days=29))
    changed = False
    for topic, days in list(state["topics"].items()):
        remaining = [d for d in days if d >= cutoff]
        if len(remaining) == len(days):
            continue
        changed = True
        if remaining:
            state["topics"][topic] = remaining
        else:
            del state["topics"][topic]
    if prune and changed:
        save(root / "learning.json", state)
    return state


def status(root):
    state = load(root)
    recent = {k: len(v) for k, v in state["topics"].items() if len(v) >= 2}
    return {"enabled": state["enabled"], "recent": recent}


def mentions(text, term):
    # Preserve Chinese adjacency ("学Rust") but distinguish Go/Django and Java/JavaScript.
    word = re.escape(term.casefold())
    if term.isascii():
        word = rf"(?<![a-z0-9]){word}(?![a-z0-9])"
    return bool(re.search(word, text.casefold()))


def match(text, explicit, recent):
    for term in explicit:
        if mentions(text, term):
            return term, 0
    for term, days in recent.items():
        if mentions(text, term):
            return term, days
    return None, 0


def forget(root, terms):
    state = load(root)
    remove = {term.casefold() for term in terms}
    topics = state["topics"]
    kept = {k: v for k, v in topics.items() if k.casefold() not in remove}
    if topics != kept:
        save(root / "learning.json", state | {"topics": kept})


def observe(root, request, topic, project):
    state = load(root)
    text = request.original_user_text or ""
    if (
        not state["enabled"]
        or not request.persist_session
        or not request.log_content
        or CRON_TRIGGER_META in request.metadata
        or LOCAL_TRIGGER_META in request.metadata
        or not project["active"]
    ):
        return {"recorded": False}
    topic = topic.strip()
    if not re.fullmatch(r"[\w+#.][\w .+#-]{1,39}", topic) or not mentions(text, topic):
        raise ValueError("只可记录用户本轮原话中出现的简短公开技术主题")
    terms = [project["name"], *project["required"].values()]
    for path in ("interests.json", "avoid.json"):
        terms.extend(read(root / path, {}).values())
    if any(mentions(term, topic) for term in terms):
        return {"recorded": False}
    topics = state["topics"]
    name = next((k for k in topics if k.casefold() == topic.casefold()), topic)
    days = topics.setdefault(name, [])
    today = str(now().date())
    if today not in days:
        days.append(today)
        save(root / "learning.json", state)
    return {"topic": name, "days": len(days), "inferred": len(days) >= 2}
