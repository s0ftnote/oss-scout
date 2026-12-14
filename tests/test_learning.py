"""User conversations can guide discovery without changing selection or subscriptions."""

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from nanobot.agent.tools.context import RequestContext, request_context
from nanobot.cron.service import CronService

from scout import digests, learning
from scout.data import read, save
from scout.tools import Scout

FRIDAY = datetime(2026, 12, 11, 10, 1, tzinfo=UTC)


class LearningTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "learning.json"
        self.cron = CronService(self.root / "cron/jobs.json")
        await self.cron.start()
        self.addCleanup(self.cron.stop)
        self.tool = Scout(SimpleNamespace(workspace=self.root, cron_service=self.cron))
        self.ctx = RequestContext(
            "websocket",
            "a",
            session_key="websocket:a",
            original_user_text="想深入了解 Rust 的所有权",
        )
        self.enterContext(request_context(self.ctx))
        self.clock = self.enterContext(patch("scout.learning.now", return_value=FRIDAY))

    async def learn_rust(self):
        for offset in (1, 0):
            self.clock.return_value = FRIDAY - timedelta(days=offset)
            await self.tool.run("observe", topic="Rust")

    def test_technical_terms_are_not_parts_of_other_names(self):
        for text, term in (("django/django", "Go"), ("JavaScript", "Java"), ("trust", "Rust")):
            self.assertEqual(learning.match(text, [], {term: 2}), (None, 0))
        self.assertEqual(learning.match("想学rust编译", [], {"Rust": 2}), ("Rust", 2))
        self.assertTrue(learning.mentions("示例：C++", "C++"))

    async def test_distinct_days_expiration_and_storage(self):
        await self.tool.run("observe", topic="Rust")
        await self.tool.run("observe", topic="rust")
        self.assertEqual(learning.status(self.root)["recent"], {})
        self.assertEqual(read(self.path)["topics"], {"Rust": ["2026-12-11"]})
        self.clock.return_value = FRIDAY + timedelta(days=29)
        await self.tool.run("observe", topic="RUST")
        self.assertEqual(learning.status(self.root)["recent"], {"Rust": 2})
        self.clock.return_value = FRIDAY + timedelta(days=30)
        self.assertFalse(learning.status(self.root)["recent"])
        self.clock.return_value = FRIDAY + timedelta(days=60)
        learning.load(self.root, prune=True)
        self.assertFalse(read(self.path)["topics"])
        self.assertFalse(self.cron.list_jobs())

    async def test_only_new_user_topics(self):
        with self.assertRaises(ValueError):
            await self.tool.run("observe", topic="Python")
        for options in (
            {"metadata": {"_cron_trigger": {}}},
            {"metadata": {"_local_trigger": {}}},
            {"persist_session": False},
            {"log_content": False},
        ):
            with request_context(
                RequestContext(
                    "websocket",
                    "a",
                    session_key="websocket:a",
                    original_user_text="了解 Rust",
                    **options,
                )
            ):
                await self.tool.run("observe", topic="Rust")
        await self.tool.run("require", changes={"运行": "Rust 1.82"})
        await self.tool.run("observe", topic="Rust")
        self.assertFalse(self.path.exists())

    async def test_correction_and_opt_out(self):
        await self.learn_rust()
        await self.tool.run("forget_topic", topic="rust")
        self.assertEqual(read(self.path)["topics"], {})
        await self.learn_rust()
        await self.tool.run("avoid", changes={"方向": "rust"})
        await self.tool.run("observe", topic="Rust")
        self.assertEqual(read(self.path)["topics"], {})
        await self.tool.run("avoid", changes={"方向": ""})
        self.assertFalse(learning.status(self.root)["recent"])
        await self.learn_rust()
        await self.tool.run("interest", changes={"语言": "Python"})
        await self.tool.run("learning", enabled=False)
        await self.tool.run("observe", topic="Rust")
        self.assertEqual(read(self.path), {"enabled": False, "topics": {}})
        await self.tool.run("learning", enabled=True)
        context = await self.tool.run("context")
        self.assertEqual(context["interests"], {"语言": "Python"})
        self.assertFalse(context["learning"]["recent"])
        self.assertFalse(context["project"]["required"])

    async def test_personalization_without_public_query_or_rank_changes(self):
        await self.learn_rust()
        await self.tool.run("interest", changes={"语言": "Python"})
        await self.tool.run("subscribe")
        job = self.cron.list_jobs()[0]
        for offset in (7, 0):
            day = (FRIDAY - timedelta(days=offset)).date()
            rows = {}
            for index, lang in enumerate(("Rust", "Python")):
                name = f"test/{lang}"
                rows[name] = {
                    "id": index,
                    "name": name,
                    "stars": 100 - offset * (2 - index),
                    "guide": lang,
                    "ok": True,
                    "archived": False,
                    "at": f"{day}T00:00:00+00:00",
                }
            save(self.root / "stars" / f"{day}.json", rows)
        with patch("scout.discovery.lookup") as lookup:
            issue = digests.freeze(self.root, job, FRIDAY)
            lookup.assert_not_called()
        self.assertEqual([row["name"] for row in issue["top"]], ["test/Rust", "test/Python"])
        self.assertEqual([name for name, _ in issue["related"]], ["test/Python", "test/Rust"])
        self.assertIn("2 天问过「Rust」", issue["body"])
        await self.tool.run("forget_topic", topic="Rust")
        self.assertEqual(digests.freeze(self.root, job, FRIDAY), issue)

    async def test_discovery_orders_explicit_then_inferred_then_other(self):
        await self.learn_rust()
        await self.tool.run("interest", changes={"语言": "Python"})
        hits = [
            {
                "repo": "test/" + lang,
                "description": lang,
                "topics": [],
                "branch": "main",
                "archived": False,
            }
            for lang in ("Java", "Rust", "Python")
        ]
        doc = {"text": "# Quick start", "url": "https://github.com/test/example/README.md"}
        with patch("scout.discovery.lookup", side_effect=[hits, doc, doc, doc]) as lookup:
            result = await self.tool.run("discover", query="helpdesk")
        self.assertEqual(
            lookup.call_args_list[0].kwargs["query"], "helpdesk archived:false fork:false"
        )
        self.assertEqual([i["interest"] for i in result["items"]], ["Python", "Rust", None])
        self.assertEqual(result["items"][1]["inferred_days"], 2)
