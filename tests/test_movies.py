import json
import sqlite3
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / ".wrangler/movie-libs")]
from movie_http import Client, Reply, canonical, public_ip, resolve
from movie_analysis import classify, analyze
from movie_scan import scan, inspect
from movie_store import plan
from movie_discovery import item, references
from update_movies import lock

POLICY = json.loads((ROOT / "scripts/movie_policy.json").read_text(encoding="utf8"))
URL = "https://example.org/film?lang=en&v=2"
CFG = '{"sites":[{"name":"test","api":"https://example.org/config"}]}'


class TestNet(unittest.TestCase):
    def test_private(self):
        for ip in [
            "127.0.0.1",
            "0.0.0.0",
            "100.64.0.2",
            "10.0.0.10",
            "172.20.1.1",
            "192.168.1.1",
            "169.254.169.254",
            "168.63.129.16",
            "::1",
            "fd00::1",
            "fe80::1",
            "::ffff:127.0.0.1",
            "64:ff9b::7f00:1",
            "224.0.0.1",
        ]:
            self.assertFalse(public_ip(ip), ip)
        self.assertTrue(public_ip("8.8.8.8"))
        for u in [
            "file:///etc",
            "http://localhost",
            "https://host.invalid/a.jar",
            "http://user:pw@example.org",
            URL + "&token=hidden",
            "https://example.org/x%2Eapk",
            "https://metadata.google.internal",
        ]:
            with self.assertRaises(ValueError):
                canonical(u)
        self.assertEqual(
            canonical("https://EXAMPLE.org:443/film?lang=en&v=2#part"), URL
        )

    def test_budget(self):
        from movie_http import DAILY

        with patch("movie_http.resolve") as dns:
            response = Client(DAILY).get(URL)
            self.assertEqual(response.info["error"], "budget")
            dns.assert_not_called()

    def test_mixed_dns(self):
        with patch(
            "socket.getaddrinfo",
            return_value=[
                (2, 1, 6, "", ("8.8.8.8", 80)),
                (2, 1, 6, "", ("10.1.2.3", 80)),
            ],
        ):
            with self.assertRaises(ValueError):
                resolve("example.org", 80)

    def test_redirect(self):
        c = Client()
        with (
            patch.object(c, "allowed", return_value=True),
            patch.object(c, "one", return_value=("", "http://127.0.0.1/")) as fetch,
        ):
            self.assertIn("error", c.get(URL).info)
            self.assertEqual(fetch.call_count, 1)
        with (
            patch.object(c, "allowed", return_value=True),
            patch("movie_http.resolve", side_effect=ValueError("non-public DNS")),
        ):
            self.assertEqual(c.get(URL).info["error"], "non-public DNS")

    def test_robots(self):
        c = Client()
        with (
            patch.object(c, "allowed", return_value=False),
            patch.object(c, "one") as fetch,
        ):
            self.assertEqual(c.get(URL).info["error"], "robots")
            fetch.assert_not_called()


