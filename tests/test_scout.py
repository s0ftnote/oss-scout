import asyncio
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nanobot.agent.tools.context import RequestContext
from nanobot.bus.events import OutboundMessage
from nanobot.cron.service import CronService
from nanobot.triggers.local_runner import run_local_trigger_queue
from nanobot.triggers.local_store import LocalTriggerStore

from scout import digests, watches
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
            self.assertEqual(list(digests.reconcile(self.root, self.cron, sessions, True)), [job.id])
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
