import types

import pytest

from scraper import Crawler


class DummyResp:
    def __init__(self, text, content_type="text/html", status_code=200):
        self.text = text
        self.headers = {"Content-Type": content_type}
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception("HTTP error")


def test_crawl_generator_basic(monkeypatch):
    # simple two-page site: root -> /page2
    html_root = '<html><main>Root content</main><a href="/page2">next</a></html>'
    html_page2 = '<html><main>Page 2 content</main></html>'

    def fake_get(self, url, timeout=None, allow_redirects=True):
        if url.endswith("/page2"):
            return DummyResp(html_page2)
        return DummyResp(html_root)

    monkeypatch.setattr("requests.Session.get", fake_get, raising=False)

    c = Crawler(max_pages=10, sleep=0)
    events = list(c.crawl_generator(["https://example.com/"]))

    # expect start, searching_links (root), page(root), link, searching_links(page2), page(page2), done
    ev_types = [e["event"] for e in events]
    assert ev_types[0] == "start"
    assert "searching_links" in ev_types
    assert "page" in ev_types
    assert "link" in ev_types
    assert "done" in ev_types


def test_crawl_generator_cancel(monkeypatch):
    html_root = '<html><main>Root content</main><a href="/page2">next</a></html>'

    def fake_get(self, url, timeout=None, allow_redirects=True):
        return DummyResp(html_root)

    monkeypatch.setattr("requests.Session.get", fake_get, raising=False)

    c = Crawler(max_pages=10, sleep=0)

    # stop immediately
    def stop_checker():
        return True

    gen = c.crawl_generator(["https://example.com/"], stop_checker=stop_checker)
    events = list(gen)
    # should see start and cancelled
    ev_types = [e["event"] for e in events]
    assert ev_types[0] == "start"
    assert "cancelled" in ev_types
