"""Watchtower 单元测试：用假 fetcher，不联网。运行: python -m unittest discover -s tests -v"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from monitor import checkers, config, engine, notify, state
from monitor.checkers import (
    CheckError,
    check_target,
    normalize_text,
    truncate,
    unified_diff_text,
)


def fake_fetcher(responses: dict):
    """responses: url -> (body, headers) 或 callable(url, headers)。"""

    def fetcher(url, headers=None, **kwargs):
        value = responses[url]
        if callable(value):
            return value(url, headers)
        body, resp_headers = value
        if isinstance(body, str):
            body = body.encode("utf-8")
        return body, resp_headers

    return fetcher


PAGE_SPEC = {
    "id": "apisou-gongyi",
    "name": "API搜 · 公益站点",
    "type": "html",
    "url": "https://apisou.com/?type=%E5%85%AC%E7%9B%8A&sort=new",
    "selector": "section.board",
}
PAGE_URL = PAGE_SPEC["url"]


def make_page(entries: list[str], total: int = 1) -> str:
    rows = "".join(f'<article class="station-row"><a href="/site/{e}">{e}</a></article>' for e in entries)
    return (
        "<html><body>"
        f"<header>收录 {total} 个站点 · 最后更新 2026-12-23</header>"
        f'<section class="board"><div class="board-head">站点 STATION</div>{rows}</section>'
        "<footer>页脚</footer></body></html>"
    )


class TestCheckers(unittest.TestCase):
    def test_normalize_text(self):
        self.assertEqual(normalize_text("  a   b \n\n   c\r\n  "), "a b\nc")
        self.assertEqual(
            normalize_text("value: 1 ts: 12:00", [r"ts: \d+:\d+"]), "value: 1"
        )

    def test_truncate(self):
        self.assertEqual(truncate("abc", 10), "abc")
        self.assertEqual(truncate("abcdef", 4), "abc…")

    def test_unified_diff(self):
        diff = unified_diff_text("a\nb", "a\nc")
        self.assertIn("+c", diff)
        self.assertIn("-b", diff)
        self.assertIn("（内容有变化", unified_diff_text("x", "x"))

    def test_html_selector_baseline_same_and_change(self):
        fetcher = fake_fetcher({PAGE_URL: (make_page(["site-a", "site-b"]), {})})
        first = check_target(PAGE_SPEC, None, fetcher)
        self.assertTrue(first.baseline)
        self.assertFalse(first.changed)
        self.assertEqual(first.snapshot, "站点 STATION\nsite-a\nsite-b")

        same = check_target(
            PAGE_SPEC,
            {"fingerprint": first.fingerprint, "snapshot": first.snapshot},
            fake_fetcher({PAGE_URL: (make_page(["site-a", "site-b"]), {})}),
        )
        self.assertFalse(same.changed)

        # 页面顶部统计、页脚变化不影响结果（不在 selector 内）
        noisy = check_target(
            PAGE_SPEC,
            {"fingerprint": first.fingerprint, "snapshot": first.snapshot},
            fake_fetcher({PAGE_URL: (make_page(["site-a", "site-b"], total=99), {})}),
        )
        self.assertFalse(noisy.changed)

        changed_page = make_page(["site-a", "site-b", "site-c"])
        changed = check_target(
            PAGE_SPEC,
            {"fingerprint": first.fingerprint, "snapshot": first.snapshot},
            fake_fetcher({PAGE_URL: (changed_page, {})}),
        )
        self.assertTrue(changed.changed)
        self.assertEqual(changed.notify_title, "【监控更新】API搜 · 公益站点 有变化")
        self.assertIn("+site-c", changed.notify_body)
        self.assertIn("【监控更新】", changed.notify_body)

    def test_html_selector_missing(self):
        spec = dict(PAGE_SPEC, selector="section.nope")
        fetcher = fake_fetcher({PAGE_URL: (make_page(["a"]), {})})
        with self.assertRaises(CheckError):
            check_target(spec, None, fetcher)

    def test_script_and_style_ignored(self):
        html = (
            '<html><body><section class="board">hi<script>var t=Date.now();</script>'
            "<style>.x{}</style></section></body></html>"
        )
        spec = dict(PAGE_SPEC)
        first = check_target(spec, None, fake_fetcher({PAGE_URL: (html, {})}))
        self.assertEqual(first.snapshot, "hi")

    def test_headers_env_resolution(self):
        spec = dict(PAGE_SPEC, headers={"X-Test": "${TEST_TOKEN_XYZ}"})
        seen = {}

        def capturer(url, headers=None, **kwargs):
            seen.update(headers or {})
            return make_page(["a"]).encode(), {}

        os.environ["TEST_TOKEN_XYZ"] = "secret-value"
        try:
            check_target(spec, None, capturer)
        finally:
            del os.environ["TEST_TOKEN_XYZ"]
        self.assertEqual(seen["X-Test"], "secret-value")

        with self.assertRaises(CheckError):
            check_target(spec, None, lambda url, headers=None, **k: (b"", {}))


class TestConfig(unittest.TestCase):
    def _write(self, payload):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "targets.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_valid(self):
        path = self._write(
            {
                "targets": [
                    {"id": "a", "type": "html", "url": "https://example.com", "name": "A"},
                    {"id": "b", "url": "https://example.com/b", "enabled": False},
                ]
            }
        )
        targets = config.load_targets(path)
        self.assertEqual([t["id"] for t in targets], ["a", "b"])
        self.assertEqual(targets[1]["name"], "b")
        self.assertTrue(targets[0]["enabled"])
        self.assertFalse(targets[1]["enabled"])

    def test_errors(self):
        with self.assertRaises(config.ConfigError):
            config.load_targets(
                self._write(
                    {
                        "targets": [
                            {"id": "a", "url": "https://example.com"},
                            {"id": "a", "url": "https://example.com/2"},
                        ]
                    }
                )
            )
        with self.assertRaises(config.ConfigError):
            config.load_targets(self._write({"targets": [{"id": "a", "url": "ftp://example.com"}]}))
        with self.assertRaises(config.ConfigError):
            config.load_targets(self._write({"targets": [{"id": "a", "url": "https://example.com", "type": "rss"}]}))
        with self.assertRaises(config.ConfigError):
            config.load_targets(self._write({"targets": "nope"}))
        with self.assertRaises(config.ConfigError):
            config.load_targets(
                self._write(
                    {"targets": [{"id": "a", "url": "https://example.com", "ignore_patterns": ["(("]}]}
                )
            )

    def test_repo_targets_json_is_valid(self):
        repo = Path(__file__).resolve().parent.parent
        targets = config.load_targets(repo / "targets.json")
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0]["id"], "apisou-gongyi")
        self.assertEqual(targets[0]["selector"], "section.board")


class TestEngineAndState(unittest.TestCase):
    def test_run_lifecycle(self):
        state_data = {"version": 1, "targets": {}}
        now1 = datetime(2024, 1, 1, tzinfo=timezone.utc)
        result1 = engine.run(
            [PAGE_SPEC],
            state_data,
            fake_fetcher({PAGE_URL: (make_page(["a"]), {})}),
            now1,
            log=lambda m: None,
        )
        self.assertEqual(result1.targets[0].status, "new")
        self.assertEqual(result1.updates, [])
        self.assertIn("apisou-gongyi", state_data["targets"])
        self.assertIsNone(state_data["targets"]["apisou-gongyi"]["last_changed"])

        now2 = datetime(2024, 1, 2, 2, tzinfo=timezone.utc)
        result2 = engine.run(
            [PAGE_SPEC],
            state_data,
            fake_fetcher({PAGE_URL: (make_page(["a", "b"]), {})}),
            now2,
            log=lambda m: None,
        )
        self.assertEqual(result2.targets[0].status, "changed")
        self.assertEqual(len(result2.updates), 1)
        self.assertEqual(result2.updates[0]["title"], "【监控更新】API搜 · 公益站点 有变化")
        self.assertEqual(state_data["targets"]["apisou-gongyi"]["last_changed"], now2.isoformat())

        result3 = engine.run(
            [PAGE_SPEC],
            state_data,
            fake_fetcher({PAGE_URL: (make_page(["a", "b"]), {})}),
            now2,
            log=lambda m: None,
        )
        self.assertEqual(result3.targets[0].status, "ok")
        self.assertEqual(result3.updates, [])

    def test_error_keeps_previous_state(self):
        state_data = {
            "version": 1,
            "targets": {"apisou-gongyi": {"fingerprint": "f", "snapshot": "old", "last_changed": None}},
        }

        def broken(url, headers=None, **kwargs):
            raise OSError("boom")

        result = engine.run([PAGE_SPEC], state_data, broken, log=lambda m: None)
        self.assertEqual(result.targets[0].status, "error")
        self.assertIn("boom", result.targets[0].error)
        self.assertEqual(state_data["targets"]["apisou-gongyi"]["fingerprint"], "f")

    def test_disabled_skipped(self):
        spec = dict(PAGE_SPEC, enabled=False)
        result = engine.run([spec], {"version": 1, "targets": {}}, log=lambda m: None)
        self.assertEqual(result.targets, [])

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "state.json"
            self.assertEqual(state.load_state(path), {"version": 1, "targets": {}})
            state.save_state(path, {"version": 1, "targets": {"a": {"fingerprint": "x"}}})
            self.assertEqual(state.load_state(path)["targets"]["a"]["fingerprint"], "x")
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(ValueError):
                state.load_state(path)


class TestDingTalk(unittest.TestCase):
    UPDATE = {
        "id": "apisou-gongyi",
        "name": "API搜 · 公益站点",
        "title": "【监控更新】API搜 · 公益站点 有变化",
        "body": "### 【监控更新】API搜 · 公益站点 有变化\n\n新增条目",
        "url": PAGE_URL,
    }

    def test_payload_contains_keyword(self):
        payload = notify.build_payload(self.UPDATE)
        self.assertEqual(payload["msgtype"], "markdown")
        self.assertIn("监控更新", payload["markdown"]["title"])
        self.assertIn("监控更新", payload["markdown"]["text"])
        # 标题/正文缺关键词时会自动补上
        bare = notify.build_payload({"name": "X", "title": "有变化", "body": "正文"})
        self.assertIn("监控更新", bare["markdown"]["title"])
        self.assertIn("监控更新", bare["markdown"]["text"])

    def test_signed_url(self):
        webhook = "https://oapi.dingtalk.com/robot/send?access_token=abc"
        url = notify.signed_url(webhook, "SECxyz", timestamp_ms=1700000000000)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["access_token"], ["abc"])
        self.assertEqual(query["timestamp"], ["1700000000000"])
        expected_digest = hmac.new(
            b"SECxyz", b"1700000000000\nSECxyz", hashlib.sha256
        ).digest()
        expected_sign = base64.b64encode(expected_digest).decode()
        self.assertEqual(query["sign"], [expected_sign])

    def test_send_update_ok(self):
        captured = {}

        def fake_fetch(url, headers=None, **kwargs):
            captured["url"] = url
            captured["body"] = json.loads(kwargs["data"].decode("utf-8"))
            return json.dumps({"errcode": 0, "errmsg": "ok"}).encode(), {}

        notify.send_update(
            self.UPDATE,
            {"DINGTALK_WEBHOOK": "https://oapi.dingtalk.com/robot/send?access_token=abc"},
            fetcher=fake_fetch,
        )
        self.assertEqual(captured["url"], "https://oapi.dingtalk.com/robot/send?access_token=abc")
        self.assertEqual(captured["body"]["msgtype"], "markdown")
        self.assertIn("监控更新", captured["body"]["markdown"]["text"])

    def test_send_update_with_secret(self):
        captured = {}

        def fake_fetch(url, headers=None, **kwargs):
            captured["url"] = url
            return json.dumps({"errcode": 0, "errmsg": "ok"}).encode(), {}

        notify.send_update(
            self.UPDATE,
            {
                "DINGTALK_WEBHOOK": "https://oapi.dingtalk.com/robot/send?access_token=abc",
                "DINGTALK_SECRET": "SECxyz",
            },
            fetcher=fake_fetch,
        )
        query = parse_qs(urlparse(captured["url"]).query)
        self.assertIn("timestamp", query)
        self.assertIn("sign", query)

    def test_send_update_error(self):
        def fake_fetch(url, headers=None, **kwargs):
            return json.dumps({"errcode": 310000, "errmsg": "keywords not in content"}).encode(), {}

        with self.assertRaises(RuntimeError) as ctx:
            notify.send_update(
                self.UPDATE,
                {"DINGTALK_WEBHOOK": "https://oapi.dingtalk.com/robot/send?access_token=abc"},
                fetcher=fake_fetch,
            )
        self.assertIn("keywords not in content", str(ctx.exception))

    def test_missing_webhook(self):
        with self.assertRaises(RuntimeError):
            notify.send_update(self.UPDATE, {}, fetcher=lambda *a, **k: (b"{}", {}))
        self.assertFalse(notify.configured({}))
        self.assertTrue(notify.configured({"DINGTALK_WEBHOOK": "https://x"}))


if __name__ == "__main__":
    unittest.main()
