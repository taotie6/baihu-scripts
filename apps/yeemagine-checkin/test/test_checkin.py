from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


APP_DIR = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("yeemagine_checkin", APP_DIR / "main" / "checkin.py")
assert SPEC is not None and SPEC.loader is not None
CHECKIN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = CHECKIN
SPEC.loader.exec_module(CHECKIN)


class FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, object]):
        self.status_code = status_code
        self._payload = payload
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, *responses: FakeResponse):
        self.responses = list(responses)
        self.headers = {}
        self.calls: list[dict[str, object]] = []

    def request(self, method, url, *, json, timeout):
        self.calls.append({"method": method, "url": url, "json": json, "timeout": timeout})
        return self.responses.pop(0)


class YeeMagineCheckinTests(unittest.TestCase):
    def test_checkin_then_reports_balance(self) -> None:
        session = FakeSession(
            FakeResponse(200, {"checkedInToday": False, "rewardCredit": 10, "balance": 20}),
            FakeResponse(
                200,
                {"checkedInToday": True, "rewardCredit": 10, "balance": 30, "message": "签到成功"},
            ),
        )
        with patch.dict(os.environ, {"YEEMAGINE_BASE_URL": "https://demo.yeelo.fun"}):
            ok, summary = CHECKIN.checkin_account(
                CHECKIN.Account("测试账号", "secret-token"),
                session_factory=lambda _token: session,
            )

        self.assertTrue(ok)
        self.assertIn("+10 Credit", summary)
        self.assertIn("余额 30.00 Credit", summary)
        self.assertEqual(session.calls[0]["method"], "GET")
        self.assertEqual(session.calls[1]["method"], "POST")
        self.assertEqual(session.calls[1]["json"], {"mode": "fixed"})

    def test_already_checked_in_does_not_post(self) -> None:
        session = FakeSession(FakeResponse(200, {"checkedInToday": True, "balance": 42}))
        ok, summary = CHECKIN.checkin_account(
            CHECKIN.Account("测试账号", "secret-token"),
            session_factory=lambda _token: session,
        )

        self.assertTrue(ok)
        self.assertIn("今日已签到", summary)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(session.calls[0]["method"], "GET")

    def test_load_single_raw_token(self) -> None:
        with patch.dict(os.environ, {"YEEMAGINE_TOKENS": "raw-token"}):
            accounts = CHECKIN.load_accounts()
        self.assertEqual([(account.label, account.token) for account in accounts], [("账号1", "raw-token")])

    def test_load_json_accounts_and_deduplicate(self) -> None:
        raw = '[{"label":"A","token":"same"},{"label":"B","token":"same"},{"token":"other"}]'
        with patch.dict(os.environ, {"YEEMAGINE_TOKENS": raw}):
            accounts = CHECKIN.load_accounts()
        self.assertEqual([account.label for account in accounts], ["A", "账号3"])


if __name__ == "__main__":
    unittest.main()
