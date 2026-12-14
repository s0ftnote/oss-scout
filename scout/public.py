"""Anonymous fallback for workspaces without GitHub MCP."""

import re
from hashlib import sha256
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen

from .data import github, now, read, repo_name, save

SEARCH_PAGE_SIZE = 6


def lookup(action, repo="", query="", ref="", path="", start=1, *, page=1, readme=False):
    if action == "search":
        if not query:
            raise ValueError("需要简短搜索词")
        result = github(
            "search/repositories", q=query + " is:public", per_page=SEARCH_PAGE_SIZE, page=page
        )
        return [
            {
                "repo": item["full_name"],
                "description": item["description"],
                "topics": item.get("topics", []),
                "branch": item["default_branch"],
                "url": item["html_url"],
                "archived": item["archived"],
            }
            for item in result["items"]
            if not item["private"]
        ]
    prefix = "repos/" + repo_name(repo)
    if action == "repo":
        item = github(prefix)
        return {
            k: item[k]
            for k in (
                "full_name",
                "description",
                "default_branch",
                "html_url",
                "archived",
                "pushed_at",
                "license",
            )
        }
    if action == "release":
        suffix = "tags/" + quote(ref, safe="") if ref else "latest"
        release = github(f"{prefix}/releases/{suffix}")
        return {
            k: release[k]
            for k in ("tag_name", "published_at", "html_url", "draft", "prerelease", "body")
        }
    if not ref or ref in {".", ".."}:
        raise ValueError("读取文件或目录需指定版本、分支或提交 ref")
    if ".." in path.split("/") or path.startswith("/"):
        raise ValueError("需要仓库内相对路径")
    sha = (
        ref
        if re.fullmatch("[a-f0-9]{40}", ref)
        else github(f"{prefix}/commits/{quote(ref, safe='')}")["sha"]
    )
    encoded = quote(path.strip("/"))
    if encoded:
        try:
            with urlopen(
                f"https://raw.githubusercontent.com/{repo}/{sha}/{encoded}", timeout=15
            ) as response:
                content = response.read(1_000_001)
            if len(content) > 1_000_000:
                raise ValueError("文件过大，请改查官方文档")
            lines = content.decode("utf-8").splitlines()
        except HTTPError as exc:
            if exc.code != 404:
                raise
            encoded = None
    if not encoded:
        items = github(f"{prefix}/contents/{quote(path)}", ref=sha)
        return {"commit": sha, "paths": [r["path"] for r in items[:150]]}
    return {
        "commit": sha,
        "url": f"https://github.com/{repo}/blob/{sha}/{encoded}#L{start}",
        "lines": len(lines),
        "text": "\n".join(lines)[:60000]
        if readme
        else "\n".join(lines[start - 1 : start + 119])[:10000],
    }


def cached(root, **args):
    cache = root / "cache" / (sha256(str(sorted(args.items())).encode()).hexdigest() + ".json")
    try:
        result = lookup(**args)
    except OSError as exc:
        prior = read(cache)
        if not prior:
            raise
        return dict(**prior, stale=True, warning=f"{exc}，仅供参考，不可作为最新事实")
    return save(cache, {"source": "GitHub REST", "at": now().isoformat(), "data": result})
