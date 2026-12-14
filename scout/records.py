"""Only the current topic chooses the project. Historical cases are immutable."""

import re
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import uuid4

from . import learning
from .data import now, read, repo_name, save


def key(text):
    return sha256(text.encode()).hexdigest()[:16]


def records(root, folder):
    return [read(path) for path in sorted((root / folder).glob("*.json"))]


def project(root, session, name=None):
    binding = root / "topics" / f"{key(session)}.json"
    if name:
        save(binding, {"name": name})
    name = read(binding, {}).get("name", "话题-" + key(session))
    path = root / "projects" / f"{key(name)}.json"
    return path, read(path, {"name": name, "active": True, "required": {}})


def patch(path, changes):
    data = read(path, {})
    for field, value in changes.items():
        if value:
            data[field] = value
        else:
            data.pop(field, None)
    return save(path, data)


def preference(root, action, changes):
    """An explicit change of mind supersedes the same topic in the other list."""
    positive, negative = root / "interests.json", root / "avoid.json"
    target, other = (positive, negative) if action == "interest" else (negative, positive)
    added = {v.strip().casefold() for v in changes.values() if v.strip()}
    remove = {k: "" for k, v in read(other, {}).items() if v.casefold() in added}
    if remove:
        patch(other, remove)
    existing = read(target, {})
    learning.forget(root, added | {existing[k] for k in changes if k in existing})
    return patch(target, {k: v.strip() for k, v in changes.items()})


def check(required, candidate):
    """Reject missing rows, mixed versions, unsupported verdicts and duplicate rows."""
    version = candidate["version"].strip()
    if not required or not version or version.lower() in {"latest", "main", "master", "head"}:
        raise ValueError("请提供必要条件和明确版本或提交")
    repo_name(candidate["repo"])
    blocked = {}
    for condition in required:
        rows = [r for r in candidate["evidence"] if r["condition"] == condition]
        if len(rows) != 1:
            blocked[condition] = "待验证：缺行或重复"
            continue
        row = rows[0]
        url = urlsplit(row.get("url", ""))
        if (
            row.get("version") != version
            or url.scheme != "https"
            or not url.hostname
            or url.path in ("", "/")
            or (
                url.hostname == "github.com"
                and (
                    not url.path.casefold().startswith("/" + candidate["repo"].casefold() + "/")
                    or any(
                        ref in url.path for ref in ("/blob/main/", "/blob/master/", "/releases/latest")
                    )
                )
            )
            or not row.get("location", "").strip()
            or row.get("kind") not in {"文档", "源码", "实测"}
        ):
            blocked[condition] = "待验证：缺少同版出处、证据类型或定位"
        elif condition == "技能入口" and (
            url.hostname != "github.com"
            or not re.fullmatch(r"[a-f0-9]{40}", version)
            or not url.path.endswith("/SKILL.md")
        ):
            blocked[condition] = "待验证：需要同一提交下具体 SKILL.md 的链接"
        elif (
            "技能入口" in required
            and url.hostname == "github.com"
            and not url.path.startswith(f"/{candidate['repo']}/blob/{version}/")
        ):
            blocked[condition] = "待验证：仓库证据需指向该 Skill 的同一提交"
        elif "部署" in condition and row["kind"] == "源码" and any(
            part in {"tests", "test", "spec", "__tests__"} for part in url.path.casefold().split("/")
        ):
            blocked[condition] = "待验证：测试源码不足以判断部署栈，请核对同版部署文档、服务清单和依赖"
        elif row.get("status") != "满足":
            status = "不满足" if row.get("status") == "不满足" else "待验证"
            blocked[condition] = status + "：" + row["location"]
    return blocked


def selection(root, session, project, goal, candidates, task, temporary):
    if not goal.strip() or not project["active"]:
        raise ValueError("需要有效项目和本次目标")
    # A copied project constraint must not reappear in a watch after the user deletes it.
    task = {k: v for k, v in task.items() if k not in project["required"]}
    required = task | project["required"] | temporary
    if not required or any(not k.strip() or not v.strip() for k, v in required.items()):
        raise ValueError("至少列出一项清晰的必要条件，例如目标功能")
    case = {
        "id": uuid4().hex[:12],
        "project": project["name"],
        "session": session,
        "at": now().isoformat(),
        "goal": goal,
        "required": required,
        "task": task,
        "temporary": temporary,
        "candidates": candidates,
        "passed": [],
    }
    for candidate in candidates:
        candidate["blocked"] = check(required, candidate)
        if not candidate["blocked"] and len(case["passed"]) < 3:
            passed = {"repo": candidate["repo"], "version": candidate["version"]}
            if "技能入口" in required:
                passed["skill"] = next(
                    r["url"] for r in candidate["evidence"] if r["condition"] == "技能入口"
                )
            case["passed"].append(passed)
    return save(root / "cases" / f"{case['id']}.json", case)
