from __future__ import annotations

import importlib.util
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[3]
MAIN_DIR = ROOT / "apps/muse-checkin/main"
if str(MAIN_DIR) not in sys.path:
    sys.path.insert(0, str(MAIN_DIR))

SPEC = importlib.util.spec_from_file_location("muse_monitor", MAIN_DIR / "monitor.py")
assert SPEC is not None and SPEC.loader is not None
MODULE: ModuleType = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, status: int, payload: Any) -> None:
        self.status_code = status
        self.payload = payload
        self.ok = 200 <= status < 400

    def json(self) -> Any:
        return self.payload


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = responses
        self.headers: dict[str, str] = {}
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"unexpected request: {method} {url}")
        return self.responses.pop(0)


class MonitorTests(unittest.TestCase):
    def client(self, responses: list[FakeResponse]) -> tuple[Any, FakeSession, list[str]]:
        session = FakeSession(responses)
        logs: list[str] = []
        client = MODULE.MuseClient(
            "__Host-muse_sid=test-cookie-value",
            session=session,
            log_fn=logs.append,
            sleep_fn=lambda _seconds: None,
        )
        return client, session, logs

    def test_credit_over_threshold_notifies(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"balance": 101}),
            ]
        )

        marker = MODULE.check_credits(client, logs.append)

        self.assertEqual(marker, "NOTIFY_MUSE=1 当前积分：101，超过 100")
        self.assertEqual([call["method"] for call in session.calls], ["GET", "GET"])
        self.assertIn("Token/Cookie 有效", "\n".join(logs))

    def test_credit_equal_to_threshold_does_not_notify(self) -> None:
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"balance": 100}),
            ]
        )

        self.assertEqual(
            MODULE.check_credits(client, logs.append),
            "NOTIFY_MUSE=0 当前积分：100，未超过 100",
        )

    def test_decimal_credit_over_threshold_notifies(self) -> None:
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"balance": 100.5}),
            ]
        )

        self.assertEqual(
            MODULE.check_credits(client, logs.append),
            "NOTIFY_MUSE=1 当前积分：100.5，超过 100",
        )

    def test_expired_cookie_notifies(self) -> None:
        client, _session, logs = self.client([FakeResponse(401, {"error": "请先登录"})])

        marker = MODULE.check_credits(client, logs.append)

        self.assertEqual(
            marker, "NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE"
        )
        self.assertIn("Token/Cookie 无效或已过期", "\n".join(logs))

    def test_session_without_user_reports_expired_cookie(self) -> None:
        client, session, logs = self.client([FakeResponse(200, {})])

        marker = MODULE.check_credits(client, logs.append)

        self.assertEqual(
            marker, "NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE"
        )
        self.assertEqual([call["method"] for call in session.calls], ["GET"])
        self.assertIn("Token/Cookie 无效或已过期", "\n".join(logs))

    def test_overview_auth_error_notifies(self) -> None:
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(403, {"error": "forbidden"}),
            ]
        )

        self.assertEqual(
            MODULE.check_credits(client, logs.append),
            "NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE",
        )

    def test_invalid_overview_format_notifies(self) -> None:
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"balance": None}),
            ]
        )

        self.assertEqual(
            MODULE.check_credits(client, logs.append),
            "NOTIFY_MUSE=1 积分读取失败：积分概览中未找到有效的 balance 字段",
        )

    def test_failure_marker_redacts_cookie(self) -> None:
        secret = "test-cookie-value"
        client, _session, logs = self.client(
            [FakeResponse(400, {"error": f"server echoed {secret}"})]
        )

        marker = MODULE.check_credits(client, logs.append)

        self.assertEqual(marker, "NOTIFY_MUSE=1 Token 检测失败：server echoed [REDACTED]")
        self.assertNotIn(secret, "\n".join(logs))

    def test_missing_cookie_outputs_marker_and_exits_successfully(self) -> None:
        output = io.StringIO()
        with patch.dict(os.environ, {"MUSE_COOKIE": ""}, clear=False):
            with redirect_stdout(output):
                result = MODULE.main([])

        self.assertEqual(result, 0)
        self.assertIn("NOTIFY_MUSE=1 MUSE_COOKIE 不能为空", output.getvalue())

    def test_missing_cookie_pushes_when_direct_notify_is_configured(self) -> None:
        output = io.StringIO()
        push = MagicMock(return_value=True)
        env = {
            "MUSE_COOKIE": "",
            "BHPKG_NOTIFY_TOKEN": "test-token",
            "BHPKG_NOTIFY_CHANNEL": "channel-1",
        }
        with patch.dict(os.environ, env, clear=True), \
                patch.object(MODULE, "push_baihu", push), \
                redirect_stdout(output):
            result = MODULE.main([])
        self.assertEqual(result, 0)
        self.assertIn("白虎直推：已发送", output.getvalue())
        push.assert_called_once()

    def test_should_notify_only_accepts_alert_marker(self) -> None:
        self.assertTrue(MODULE.should_notify("NOTIFY_MUSE=1 当前积分：101"))
        self.assertFalse(MODULE.should_notify("NOTIFY_MUSE=0 当前积分：100"))


