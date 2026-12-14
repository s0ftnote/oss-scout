"""Prepare a private checkout-local nanobot instance."""

import os
from pathlib import Path
from shutil import copyfile

from dotenv import load_dotenv

from .data import read, save

BASE = Path(__file__).resolve().parents[1]
HOME = BASE / ".nanobot"
ROOT = BASE / "workspace"
CONFIG = HOME / "config.json"


def prepare():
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
    config.setdefault("gateway", {})["heartbeat"] = {"enabled": False}
    tools = config.setdefault("tools", {})
    tools.update(restrictToWorkspace=True, exec={"enable": False}, cliApps={"enable": False})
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
    for src in [BASE / "assistant.md", *(BASE / "skills").glob("*/SKILL.md")]:
        dst = ROOT / ("AGENTS.md" if src.name == "assistant.md" else src.relative_to(BASE))
        dst.parent.mkdir(parents=True, exist_ok=True)
        copyfile(src, dst)


if __name__ == "__main__":
    prepare()
