"""Daily UTC observations. Never backfill an earlier day with today's count."""

from datetime import date, timedelta

from .data import github, now, read, repo_name, save

POOL = {
    "HKUDS/nanobot": "个人助手，沿 agent/loop.py 看工具如何接续对话",
    "fastapi/fastapi": "Python API 框架，从 docs_src 看依赖注入的最小示例",
    "django/django": "Web 框架，读 django/db/models 看查询如何组成",
    "chatwoot/chatwoot": "客服系统，读 app/models/conversation.rb 看会话状态",
    "numpy/numpy": "数组计算，从 numpy/_core/tests 看广播的边界用例",
    "anthropics/skills": "Agent Skills，读 skills/pdf/SKILL.md 看任务和依赖说明",
}


def sample(root):
    stamp = now()
    path = root / "stars" / f"{stamp.date()}.json"
    rows = read(path, {})
    pool = POOL | read(root / "pool.json", {})
    for name, guide in pool.items():
        if rows.get(name, {}).get("ok"):
            continue
        row = {"name": name, "guide": guide, "ok": False, "at": now().isoformat()}
        try:
            repo = github(f"repos/{repo_name(name)}")
            stars = repo["stargazers_count"]
            if repo["private"] or type(stars) is not int or stars < 0:
                raise ValueError("非公开仓库或无效计数")
            row.update(
                id=int(repo["id"]),
                name=repo_name(repo["full_name"]),
                stars=stars,
                archived=repo["archived"],
                ok=True,
            )
        except (OSError, KeyError, TypeError, ValueError) as exc:
            row["error"] = str(exc)
        rows[name] = row
    return save(path, rows)


def rank(root, end: date):
    start = end - timedelta(days=7)
    past, current = [read(root / "stars" / f"{d}.json", {}) for d in (start, end)]
    before = {r["id"]: r for r in past.values() if r["ok"]}
    comparable, missing, seen = [], [], set()
    for key, row in current.items():
        if not row["ok"]:
            missing.append([key, "本期缺数"])
            continue
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        old = before.get(row["id"])
        if old and not row["archived"] and not old["archived"]:
            comparable.append(
                dict(
                    row, delta=row["stars"] - old["stars"], previous=old["stars"], previous_at=old["at"]
                )
            )
        else:
            missing.append([row["name"], "归档" if old else "新发现或上期缺数"])
    for key, row in past.items():
        if key not in current and row.get("id") not in seen:
            missing.append([key, "本期缺数"])
    comparable.sort(key=lambda r: (-r["delta"], r["id"]))
    return {
        "start": str(start),
        "end": str(end),
        "total": len(comparable) + len(missing),
        "comparable": len(comparable),
        "missing": missing,
        "top": comparable[:5],
    }
