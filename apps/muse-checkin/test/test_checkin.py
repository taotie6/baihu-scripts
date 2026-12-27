from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "muse_checkin", ROOT / "apps/muse-checkin/main/checkin.py"
)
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


class CookieTests(unittest.TestCase):
    def test_normalize_full_cookie_header(self) -> None:
        self.assertEqual(
            MODULE.normalize_cookie("Cookie: foo=bar; __Host-muse_sid=secret-value"),
            "__Host-muse_sid=secret-value",
        )

    def test_normalize_named_cookie(self) -> None:
        self.assertEqual(
            MODULE.normalize_cookie("__Host-muse_sid=secret-value"),
            "__Host-muse_sid=secret-value",
        )

    def test_normalize_bare_value(self) -> None:
        self.assertEqual(
            MODULE.normalize_cookie("  secret-value  "),
            "__Host-muse_sid=secret-value",
        )

    def test_rejects_multiline_cookie(self) -> None:
        with self.assertRaisesRegex(ValueError, "换行符"):
            MODULE.normalize_cookie("secret\nInjected: value")


class CheckinTests(unittest.TestCase):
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

    def test_already_checked_does_not_post(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"checked": True}),
                FakeResponse(200, {"balance": 40, "streak": 2, "checked_days": 2}),
            ]
        )

        self.assertTrue(MODULE.run_checkin(client, logs.append))
        self.assertEqual([call["method"] for call in session.calls], ["GET", "GET", "GET"])
        self.assertIn("今日已签到", "\n".join(logs))

    def test_success_posts_once_and_reports_reward(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"checked": False}),
                FakeResponse(200, {"reward": 20}),
                FakeResponse(200, {"balance": 40, "streak": 2, "checked_days": 2}),
            ]
        )

        self.assertTrue(MODULE.run_checkin(client, logs.append))
        methods = [call["method"] for call in session.calls]
        self.assertEqual(methods, ["GET", "GET", "POST", "GET"])
        self.assertEqual(session.calls[2]["headers"]["Content-Type"], "application/json")
        self.assertIn("签到成功，获得积分：20", "\n".join(logs))

    def test_conflict_already_checked_is_success(self) -> None:
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(200, {"checked": False}),
                FakeResponse(409, {"error": "今天已经签到过了"}),
                FakeResponse(200, {"balance": 40, "streak": 2}),
            ]
        )

        self.assertTrue(MODULE.run_checkin(client, logs.append))
        self.assertIn("今日已签到（服务端返回已领取）", "\n".join(logs))

    def test_401_reports_expired_cookie(self) -> None:
        client, _session, logs = self.client([FakeResponse(401, {"error": "请先登录"})])

        self.assertFalse(MODULE.run_checkin(client, logs.append))
        self.assertIn("Cookie 无效或已过期", "\n".join(logs))

    def test_session_without_user_reports_expired_cookie(self) -> None:
        client, session, logs = self.client([FakeResponse(200, {})])

        self.assertFalse(MODULE.run_checkin(client, logs.append))
        self.assertEqual([call["method"] for call in session.calls], ["GET"])
        self.assertIn("Cookie 无效或已过期", "\n".join(logs))

    def test_5xx_is_retried(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(503, {"error": "temporary"}),
                FakeResponse(200, {"checked": True}),
                FakeResponse(200, {"balance": 40}),
            ]
        )

        self.assertTrue(MODULE.run_checkin(client, logs.append))
        self.assertEqual(
            [call["method"] for call in session.calls], ["GET", "GET", "GET", "GET"]
        )
        self.assertIn("HTTP 503", "\n".join(logs))

    def test_logs_never_include_cookie(self) -> None:
        secret = "test-cookie-value"
        client, _session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(500, {"error": f"server echoed {secret}"}),
                FakeResponse(500, {"error": f"server echoed {secret}"}),
                FakeResponse(500, {"error": f"server echoed {secret}"}),
            ]
        )

        self.assertFalse(MODULE.run_checkin(client, logs.append))
        output = "\n".join(logs)
        self.assertNotIn(secret, output)
        self.assertIn("[REDACTED]", output)


class CampaignTests(unittest.TestCase):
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

    def test_active_new_year_campaign_claims_and_reports_reward(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(
                    200,
                    {
                        "campaign": {
                            "id": "new-year-2027",
                            "title": "元旦限定奖励",
                            "state": "active",
                        }
                    },
                ),
                FakeResponse(200, {"reward": 888}),
                FakeResponse(200, {"balance": 888}),
            ]
        )

        self.assertTrue(MODULE.run_new_year_campaign(client, logs.append))
        self.assertEqual(
            [call["method"] for call in session.calls], ["GET", "GET", "POST", "GET"]
        )
        self.assertEqual(
            session.calls[2]["url"],
            "https://muse.hmgpro.shop/api/credits/campaigns/new-year-2027/claim",
        )
        self.assertIn("领取成功，获得积分：888", "\n".join(logs))

    def test_upcoming_campaign_does_not_post(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(
                    200,
                    {
                        "campaign": {
                            "id": "new-year-2027",
                            "title": "元旦限定奖励",
                            "state": "upcoming",
                        }
                    },
                ),
            ]
        )

        self.assertTrue(MODULE.run_new_year_campaign(client, logs.append))
        self.assertEqual([call["method"] for call in session.calls], ["GET", "GET"])
        self.assertIn("当前状态：upcoming，跳过", "\n".join(logs))

    def test_already_claimed_is_success_without_post(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(
                    200,
                    {
                        "campaign": {
                            "id": "new-year-2027",
                            "title": "元旦限定奖励",
                            "state": "claimed",
                        }
                    },
                ),
            ]
        )

        self.assertTrue(MODULE.run_new_year_campaign(client, logs.append))
        self.assertEqual([call["method"] for call in session.calls], ["GET", "GET"])
        self.assertIn("已领取，跳过", "\n".join(logs))

    def test_other_campaign_is_ignored(self) -> None:
        client, session, logs = self.client(
            [
                FakeResponse(200, {"user": {"id": 1}}),
                FakeResponse(
                    200,
                    {
                        "campaign": {
                            "id": "other",
                            "title": "其他活动",
                            "state": "active",
                        }
                    },
                ),
            ]
        )

        self.assertTrue(MODULE.run_new_year_campaign(client, logs.append))
        self.assertEqual([call["method"] for call in session.calls], ["GET", "GET"])
        self.assertIn("未发现元旦限定奖励，跳过", "\n".join(logs))


if __name__ == "__main__":
    unittest.main()
