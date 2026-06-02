"""Global RSS news fetcher — free, no API keys, never crashes the brief.

Pulled twice a day (07:00 IST + 12:30 IST) for the Daily Brief.  Sources:
five major Indian markets RSS feeds.  If *any* source fails, we use whatever
the others returned — we never invent headlines, we never crash the endpoint.

Stored in Redis:  news:headlines:{trading_day_iso} → JSON list (24 h TTL).

Each headline:
  {
    "title":        str,
    "url":          str,
    "source":       str,    # short name for UI
    "published_iso": str,   # ISO 8601 if parsable, else fetch time
    "summary":      str,    # short description, may be empty
  }
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree as ET

import httpx
import redis.asyncio as aioredis

log = logging.getLogger(__name__)

# ── Source list ──────────────────────────────────────────────────────────────
# Stable, high-volume Indian market RSS feeds. Each entry: (display_name, url).
# Designed for redundancy — if one or two go down, the Brief still has news.
RSS_SOURCES: list[tuple[str, str]] = [
    ("LiveMint",        "https://www.livemint.com/rss/markets"),
    ("MoneyControl",    "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("ETMarkets",       "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms"),
    ("BusinessLine",    "https://www.thehindubusinessline.com/markets/feeder/default.rss"),
    ("Mint Companies",  "https://www.livemint.com/rss/companies"),
]

_TIMEOUT = 6.0
_MAX_PER_SOURCE = 5
_TOTAL_LIMIT = 12
_TTL_SEC = 24 * 3600   # one trading day
_USER_AGENT = "Yug/1.0 (news aggregator; admin@arthaura.in)"

_TAG_STRIPPER = re.compile(r"<[^>]+>")


def _key(day_iso: str) -> str:
    return f"news:headlines:{day_iso}"


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

async def fetch_all_headlines(
    sources: list[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch headlines from every source in parallel; degrade gracefully.

    Per-source failures are logged but never raised.  Returns a deduped,
    date-sorted list of up to `_TOTAL_LIMIT` items.
    """
    sources = sources or RSS_SOURCES
    async with httpx.AsyncClient(
        timeout=_TIMEOUT,
        headers={"User-Agent": _USER_AGENT, "Accept": "application/rss+xml, application/xml"},
        follow_redirects=True,
    ) as client:
        results = await asyncio.gather(
            *(_fetch_one_source(client, name, url) for name, url in sources),
            return_exceptions=True,
        )

    items: list[dict[str, Any]] = []
    succeeded = 0
    for r in results:
        if isinstance(r, Exception) or not r:
            continue
        items.extend(r)
        succeeded += 1

    deduped = _dedupe_and_sort(items)[:_TOTAL_LIMIT]
    if succeeded == 0:
        log.warning("news_rss: ALL %d sources failed — no headlines this cycle", len(sources))
    else:
        log.info("news_rss: %d/%d sources OK → %d unique headlines",
                 succeeded, len(sources), len(deduped))
    return deduped


async def store_headlines(
    redis: aioredis.Redis,
    day_iso: str,
    headlines: list[dict[str, Any]],
) -> None:
    """Persist today's headlines.  Idempotent — overwrites previous."""
    try:
        await redis.setex(_key(day_iso), _TTL_SEC, json.dumps(headlines))
    except Exception:
        log.exception("news_rss: store failed for %s", day_iso)


async def read_headlines(
    redis: aioredis.Redis,
    day_iso: str,
) -> list[dict[str, Any]] | None:
    """Read stored headlines for a given trading day.  Returns None if absent."""
    try:
        raw = await redis.get(_key(day_iso))
        if not raw:
            return None
        return json.loads(raw)
    except Exception:
        log.exception("news_rss: read failed for %s", day_iso)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Internals
# ─────────────────────────────────────────────────────────────────────────────

async def _fetch_one_source(
    client: httpx.AsyncClient,
    name: str,
    url: str,
) -> list[dict[str, Any]]:
    """Fetch + parse one RSS feed.  Returns [] on any failure (never raises).

    Per-source failures are logged at DEBUG (not WARNING) since the overall
    aggregator (`fetch_all_headlines`) tolerates partial failures cleanly.
    The aggregator surfaces a WARNING only if ALL sources fail.
    """
    try:
        r = await client.get(url)
        r.raise_for_status()
        return _parse_rss(r.text, source_name=name)[:_MAX_PER_SOURCE]
    except Exception as e:
        log.debug("news_rss: %s failed — %s", name, e)
        return []


def _parse_rss(xml_text: str, source_name: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 XML into our headline dict shape.  Handles malformed XML."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    # RSS 2.0: <rss><channel><item>...; Atom: <feed><entry>...
    items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    out: list[dict[str, Any]] = []
    for item in items:
        title = _first_text(item, ("title", "{http://www.w3.org/2005/Atom}title"))
        link = _first_text(item, ("link", "{http://www.w3.org/2005/Atom}link"))
        if link == "" and item.find("{http://www.w3.org/2005/Atom}link") is not None:
            link = item.find("{http://www.w3.org/2005/Atom}link").get("href", "")
        pub = _first_text(item, ("pubDate", "{http://www.w3.org/2005/Atom}updated",
                                  "{http://www.w3.org/2005/Atom}published"))
        desc = _first_text(item, ("description", "{http://www.w3.org/2005/Atom}summary"))

        if not title or not link:
            continue

        out.append({
            "title":         title.strip()[:240],
            "url":           link.strip(),
            "source":        source_name,
            "published_iso": _normalise_date(pub),
            "summary":       _strip_html(desc)[:280],
        })
    return out


def _first_text(elem: ET.Element, tags: tuple[str, ...]) -> str:
    for tag in tags:
        child = elem.find(tag)
        if child is not None and child.text:
            return child.text
    return ""


def _strip_html(s: str) -> str:
    if not s:
        return ""
    return _TAG_STRIPPER.sub("", s).strip()


def _normalise_date(s: str) -> str:
    """Parse RFC-822 or ISO 8601 → ISO 8601 UTC. Fallback: current UTC."""
    if s:
        try:
            dt = parsedate_to_datetime(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
                return dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                pass
    return datetime.now(timezone.utc).isoformat()


def _dedupe_and_sort(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """De-dupe by URL, sort newest first."""
    seen_urls: set[str] = set()
    unique: list[dict[str, Any]] = []
    for it in items:
        url = it.get("url", "")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique.append(it)
    # Newest first
    unique.sort(key=lambda x: x.get("published_iso", ""), reverse=True)
    return unique
