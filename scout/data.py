"""Public GitHub reads and local JSON records."""

import json
import re
from datetime import UTC, datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def now():
    return datetime.now(UTC)


def read(path, default=None):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)
    return data


def repo_name(name):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", name, re.ASCII) or any(
        part in {".", ".."} for part in name.split("/")
    ):
        raise ValueError("需要公开仓库 owner/repo")
    return name


def github(endpoint, **params):
    url = "https://api.github.com/" + endpoint
    if params:
        url += "?" + urlencode(params)
    req = Request(url, headers={"User-Agent": "oss-scout", "Accept": "application/vnd.github+json"})
    with urlopen(req, timeout=15) as response:
        return json.load(response)
