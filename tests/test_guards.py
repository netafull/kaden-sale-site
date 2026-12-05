#!/usr/bin/env python3
"""取得まわりの歯止め(429連続の中止・一部失敗の可視化)と、
重複ページのcanonical・ウィジェットのURL検証・sitemapのlastmodのテスト。

ネットワークには一切出ない。API呼び出しはスタブに差し替え、状態ファイル・
出力先は一時ディレクトリに向ける(test_item_history.py と同じ流儀)。

実行: python3 -m unittest discover -s tests
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch_deals as fd  # noqa: E402
import generate_site as gs  # noqa: E402
from test_item_history import make_item  # noqa: E402


class _Headers(dict):
    def get(self, k, default=None):
        return super().get(k, default)


def http_error(code, retry_after=None):
    headers = _Headers({"Retry-After": retry_after} if retry_after else {})
    return urllib.error.HTTPError("https://x.test/", code, "err", headers, io.BytesIO(b"{}"))


def reset_counters():
    fd.GIVE_UPS = 0
    fd.CONSECUTIVE_429 = 0
    fd.API_ATTEMPTS = 0


class TestRetry(unittest.TestCase):
    def setUp(self):
        reset_counters()
        self.sleeps = []
        p = mock.patch.object(fd.time, "sleep", lambda s: self.sleeps.append(s))
        p.start()
        self.addCleanup(p.stop)
        self.auth = {"token": "t", "id": "i", "secret": "s"}

    def search(self, side_effect):
        with mock.patch.object(fd, "search_items", side_effect=side_effect), \
                contextlib.redirect_stderr(io.StringIO()):
            return fd.search_with_retry(
                self.auth, "tag", keywords="k", search_index="All",
                item_page=1, sort_by="x", label="L")

    def test_three_429_gives_up_without_more_retries(self):
        res = self.search([http_error(429)] * 3)
        self.assertEqual(res, {})
        self.assertEqual(fd.GIVE_UPS, 1)
        self.assertEqual(fd.API_ATTEMPTS, 3)
        self.assertEqual(self.sleeps, [5, 10])

    def test_retry_after_is_followed_and_capped(self):
        self.search([http_error(429, "7"), http_error(429, "999"), {"ok": 1}])
        self.assertEqual(self.sleeps, [7, 60])

    def test_success_resets_consecutive_count(self):
        # 4連続429 → 成功 → 4連続429、でも連続は5に達しない
        self.search([http_error(429), http_error(429), {"ok": 1}])
        self.assertEqual(fd.CONSECUTIVE_429, 0)
        self.search([http_error(429)] * 2 + [{"ok": 1}])
        self.assertEqual(fd.CONSECUTIVE_429, 0)

    def test_fifth_consecutive_429_aborts(self):
        self.search([http_error(429)] * 3)  # 3回目で諦める(連続3)
        with self.assertRaises(fd.RateLimitAbort):
            self.search([http_error(429)] * 3)  # 連続5回目で中止
        self.assertEqual(fd.API_ATTEMPTS, 5)

    def test_get_items_and_variations_share_the_counter(self):
        with mock.patch.object(fd, "get_items", side_effect=[http_error(429)] * 3), \
                contextlib.redirect_stderr(io.StringIO()):
            fd.get_items_with_retry(self.auth, "tag", ["A"], "L")
        with mock.patch.object(fd, "get_variations", side_effect=[http_error(429)] * 3), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(fd.RateLimitAbort):
                fd.get_variations_with_retry(self.auth, "tag", "A", 1, "L")


class TestRequestBudgetCountsRetries(unittest.TestCase):
    def setUp(self):
        reset_counters()
        p = mock.patch.object(fd.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)

    def fam(self, attempts_per_call, page_count):
        def fake(auth, tag, seed, page, label):
            fd.API_ATTEMPTS += attempts_per_call
            return {"variationsResult": {
                "items": [make_item(f"I{page}", "x")],
                "variationSummary": {"pageCount": page_count}}}
        with mock.patch.object(fd, "get_variations_with_retry", fake):
            return fd.fetch_family_variations({}, "tag", "S", 4, "L")

    def test_retries_are_counted(self):
        r = self.fam(2, 2)
        self.assertTrue(r["ok"])
        self.assertEqual(r["requests"], 4)

    def test_stops_when_retries_used_up_budget(self):
        r = self.fam(3, 3)  # 1ページ目で3使い、2ページ目で6>4
        self.assertFalse(r["ok"])
        self.assertLessEqual(r["requests"], 6)
        self.assertIn("上限", r["reason"])

    def test_without_retries_same_as_before(self):
        r = self.fam(1, 4)
        self.assertTrue(r["ok"])
        self.assertEqual(r["requests"], 4)


class MainCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "data").mkdir()

    def run_main(self, config, patches):
        (self.dir / "config.json").write_text(
            json.dumps(config, ensure_ascii=False), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for name, rel in (
                ("CONFIG_PATH", "config.json"),
                ("OUTPUT_PATH", "data/sales.json"),
                ("STATE_PATH", "data/item_state.json"),
                ("VARIANTS_PATH", "data/variants.json"),
                ("NOTIFY_PATH", "data/pending_notification.json"),
            ):
                stack.enter_context(mock.patch.object(fd, name, self.dir / rel))
            stack.enter_context(mock.patch.dict(os.environ, {
                "CREATORSAPI_CREDENTIAL_ID": "id",
                "CREATORSAPI_CREDENTIAL_SECRET": "secret",
                "CREATORSAPI_PARTNER_TAG": "tag-22",
            }))
            stack.enter_context(mock.patch.object(fd, "get_access_token", return_value="tok"))
            stack.enter_context(mock.patch.object(fd.time, "sleep", lambda s: None))
            for name, fn in patches.items():
                stack.enter_context(mock.patch.object(fd, name, fn))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            reset_counters()
            rc = fd.main()
        return rc, out.getvalue(), err.getvalue()

    def written(self):
        return [p.name for p in (self.dir / "data").iterdir()]


GENRE = {
    "name": "Apple製品", "keywords": ["iPad"], "search_index": "Electronics",
    "must_include_any": ["iPad"], "known_brands": [], "exclude_any": [],
    "watch_asins": [f"W{i:02d}" for i in range(11)],  # 11件 = 2バッチ
}
CONFIG = {
    "site_url": "https://example.test/", "min_saving_percent": 15,
    "pages_per_genre": 1, "genres": [GENRE],
    "variation_discovery": {
        "enabled": True, "dry_run": False, "genres": ["Apple製品"],
        "sweep_families_per_run": 0, "max_requests_per_run": 10,
        "hot_floor_ratio": 0.5, "member_grace_days": 14, "exclude_any": [],
    },
}


class TestMainAbort(MainCase):
    def test_429_streak_aborts_without_writing_state(self):
        calls = []

        def always_429(*a, **k):
            calls.append(1)
            raise http_error(429)

        cfg = dict(CONFIG, pages_per_genre=3)
        cfg["genres"] = [dict(GENRE, keywords=["a", "b", "c"])]
        rc, out, err = self.run_main(cfg, {"search_items": always_429})
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 5)  # 5回目で打ち切り、以降は投げない
        self.assertEqual(self.written(), [])  # state/sales/variants/通知を書かない
        self.assertIn("429", err)


class TestMainPartialFailures(MainCase):
    def search(self, auth, tag, **kw):
        return {"searchResult": {"items": [make_item("S1", "Apple iPad 本体")]}}

    def run_with_items(self, fail_batches):
        n = {"i": 0}

        def get_items(auth, tag, batch, label):
            idx = n["i"]
            n["i"] += 1
            if idx in fail_batches:
                return fd.give_up(label, "テスト失敗")
            return {}

        return self.run_main(CONFIG, {
            "search_with_retry": self.search,
            "get_items_with_retry": get_items,
            "get_variations_with_retry": lambda *a, **k: {},
        })

    def test_all_watch_batches_failed_exits_1_before_state_write(self):
        rc, out, err = self.run_with_items({0, 1})
        self.assertEqual(rc, 1)
        self.assertIn("全部失敗", err)
        self.assertNotIn("item_state.json", self.written())
        self.assertNotIn("sales.json", self.written())

    def test_partial_failure_warns_and_summarises_on_one_line(self):
        rc, out, err = self.run_with_items({1})
        self.assertEqual(rc, 0, err)
        lines = [l for l in out.splitlines() if l.startswith("[取得結果]")]
        self.assertEqual(len(lines), 1)
        self.assertIn("検索 0/2ページ", lines[0])
        self.assertIn("getItems 1/2バッチ", lines[0])
        self.assertIn("一部の取得に失敗", err)
        self.assertIn("item_state.json", self.written())

    def test_no_failure_summary_is_zero(self):
        rc, out, err = self.run_with_items(set())
        self.assertEqual(rc, 0, err)
        self.assertIn("getItems 0/2バッチ", out)
        self.assertNotIn("一部の取得に失敗", err)


class TestBrandCanonicalAndSitemap(unittest.TestCase):
    CFG = {
        "site_title": "家電ポチ", "site_tagline": "", "site_description": "d",
        "meta_description": "m", "site_url": "https://example.test/",
        "brand_pages": [
            {"slug": "amazon-devices", "name": "Amazonデバイス", "match": ["Amazon"]},
            {"slug": "anker", "name": "Anker", "match": ["Anker"]},
        ],
        "genre_pages": [{"slug": "amazon-devices", "name": "Amazonデバイス"}],
    }

    def setUp(self):
        p = mock.patch.dict(gs.CONFIG, self.CFG, clear=False)
        p.start()
        self.addCleanup(p.stop)
        self.data = {
            "fetched_at": "2026-11-14T16:30:00+00:00",  # JSTでは翌15日
            "min_saving_percent": 15,
            "genres": [{"name": "Amazonデバイス", "items": [{
                "asin": "A1", "title": "Echo Dot", "brand": "Amazon", "price": 3000,
                "list_price": 6000, "percent_off": 50, "points": None,
                "points_percent": None, "image": "https://e.test/i.jpg",
                "url": "https://www.amazon.co.jp/dp/A1?tag=t"}]}],
        }
        self.brands = [
            {"slug": "amazon-devices", "name": "Amazonデバイス", "current": [], "history": []},
            {"slug": "anker", "name": "Anker", "current": [], "history": []},
        ]
        self.genres = [
            {"slug": "amazon-devices", "name": "Amazonデバイス", "current": [], "history": []}
        ]

    def test_brand_canonical_points_to_genre(self):
        b = self.brands[0]
        html_text = gs.generate_brand_page(b, self.data, self.brands, self.genres)
        self.assertIn(
            '<link rel="canonical" href="https://example.test/genres/amazon-devices/">',
            html_text)

    def test_other_brand_keeps_own_canonical(self):
        html_text = gs.generate_brand_page(self.brands[1], self.data, self.brands, self.genres)
        self.assertIn('<link rel="canonical" href="https://example.test/brands/anker/">', html_text)

    def test_no_genre_data_keeps_own_canonical(self):
        html_text = gs.generate_brand_page(self.brands[0], self.data, self.brands)
        self.assertIn(
            '<link rel="canonical" href="https://example.test/brands/amazon-devices/">',
            html_text)

    def test_genre_page_canonical_is_itself(self):
        g = self.genres[0]
        html_text = gs.generate_genre_page(g, self.data, self.brands, self.genres)
        self.assertIn(
            '<link rel="canonical" href="https://example.test/genres/amazon-devices/">',
            html_text)

    def test_sitemap_drops_duplicated_brand_only(self):
        sm = gs.generate_sitemap(self.data, self.brands, self.genres)
        self.assertNotIn("brands/amazon-devices/", sm)
        self.assertIn("<loc>https://example.test/genres/amazon-devices/</loc>", sm)
        self.assertIn("<loc>https://example.test/brands/anker/</loc>", sm)

    def test_sitemap_lastmod_is_jst_date(self):
        sm = gs.generate_sitemap(self.data, self.brands, self.genres)
        self.assertIn("<lastmod>2026-11-15</lastmod>", sm)
        self.assertNotIn("2026-11-14", sm)


class TestWidgetUrlValidation(unittest.TestCase):
    JS = gs.WIDGET_JS

    def test_safe_url_helper_requires_https(self):
        self.assertIn('u.indexOf("https://") === 0', self.JS)

    def test_row_href_and_image_src_go_through_safe_url(self):
        self.assertIn("var bookUrl = safeUrl(book.url);", self.JS)
        self.assertIn("var bookImage = safeUrl(book.image);", self.JS)
        self.assertIn("src: bookImage", self.JS)
        self.assertNotIn("book.url ||", self.JS)
        self.assertNotIn("src: book.image", self.JS)

    def test_site_url_is_validated_and_head_falls_back_to_plain_div(self):
        self.assertIn("safeUrl(data.site_url)", self.JS)
        self.assertIn('el("div", { className: "kdn-head" })', self.JS)

    def test_no_unvalidated_href_assignments(self):
        import re
        for m in re.finditer(r"href:\s*([^,}\n]+)", self.JS):
            self.assertIn(m.group(1).strip(), {"bookUrl", "siteUrl"})


if __name__ == "__main__":
    unittest.main()
