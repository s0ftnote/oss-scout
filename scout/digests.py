"""Weekly delivery uses the current topic's native automation, including its switch."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import croniter
from nanobot.cron.types import CronSchedule

from . import learning
from .data import now, read, save
from .discovery import discover
from .records import patch, project, records
from .stars import rank

PROMPT = "请调用 scout(action=digest)，原样发送返回的本周跟踪仓库增长榜正文，保留期号和顺序。"


def weekly(root, cron, ctx, action, expr=None, tz=None, topic=None, query=None):
    jobs = cron.list_bound_cron_jobs_for_session(ctx.session_key)
    job = next((j for j in jobs if j.payload.message == PROMPT), None)
    if action == "subscribe":
        tz = tz or (job.schedule.tz if job else "Asia/Shanghai")
        expr = expr or (job.schedule.expr if job else "0 18 * * 5")
        ZoneInfo(tz)
        if len(expr.split()) != 5 or not croniter.is_valid(expr):
            raise ValueError("请提供五段 cron 表达式和 IANA 时区")
        schedule = CronSchedule(kind="cron", expr=expr, tz=tz)
        name = job.name if job else "增长榜"
        if topic is not None:
            name = "增长榜 · " + topic if topic else "增长榜"
        if job:
            job = cron.update_job(job.id, schedule=schedule, name=name)
        else:
            job = cron.add_job(
                name=name,
                schedule=schedule,
                message=PROMPT,
                session_key=ctx.session_key,
                origin_channel=ctx.channel,
                origin_chat_id=ctx.chat_id,
                origin_metadata=ctx.metadata,
            )
    if not job:
        raise ValueError("此话题未订阅周榜")
    if action in {"pause", "resume"}:
        job = cron.enable_job(job.id, action != "pause")
    if action == "subscribe" and query is not None:
        patch(root / "discovery.json", {job.id: query.strip()})
    return {
        "id": job.id,
        "name": job.name,
        "enabled": job.enabled,
        "tz": job.schedule.tz,
        "expr": job.schedule.expr,
        "query": read(root / "discovery.json", {}).get(job.id),
        "next_ms": job.state.next_run_at_ms,
    }


def due(job, when):
    local = when.astimezone(ZoneInfo(job.schedule.tz))
    return croniter(job.schedule.expr, local + timedelta(microseconds=1)).get_prev(datetime)


def body(issue):
    rows = issue["top"]
    lines = [
        f"**本周跟踪仓库增长榜** · {issue['id']}",
        (
            f"{issue['start']} 至 {issue['end']}（UTC）｜GitHub 公开跟踪池 · "
            f"共 {issue['total']} 个，可比 {issue['comparable']}，缺数或除外 {len(issue['missing'])}。"
        ),
    ]
    if not rows:
        lines.append("数据积累中，暂时没有两端都可核实的七天增量。")
    for i, row in enumerate(rows, 1):
        name = row["name"]
        lines.append(
            f"{i}. [{name}](https://github.com/{name}) · 七天 {row['delta']:+d} Star · {row['guide']}"
        )
    if issue["missing"]:
        lines.append("另列 · " + "、".join(f"{name}（{why}）" for name, why in issue["missing"]))
    if issue["related"]:
        lines.append("**与你的项目相关**")
        lines.extend(
            f"- [{name}](https://github.com/{name}) · {reason}" for name, reason in issue["related"]
        )
    if search := issue.get("discovery"):
        lines.append(f"**池外学习项目 · {search['query']}**（不参与排名）")
        for item in search["items"]:
            reason = f" · 符合兴趣「{item['interest']}」" if item["interest"] else ""
            if days := item.get("inferred_days"):
                reason = f" · 近 30 天有 {days} 天问过「{item['interest']}」"
            description = " ".join(item["description"].split())[:140].replace("`", "ʼ")
            lines.append(
                f"- **{item['repo']}**{reason} · 仓库简介 `{description}`"
                f" · [从 README 的入门示例读起]({item['url']})"
            )
        if search.get("notice"):
            lines.append(search["notice"])
        elif not search["items"]:
            lines.append("本期没有核实到新的学习入口。")
    return "\n\n".join(lines)


def freeze(root, job, when):
    session = job.payload.session_key
    stamp = due(job, when).astimezone(UTC)
    ident = f"{job.id}-{stamp:%Y%m%d-%H%M}"
    path = root / "digests" / f"{ident}.json"
    if path.exists():
        return read(path)
    files = sorted((root / "stars").glob("????-??-??.json"))
    available = [
        p
        for p in files
        if p.stem <= str(stamp.date())
        and all(datetime.fromisoformat(r["at"]) <= stamp for r in read(p).values())
    ]
    end = date.fromisoformat(available[-1].stem) if available else stamp.date()
    issue = rank(root, end)
    if not available:
        issue.update(top=[], comparable=0, total=0, missing=[])
    _, proj = project(root, session)
    interests = list(read(root / "interests.json", {}).values())
    if proj["active"]:
        interests += list(proj["required"].values())
    if " · " in job.name:
        interests.append(job.name.split(" · ", 1)[1])
    query = read(root / "discovery.json", {}).get(job.id)
    page = 1
    previous = set()
    for d in records(root, "digests"):
        if d["session"] == session:
            previous.update(name for name, _ in d["related"])
            search = d.get("discovery", {})
            previous.update(r["repo"] for r in search.get("items", []))
            if d["id"].startswith(job.id + "-") and search.get("query") == query:
                page = search.get("next_page", page)
    avoid = read(root / "avoid.json", {}).values()
    recent = learning.status(root)["recent"]
    related = []
    inferred = []
    for r in read(available[-1]).values() if available else []:
        if not r["ok"] or r["archived"] or r["name"] in previous:
            continue
        haystack = r["name"] + " " + r["guide"]
        if any(learning.mentions(haystack, term) for term in avoid):
            continue
        match, days = learning.match(haystack, interests, recent)
        if days:
            inferred.append([r["name"], f"近 30 天有 {days} 天问过「{match}」· {r['guide']}"])
        elif match:
            related.append([r["name"], f"符合「{match}」· {r['guide']}"])
    issue.update(id=ident, session=session, related=(related + inferred)[:3], state="待核对")
    if query:
        issue["discovery"] = discover(root, query, previous, page)
    issue["body"] = body(issue)
    return save(path, issue)


def history(root, session, issue_id=None):
    issues = [
        d
        for d in records(root, "digests")
        if d["session"] == session and (not issue_id or d["id"] == issue_id)
    ]
    if len(issues) == 1:
        return issues[0]
    return {"请确认期次": [d["id"] for d in issues]}


def reconcile(root, cron, sessions, startup=False):
    """Do not replay ambiguous runs. Recover only the last missed slot on startup."""
    for job in cron.list_jobs():
        if job.payload.message != PROMPT or job.schedule.kind != "cron":
            continue
        session = sessions.read_session_snapshot(job.payload.session_key)
        if not session:
            continue
        for issue in records(root, "digests"):
            if issue["session"] != session.key or issue["state"] == "已送达":
                continue
            if any(
                m["role"] == "assistant" and issue["id"] in str(m.get("content"))
                for m in session.messages
            ):
                issue["state"] = "已送达"
                save(root / "digests" / f"{issue['id']}.json", issue)
        if startup:
            when = now()
            slot = due(job, when)
            if slot.timestamp() * 1000 <= max(job.updated_at_ms, job.state.last_run_at_ms or 0):
                continue
            ident = f"{job.id}-{slot.astimezone(UTC):%Y%m%d-%H%M}"
            if (root / "digests" / f"{ident}.json").exists():
                continue
            if any(ident in str(m.get("content")) for m in session.messages):
                continue
            yield job, when