class TestClassification(unittest.TestCase):
    def test_formats(self):
        fixtures = [
            (CFG, "single"),
            ("// public\n{urls:[{url:'/next',},],}", "multi"),
            ("#EXTM3U\n#EXTINF:-1,Public\nhttps://example.org/channel", "live"),
            ("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2000\nvideo.m3u8", "live"),
            ("TV,https://example.org/channel", "live"),
            (
                "<html><title>Open Films</title>" + ("Watch films " * 30) + "</html>",
                "site",
            ),
            ("<title>404 Not Found</title>" + ("Watch " * 50), None),
            ('{bad: eval("test")}', None),
            ("", None),
            ("{}", None),
        ]
        for text, category in fixtures:
            self.assertEqual(classify(text, URL)[0], category)
        release = json.dumps(
            {
                "published_at": "2026",
                "html_url": "https://github.com/org/tv/releases",
                "assets": [{"name": "offline-config.zip"}],
            }
        )
        self.assertEqual(classify(release, URL, "release")[0], "local")
        self.assertIsNone(classify('{"assets":[{"name":"a.zip"}]}', URL, "release")[0])

    def test_repo_and_config_discovery(self):
        policy = dict(POLICY, search=["public domain"], repositories=[], seeds=[])

        class Fake:
            used = 0

            def get(self, url, mode="text"):
                if "search/repositories" in url:
                    body = json.dumps(
                        {
                            "items": [
                                {
                                    "full_name": "open/public",
                                    "default_branch": "main",
                                    "license": {"spdx_id": "MIT"},
                                    "description": "public domain films",
                                }
                            ]
                        }
                    )
                elif "git/trees" in url:
                    body = json.dumps(
                        {"tree": [{"path": "config.json", "type": "blob", "size": 103}]}
                    )
                elif url.endswith("config.json"):
                    body = '{"urls":[{"url":"./next.json"}]}'
                elif url.endswith("next.json"):
                    body = CFG
                else:
                    body = "{}"
                return Reply(url, body, dict(http=200, playback="untested"))

        rows, notes = scan(policy, [], Fake())
        self.assertEqual(notes["approved_projects"], 1)
        self.assertEqual(
            set(r["category"] for r in rows if r["category"]), {"single", "multi"}
        )

    def test_references(self):
        seed = item("web", URL, "site")
        links = list(
            references(seed, '<a href="/config.json">a</a>', "site", [], POLICY)
        )
        self.assertEqual(links[0]["url"], "https://example.org/config.json")

    def test_risk(self):
        self.assertEqual(analyze("cdn.example.org *.jar", URL, None, POLICY)[0], "low")
        self.assertEqual(analyze('{"p2pUpload":true}', URL, None, POLICY)[0], "medium")
        self.assertEqual(analyze('{"p2pUpload":false}', URL, None, POLICY)[0], "normal")
        self.assertEqual(
            analyze("fetch", URL, "bad", dict(POLICY, confirmedHashes=["bad"]))[0],
            "high",
        )
        self.assertEqual(analyze("", URL, None, POLICY)[0], "unknown")

    def test_transport_only(self):
        calls = []

        class Fake:
            def get(self, url, mode="text"):
                calls.append(mode)
                return Reply(
                    url,
                    CFG if mode == "text" else "",
                    dict(http=200 if mode == "text" else 403, playback="untested"),
                )

        result, _ = inspect(item("test", URL, "tree"), Fake(), POLICY)
        self.assertEqual(calls, ["text", "sample"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["diagnostics"]["playback"], "untested")


def record(url=URL, day=0, ok=True):
    base = item("O'Brien", url, "tree")
    when = str(date(2026, 1, 1) + timedelta(days=day))
    return dict(
        base,
        found=True,
        origins=[base],
        canonical=canonical(url),
        category="single" if ok else None,
        resource_count=1,
        status="passed" if ok else "failed",
        risk="normal" if ok else "unknown",
        evidence=[],
        digest="a" if ok else None,
        diagnostics={"checked": when, "reason": "", "ms": 12},
    )


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        for p in sorted((ROOT / "migrations").glob("*.sql")):
            self.db.executescript(p.read_text(encoding="utf8"))

    def tearDown(self):
        self.db.close()

    def run_batch(self, rows):
        db = self.db
        state = [
            [dict(r) for r in db.execute(q)]
            for q in (
                "SELECT s.*,m.* FROM movie_sources s JOIN movie_monitor m ON m.source_id=s.id",
                "SELECT * FROM movie_origins",
                "SELECT * FROM movie_checks",
                "SELECT * FROM movie_runs",
            )
        ]
        sql, _ = plan(rows, {}, state, rows[0]["diagnostics"]["checked"], 1)
        db.executescript(sql)
        return db.execute("SELECT * FROM movie_monitor").fetchone()

    def test_retention(self):
        self.run_batch([record()])
        for day in range(1, 31):
            result = self.run_batch([record(day=day, ok=False)])
            self.assertEqual(result["failures"], day)
            self.assertEqual(
                result["lifecycle"],
                "visible" if day < 7 else "hidden" if day < 30 else "archived",
            )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM movie_checks").fetchone()[0], 30
        )
        result = self.run_batch([record(day=31)])
        self.assertEqual(result["failures"], 0)
        self.assertEqual(result["lifecycle"], "visible")

    def test_mirror_replay(self):
        batch = [record(), record("https://mirror.example.org/config")]
        for _ in range(2):
            self.run_batch(batch)
        for table, n in [
            ("movie_sources", 1),
            ("movie_origins", 2),
            ("movie_checks", 1),
            ("movie_runs", 1),
        ]:
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM " + table).fetchone()[0], n
            )
        self.assertEqual(
            self.db.execute("SELECT import_url FROM movie_sources").fetchone()[0], URL
        )

    def test_missing_day_resets_streak(self):
        self.run_batch([record()])
        self.run_batch([record(day=1, ok=False)])
        self.assertEqual(self.run_batch([record(day=3, ok=False)])["failures"], 1)

    def test_split_and_rejoin(self):
        a = record()
        b = record("https://mirror.example.org/config")
        self.run_batch([a, b])
        b["digest"] = "b"
        self.run_batch([a, b])
        self.assertEqual(
            self.db.execute(
                "SELECT COUNT(*) FROM movie_monitor WHERE lifecycle='visible'"
            ).fetchone()[0],
            2,
        )
        b["digest"] = "a"
        self.run_batch([a, b])
        self.assertEqual(
            self.db.execute(
                "SELECT COUNT(*) FROM movie_monitor WHERE lifecycle='visible'"
            ).fetchone()[0],
            1,
        )

    def test_concurrency(self):
        import tempfile

        with (
            tempfile.TemporaryDirectory() as d,
            patch("update_movies.STATE", Path(d)),
            lock(),
        ):
            with self.assertRaises(SystemExit):
                with lock():
                    pass


