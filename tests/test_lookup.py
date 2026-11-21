import requests

from core.lookup import LookupRequest, WebLookup
from core.response import parse_response, response_schema
from integrations.hackernews import HackerNewsClient
from integrations.http import USER_AGENT, LookupError_
from integrations.wikipedia import WikipediaClient


class R:
    def __init__(self, body, status=200):
        self._body = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        return self._body


class Session:
    """URL (とクエリの一部) に応じて決まった応答を返す偽セッション。"""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params or {}, headers or {}))
        for key, resp in self.routes.items():
            if key in url or (params and key == params.get("list", params.get("prop"))):
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise AssertionError(f"unexpected url {url} {params}")


# ---------- Wikipedia ----------

def test_wikipedia_lookup():
    s = Session({
        "search": R({"query": {"search": [{"title": "動的計画法"}, {"title": "貪欲法"}]}}),
        "extracts|info": R({"query": {"pages": {"1": {
            "title": "動的計画法", "fullurl": "https://ja.wikipedia.org/wiki/DP", "extract": "動的計画法は…",
        }}}}),
    })
    text = WikipediaClient(session=s).lookup("動的計画法")
    assert "Wikipedia 記事「動的計画法」" in text and "https://ja.wikipedia.org/wiki/DP" in text
    assert "動的計画法は…" in text and "関連する記事: 貪欲法" in text
    assert s.calls[0][1]["srsearch"] == "動的計画法"
    assert s.calls[0][2]["User-Agent"] == USER_AGENT  # 個人情報を含まない UA


def test_wikipedia_no_hits_and_errors():
    s = Session({"search": R({"query": {"search": []}})})
    assert "見つかりませんでした" in WikipediaClient(session=s).lookup("存在しない言葉")
    s = Session({"search": requests.ConnectionError()})
    try:
        WikipediaClient(session=s).lookup("x")
        raise AssertionError("should fail")
    except LookupError_ as e:
        assert "Wikipedia に接続できませんでした" in str(e)


# ---------- Hacker News ----------

def test_hn_top_stories():
    s = Session({
        "topstories.json": R([11, 22, 33]),
        "item/11.json": R({"id": 11, "title": "Rust 2.0", "score": 300, "descendants": 120, "url": "https://ex.com/a"}),
        "item/22.json": requests.ConnectionError(),  # 1 件取れなくても続ける
        "item/33.json": R({"id": 33, "title": "Ask HN: ?", "score": 50, "descendants": 10}),
    })
    text = HackerNewsClient(session=s).top_stories(limit=3)
    assert "1. Rust 2.0（300 points, コメント 120 件）" in text
    assert "記事: https://ex.com/a" in text and "HN: https://news.ycombinator.com/item?id=11" in text
    assert "2. Ask HN: ?" in text and "id=33" in text


def test_hn_search():
    s = Session({"hn.algolia.com": R({"hits": [
        {"title": "Why X uses Rust", "points": 1500, "num_comments": 400, "url": "https://ex.com/r",
         "objectID": "99", "created_at": "2024-05-01T00:00:00Z"},
    ]})})
    text = HackerNewsClient(session=s).search("rust")
    assert "「rust」を検索" in text and "Why X uses Rust（2024-05-01）" in text and "id=99" in text
    assert s.calls[0][1]["query"] == "rust" and s.calls[0][1]["tags"] == "story"


# ---------- 振り分け ----------

class FakeWiki:
    def __init__(self, fail=False):
        self.fail = fail

    def lookup(self, q):
        if self.fail:
            raise LookupError_("接続できません")
        return f"wiki:{q}"


class FakeHN:
    def top_stories(self, limit=10):
        return "top"

    def search(self, q, limit=10):
        return f"search:{q}"


