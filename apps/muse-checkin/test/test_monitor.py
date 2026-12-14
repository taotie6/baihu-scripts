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
from unittest.mock import patch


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
        self.assertIn(
            "[BHP_VAR] muse_message=NOTIFY_MUSE=1 MUSE_COOKIE 不能为空",
            output.getvalue(),
        )

    def test_should_notify_only_accepts_alert_marker(self) -> None:
        self.assertTrue(MODULE.should_notify("NOTIFY_MUSE=1 当前积分：101"))
        self.assertFalse(MODULE.should_notify("NOTIFY_MUSE=0 当前积分：100"))


class MonitorMainOutputTests(unittest.TestCase):
    def test_main_emits_marker_and_notification_variable(self) -> None:
        marker = "NOTIFY_MUSE=1 当前积分：101，超过 100"
        output = io.StringIO()
        with patch.dict(
            os.environ,
            {"MUSE_COOKIE": "__Host-muse_sid=test-cookie-value"},
            clear=True,
        ), patch.object(MODULE, "MuseClient", return_value=object()), \
                patch.object(MODULE, "check_credits", return_value=marker), \
                redirect_stdout(output):
            result = MODULE.main([])
        self.assertEqual(result, 0)
        self.assertIn(marker, output.getvalue())
        self.assertIn(f"[BHP_VAR] muse_message={marker}", output.getvalue())


if __name__ == "__main__":
    unittest.main()
