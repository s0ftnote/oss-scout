"""A scripted LLM exercises the official AgentLoop, tools, scheduler and session DB."""

import asyncio
import json
import shutil
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from nanobot.agent.loop import AgentLoop
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.config.schema import Config
from nanobot.cron.bound_runner import run_bound_cron_job
from nanobot.cron.service import CronService
from nanobot.prompt_assembly import build_context_builder
from nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from nanobot.session.manager import SessionManager

from scout import digests
from scout.data import now
from scout.setup import BASE


class Script(LLMProvider):
    def __init__(self):
        super().__init__(provider_name="custom")
        self.calls = []
        self.prompts = []

    def get_default_model(self):
        return "test"

    async def chat(self, messages, **kwargs):
        self.prompts.append(str(messages))
        if not self.calls:
            return LLMResponse("是否继续查组件依赖？")
        step = self.calls.pop(0)
        if isinstance(step, str):
            return LLMResponse(step)
        if step is None:
            return LLMResponse(next(m["content"] for m in reversed(messages) if m["role"] == "tool"))
        return LLMResponse(None, [ToolCallRequest(uuid4().hex, *step)], "tool_calls")


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_turns(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp) / "workspace"
            shutil.copytree(BASE / "skills", root / "skills")
            shutil.copyfile(BASE / "assistant.md", root / "AGENTS.md")
            (root / ".oss-scout").touch()
            config = Config()
            config.agents.defaults.workspace = str(root)
            config.tools.exec.enable = False
            sessions = SessionManager(root, sessions_root=Path(tmp) / "sessions")
            provider = Script()
            cron = CronService(root / "cron/jobs.json")
            agent = AgentLoop.from_config(
                config,
                context_builder=build_context_builder(config),
                provider=provider,
                tool_registry=ToolRegistry(),
                session_manager=sessions,
                cron_service=cron,
            )
            self.assertIn("scout", agent.tools.tool_names)

            async def execute(job):
                return await run_bound_cron_job(job, agent=agent, cron=cron)

            cron.on_job = execute
            await cron.start()
            self.addCleanup(cron.stop)

            async def say(topic, content, *steps):
                provider.calls = list(steps)
                return (
                    await agent.process_direct(
                        content, session_key="websocket:" + topic, channel="websocket", chat_id=topic
                    )
                ).content

            await say(
                "A",
                "$compare-practices 工单关闭后客户又回复怎么办？",
                ("scout", {"action": "bind", "project": "客服"}),
                "已记录客服场景",
            )
            result = await say(
                "A",
                "$select-component 只能部署 Python 服务",
                ("scout", {"action": "require", "changes": {"部署": "Python"}}),
                None,
            )
            self.assertIn("成熟实践调研", provider.prompts[0])
            self.assertIn("项目、组件与 Skill 选型", provider.prompts[2])
            self.assertIn("客服", result)
            self.assertIn("Python", result)
            self.assertIn("从对话里学习", provider.prompts[0])
            for offset, topic in enumerate(("A", "B")):
                with patch("scout.learning.now", return_value=now() - timedelta(days=1 - offset)):
                    result = await say(
                        topic,
                        "我想深入了解 Rust 的所有权",
                        ("scout", {"action": "observe", "topic": "Rust"}),
                        None,
                    )
                    self.assertEqual(json.loads(result)["inferred"], offset == 1)
            at = (now() + timedelta(seconds=3)).isoformat()
            await say(
                "A",
                "只在此话题再问一次",
                ("scout", {"action": "ask", "at": at, "question": "是否继续查组件依赖？"}),
                "已约好",
            )
            self.assertEqual(len(cron.list_bound_cron_jobs_for_session("websocket:A")), 1)
            result = await say("B", "这里有什么要求？", ("scout", {"action": "context"}), None)
            self.assertIn("本话题有效条件", provider.prompts[-1])
            self.assertEqual(json.loads(result)["project"]["required"], {})
            self.assertEqual(json.loads(result)["learning"]["recent"], {"Rust": 2})
            runner = asyncio.create_task(agent.run())
            try:
                async with asyncio.timeout(18):
                    while cron.list_jobs():
                        await asyncio.sleep(0.2)
                await say(
                    "A",
                    "周榜里额外搜索公开的 helpdesk 项目",
                    ("scout", {"action": "subscribe", "query": "helpdesk"}),
                    "已订阅周榜",
                )
                await say("B", "聊聊别的", "好")
                job = cron.list_bound_cron_jobs_for_session("websocket:A")[0]
                provider.calls = [("scout", {"action": "digest"}), None]
                hit = {
                    "repo": "demo/support",
                    "branch": "main",
                    "description": "Helpdesk",
                    "topics": [],
                    "archived": False,
                }
                doc = {
                    "text": "# Helpdesk\n## Usage",
                    "url": "https://github.com/demo/support/blob/" + "a" * 40 + "/README.md#L1",
                }
                with patch("scout.discovery.lookup", side_effect=[[hit], doc]):
                    async with asyncio.timeout(15):
                        await cron.run_job(job.id)
                reopened = SessionManager(root, sessions_root=Path(tmp) / "sessions")
                list(digests.reconcile(root, cron, reopened))
                issue = digests.history(root, "websocket:A")
                self.assertEqual(issue["state"], "已送达")
                self.assertIn("demo/support", issue["body"])
                for topic, count in [("A", 1), ("B", 0)]:
                    history = reopened.read_session_snapshot("websocket:" + topic).messages
                    self.assertEqual(
                        sum(
                            m["role"] == "assistant" and m.get("content") == issue["body"]
                            for m in history
                        ),
                        count,
                    )
                    self.assertEqual(
                        sum(
                            m["role"] == "assistant" and m.get("content") == "是否继续查组件依赖？"
                            for m in history
                        ),
                        count,
                    )
            finally:
                agent.stop()
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)
                await agent.aclose()
