"""Free-first, server-side web search using Bing HTML results."""
from html.parser import HTMLParser
import base64
from urllib.parse import parse_qs, urlparse
import re

import httpx


class _ResultsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self.current = None
        self.capture = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag == "li" and "b_algo" in classes:
            self.current = {"title": "", "url": "", "snippet": ""}
        elif self.current is not None:
            if tag == "h2":
                self.capture = "title"
            elif tag == "a" and self.capture == "title":
                self.current["url"] = attrs.get("href", "")
            elif tag == "p" and not self.current["snippet"]:
                self.capture = "snippet"

    def handle_data(self, data):
        if self.current is not None and self.capture:
            self.current[self.capture] += data

    def handle_endtag(self, tag):
        if self.current is None:
            return
        if tag == "h2" and self.capture == "title":
            self.capture = None
        elif tag == "p" and self.capture == "snippet":
            self.capture = None
        elif tag == "li":
            self.results.append(self.current)
            self.current = None
            self.capture = None


def _clean_url(raw: str) -> str:
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urlparse(raw)
    if parsed.hostname and parsed.hostname.endswith("duckduckgo.com"):
        target = parse_qs(parsed.query).get("uddg", [""])[0]
        if target:
            raw = target
            parsed = urlparse(raw)
    if parsed.hostname and parsed.hostname.endswith("bing.com") and "/ck/a" in parsed.path:
        encoded = parse_qs(parsed.query).get("u", [""])[0]
        if encoded.startswith("a1"):
            try:
                raw = base64.urlsafe_b64decode(encoded[2:] + "==").decode("utf-8")
                parsed = urlparse(raw)
            except (ValueError, UnicodeDecodeError):
                return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.hostname.lower() in {"duckduckgo.com", "www.duckduckgo.com", "bing.com", "www.bing.com"}:
        return ""
    return raw[:2048]


async def search_web(query: str, limit: int = 5) -> list[dict[str, str]]:
    query = re.sub(r"\s+", " ", query).strip()
    if not query or len(query) > 300:
        raise ValueError("Search query must contain 1–300 characters.")
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
    }) as client:
        response = await client.get("https://www.bing.com/search", params={"q": query})
        response.raise_for_status()
    parser = _ResultsParser()
    parser.feed(response.text)
    output, seen = [], set()
    for item in parser.results:
        url = _clean_url(item.get("url", ""))
        title = re.sub(r"\s+", " ", item.get("title", "")).strip()
        snippet = re.sub(r"\s+", " ", item.get("snippet", "")).strip()
        if url and title and url not in seen:
            seen.add(url)
            output.append({"title": title[:300], "url": url, "snippet": snippet[:700]})
        if len(output) >= max(1, min(limit, 6)):
            break
    return output