class TestDiscoveryRepair(unittest.TestCase):
    def test_missing_license_and_nonenglish_are_candidates(self):
        from movie_discovery import candidates
        from collections import Counter

        class Fake:
            def get(self, url, mode="text"):
                if "search/repositories" in url:
                    body = json.dumps(
                        {
                            "total_count": 1,
                            "items": [
                                {
                                    "full_name": "person/config",
                                    "description": "影视配置",
                                    "default_branch": "main",
                                }
                            ],
                        }
                    )
                elif "git/trees" in url:
                    body = json.dumps(
                        {"tree": [{"type": "blob", "path": "接口", "size": 100}]}
                    )
                else:
                    body = "{}"
                return Reply(url, body, {"http": 200})

        policy = dict(
            POLICY,
            searchTasks={"single": ["单仓"], "multi": ["多仓"]},
            seeds=[],
            repositories=[],
            discovery={
                "pages": 2,
                "repositoriesPerCategory": 1,
                "filesPerRepository": 10,
            },
        )
        client = Fake()
        stats = Counter()
        values = list(candidates(policy, client, stats))
        self.assertEqual(stats["projects"], 2)
        self.assertEqual(stats["unique_repositories"], 1)
        self.assertTrue(any(x["url"].endswith("%E6%8E%A5%E5%8F%A3") for x in values))
        self.assertEqual(
            [q["total_count"] for q in client.discovery_audit["searches"]], [1, 1]
        )

    def test_failures_do_not_blacklist_origin(self):
        from urllib.robotparser import RobotFileParser

        c = Client()
        rule = RobotFileParser()
        rule.parse([])
        c.rules["https://example.org"] = rule
        c.failures["https://example.org"] = 100
        self.assertTrue(c.allowed(URL))

    def test_nested_json5(self):
        self.assertEqual(
            classify(
                '\ufeff/* comment */{data:{config:{sites:[{key:"one",name:"one",api:"./api"}]}}}',
                URL,
            )[0],
            "single",
        )

    def test_pagination_keeps_all_returned_projects(self):
        from movie_discovery import candidates
        from collections import Counter
        from urllib.parse import urlsplit, parse_qs

        class Fake:
            def get(self, url, mode="text"):
                page = int(parse_qs(urlsplit(url).query).get("page", ["1"])[0])
                body = json.dumps(
                    {
                        "total_count": 250,
                        "items": [
                            {
                                "full_name": f"person/repo{page}_{i}",
                                "default_branch": "main",
                            }
                            for i in range(100)
                        ],
                    }
                )
                return Reply(url, body, {"http": 200, "rate_remaining": "8"})

        policy = dict(
            POLICY,
            searchTasks={"single": ["TVBox"]},
            seeds=[],
            repositories=[],
            discovery={"pages": 2, "repositoriesPerCategory": 0, "perPage": 100},
        )
        client = Fake()
        notes = Counter()
        list(candidates(policy, client, notes))
        self.assertEqual(notes["unique_repositories"], 200)
        self.assertEqual(
            [p["page"] for p in client.discovery_audit["searches"]], [1, 2]
        )
        self.assertEqual(
            [p["total_count"] for p in client.discovery_audit["searches"]], [250, 250]
        )

    def test_public_archive_metadata_needs_no_download(self):
        class NoNetwork:
            def get(self, *args):
                raise AssertionError("binary should not be fetched")

        value = dict(
            item(
                "public config",
                "https://github.com/example/config/tree/main",
                "package",
            ),
            package_evidence="offline-config.zip",
        )
        result, _ = inspect(value, NoNetwork(), POLICY)
        self.assertEqual(result["category"], "local")
        self.assertEqual(result["diagnostics"]["transport"], "github-tree-metadata")

    def test_contents_transport_fallback_on_raw_error(self):
        import base64, hashlib

        class Fake:
            def get(self, url, mode="text"):
                if "raw.githubusercontent.com" in url:
                    return Reply(url, "", {"error": "OSError"})
                if "/contents/" in url:
                    return Reply(
                        url,
                        json.dumps(
                            {
                                "encoding": "base64",
                                "size": len(CFG),
                                "content": base64.b64encode(CFG.encode()).decode(),
                            }
                        ),
                        {"http": 200},
                    )
                return Reply(url, "", {"http": 403})

        result, _ = inspect(
            item(
                "config",
                "https://raw.githubusercontent.com/person/config/main/config.json",
                "tree",
            ),
            Fake(),
            POLICY,
        )
        self.assertEqual(result["category"], "single")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["diagnostics"]["import_url_access"], "untested")
        self.assertEqual(result["digest"], hashlib.sha256(CFG.encode()).hexdigest())

    def test_scoring_and_filters(self):
        from movie_scoring import score_repository

        high = score_repository(
            {
                "name": "user/tvbox-config",
                "description": "TVBox 影视仓 单仓 多仓 storeHouse 接口",
                "topics": ["tvbox", "fongmi"],
            }
        )
        self.assertEqual(high["relevance_tier"], "high")
        self.assertGreaterEqual(high["relevance"], 12)

        irrelevant = score_repository(
            {
                "name": "dev/offline-finance",
                "description": "Offline-first accounting ledger monorepo with webpack",
            }
        )
        self.assertEqual(irrelevant["relevance_tier"], "irrelevant")
        self.assertEqual(irrelevant["relevance"], 0)

        unscored = score_repository({"name": "random/project"})
        self.assertEqual(unscored["score_status"], "unscored")

        # Markdown links should not be misclassified as multi-storehouse
        md_text = "[a](https://example.org/1)\n[b](https://example.org/2)\n"
        self.assertIsNone(classify(md_text, URL)[0])

        # JSON5 larger than 100KB but under 512KB should still parse
        big_json5 = "// comment\n{sites:[" + ",".join('{"name":"n","api":"https://example.org/a"}' for _ in range(3000)) + "]}"
        self.assertGreater(len(big_json5), 100000)
        self.assertEqual(classify(big_json5, URL)[0], "single")

    def test_head_405_triggers_sample_get(self):
        calls = []

        class Fake:
            def get(self, url, mode="text"):
                calls.append(mode)
                if mode == "text":
                    return Reply(url, CFG, {"http": 200, "playback": "untested"})
                if mode == "sample":
                    return Reply(url, "", {"http": 405, "playback": "untested"})
                return Reply(url, "", {"http": 206, "ms": 25, "playback": "untested"})

        result, _ = inspect(item("test", URL, "tree"), Fake(), POLICY)
        self.assertEqual(calls, ["text", "sample", "sample_get"])
        self.assertEqual(result["status"], "passed")
