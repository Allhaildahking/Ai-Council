from app.web_search import _ResultsParser, _clean_url


def test_bing_results_parser_extracts_title_url_and_snippet():
    parser = _ResultsParser()
    parser.feed('<ol><li class="b_algo"><h2><a href="https://example.com">Example title</a></h2><p>Useful snippet</p></li></ol>')
    assert parser.results == [{"title": "Example title", "url": "https://example.com", "snippet": "Useful snippet"}]


def test_bing_redirect_is_unwrapped_to_original_url():
    import base64
    from urllib.parse import quote
    target = "https://example.com/article"
    encoded = "a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    assert _clean_url("https://www.bing.com/ck/a?u=" + quote(encoded)) == target


def test_rejects_non_http_and_search_engine_urls():
    assert _clean_url("javascript:alert(1)") == ""
    assert _clean_url("https://www.bing.com/ck/a") == ""


def test_search_provider_host_matching_requires_dns_label_boundary():
    assert _clean_url("https://evilduckduckgo.com/?uddg=https%3A%2F%2Fexample.com") == "https://evilduckduckgo.com/?uddg=https%3A%2F%2Fexample.com"
    assert _clean_url("https://evilbing.com/ck/a?u=a1ZmFrZQ") == "https://evilbing.com/ck/a?u=a1ZmFrZQ"


def test_real_duckduckgo_subdomain_redirect_is_unwrapped():
    target = "https://example.com/article"
    from urllib.parse import quote
    assert _clean_url("https://links.duckduckgo.com/?uddg=" + quote(target)) == target


def test_bing_redirect_requires_exact_redirect_path():
    assert _clean_url("https://www.bing.com/not-ck/a?u=a1ZmFrZQ") == ""


def test_rejects_credentials_and_malformed_ports():
    assert _clean_url("https://user:pass@example.com/article") == ""
    assert _clean_url("https://example.com:bad/article") == ""


def test_search_client_does_not_follow_external_redirects(monkeypatch):
    import asyncio
    import httpx
    from app import web_search

    observed = {}

    class FakeClient:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params):
            return httpx.Response(200, request=httpx.Request("GET", url), text='<ol><li class="b_algo"><h2><a href="https://example.com">Example</a></h2><p>Safe result</p></li></ol>')

    monkeypatch.setattr(web_search.httpx, "AsyncClient", FakeClient)
    results = asyncio.run(web_search.search_web("example query"))
    assert observed["follow_redirects"] is False
    assert results[0]["url"] == "https://example.com"