class BaihuPushConfigTests(unittest.TestCase):
    def test_not_configured_returns_none(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(MODULE.BaihuPushConfig.from_env())

    def test_partial_configuration_is_rejected(self) -> None:
        with patch.dict(
            os.environ, {"BHPKG_NOTIFY_TOKEN": "test-token"}, clear=True
        ):
            with self.assertRaisesRegex(ValueError, "同时配置"):
                MODULE.BaihuPushConfig.from_env()

    def test_joined_credentials_are_rejected(self) -> None:
        values = {
            "BHPKG_NOTIFY_TOKEN": "old&new-token",
            "BHPKG_NOTIFY_CHANNEL": "channel-1",
        }
        with patch.dict(os.environ, values, clear=True):
            with self.assertRaisesRegex(ValueError, "删除重复项"):
                MODULE.BaihuPushConfig.from_env()

    def test_default_url_and_custom_url(self) -> None:
        values = {
            "BHPKG_NOTIFY_TOKEN": "test-token",
            "BHPKG_NOTIFY_CHANNEL": "channel-1",
        }
        with patch.dict(os.environ, values, clear=True):
            config = MODULE.BaihuPushConfig.from_env()
        assert config is not None
        self.assertEqual(config.url, MODULE.DEFAULT_BAIHU_NOTIFY_URL)

        values["BHPKG_NOTIFY_URL"] = "http://baihu/api?foo=1&bar=2"
        with patch.dict(os.environ, values, clear=True):
            config = MODULE.BaihuPushConfig.from_env()
        assert config is not None
        self.assertEqual(config.url, "http://baihu/api?foo=1&bar=2")


class PushBaihuTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = MODULE.BaihuPushConfig(
            "test-token", "channel-1", "http://baihu/api"
        )

    def test_sends_markdown_payload_with_token_header(self) -> None:
        response = MagicMock()
        response.json.return_value = {"code": 200}
        with patch.object(MODULE.requests, "post", return_value=response) as post:
            self.assertTrue(MODULE.push_baihu(self.config, "标题", "内容"))

        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"], {"notify-token": "test-token"})
        self.assertEqual(
            kwargs["json"],
            {
                "channel_id": "channel-1",
                "title": "标题",
                "content": "内容",
                "options": {"format": "markdown"},
            },
        )

    def test_failure_is_reported_without_leaking_token(self) -> None:
        logs: list[str] = []
        with patch.object(
            MODULE.requests,
            "post",
            side_effect=RuntimeError("request failed with test-token"),
        ):
            self.assertFalse(
                MODULE.push_baihu(
                    self.config, "标题", "内容", log_fn=logs.append
                )
            )
        self.assertIn("白虎直推失败", "\n".join(logs))
        self.assertNotIn("test-token", "\n".join(logs))

    def test_non_success_api_code_returns_false(self) -> None:
        response = MagicMock()
        response.json.return_value = {"code": 401, "msg": "通知 Token 无效"}
        with patch.object(MODULE.requests, "post", return_value=response):
            self.assertFalse(MODULE.push_baihu(self.config, "标题", "内容"))

    def test_channel_delivery_failure_returns_false(self) -> None:
        response = MagicMock()
        response.json.return_value = {
            "code": 200,
            "data": {"success": False, "error": "渠道已禁用"},
        }
        with patch.object(MODULE.requests, "post", return_value=response):
            self.assertFalse(MODULE.push_baihu(self.config, "标题", "内容"))


class MonitorMainTests(unittest.TestCase):
    def run_main(
        self,
        marker: str,
        env: dict[str, str],
        *,
        push_result: bool = True,
    ) -> tuple[int, str, MagicMock]:
        output = io.StringIO()
        push = MagicMock(return_value=push_result)
        base_env = {"MUSE_COOKIE": "__Host-muse_sid=test-cookie-value"}
        base_env.update(env)
        with patch.dict(os.environ, base_env, clear=True), \
                patch.object(MODULE, "MuseClient", return_value=object()), \
                patch.object(MODULE, "check_credits", return_value=marker), \
                patch.object(MODULE, "push_baihu", push), \
                redirect_stdout(output):
            result = MODULE.main([])
        return result, output.getvalue(), push

    def test_credit_below_threshold_does_not_push(self) -> None:
        marker = "NOTIFY_MUSE=0 当前积分：80，未超过 100"
        result, _output, push = self.run_main(
            marker,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
        )
        self.assertEqual(result, 0)
        push.assert_not_called()

    def test_credit_over_threshold_pushes_once(self) -> None:
        marker = "NOTIFY_MUSE=1 当前积分：101，超过 100"
        result, output, push = self.run_main(
            marker,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
        )
        self.assertEqual(result, 0)
        self.assertIn("白虎直推：已发送", output)
        push.assert_called_once()

    def test_invalid_cookie_pushes_once(self) -> None:
        marker = "NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE"
        result, _output, push = self.run_main(
            marker,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
        )
        self.assertEqual(result, 0)
        push.assert_called_once()

    def test_alert_without_push_config_keeps_filter_fallback(self) -> None:
        marker = "NOTIFY_MUSE=1 当前积分：101，超过 100"
        result, output, push = self.run_main(marker, {})
        self.assertEqual(result, 0)
        self.assertIn("未配置白虎直推", output)
        push.assert_not_called()

    def test_alert_with_push_failure_exits_non_zero(self) -> None:
        marker = "NOTIFY_MUSE=1 当前积分：101，超过 100"
        result, _output, push = self.run_main(
            marker,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            push_result=False,
        )
        self.assertEqual(result, 1)
        push.assert_called_once()

    def test_test_notify_does_not_require_muse_cookie(self) -> None:
        output = io.StringIO()
        push = MagicMock(return_value=True)
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ), patch.object(MODULE, "push_baihu", push), redirect_stdout(output):
            result = MODULE.main(["--test-notify"])
        self.assertEqual(result, 0)
        self.assertIn("白虎直推测试：已发送", output.getvalue())
        push.assert_called_once()


if __name__ == "__main__":
    unittest.main()
