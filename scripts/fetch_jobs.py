#!/usr/bin/env python3
"""Fetch job postings into incoming_jobs using only Python's standard library.

Supported feed types: Greenhouse public boards, Lever postings, RSS/Atom, and
generic JSON APIs. Configure them in profile/preferences.yaml (JSON is a valid
YAML subset). Optional API keys can be passed by environment-variable name via
the feed's ``auth_env`` field; secrets are never written to posting files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "profile" / "preferences.yaml"
INCOMING = ROOT / "incoming_jobs"
APPLICATIONS = ROOT / "applications"
USER_AGENT = "job-search-pipeline/1.0 (standard-library fetcher)"


def load_config() -> dict[str, Any]:
    """Read JSON-compatible YAML without external dependencies."""
    raw = CONFIG.read_text(encoding="utf-8")
    # Permit explanatory YAML comment lines around the JSON-compatible body.
    json_text = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#"))
    try:
        # JSON is a deliberately supported subset of YAML and is sufficient for
        # the checked-in example. Users may install PyYAML for general YAML.
        parsed = json.loads(json_text)
        if not isinstance(parsed, dict):
            raise ValueError("preferences.yaml must contain a mapping at its root")
        return parsed
    except json.JSONDecodeError as json_error:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ValueError(
                f"{CONFIG} is not JSON-compatible YAML. Install PyYAML to parse "
                "general YAML, or keep the file in the documented JSON subset."
            ) from json_error
        parsed = yaml.safe_load(raw)
        if not isinstance(parsed, dict):
            raise ValueError("preferences.yaml must contain a mapping at its root")
        return parsed


def get_json(url: str, feed: dict[str, Any]) -> Any:
    """Fetch JSON, optionally adding a bearer token from an environment var."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    auth_env = feed.get("auth_env")
    if auth_env:
        token = os.environ.get(str(auth_env))
        if token:
            headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def normalize_job(item: dict[str, Any], company: str, source: str) -> dict[str, str]:
    """Map common API fields to a stable local posting shape."""
    title = item.get("title") or item.get("text") or item.get("name") or "Untitled role"
    url = item.get("absolute_url") or item.get("hostedUrl") or item.get("url") or item.get("applyUrl") or ""
    description = item.get("content") or item.get("description") or item.get("body") or ""
    if isinstance(description, dict):
        description = json.dumps(description, ensure_ascii=False, indent=2)
    if not description:
        # Preserve the raw record when a provider exposes only structured fields.
        description = json.dumps(item, ensure_ascii=False, indent=2)
    job_id = item.get("id") or item.get("requisitionId") or ""
    categories = item.get("categories")
    categorized_location = categories.get("location", "") if isinstance(categories, dict) else ""
    location = item.get("location") or categorized_location
    if isinstance(location, dict):
        location = location.get("name") or location.get("location") or ""
    return {
        "company": str(company), "title": str(title), "url": str(url),
        "description": str(description), "id": str(job_id),
        "location": str(location), "source": source,
    }


def fetch_greenhouse(feed: dict[str, Any]) -> list[dict[str, str]]:
    token = str(feed["board_token"])
    url = f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(token)}/jobs?content=true"
    payload = get_json(url, feed)
    return [normalize_job(item, feed.get("company", token), url)
            for item in payload.get("jobs", []) if isinstance(item, dict)]


def fetch_lever(feed: dict[str, Any]) -> list[dict[str, str]]:
    site = str(feed["site"])
    url = f"https://api.lever.co/v0/postings/{urllib.parse.quote(site)}?mode=json"
    payload = get_json(url, feed)
    return [normalize_job(item, feed.get("company", site), url)
            for item in payload if isinstance(item, dict)]


def _xml_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _first_child(parent: ET.Element, *paths: str) -> ET.Element | None:
    """Return the first existing element without relying on Element truthiness."""
    for path in paths:
        child = parent.find(path)
        if child is not None:
            return child
    return None


def fetch_rss(feed: dict[str, Any]) -> list[dict[str, str]]:
    url = str(feed["url"])
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        root = ET.fromstring(response.read())
    jobs: list[dict[str, str]] = []
    # RSS uses channel/item; Atom uses entry and a namespaced link href.
    entries = root.findall(".//item") or root.findall(".//{*}entry")
    for entry in entries:
        link_node = _first_child(entry, "link", "{*}link")
        link = (link_node.get("href", "") if link_node is not None else "") or _xml_text(link_node)
        item = {
            "title": _xml_text(_first_child(entry, "title", "{*}title")),
            "description": _xml_text(_first_child(entry, "description", "{*}summary", "{*}content")),
            "id": _xml_text(_first_child(entry, "guid", "{*}id")),
            "url": link,
        }
        jobs.append(normalize_job(item, feed.get("company", "RSS feed"), url))
    return jobs


