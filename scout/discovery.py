"""Find public learning examples separately from the measured growth ranking."""

import re

from markdown_it import MarkdownIt

from . import learning
from .data import read
from .public import SEARCH_PAGE_SIZE, lookup
from .stars import POOL


def discover(root, query, previous=(), page=1):
    query = query.strip()
    if not query:
        raise ValueError("需要公开检索关键词")
    avoid = read(root / "avoid.json", {}).values()
    result = {"query": query, "items": []}
    if any(learning.mentions(query, term) for term in avoid):
        return result | {"notice": "该关键词已设为少推，跳过探索。"}
    try:
        hits = lookup("search", query=query + " archived:false fork:false", page=page)
    except (OSError, ValueError):
        return result | {"notice": "GitHub 检索暂不可用，未生成新推荐。"}
    more = len(hits) == SEARCH_PAGE_SIZE and (page + 1) * SEARCH_PAGE_SIZE <= 1000
    result["next_page"] = page + 1 if more else 1
    known = {name.casefold() for name in (*POOL, *read(root / "pool.json", {}), *previous)}
    interests = read(root / "interests.json", {}).values()
    recent = learning.status(root)["recent"]
    candidates = []
    for hit in hits:
        repo = hit["repo"]
        description = hit["description"] or ""
        text = " ".join([repo, description, *hit["topics"]])
        if hit["archived"] or repo.casefold() in known or not description:
            continue
        if any(learning.mentions(text, term) for term in avoid):
            continue
        match, days = learning.match(text, interests, recent)
        candidates.append((hit, match, days))
    # Explicit interests first, then recent interests, then GitHub search order.
    candidates.sort(key=lambda row: (row[1] is None, bool(row[2])))
    for hit, match, days in candidates[:3]:
        repo = hit["repo"]
        try:
            doc = lookup("file", repo, ref=hit["branch"], path="README.md", readme=True)
        except (OSError, ValueError):
            result["notice"] = "部分项目的学习入口未能核实，已略过。"
            continue
        tokens = MarkdownIt().parse(doc.get("text", ""))
        for i, token in enumerate(tokens):
            if token.type != "heading_open":
                continue
            if not re.search(
                r"quick[ -]?start|getting started|usage|examples?|tutorial|入门|示例|用法|快速开始",
                tokens[i + 1].content,
                re.IGNORECASE,
            ):
                continue
            result["items"].append(
                {
                    "repo": repo,
                    "description": hit["description"],
                    "interest": match,
                    "inferred_days": days,
                    "url": doc["url"].split("#")[0] + f"#L{token.map[0] + 1}",
                }
            )
            break
    return result