def test_web_lookup_dispatch_and_failures():
    web = WebLookup(FakeWiki(), FakeHN())
    assert web.run(LookupRequest("wikipedia", "DP")).text == "wiki:DP"
    assert web.run(LookupRequest("hackernews_top")).text == "top"
    assert web.run(LookupRequest("hackernews_search", "rust")).text == "search:rust"
    bad = web.run(LookupRequest("shell", "rm -rf"))
    assert not bad.ok and "調べられません" in bad.text
    failed = WebLookup(FakeWiki(fail=True), FakeHN()).run(LookupRequest("wikipedia", "DP"))
    assert not failed.ok and "失敗しました" in failed.text


def test_long_result_is_truncated():
    class Big(FakeWiki):
        def lookup(self, q):
            return "あ" * 20000

    r = WebLookup(Big(), FakeHN()).run(LookupRequest("wikipedia", "x"))
    assert len(r.text) < 6100 and r.text.endswith("(以下省略)")


def test_labels():
    assert LookupRequest("wikipedia", "DP").label == "Wikipediaで「DP」"
    assert LookupRequest("hackernews_top").label == "Hacker News のトップ記事"


# ---------- AI 応答の lookup ----------

EXPR = ("normal", "happy")


def test_parse_lookup():
    r = parse_response('{"message": "調べるね", "expression": "normal", "lookup": {"source": "wikipedia", "query": " DP "}}', EXPR)
    assert r.lookup == LookupRequest("wikipedia", "DP")
    for raw in (
        '{"message": "x", "expression": "normal", "lookup": {"source": "none"}}',
        '{"message": "x", "expression": "normal", "lookup": {"source": "shell", "query": "ls"}}',
        '{"message": "x", "expression": "normal", "lookup": {"source": "wikipedia", "query": ""}}',
        '{"message": "x", "expression": "normal", "lookup": "wikipedia"}',
        '{"message": "x", "expression": "normal"}',
    ):
        assert parse_response(raw, EXPR).lookup is None
    r = parse_response('{"message": "x", "expression": "normal", "lookup": {"source": "hackernews_top"}}', EXPR)
    assert r.lookup == LookupRequest("hackernews_top", "")


def test_schema_with_lookup():
    schema = response_schema(EXPR, ("idle",), with_lookup=True)
    assert schema["properties"]["lookup"]["properties"]["source"]["enum"] == [
        "none", "wikipedia", "hackernews_top", "hackernews_search",
    ]
    assert "lookup" not in schema["required"]
    assert "lookup" not in response_schema(EXPR, ("idle",))["properties"]


def test_wikipedia_random_article_picks_long_normal_article():
    class RandomSession:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, headers=None, timeout=None):
            self.calls.append(params)
            if params.get("generator") == "random":
                return R({"query": {"pages": {
                    "1": {"pageid": 1, "title": "短い駅", "length": 500},
                    "2": {"pageid": 2, "title": "曖昧", "length": 9000, "pageprops": {"disambiguation": ""}},
                    "3": {"pageid": 3, "title": "駅の一覧", "length": 50000},
                    "4": {"pageid": 4, "title": "面白い記事", "length": 8000},
                }}})
            assert params["pageids"] == 4  # 曖昧さ回避・一覧を除いた最長の記事
            return R({"query": {"pages": {"4": {"title": "面白い記事", "fullurl": "https://ja.wikipedia.org/wiki/X",
                                                "extract": "本文" * 300}}}})

    a = WikipediaClient(session=RandomSession()).random_article()
    assert a["title"] == "面白い記事" and a["url"].endswith("/X") and len(a["text"]) >= 300


def test_wikipedia_random_article_none_when_all_short():
    class ShortSession:
        def get(self, url, params=None, headers=None, timeout=None):
            if params.get("generator") == "random":
                return R({"query": {"pages": {"1": {"pageid": 1, "title": "A", "length": 100}}}})
            return R({"query": {"pages": {"1": {"title": "A", "extract": "短い"}}}})

    assert WikipediaClient(session=ShortSession()).random_article() is None
