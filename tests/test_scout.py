import asyncio
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nanobot.agent.memory import MemoryStore
from nanobot.agent.tools.context import RequestContext, request_context
from nanobot.bus.events import OutboundMessage
from nanobot.config.loader import load_config, resolve_config_env_vars
from nanobot.cron.service import CronService
from nanobot.cron.types import CronJob, CronPayload, CronSchedule
from nanobot.triggers.local_runner import run_local_trigger_queue
from nanobot.triggers.local_store import LocalTriggerStore

from scout import digests, setup, watches
from scout.data import read, save
from scout.public import lookup
from scout.records import check, records
from scout.stars import rank
from scout.tools import Scout

A = RequestContext("websocket", "a", session_key="websocket:a")
B = RequestContext("websocket", "b", session_key="websocket:b")
FRIDAY = datetime(2026, 12, 11, 10, 1, tzinfo=UTC)


def numpy():
    return {
        "repo": "numpy/numpy",
        "version": "1.25.2",
        "evidence": [
            {
                "condition": "运行",
                "version": "1.25.2",
                "status": "不满足",
                "kind": "文档",
                "url": "https://numpy.org/doc/1.26/release/1.25.2-notes.html",
                "location": "计划支持",
            }
        ],
    }


def release(version, supports):
    return {
        "version": version,
        "url": f"https://pypi.org/project/numpy/{version}/",
        "text": "",
        "classifiers": ["Programming Language :: Python :: " + supports],
    }


class ScoutTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cron = CronService(self.root / "cron/jobs.json")
        await self.cron.start()
        self.addCleanup(self.cron.stop)
        self.tool = Scout(SimpleNamespace(workspace=self.root, cron_service=self.cron))
        self.call("bind", project="数据")
        self.call("require", changes={"运行": "Python 3.12"})

    def call(self, action, ctx=A, **kwargs):
        return self.tool.dispatch(ctx, action, kwargs)

    def watch(self):
        case = self.call("select", goal="数组计算", candidates=[numpy()])
        self.assertEqual(case["passed"], [])
        return self.call("watch", repo="numpy/numpy", id=case["id"], package="numpy")

    def test_gate(self):
        candidate = numpy()
        row = candidate["evidence"][0]
        row["status"] = "满足"
        required = {"运行": "Python 3.12"}
        self.assertFalse(check(required, candidate))
        self.assertIn("离线", check(required | {"离线": "必要"}, candidate))
        for k in ["url", "kind", "version", "location", "status"]:
            self.assertTrue(check(required, dict(candidate, evidence=[row | {k: ""}])))
        self.assertTrue(check(required, dict(candidate, evidence=[row, row])))

    def test_deployment_needs_more_than_test_imports(self):
        candidate = numpy()
        row = candidate["evidence"][0]
        row.update(condition="部署", status="满足", kind="源码", location="Python imports")
        row["url"] = "https://github.com/numpy/numpy/blob/v1.25.2/tests/test_feature.py"
        self.assertIn("待验证", check({"部署": "Python 服务"}, candidate)["部署"])
        row["condition"] = "功能"
        self.assertFalse(check({"功能": "业务规则"}, candidate))

    def test_watch_does_not_restore_removed_constraints(self):
        case = self.call("select", goal="数组计算", candidates=[numpy()], task={"运行": "Python 3.12"})
        self.assertEqual(case["task"], {})
        self.assertEqual(case["required"], {"运行": "Python 3.12"})

    async def test_scope(self):
        self.call("interest", changes={"语言": "Python"})
        case = self.call("select", goal="试用", candidates=[numpy()], temporary={"离线": "是"})
        self.assertIn("离线", case["required"])
        self.assertNotIn("离线", self.call("context")["project"]["required"])
        self.assertEqual(self.call("context", B)["project"]["required"], {})
        self.assertIn("Python", (await self.tool.current_project(B)).content)
        self.call("require", changes={"运行": ""})
        self.call("interest", changes={"语言": ""})
        self.call("bind", B, project="数据")
        self.assertNotIn("Python", (await self.tool.current_project(B)).content)
        self.assertEqual(self.call("case", B, id=case["id"])["required"]["运行"], "Python 3.12")

    def test_setup_preserves_local_options_and_dream_guide(self):
        config = self.root / "config.json"
        with patch.object(setup, "ROOT", self.root), patch.object(setup, "CONFIG", config):
            setup.prepare()
            self.assertNotIn("heartbeat", read(config).get("gateway", {}))
            memory = MemoryStore(self.root)
            memory.append_history("本次任务需要离线")
            prompt, _ = memory.build_dream_prompt()
            self.assertIn("小屿的长期记忆", prompt)
            memory.dream_prompt_file.write_text("自定义策略", "utf-8")
            save(config, {"gateway": {"heartbeat": {"enabled": False, "intervalS": 900}}})
            setup.prepare()
            self.assertFalse(read(config)["gateway"]["heartbeat"]["enabled"])
            setup.prepare(heartbeat=True)
            self.assertEqual(
                read(config)["gateway"]["heartbeat"], {"enabled": True, "intervalS": 900}
            )
            self.assertEqual(memory.dream_prompt_file.read_text("utf-8"), "自定义策略")

    async def test_manual_heartbeat(self):
        calls = []

        async def run(job):
            calls.append(job.id)

        self.cron.on_job = run
        self.cron.register_system_job(
            CronJob(
                id="heartbeat",
                name="heartbeat",
                schedule=CronSchedule(kind="every", every_ms=1800000),
                payload=CronPayload(kind="system_event"),
            )
        )
        with request_context(A), self.assertRaises(ValueError):
            await self.tool.run("heartbeat")
        request = RequestContext(
            "websocket", "a", session_key=A.session_key, original_user_text="调试心跳"
        )
        with request_context(request):
            self.assertEqual((await self.tool.run("heartbeat"))["status"], "ok")
        self.assertEqual(calls, ["heartbeat"])
        for sid in ("heartbeat", "dream:1"):
            internal = RequestContext("websocket", "a", session_key=sid)
            self.assertIsNone(await self.tool.current_project(internal))
            with request_context(internal), self.assertRaises(ValueError):
                await self.tool.run("require", changes={"运行": "Python 3.14"})

    async def test_same_project_across_topics(self):
        case = self.call("select", goal="计算", candidates=[numpy()])
        args = {"id": case["id"], "repo": "numpy/numpy", "package": "numpy"}
        with self.assertRaises(ValueError):
            self.call("watch", B, **args)
        self.call("bind", B, project="数据")
        watch = self.call("watch", B, **args)
        self.assertEqual(self.call("watch", A, **args)["id"], watch["id"])
        store = LocalTriggerStore(self.root)
        self.assertEqual(store.get(watch["trigger"]).session_key, B.session_key)
        self.assertEqual(len(store.list_triggers()), 1)
        self.call("cancel", A, id=watch["id"])
        self.assertIsNone(store.get(watch["trigger"]))

    async def test_watch_stays_with_requested_topic(self):
        watch = self.watch()
        self.call("bind", B, project="数据")
        other = self.call("select", B, goal="图像处理", candidates=[numpy()])
        with self.assertRaisesRegex(ValueError, "其他话题已跟进"):
            self.call("watch", B, id=other["id"], repo="NumPy/NumPy")
        self.call("bind", A, project="客服")
        with self.assertRaisesRegex(ValueError, "原话题已切换项目"):
            self.call("watch", B, id=watch["case"], repo="numpy/numpy")
        with patch("scout.watches.latest", return_value=release("1.26.0", "3.12")) as fetch:
            status = await watches.check_release(self.root, watch, None)
            self.assertIn("原话题已切换项目", status)
            fetch.assert_not_called()
            self.call("bind", A, project="数据")
            await watches.check_release(self.root, watch, None)
        store = LocalTriggerStore(self.root)
        self.assertEqual(len(store.claim_deliveries()), 1)
        self.assertEqual(store.get(watch["trigger"]).session_key, A.session_key)

    async def test_reverting_requirement_does_not_repeat_alert(self):
        watch = self.watch()
        store = LocalTriggerStore(self.root)
        await watches.evaluate(self.root, watch, release("1.26.0", "3.12"))
        self.assertEqual(len(store.claim_deliveries()), 1)
        for value in ("Python 3.13", "Python 3.12"):
            self.call("require", changes={"运行": value})
            watch = records(self.root, "watches")[0]
            await watches.evaluate(self.root, watch, release("1.26.0", "3.12"))
        self.assertTrue(watches.settled(watch))
        await watches.evaluate(self.root, watch, release("1.26.1", "3.12"))
        self.assertEqual(store.claim_deliveries(), [])

    async def test_requirement_change_rearms_after_first_notification(self):
        watch = self.watch()
        store = LocalTriggerStore(self.root)
        await watches.evaluate(self.root, watch, release("1.26.0", "3.12"))
        self.assertEqual(len(store.claim_deliveries()), 1)
        self.call("bind", B, project="数据")
        self.call("require", B, changes={"运行": "Python 3.13"})
        sessions = SimpleNamespace(read_session_snapshot=lambda sid: SimpleNamespace(messages=[]))
        self.tool.ctx.sessions = sessions
        self.tool.ctx.provider_snapshot_loader = None
        with patch("scout.watches.latest", return_value=release("1.26.0", "3.12")):
            await watches.poll(self.root, sessions, None)
        self.assertIn("运行", records(self.root, "watches")[0]["blocked"])
        with patch("scout.watches.latest", return_value=release("2.1.0", "3.13")) as fetch:
            await watches.poll(self.root, sessions, None)
            fetch.assert_not_called()
            with request_context(B):
                result = await self.tool.run("check_watch", id=watch["id"])
            self.assertEqual(len(result["watch"]["sent"]), 2)
            self.assertEqual(len(store.claim_deliveries()), 1)
            self.call("require", B, changes={"运行": ""})
            await watches.poll(self.root, sessions, None)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(store.claim_deliveries(), [])

    async def test_same_release_is_not_an_update(self):
        watch = self.watch()
        self.call("require", changes={"运行": "Python 3.11"})
        watch = records(self.root, "watches")[0]
        await watches.evaluate(self.root, watch, release("1.25.2", "3.11"))
        self.assertEqual(watch["blocked"], {})
        self.assertFalse(LocalTriggerStore(self.root).claim_deliveries())

    def samples(self):
        end = FRIDAY.date()
        for d, counts in [(end - timedelta(days=7), [100, 200, 50]), (end, [130, 280, 80, 500])]:
            data = {}
            for i, n in enumerate(counts):
                name = f"a/{i}"
                data[name] = {
                    "name": name,
                    "stars": n,
                    "id": i,
                    "ok": True,
                    "archived": False,
                    "at": str(d) + "T00:00:00+00:00",
                    "guide": "Python 示例",
                }
            save(self.root / "stars" / f"{d}.json", data)

    def test_mcp_config_is_opt_in_and_preserves_other_servers(self):
        config = self.root / "config.json"
        save(config, {"tools": {"mcpServers": {"docs": {"command": "local-docs"}}}})
        with (
            patch.object(setup, "ROOT", self.root),
            patch.object(setup, "CONFIG", config),
            patch.dict(os.environ, SCOUT_GITHUB_TOKEN="fake-token"),
        ):
            setup.prepare(github_mcp=True)
            setup.prepare()
            self.assertNotIn("fake-token", config.read_text())
            servers = resolve_config_env_vars(load_config(config)).tools.mcp_servers
            server = servers["scout-github"]
            self.assertEqual(server.headers["Authorization"], "Bearer fake-token")
            self.assertEqual(server.headers["X-MCP-Readonly"], "true")
            self.assertEqual(
                set(server.enabled_tools),
                {
                    "search_repositories",
                    "get_file_contents",
                    "get_commit",
                    "get_latest_release",
                    "get_release_by_tag",
                },
            )
            setup.prepare(github_mcp=False)
            self.assertEqual(list(load_config(config).tools.mcp_servers), ["docs"])

    def test_skill_requires_specific_file_and_permissions(self):
        self.call("bind", project="解析 PDF")
        sha = "a" * 40
        url = f"https://github.com/example/tools/blob/{sha}/skills/pdf/SKILL.md"
        rows = [
            {
                "condition": name,
                "version": sha,
                "url": url,
                "kind": "文档",
                "status": "满足",
                "location": name,
            }
            for name in ("技能入口", "功能", "环境", "依赖", "权限")
        ]
        item = {"repo": "example/tools", "version": sha, "evidence": rows}
        result = self.call("select_skill", goal="读 PDF", candidates=[item])
        self.assertEqual(result["passed"][0]["skill"], url)
        rows.pop()
        rows[0]["url"] = url.replace(sha, "main")
        result = self.call("select_skill", goal="读 PDF", candidates=[item])
        self.assertFalse(result["passed"])
        self.assertEqual(set(item["blocked"]), {"技能入口", "权限"})

    async def test_discovery_keeps_personal_context_local(self):
        self.call("interest", changes={"语言": "Python", "方向": "音频"})
        self.call("avoid", B, changes={"不再关注": "音频"})
        self.assertEqual(self.call("context")["interests"], {"语言": "Python"})
        self.call("interest", B, changes={"方向": "音频"})
        self.assertEqual(self.call("context")["avoid"], {})
        self.call("avoid", changes={"少推": "video"})
        hits = [
            {
                "repo": repo,
                "branch": "main",
                "description": "音频",
                "topics": topics,
                "archived": False,
            }
            for repo, topics in [
                ("numpy/numpy", []),
                ("dev/movie", ["video"]),
                ("dev/audio", ["Python"]),
                ("dev/without-guide", []),
            ]
        ]
        url = "https://github.com/dev/audio/blob/" + "a" * 40 + "/README.md#L1"
        with request_context(B), patch("scout.discovery.lookup") as lookup:
            lookup.side_effect = [
                hits,
                {"text": "# Audio\n## Quick Start\nDemo", "url": url},
                {"text": "# Info", "url": "other"},
            ]
            result = await self.tool.run("discover", query="sound")
            self.assertEqual(
                lookup.call_args_list[0].kwargs["query"], "sound archived:false fork:false"
            )
            self.assertEqual([r["repo"] for r in result["items"]], ["dev/audio"])
            self.assertTrue(result["items"][0]["url"].endswith("#L2"))
            self.assertEqual(result["items"][0]["interest"], "Python")
            self.assertFalse(self.cron.list_jobs())
            self.assertFalse((self.root / "pool.json").exists())
            await self.tool.run("discover", query="video")
            self.assertEqual(lookup.call_count, 3)

    async def test_weekly_discovery_freezes_and_can_be_turned_off(self):
        self.samples()
        sub = self.call("subscribe", query="arrays")
        self.assertEqual(self.call("context")["discovery"], {sub["id"]: "arrays"})
        self.assertFalse(self.call("context", B)["discovery"])
        hit = {
            "repo": "dev/new",
            "description": "arrays",
            "topics": [],
            "branch": "main",
            "archived": False,
        }
        doc = {
            "text": "```sh\n# Example\n```\n## Usage",
            "url": "https://github.com/dev/new/blob/sha/README.md#L1",
        }
        with request_context(A), patch("scout.discovery.lookup") as lookup:
            lookup.side_effect = [[hit] + [dict(hit, archived=True)] * 5, doc, [hit]]
            with patch("scout.tools.now", return_value=FRIDAY):
                body = await self.tool.run("digest")
                self.assertIn("dev/new", body)
                self.assertIn("README.md#L4", body)
                self.assertEqual(await self.tool.run("digest"), body)
                self.assertEqual(lookup.call_count, 2)
                self.assertEqual([r["id"] for r in self.call("history")["top"]], [1, 0, 2])
            with patch("scout.tools.now", return_value=FRIDAY + timedelta(days=7)):
                self.assertNotIn("dev/new", await self.tool.run("digest"))
                self.assertEqual(lookup.call_args.kwargs["page"], 2)
            self.call("pause")
            self.assertFalse(self.call("subscribe", query="")["enabled"])
            with self.assertRaises(ValueError):
                await self.tool.run("digest")
            self.assertIsNone(self.call("resume")["query"])
            with patch("scout.tools.now", return_value=FRIDAY + timedelta(days=14)):
                self.assertNotIn("池外学习项目", await self.tool.run("digest"))
            self.assertEqual(lookup.call_count, 3)

    async def test_discovery_failure_preserves_rank(self):
        self.samples()
        self.call("subscribe", topic="Python")
        job = self.cron.list_jobs()[0]
        with patch("scout.discovery.lookup", side_effect=OSError):
            first = digests.freeze(self.root, job, FRIDAY)
            self.assertNotIn("discovery", first)
            self.call("subscribe", query="helpdesk")
            second = digests.freeze(self.root, job, FRIDAY + timedelta(days=7))
            self.assertIn("暂不可用", second["body"])
            self.assertEqual(second["top"], first["top"])

    async def test_digest_freeze(self):
        self.samples()
        self.call("subscribe", topic="Python")
        job = self.cron.list_jobs()[0]
        issue = digests.freeze(self.root, job, FRIDAY)
        self.assertEqual([r["id"] for r in issue["top"]], [1, 0, 2])
        self.assertEqual(issue["comparable"], 3)
        self.assertEqual(len(issue["related"]), 3)
        self.assertEqual(len(issue["missing"]), 1)
        save(self.root / "stars" / f"{FRIDAY.date()}.json", {})
        self.assertEqual(digests.freeze(self.root, job, FRIDAY), issue)
        self.assertEqual(self.call("history")["top"][1]["name"], "a/0")
        self.assertNotIn("top", self.call("history", B))
        self.assertFalse(self.call("pause")["enabled"])
        self.assertTrue(self.call("resume")["enabled"])

    async def test_no_gap_estimate(self):
        self.samples()
        end = FRIDAY.date()
        self.assertFalse(rank(self.root, end + timedelta(days=1))["top"])
        self.call("subscribe")
        issue = digests.freeze(self.root, self.cron.list_jobs()[0], FRIDAY - timedelta(days=7))
        self.assertIn("数据积累中", issue["body"])

    async def test_missed_slot_once(self):
        self.call("subscribe")
        job = self.cron.list_jobs()[0]
        session = SimpleNamespace(key=A.session_key, messages=[])
        sessions = SimpleNamespace(read_session_snapshot=lambda sid: session)
        with patch("scout.digests.now", return_value=FRIDAY):
            store = read(self.cron.store_path)
            store["jobs"][0]["updatedAtMs"] = int((FRIDAY - timedelta(days=18)).timestamp() * 1000)
            save(self.cron.store_path, store)
            [(missed, when)] = digests.reconcile(self.root, self.cron, sessions, True)
            self.assertEqual(missed.id, job.id)
            digests.freeze(self.root, missed, when)
            self.assertEqual(list(digests.reconcile(self.root, self.cron, sessions, True)), [])
            session.messages.append({"role": "assistant", "content": self.call("history")["body"]})
            list(digests.reconcile(self.root, self.cron, sessions))
            self.assertEqual(self.call("history")["state"], "已送达")
            self.call("pause")
            self.assertFalse(list(digests.reconcile(self.root, self.cron, sessions, True)))

    async def test_blocked_and_archive(self):
        watch = self.watch()
        self.call("require", changes={"离线": "必须"})
        watch = records(self.root, "watches")[0]
        await watches.evaluate(self.root, watch, release("1.26.0", "3.12"))
        self.assertIn("离线", watch["blocked"])
        store = LocalTriggerStore(self.root)
        self.assertEqual(store.claim_deliveries(), [])
        self.call("subscribe")
        self.call("archive")
        self.assertFalse(store.get(watch["trigger"]))
        self.assertTrue(self.cron.list_jobs())
        self.assertFalse(self.call("context")["project"]["active"])

    async def test_conflicting_release(self):
        watch = self.watch()
        for v in ["1.26.0rc1", "1.24.0", "1.26.0"]:
            data = release(v, "3.12")
            if v == "1.26.0":
                data["requires"] = "<3.12"
            await watches.evaluate(self.root, watch, data)
        self.assertFalse(LocalTriggerStore(self.root).claim_deliveries())

    async def test_no_repeated_patches(self):
        watch = self.watch()
        for v in ["1.26.0", "1.26.1", "1.27.0"]:
            await watches.evaluate(self.root, watch, release(v, "3.12"))
        self.assertEqual(len(LocalTriggerStore(self.root).claim_deliveries()), 1)

    async def test_avoid_keeps_order(self):
        self.samples()
        self.call("subscribe", topic="Python")
        self.call("avoid", changes={"少推": "Python"})
        issue = digests.freeze(self.root, self.cron.list_jobs()[0], FRIDAY)
        self.assertEqual(issue["related"], [])
        self.assertEqual([r["id"] for r in issue["top"]], [1, 0, 2])

    async def test_cancel(self):
        watch = self.watch()
        self.call("cancel", id=watch["id"])
        await watches.evaluate(self.root, watch, release("1.26.0", "3.12"))
        self.assertFalse(LocalTriggerStore(self.root).claim_deliveries())

    async def test_trigger(self):
        await self.replay(release("1.25.2", "3.11"), release("1.26.0", "3.12"))

    async def replay(self, old, new):
        watch = self.watch()
        self.call("bind", B, project="客服")
        store = LocalTriggerStore(self.root)
        await watches.evaluate(self.root, watch, old)
        self.assertFalse(store.claim_deliveries())
        await watches.evaluate(self.root, watch, new)
        await watches.evaluate(self.root, records(self.root, "watches")[0], new)
        messages = []

        async def submit(msg):
            messages.append(msg)
            return OutboundMessage(channel=msg.channel, chat_id=msg.chat_id, content="ok")

        task = asyncio.create_task(
            run_local_trigger_queue(
                store=store, submit_turn=submit, is_channel_enabled=lambda c: True, poll_interval_s=0.02
            )
        )
        try:
            await asyncio.sleep(0.2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual([m.session_key_override for m in messages], [A.session_key])
        self.assertIn("1.26.0", messages[0].content)
        self.assertEqual(store.get(watch["trigger"]).last_status, "ok")

    @unittest.skipUnless(os.getenv("SCOUT_LIVE"), "public network")
    async def test_real_pypi(self):
        old, new = [await asyncio.to_thread(watches.pypi, "numpy", v) for v in ("1.25.2", "1.26.0")]
        self.assertNotIn("Programming Language :: Python :: 3.12", old["classifiers"])
        await self.replay(old, new)

    @unittest.skipUnless(os.getenv("SCOUT_LIVE"), "public network")
    def test_real_github(self):
        self.assertTrue(lookup("search", query="helpdesk language:python"))
        self.assertEqual(lookup("repo", "HKUDS/nanobot")["full_name"], "HKUDS/nanobot")
        self.assertFalse(lookup("release", "HKUDS/nanobot", ref="v0.5.0")["prerelease"])
        for repo, ref, path, start, expected in [
            ("chatwoot/chatwoot", "v4.20.3", "spec/models/message_spec.rb", 288, "reopens resolved"),
            (
                "django-helpdesk/django-helpdesk",
                "v2.6.2",
                "tests/test_email_reopen.py",
                49,
                "EMAIL_REOPEN_STATUSES",
            ),
            ("anthropics/skills", "main", "skills/pdf/SKILL.md", 1, "pdf"),
        ]:
            result = lookup("file", repo, ref=ref, path=path, start=start)
            self.assertIn(expected, result["text"])
            self.assertIn(result["commit"], result["url"])
