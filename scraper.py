"""
scraper.py

Provides `Crawler` class that uses requests + BeautifulSoup to recursively crawl internal links,
extract content from <main>, <article>, or content-like divs, and returns cleaned text chunks.

Usage:
    from scraper import Crawler
    crawler = Crawler(max_pages=500)
    pages = crawler.crawl(["https://help.instagram.com/"])

Returns:
    Dict[url, text]
"""

from __future__ import annotations

import re
import time
from typing import Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup


USER_AGENT = "ModuleExtractionAgent/1.0 (+https://example.com)"


def _clean_text(s: str) -> str:
    # collapse whitespace and remove repeated newlines
    return re.sub(r"\s+", " ", s).strip()


class Crawler:
    def __init__(self, max_pages: int = 500, timeout: int = 8, sleep: float = 0.1):
        self.max_pages = max_pages
        self.timeout = timeout
        self.sleep = sleep
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def _is_same_domain(self, start_domain: str, url: str) -> bool:
        try:
            return urlparse(url).netloc.endswith(start_domain)
        except Exception:
            return False

    def _get_candidate_text(self, soup: BeautifulSoup) -> str:
        # Preference: <main>, <article>, then known content-like classes
        parts = []
        main = soup.find("main")
        if main:
            parts.append(main.get_text(separator=" ", strip=True))
        article = soup.find("article")
        if article:
            parts.append(article.get_text(separator=" ", strip=True))
        # common content container classes
        content_divs = soup.find_all(
            lambda tag: tag.name == "div" and tag.get("class") and any(
                c and re.search(r"content|main|article|body|post|doc|help|guide", c, re.I)
                for c in (" ".join(tag.get("class")),)
            )
        )
        for d in content_divs:
            parts.append(d.get_text(separator=" ", strip=True))
        # fallback: biggest <p> block
        if not parts:
            paragraphs = [p.get_text(separator=" ", strip=True) for p in soup.find_all("p")]
            if paragraphs:
                # it's better to join the largest contiguous paragraph block
                parts.append(" ".join(paragraphs))

        joined = "\n\n".join([_clean_text(p) for p in parts if p and len(p) > 50])
        return joined

    def _extract_links(self, base_url: str, soup: BeautifulSoup) -> List[str]:
        links = []
        parsed_base = urlparse(base_url)
        base_domain = parsed_base.netloc
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if href.startswith("#"):
                continue
            absolute = urljoin(base_url, href)
            # only keep http/https
            p = urlparse(absolute)
            if p.scheme not in ("http", "https"):
                continue
            # same-domain only
            if p.netloc.endswith(base_domain):
                # remove fragments
                absolute = absolute.split("#")[0]
                links.append(absolute)
        return links

    def fetch(self, url: str) -> Tuple[Optional[str], Optional[BeautifulSoup], Optional[str]]:
        try:
            r = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            r.raise_for_status()
            content_type = r.headers.get("Content-Type", "")
            if "text/html" not in content_type:
                return None, None, content_type
            soup = BeautifulSoup(r.text, "html.parser")
            return r.text, soup, content_type
        except requests.RequestException:
            return None, None, None

    def crawl(
        self,
        start_urls: Iterable[str],
        max_depth: int = 3,
        progress_callback=None,
    ) -> Dict[str, str]:
        """Recursively crawl start_urls and return mapping of url -> extracted text.

        - Limits pages to self.max_pages
        - Uses visited set to avoid loops
        - Filters to same-domain links

        Optional:
        - progress_callback: callable(event: str, info: dict) used to notify callers of progress.
          Events emitted:
            - 'start' : {'start_urls': [...], 'max_pages': int}
            - 'searching_links' : {'url': str}
            - 'page_fetched' : {'url': str, 'visited': int}
            - 'link_discovered' : {'from': str, 'link': str}
            - 'done' : {'fetched_pages': int}
        """
        start_urls = list(start_urls)
        if not start_urls:
            return {}

        if callable(progress_callback):
            try:
                progress_callback("start", {"start_urls": start_urls, "max_pages": self.max_pages})
            except Exception:
                pass

        visited: Set[str] = set()
        to_visit: List[Tuple[str, int]] = [(u, 0) for u in start_urls]
        out: Dict[str, str] = {}

        while to_visit and len(visited) < self.max_pages:
            url, depth = to_visit.pop(0)
            if url in visited:
                continue
            if depth > max_depth:
                continue

            if callable(progress_callback):
                try:
                    progress_callback("searching_links", {"url": url})
                except Exception:
                    pass

            visited.add(url)
            raw, soup, content_type = self.fetch(url)
            if not raw or not soup:
                # skip non-html or failed requests
                time.sleep(self.sleep)
                continue
            text = self._get_candidate_text(soup)
            if text:
                out[url] = text

            if callable(progress_callback):
                try:
                    progress_callback("page_fetched", {"url": url, "visited": len(visited)})
                except Exception:
                    pass

            # discover links
            links = self._extract_links(url, soup)
            # add new links
            for l in links:
                if l not in visited and all(l != u for u, _ in to_visit):
                    to_visit.append((l, depth + 1))
                    if callable(progress_callback):
                        try:
                            progress_callback("link_discovered", {"from": url, "link": l})
                        except Exception:
                            pass
            time.sleep(self.sleep)

        if callable(progress_callback):
            try:
                progress_callback("done", {"fetched_pages": len(visited)})
            except Exception:
                pass

        return out

    def crawl_generator(self, start_urls: Iterable[str], max_depth: int = 3, stop_checker=None):
        """A generator-based crawler that yields progress updates and page contents as they are discovered.

        Yields dicts with these example shapes:
            {"event": "start", "start_urls": [...], "max_pages": int}
            {"event": "searching_links", "url": url}
            {"event": "page", "url": url, "content": text_or_none, "visited": int}
            {"event": "link", "from": url, "link": link}
            {"event": "done", "fetched_pages": int}
            {"event": "cancelled"}  # when stop_checker returns True

        stop_checker: optional callable that returns True when crawling should stop.
        """
        start_urls = list(start_urls)
        if not start_urls:
            return

        yield {"event": "start", "start_urls": start_urls, "max_pages": self.max_pages}

        visited: Set[str] = set()
        to_visit: List[Tuple[str, int]] = [(u, 0) for u in start_urls]

        while to_visit and len(visited) < self.max_pages:
            # check for cancellation
            try:
                if callable(stop_checker) and stop_checker():
                    yield {"event": "cancelled"}
                    return
            except Exception:
                # ignore stop_checker errors and continue
                pass

            url, depth = to_visit.pop(0)
            if url in visited:
                continue
            if depth > max_depth:
                continue

            yield {"event": "searching_links", "url": url}

            visited.add(url)
            raw, soup, content_type = self.fetch(url)
            if not raw or not soup:
                yield {"event": "page", "url": url, "content": None, "visited": len(visited)}
                time.sleep(self.sleep)
                continue

            text = self._get_candidate_text(soup)
            yield {"event": "page", "url": url, "content": text, "visited": len(visited)}

            # discover links
            links = self._extract_links(url, soup)
            for l in links:
                if l not in visited and all(l != u for u, _ in to_visit):
                    to_visit.append((l, depth + 1))
                    yield {"event": "link", "from": url, "link": l}

            time.sleep(self.sleep)

        yield {"event": "done", "fetched_pages": len(visited)}

    @staticmethod
    def chunk_text(text: str, max_chars: int = 3000) -> List[str]:
        """Simple character-based chunking that keeps paragraph boundaries when possible."""
        if len(text) <= max_chars:
            return [text]
        chunks = []
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        cur = []
        cur_len = 0
        for p in paragraphs:
            if cur_len + len(p) + 2 <= max_chars or not cur:
                cur.append(p)
                cur_len += len(p) + 2
            else:
                chunks.append("\n\n".join(cur))
                cur = [p]
                cur_len = len(p) + 2
        if cur:
            chunks.append("\n\n".join(cur))
        return chunks
