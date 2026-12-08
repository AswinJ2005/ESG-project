import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup
from duckduckgo_search import DDGS

from app.config import settings


@dataclass
class ScrapedPageResult:
    url: str
    title: str
    text_content: str
    published_date: str | None
    retrieved_at: str
    robots_allowed: bool
    used_playwright: bool
    pages_visited: int
    next_links: list[str] = field(default_factory=list)
    error: str | None = None


class DomainRateLimiter:
    """Enforces per-domain politeness delay between HTTP/Playwright requests."""

    def __init__(self, min_interval_sec: float | None = None):
        self.min_interval = min_interval_sec or settings.MAX_SCRAPE_RATE_PER_DOMAIN_SEC
        self._last_hit: dict[str, float] = {}

    async def wait_for_domain(self, url: str) -> None:
        domain = urlparse(url).netloc.lower()
        now = time.monotonic()
        last = self._last_hit.get(domain, 0.0)
        delta = now - last
        if delta < self.min_interval:
            await asyncio.sleep(self.min_interval - delta)
        self._last_hit[domain] = time.monotonic()


rate_limiter = DomainRateLimiter()


async def check_robots_txt(url: str, user_agent: str = "ImpactreeESGBot/1.0") -> bool:
    """Check domain robots.txt before scraping."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(robots_url, headers={"User-Agent": user_agent})
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                return rp.can_fetch(user_agent, url)
    except Exception:
        # If robots.txt is unreachable, default allow politely with rate limiting
        return True
    return True


def search_esg_web(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """Search public ESG disclosures via Tavily (if configured) or DuckDuckGo Search."""
    if settings.TAVILY_API_KEY:
        try:
            resp = httpx.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": settings.TAVILY_API_KEY,
                    "query": query,
                    "max_results": max_results,
                    "include_answer": False,
                },
                timeout=15.0,
            )
            resp.raise_for_status()
            data = resp.json()
            return [
                {
                    "title": r.get("title", ""),
                    "url": r.get("url", ""),
                    "snippet": r.get("content", ""),
                    "provider": "tavily",
                }
                for r in data.get("results", [])
            ]
        except Exception:
            pass

    results: list[dict[str, str]] = []
    try:
        with DDGS() as ddgs:
            for item in ddgs.text(query, max_results=max_results):
                results.append(
                    {
                        "title": item.get("title", ""),
                        "url": item.get("href", item.get("link", "")),
                        "snippet": item.get("body", ""),
                        "provider": "duckduckgo",
                    }
                )
    except Exception as exc:
        results.append({"title": "Search error", "url": "", "snippet": str(exc), "provider": "duckduckgo"})
    return results


def _extract_clean_html(html: str, base_url: str) -> tuple[str, str, str | None, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    title = (soup.title.string.strip() if soup.title and soup.title.string else base_url)

    pub_date = None
    for meta in soup.find_all("meta"):
        prop = (meta.get("property") or meta.get("name") or "").lower()
        if any(k in prop for k in ["published_time", "date", "modified"]):
            pub_date = meta.get("content")
            if pub_date:
                break

    next_links: list[str] = []
    for a in soup.find_all("a", href=True):
        txt = a.get_text(" ", strip=True).lower()
        rel = " ".join(a.get("rel") or []).lower()
        if "next" in txt or "next" in rel or "page=" in a["href"].lower():
            next_links.append(urljoin(base_url, a["href"]))

    text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
    return title, text, pub_date, next_links[:5]


async def scrape_sustainability_site(
    url: str,
    max_pages: int = 3,
    use_playwright: bool = True,
) -> ScrapedPageResult:
    """
    Scrape sustainability pages (supporting JS-rendered content and pagination)
    while respecting robots.txt and rate limits, and tracking URL + timestamp provenance.
    """
    retrieved_at = datetime.now(timezone.utc).isoformat()
    allowed = await check_robots_txt(url)
    if not allowed:
        return ScrapedPageResult(
            url=url,
            title="Blocked by robots.txt",
            text_content="",
            published_date=None,
            retrieved_at=retrieved_at,
            robots_allowed=False,
            used_playwright=False,
            pages_visited=0,
            error="Disallowed by target domain robots.txt policy.",
        )

    visited: set[str] = set()
    queue: list[str] = [url]
    collected_texts: list[str] = []
    main_title = url
    pub_date: str | None = None
    used_pw = False

    while queue and len(visited) < max_pages:
        target = queue.pop(0)
        if target in visited:
            continue
        visited.add(target)
        await rate_limiter.wait_for_domain(target)

        html = ""
        if use_playwright:
            try:
                from playwright.async_api import async_playwright

                async with async_playwright() as p:
                    browser = await p.chromium.launch(headless=True)
                    page = await browser.new_page(user_agent="ImpactreeESGBot/1.0")
                    await page.goto(target, wait_until="networkidle", timeout=20000)
                    html = await page.content()
                    await browser.close()
                    used_pw = True
            except Exception:
                html = ""

        if not html:
            try:
                async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                    resp = await client.get(target, headers={"User-Agent": "ImpactreeESGBot/1.0"})
                    resp.raise_for_status()
                    html = resp.text
            except Exception as exc:
                return ScrapedPageResult(
                    url=url,
                    title=main_title,
                    text_content="\n\n".join(collected_texts),
                    published_date=pub_date,
                    retrieved_at=retrieved_at,
                    robots_allowed=True,
                    used_playwright=used_pw,
                    pages_visited=len(visited),
                    error=str(exc),
                )

        title, text, pdate, next_links = _extract_clean_html(html, target)
        if len(visited) == 1:
            main_title = title
        if not pub_date and pdate:
            pub_date = pdate
        collected_texts.append(f"[URL: {target} | Retrieved: {retrieved_at}]\n{text}")
        for nl in next_links:
            if nl not in visited and nl not in queue:
                queue.append(nl)

    return ScrapedPageResult(
        url=url,
        title=main_title,
        text_content="\n\n".join(collected_texts),
        published_date=pub_date,
        retrieved_at=retrieved_at,
        robots_allowed=True,
        used_playwright=used_pw,
        pages_visited=len(visited),
    )
