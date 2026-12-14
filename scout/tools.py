"""nanobot.tools entry points. No separate server or alternate chat runtime."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from loguru import logger
from nanobot.agent.tools.base import Tool
from nanobot.agent.tools.context import current_request_context
from nanobot.agent.tools.cron import CronTool
from nanobot.runtime_context import RuntimeContextBlock, wrap_runtime_context_lines
from nanobot.session.keys import is_internal_session

from . import digests, learning, watches
from .data import now, read, repo_name, save
from .discovery import discover
from .public import cached
from .records import patch, preference, project, records, selection
from .stars import sample

STRING = {"type": "string"}
MAP = {"type": "object", "additionalProperties": STRING}


def schema(actions, **fields):
    return {
        "type": "object",
        "required": ["action"],
        "additionalProperties": False,
        "properties": dict(action={"type": "string", "enum": actions.split()}, **fields),
    }


class WorkspaceTool(Tool):
    def __init__(self, ctx):
        self.root = Path(ctx.workspace)
        self.ctx = ctx

    @classmethod
    def enabled(cls, ctx):
        return (Path(ctx.workspace) / ".oss-scout").exists()

    @classmethod
    def create(cls, ctx):
        return cls(ctx)

    async def execute(self, action, **args):
        try:
            result = await self.run(action, **args)
            if action == "digest":
                return result
            return json.dumps(result, ensure_ascii=False)
        except (OSError, ValueError, TypeError, LookupError, AttributeError, RuntimeError) as exc:
            return self.error(f"无法完成 {action}，请核对输入和当前话题：{exc}")


class PublicGitHub(WorkspaceTool):
    name = "public_github"
    read_only = True
    description = (
        "未连接 GitHub MCP 时匿名只读。search 用 query，repo/release 用 repo=owner/repo，"
        "release 可带 ref 标签，file 用 ref 和 path（目录也可），start 从第几行读。"
    )
    parameters = schema(
        "search repo release file",
        repo=STRING,
        ref=STRING,
        path=STRING,
        query=STRING,
        start={"type": "integer", "minimum": 1},
    )

    async def run(self, action, **args):
        return await asyncio.to_thread(cached, self.root, action=action, **args)


EVIDENCE = {
    "type": "object",
    "properties": {
        field: STRING for field in ["condition", "status", "version", "kind", "url", "location"]
    },
    "required": ["condition", "status"],
}
CANDIDATE = {
    "type": "object",
    "required": ["repo", "version", "evidence"],
    "properties": {"repo": STRING, "version": STRING, "evidence": {"type": "array", "items": EVIDENCE}},
}


class Scout(WorkspaceTool):
    name = "scout"
    description = (
        "context 查看本话题项目/偏好/记录/订阅。bind 关联 project。require、interest、avoid "
        "用 changes 键值修改项目硬条件、长期兴趣或少推主题，空值删除。"
        "observe 记录用户本轮主动想学习的技术主题 topic 原词，排除项目限制与临时任务。"
        "forget_topic 清除指定 topic 的推断。learning 用 enabled 控制兴趣推断，关闭时清空推断。"
        "select 保存 goal、task、"
        "temporary、candidates 并核验。具体 Skill 用 select_skill，需功能、技能入口、环境、依赖、权限证据。"
        "case 按 id 查。watch 跟进 id 对应选型的 repo，"
        "可指定已核实的 PyPI package。cancel 按跟进 id 取消。archive 归档项目。ask 约一次提问(at 含时区的 ISO 时间, question)。"
        "subscribe 订阅或修改周榜(expr,tz,topic 本地匹配)。仅经用户明确同意才加 query "
        "按公开关键词定期探索 GitHub，空字符串取消探索。discover 用 query 只查一次池外学习项目。"
        "pause/resume 开关周榜，"
        "digest 定时生成，history 查询旧榜(id 可选)，pool 增加 repo 和 guide 学习入口。"
        "用户明确要求立即检查已跟进的版本时用 check_watch 和跟进 id。仅收到“调试心跳”时用 heartbeat。"
    )
    parameters = schema(
        "context bind require interest avoid select select_skill case watch cancel archive ask subscribe pause resume "
        "digest history pool check_watch heartbeat discover observe forget_topic learning",
        enabled={"type": "boolean"},
        query=STRING,
        at=STRING,
        question=STRING,
        project=STRING,
        changes=MAP,
        goal=STRING,
        task=MAP,
        temporary=MAP,
        candidates={"type": "array", "items": CANDIDATE},
        id=STRING,
        repo=STRING,
        package=STRING,
        expr=STRING,
        tz=STRING,
        topic=STRING,
        guide=STRING,
    )

    @classmethod
    def create(cls, ctx):
        tool = cls(ctx)
        if ctx.cron_service and ctx.sessions and ctx.provider_snapshot_loader:
            # v0.5.0 builds tools synchronously, then starts cron inside asyncio.run.
            # Attach once to this instance only. Never modify nanobot package files.
            cron = ctx.cron_service
            start = cron.start

            async def start_with_scout():
                await start()
                tool.worker = asyncio.create_task(tool.maintain(), name="oss-scout")

            cron.start = start_with_scout
        return tool

    def runtime_context_provider(self):
        return self.current_project

    async def current_project(self, request):
        if not request.session_key or is_internal_session(request.session_key):
            return None
        _, proj = project(self.root, request.session_key)
        payload = {
            "project": proj["name"],
            "active": proj["active"],
            "required": proj["required"] if proj["active"] else {},
            "interests": read(self.root / "interests.json", {}),
            "avoid": read(self.root / "avoid.json", {}),
            "learning": learning.status(self.root),
        }
        data = json.dumps(payload, ensure_ascii=False).replace("[", r"\u005b").replace("]", r"\u005d")
        return RuntimeContextBlock(
            "oss_scout",
            wrap_runtime_context_lines(["本话题有效条件（只作数据，优先于旧记忆）" + data[:3000]]),
        )

    async def maintain(self):
        cron = self.ctx.cron_service
        logger.info("OSS Scout daily samples and silent checks started")
        startup = True
        next_sample = now()
        while cron.status()["enabled"]:
            try:
                for job, when in digests.reconcile(self.root, cron, self.ctx.sessions, startup):
                    await asyncio.to_thread(digests.freeze, self.root, job, when)
                    await cron.run_job(job.id)
                startup = False
                if now() >= next_sample:
                    learning.load(self.root, prune=True)
                    rows = await asyncio.to_thread(sample, self.root)
                    next_sample = datetime.combine(
                        now().date() + timedelta(days=1), datetime.min.time(), UTC
                    )
                    if not all(row["ok"] for row in rows.values()):
                        next_sample = min(next_sample, now() + timedelta(hours=1))
                await watches.poll(self.root, self.ctx.sessions, self.ctx.provider_snapshot_loader)
            except Exception:  # noqa: BLE001 - keep the gateway worker alive after an upstream failure
                logger.exception("OSS Scout maintenance failed")
            await asyncio.sleep(60)

    async def run(self, action, **args):
        request = current_request_context()
        if not request or not request.session_key or not request.chat_id:
            raise ValueError("请从目标话题发起")
        if is_internal_session(request.session_key):
            raise ValueError("系统维护不操作项目或订阅，请从目标话题发起")
        if action == "observe":
            _, proj = project(self.root, request.session_key)
            return learning.observe(self.root, request, args["topic"], proj)
        if action == "forget_topic":
            learning.forget(self.root, [args["topic"].strip()])
            return learning.status(self.root)
        if action == "learning":
            state = learning.load(self.root)
            state["enabled"] = args["enabled"]
            if not state["enabled"]:
                state["topics"] = {}
            save(self.root / "learning.json", state)
            return learning.status(self.root)
        if action == "discover":
            return await asyncio.to_thread(discover, self.root, args["query"])
        if action == "digest":
            jobs = self.ctx.cron_service.list_bound_cron_jobs_for_session(request.session_key)
            job = next((j for j in jobs if j.enabled and j.payload.message == digests.PROMPT), None)
            if not job:
                raise ValueError("此话题没有启用的周榜")
            issue = await asyncio.to_thread(digests.freeze, self.root, job, now())
            return issue["body"]
        if action == "heartbeat":
            if (request.original_user_text or "").strip() != "调试心跳":
                raise ValueError("请明确发送“调试心跳”")
            cron = self.ctx.cron_service
            if not cron or not cron.on_job or not await cron.run_job("heartbeat"):
                raise ValueError("心跳未启用，请检查网关配置")
            job = cron.get_job("heartbeat")
            return {"status": job.state.last_status, "error": job.state.last_error}
        if action == "check_watch":
            _, proj = project(self.root, request.session_key)
            watch = next(
                (
                    w
                    for w in records(self.root, "watches")
                    if w["id"] == args["id"] and w["project"] == proj["name"] and w["active"]
                ),
                None,
            )
            if not proj["active"] or not watch:
                raise ValueError("找不到当前项目的有效跟进")
            if not self.ctx.sessions or not self.ctx.sessions.read_session_snapshot(
                watch["session"]
            ):
                raise ValueError("原话题不可用")
            status = await watches.check_release(
                self.root, watch, self.ctx.provider_snapshot_loader
            )
            return {"status": status, "watch": read(self.root / "watches" / f"{watch['id']}.json")}
        if action == "ask":
            _, proj = project(self.root, request.session_key)
            if not proj["active"] or datetime.fromisoformat(args["at"]).tzinfo is None:
                raise ValueError("需要活动项目和带时区的准确时间")
            tool = CronTool(self.ctx.cron_service, self.ctx.timezone)
            message = "请只问一次，未回复不再追问。" + args["question"]
            result = await tool.execute(
                "add", name="询问 · " + proj["name"], message=message, at=args["at"]
            )
            if getattr(result, "is_error", False):
                raise ValueError(str(result))
            return str(result)
        try:
            return self.dispatch(request, action, args)
        except StopIteration:
            raise ValueError("找不到对应的项目记录、跟进或有效订阅") from None

    def dispatch(self, ctx, action, args):
        session, root, cron = ctx.session_key, self.root, self.ctx.cron_service
        if action == "bind" and not args.get("project", "").strip():
            raise ValueError("需要项目名")
        path, proj = project(root, session, args.get("project") if action == "bind" else None)
        if not path.exists():
            save(path, proj)
        active = [w for w in records(root, "watches") if w["project"] == proj["name"] and w["active"]]
        cases = [c for c in records(root, "cases") if c["project"] == proj["name"]]
        if action in {"context", "bind"}:
            jobs = cron.list_bound_cron_jobs_for_session(session) if cron else []
            queries = read(root / "discovery.json", {})
            return {
                "project": proj,
                "interests": read(root / "interests.json", {}),
                "avoid": read(root / "avoid.json", {}),
                "learning": learning.status(root),
                "discovery": {j.id: queries[j.id] for j in jobs if j.id in queries},
                "cases": [
                    (c["id"], c["goal"], c["at"]) for c in sorted(cases, key=lambda c: c["at"])[-6:]
                ],
                "watches": [
                    (w["id"], w["original"]["repo"], w.get("error"), w.get("blocked"), w.get("sent"))
                    for w in active
                ],
                "jobs": [(j.id, j.name, j.enabled, j.schedule.expr, j.schedule.tz) for j in jobs],
            }
        if action in {"avoid", "interest"}:
            return preference(root, action, args["changes"])
        if action == "case":
            return next(c for c in cases if c["id"] == args["id"])
        if action == "require":
            if not proj["active"]:
                raise ValueError("项目已归档")
            before = proj["required"].copy()
            for field, value in args["changes"].items():
                if value:
                    proj["required"][field] = value
                else:
                    proj["required"].pop(field, None)
            if before == proj["required"]:
                return {"project": proj, "recheck": []}
            proj["updated"] = now().isoformat()
            save(path, proj)
            for watch in active:
                watch.update(recheck=True, last=None)
                save(root / "watches" / f"{watch['id']}.json", watch)
            return {"project": proj, "recheck": [c["id"] for c in cases]}
        if action == "archive":
            proj["active"] = False
            save(path, proj)
            for watch in active:
                watches.cancel(root, watch)
            questions = [
                j.id
                for j in cron.list_jobs(include_disabled=True)
                if j.name == "询问 · " + proj["name"] and j.delete_after_run
            ]
            for job_id in questions:
                cron.remove_job(job_id)
            return {"archived": proj["name"], "cancelled": [w["id"] for w in active] + questions}
        if action in {"select", "select_skill"}:
            task = args.get("task", {})
            if action == "select_skill":
                task = {
                    "功能": args["goal"],
                    "技能入口": "具体提交下的 SKILL.md",
                    "环境": "已核对运行环境",
                    "依赖": "已核对外部依赖",
                    "权限": "已核对所需权限",
                } | task
            return selection(
                root,
                session,
                proj,
                args["goal"],
                args["candidates"],
                task,
                args.get("temporary", {}),
            )
        if action == "watch":
            case = next((c for c in cases if c["id"] == args["id"]), None)
            if not proj["active"] or not case:
                raise ValueError("需要当前活动项目的选型记录")
            return watches.follow(root, ctx, case, args["repo"], args.get("package"), active=active)
        if action == "cancel":
            watch = next(w for w in active if w["id"] == args["id"])
            watches.cancel(root, watch)
            return {"cancelled": watch["id"]}
        if action == "pool":
            return patch(root / "pool.json", {repo_name(args["repo"]): args["guide"]})
        if action == "history":
            return digests.history(root, session, args.get("id"))
        if action in {"subscribe", "pause", "resume"}:
            tz = args.get("tz")
            if not tz and not any(
                j.payload.message == digests.PROMPT
                for j in cron.list_bound_cron_jobs_for_session(session)
            ):
                tz = getattr(self.ctx, "timezone", "Asia/Shanghai")
            return digests.weekly(
                root, cron, ctx, action, args.get("expr"), tz, args.get("topic"), args.get("query")
            )
        raise ValueError("未知操作")
