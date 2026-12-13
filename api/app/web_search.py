"""Free-first, server-side web search using Bing HTML results."""
from html.parser import HTMLParser
import base64
from urllib.parse import parse_qs, urlsplit, urlunsplit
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


def _host_is_domain(host: str | None, domain: str) -> bool:
    """Match a DNS name or its true subdomains, never a lookalike suffix."""
    if not host:
        return False
    normalized = host.rstrip(".").lower()
    return normalized == domain or normalized.endswith("." + domain)


def _clean_url(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname
        # Only unwrap redirects from the actual search-provider domains.
        if _host_is_domain(host, "duckduckgo.com"):
            target = parse_qs(parsed.query).get("uddg", [""])[0]
            if not target:
                return ""
            raw = target
            parsed = urlsplit(raw)
            host = parsed.hostname
        elif _host_is_domain(host, "bing.com") and parsed.path == "/ck/a":
            encoded = parse_qs(parsed.query).get("u", [""])[0]
            if encoded.startswith("a1"):
                try:
                    raw = base64.urlsafe_b64decode(encoded[2:] + "==").decode("utf-8")
                except (ValueError, UnicodeDecodeError):
                    return ""
                parsed = urlsplit(raw)
                host = parsed.hostname
        # Reject malformed URLs, credentials, non-web schemes and provider
        # redirectors. Host matching uses DNS-label boundaries, not substrings.
        if parsed.scheme.lower() not in {"http", "https"} or not host:
            return ""
        if parsed.username is not None or parsed.password is not None:
            return ""
        if _host_is_domain(host, "duckduckgo.com") or _host_is_domain(host, "bing.com"):
            return ""
        # Force validation of malformed ports before returning the URL.
        _ = parsed.port
        return urlunsplit(parsed)[:2048]
    except (ValueError, UnicodeError):
        return ""


async def search_web(query: str, limit: int = 5) -> list[dict[str, str]]:
    query = re.sub(r"\s+", " ", query).strip()
    if not query or len(query) > 300:
        raise ValueError("Search query must contain 1–300 characters.")
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=False, headers={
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
