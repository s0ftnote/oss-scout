"""Prepare a private checkout-local nanobot instance."""

import argparse
import os
from pathlib import Path
from shutil import copyfile

from dotenv import load_dotenv

from .data import read, save

BASE = Path(__file__).resolve().parents[1]
HOME = BASE / ".nanobot"
ROOT = BASE / "workspace"
CONFIG = HOME / "config.json"


def prepare(heartbeat=None, github_mcp=None):
    if github_mcp and not os.getenv("SCOUT_GITHUB_TOKEN"):
        raise ValueError("请先在启动网关的终端设置 SCOUT_GITHUB_TOKEN 环境变量")
    load_dotenv(BASE / ".env")
    ROOT.mkdir(exist_ok=True)
    (ROOT / ".oss-scout").touch()
    soul = ROOT / "SOUL.md"
    if not soul.exists() or soul.read_text("utf-8").startswith("# Soul\n\nI am nanobot"):
        soul.write_text(
            "我是小屿，帮开发者发现、理解和选择开源项目。先说结论，再给依据，记得上次卡在哪里。",
            "utf-8",
        )
    config = read(CONFIG, {})
    defaults = config.setdefault("agents", {}).setdefault("defaults", {})
    defaults.update(workspace=str(ROOT), botName="小屿", botIcon="🔎")
    defaults.setdefault("timezone", "Asia/Shanghai")
    defaults.setdefault("maxToolIterations", 32)
    # Fall back to nanobot's default and respect existing workspaces.
    if heartbeat is not None:
        config.setdefault("gateway", {}).setdefault("heartbeat", {})["enabled"] = heartbeat
    tools = config.setdefault("tools", {})
    tools.update(restrictToWorkspace=True, exec={"enable": False}, cliApps={"enable": False})
    if github_mcp is not None:
        servers = tools.setdefault("mcpServers", {})
        if github_mcp:
            servers["scout-github"] = {
                "type": "streamableHttp",
                "url": "https://api.githubcopilot.com/mcp/x/repos",
                "headers": {
                    "Authorization": "Bearer ${SCOUT_GITHUB_TOKEN}",
                    "X-MCP-Readonly": "true",
                },
                "enabledTools": [
                    "search_repositories",
                    "get_file_contents",
                    "get_commit",
                    "get_latest_release",
                    "get_release_by_tag",
                ],
            }
        else:
            servers.pop("scout-github", None)
    if model := os.getenv("SCOUT_MODEL"):
        base = os.getenv("SCOUT_BASE_URL")
        if not base:
            raise ValueError("请在 .env 填写 SCOUT_BASE_URL")
        config.setdefault("providers", {})["custom"] = {
            "apiBase": base,
            "apiKey": os.getenv("SCOUT_API_KEY", ""),
        }
        config.setdefault("modelPresets", {})["scout"] = {
            "provider": "custom",
            "model": model,
            "contextWindowTokens": 64000,
        }
        defaults["modelPreset"] = "scout"
    save(CONFIG, config)
    dream = ROOT / "prompts/dream.md"
    if not dream.exists():
        dream.parent.mkdir(exist_ok=True)
        copyfile(BASE / "prompts/dream.md", dream)
    for src in [BASE / "assistant.md", *(BASE / "skills").glob("*/SKILL.md")]:
        dst = ROOT / ("AGENTS.md" if src.name == "assistant.md" else src.relative_to(BASE))
        dst.parent.mkdir(parents=True, exist_ok=True)
        copyfile(src, dst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--heartbeat", action=argparse.BooleanOptionalAction)
    parser.add_argument("--github-mcp", action=argparse.BooleanOptionalAction)
    prepare(**vars(parser.parse_args()))