def fetch_generic_json(feed: dict[str, Any]) -> list[dict[str, str]]:
    """Generic GET API hook; use items_key when the response wraps its list."""
    url = str(feed["url"])
    payload = get_json(url, feed)
    if isinstance(payload, dict):
        key = str(feed.get("items_key", "jobs"))
        payload = payload.get(key, [])
    if not isinstance(payload, list):
        raise ValueError("Generic JSON response must be a list or contain a list at items_key")
    return [normalize_job(item, feed.get("company", "JSON API"), url)
            for item in payload if isinstance(item, dict)]


def fetch_feed(feed: dict[str, Any]) -> list[dict[str, str]]:
    kind = str(feed.get("type", "")).lower()
    if kind == "greenhouse":
        return fetch_greenhouse(feed)
    if kind == "lever":
        return fetch_lever(feed)
    if kind in {"rss", "atom"}:
        return fetch_rss(feed)
    if kind in {"json", "api", "webhook"}:
        # Webhooks that accept POST require provider-specific payload semantics;
        # this generic hook intentionally uses a portable JSON GET endpoint.
        return fetch_generic_json(feed)
    raise ValueError(f"Unsupported job feed type: {kind!r}")


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def application_keys() -> set[str]:
    """Collect URLs, job IDs, and company/title keys from existing applications."""
    keys: set[str] = set()
    if not APPLICATIONS.exists():
        return keys
    for path in APPLICATIONS.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".json"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for url in re.findall(r"https?://[^\s)>]+", text):
            keys.add(url.rstrip(".,;"))
        fields = {
            key.lower(): value.strip().strip("`")
            for key, value in re.findall(r"(?im)^\s*(company|employer|title|role|job id|id)\s*:\s*(.+)$", text)
        }
        for value in fields.values():
            keys.add(normalized(value))
        company = fields.get("company", fields.get("employer", ""))
        title = fields.get("title", fields.get("role", ""))
        if company and title:
            keys.add(normalized(f"{company} {title}"))
    return keys


def slug(value: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return result[:60] or "job"


def markdown(job: dict[str, str]) -> str:
    fetched = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    # Quote metadata as inline code so unusual employer titles cannot inject
    # Markdown headings or front matter.
    return (
        f"# {job['title']} — {job['company']}\n\n"
        f"- Company: `{job['company']}`\n- Title: `{job['title']}`\n"
        f"- Location: `{job['location']}`\n- Job ID: `{job['id']}`\n"
        f"- Source URL: {job['url'] or job['source']}\n- Retrieved: {fetched}\n\n"
        "## Raw posting\n\n"
        f"{html.unescape(job['description']).strip()}\n"
    )


def main() -> int:
    try:
        config = load_config()
        feeds = config.get("job_feeds", [])
        if not isinstance(feeds, list):
            raise ValueError("job_feeds must be a list")
    except (OSError, ValueError, KeyError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    INCOMING.mkdir(parents=True, exist_ok=True)
    seen = application_keys()
    for path in INCOMING.glob("*.md"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for url in re.findall(r"https?://[^\s)>]+", text):
            seen.add(url.rstrip(".,;"))
        fields = {
            key.lower(): value.strip().strip("`")
            for key, value in re.findall(r"(?im)^\s*(company|title|job id)\s*:\s*(.+)$", text)
        }
        company, title = fields.get("company", ""), fields.get("title", "")
        if company:
            seen.add(normalized(company))
        if title:
            seen.add(normalized(title))
        if company and title:
            seen.add(normalized(f"{company} {title}"))
    written = duplicates = failures = 0
    for feed in feeds:
        if not isinstance(feed, dict) or not feed.get("enabled", False):
            continue
        label = feed.get("company", feed.get("type", "feed"))
        try:
            jobs = fetch_feed(feed)
            for job in jobs:
                identity = " ".join((normalized(job["company"]), normalized(job["title"])))
                keys = [job["url"], job["id"], identity]
                if any(key and (key in seen or normalized(key) in seen) for key in keys):
                    duplicates += 1
                    continue
                body = markdown(job)
                digest = hashlib.sha256((job["url"] + job["id"] + identity).encode()).hexdigest()[:10]
                filename = f"{slug(job['company'])}-{slug(job['title'])}-{digest}.md"
                destination = INCOMING / filename
                if destination.exists():
                    duplicates += 1
                    continue
                destination.write_text(body, encoding="utf-8")
                seen.update(key for key in keys if key)
                written += 1
        except (KeyError, ValueError, OSError, urllib.error.URLError, ET.ParseError, json.JSONDecodeError) as exc:
            failures += 1
            print(f"Feed {label!r} failed: {exc}", file=sys.stderr)

    print(f"Fetched {written} posting(s); skipped {duplicates} duplicate(s); {failures} feed failure(s).")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
