"""Tests of program/lib/source_github.py. Every repository, issue and person here is invented."""

from __future__ import annotations

from support.source_case import SourceCase

TOKEN = "invented-" + "token-" + "0123456789"


def repository(name: str, **changes) -> dict:
    return dict({"html_url": "https://github.com/" + name, "full_name": name, "description": "Counts reefs",
                 "pushed_at": "2026-11-05T10:00:00Z", "language": "Python", "stargazers_count": 12, "archived": False},
                **changes)


def issue(number: int) -> dict:
    return {"html_url": "https://github.com/reefs/count/issues/%d" % number, "title": "Wrong count %d" % number,
            "created_at": "2025-02-03T00:00:00Z", "state": "open", "comments": 7, "body": "Text of a person"}


class TestGitHub(SourceCase):
    ID = "github-rest"

    def test_repositories_then_issues(self):
        self.answer("repositories", {"items": [repository("reefs/count", archived=True),
                                               repository("reefs/bare", description=None, language=None)]})
        self.answer("issues", {"items": [issue(1), issue(2)]})
        items = self.ask("coral reef").items
        self.assertEqual([(row["url"], row["title"], row["date"], row["description"]) for row in items], [
            ("https://github.com/reefs/count", "reefs/count: Counts reefs", "2026-11-05", "repository, Python, stars: 12, archived"),
            ("https://github.com/reefs/bare", "reefs/bare", "2026-11-05", "repository, stars: 12"),
            ("https://github.com/reefs/count/issues/1", "Wrong count 1", "2025-02-03", "issue, open, comments: 7"),
            ("https://github.com/reefs/count/issues/2", "Wrong count 2", "2025-02-03", "issue, open, comments: 7")])

    def test_a_bad_address_does_not_lose_the_good_rows(self):
        self.answer("repositories", {"items": [repository("reefs/bad", html_url={"a": 1}), repository("reefs/count")]})
        self.answer("issues", {"items": []})
        result = self.ask("coral reef")
        self.assertEqual((result.outcome, [row["url"] for row in result.items]), ("ok", ["https://github.com/reefs/count"]))

    def test_a_long_query_is_cut_until_enough_is_found(self):
        self.answer("repositories", {"items": []}, {"items": [repository("reefs/a")]},
                    {"items": [repository("reefs/a")] + [repository("reefs/b%d" % k) for k in range(9)]})
        self.answer("issues", {"items": []})
        items = self.ask("How does coral reef counting software handle errors in 2026")
        self.assertEqual([row["q"] for row in self.sent("repositories")],
                         [["coral reef counting software"], ["coral reef counting"], ["coral reef"]])
        self.assertEqual(self.sent("issues")[0], {"q": ["coral reef counting in:title is:issue"], "sort": ["reactions"], "per_page": ["2"]})
        self.assertEqual([row["title"].split(":")[0] for row in items.items],
                         ["reefs/a"] + ["reefs/b%d" % k for k in range(5)])

    def test_keyless_and_with_a_token(self):
        """Ten searches a minute without a token; the token goes only in the header, and is in no log line."""
        for token, header, interval in ((None, None, 6.5), (TOKEN, "Bearer " + TOKEN, 2.1)):
            self.env.set_env("TRIANGULATE_GITHUB_TOKEN", token)
            self.use(self.source)
            self.answer("repositories", {"items": []})
            self.answer("issues", {"items": [issue(1)]})
            self.ask("coral reef")
            self.assertEqual({self.t.header(request, "authorization") for request in self.t.requests}, {header})
            self.assertEqual({request["host"] for request in self.t.requests}, {"api.github.com"})
            self.assertAlmostEqual(self.env.slept[-1], interval)
            self.assertNotIn(TOKEN, str(self.log))

    def test_no_call_left(self):
        self.answer("repositories", {"message": "API rate limit exceeded"}, status=403,
                    headers=[("X-RateLimit-Remaining", "0")])
        self.assertEqual(self.ask("coral reef").outcome, "rate-limited")
