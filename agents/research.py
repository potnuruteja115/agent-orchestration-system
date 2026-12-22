"""Tools for a LangGraph research workflow. Network search is explicitly opt-in."""

import html
import re
import time
from urllib.parse import quote

import httpx


def split_task(task):
    task = task.strip().strip("?.!")
    if re.match(r"(?i)^compare\s", task):
        task = re.sub("(?i)^compare\\s+", "", task)
        return [
            p.strip()
            for p in re.split(r"\s+(?:and|with|versus|vs\.?)\s+", task, flags=re.I)
            if p.strip()
        ][:3] or [task]
    return [task]


def wikipedia(topic):
    """Two attempts, eight seconds each. The endpoint is fixed, never supplied by the model."""
    for attempt in range(2):
        try:
            r = httpx.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "format": "json",
                    "list": "search",
                    "srsearch": topic,
                    "srlimit": 2,
                    "srprop": "snippet",
                    "utf8": "1",
                },
                headers={
                    "User-Agent": "BTechResearchLab/1.0 (educational local desktop project)"
                },
                timeout=8,
            )
            r.raise_for_status()
            items = r.json()["query"]["search"]
            return [
                dict(
                    topic=topic,
                    title=i["title"],
                    quote=html.unescape(re.sub(r"<[^>]+>", "", i["snippet"])),
                    url="https://en.wikipedia.org/wiki/"
                    + quote(i["title"].replace(" ", "_")),
                    source="Wikipedia contributors · CC BY-SA 4.0",
                )
                for i in items
                if i["snippet"]
            ]
        except (httpx.HTTPError, KeyError, ValueError):
            if attempt == 0:
                time.sleep(0.25)
    return []
