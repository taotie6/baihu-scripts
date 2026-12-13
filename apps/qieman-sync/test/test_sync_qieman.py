#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "main" / "sync_qieman.py"
SPEC = importlib.util.spec_from_file_location("qieman_sync", MODULE_PATH)
assert SPEC and SPEC.loader
QIEMAN = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = QIEMAN
SPEC.loader.exec_module(QIEMAN)


class ParsePlansTest(unittest.TestCase):
    def test_defaults_and_multiple_plans(self) -> None:
        self.assertEqual(
            QIEMAN.parse_plans(""),
            {
                "LONG_WIN": "长赢指数150计划",
                "LONG_WIN_S": "长赢指数S计划",
            },
        )
        self.assertEqual(
            QIEMAN.parse_plans("LONG_WIN:计划 A, LONG_WIN_S:计划 B"),
            {"LONG_WIN": "计划 A", "LONG_WIN_S": "计划 B"},
        )

    def test_rejects_missing_name(self) -> None:
        with self.assertRaisesRegex(ValueError, "缺少计划名称"):
            QIEMAN.parse_plans("LONG_WIN:")


def make_token(expires_at: float) -> str:
    payload = QIEMAN.base64.urlsafe_b64encode(
        QIEMAN.json.dumps({"exp": expires_at}).encode("utf-8")
    ).decode("ascii").rstrip("=")
    return f"header.{payload}.signature"


class QiemanClientAuthTest(unittest.TestCase):
    def test_bearer_token_is_used_only_for_allowed_get_requests(self) -> None:
        token = make_token(QIEMAN.time.time() + 3600)
        session = unittest.mock.MagicMock()
        session.get.return_value.json.return_value = {"composition": []}
        client = QIEMAN.QiemanClient(session=session, access_token=token)

        client.get_plan_composition("LONG_WIN")

        headers = session.get.call_args.kwargs["headers"]
        self.assertEqual(headers["Authorization"], f"Bearer {token}")
        with self.assertRaisesRegex(RuntimeError, "只读客户端拒绝"):
            client._get(
                "/pmdj/v2/ca/orders",
                params={},
                referer=QIEMAN.QIEMAN_BASE_URL,
            )
        self.assertEqual(session.get.call_count, 1)

    def test_http_error_does_not_leak_capital_account_id(self) -> None:
        session = unittest.mock.MagicMock()
        response = session.get.return_value
        response.status_code = 401
        response.raise_for_status.side_effect = QIEMAN.requests.HTTPError(
            "https://qieman.com/pmdj/v2/long-win/ca/dividend-methods"
            "?capitalAccountId=sensitive-account-id"
        )
        client = QIEMAN.QiemanClient(session=session, access_token="")

        with self.assertRaises(RuntimeError) as context:
            client._get(
                "/pmdj/v2/long-win/ca/dividend-methods",
                params={"capitalAccountId": "sensitive-account-id"},
                referer=QIEMAN.QIEMAN_BASE_URL,
            )

        message = str(context.exception)
        self.assertIn("HTTP 401", message)
        self.assertNotIn("sensitive-account-id", message)

    def test_public_client_does_not_send_authorization(self) -> None:
        session = unittest.mock.MagicMock()
        session.get.return_value.json.return_value = {"composition": []}
        client = QIEMAN.QiemanClient(session=session, access_token="")

        client.get_plan_composition("LONG_WIN")

        headers = session.get.call_args.kwargs["headers"]
        self.assertNotIn("Authorization", headers)

    def test_expired_token_is_rejected_without_leaking_it(self) -> None:
        token = make_token(QIEMAN.time.time() - 1)
        with self.assertRaises(ValueError) as context:
            QIEMAN.QiemanClient(access_token=token)
        self.assertIn("已过期", str(context.exception))
        self.assertNotIn(token, str(context.exception))

    def test_capital_account_id_uses_user_property_endpoint(self) -> None:
        client = QIEMAN.QiemanClient(
            access_token=make_token(QIEMAN.time.time() + 3600)
        )
        properties = [
            {
                "faceCode": "LONG_WIN",
                "prodCode": "LONG_WIN",
                "capitalAccountId": "12345",
                "userPropertyId": "property-id",
            }
        ]
        with patch.object(client, "_get", return_value=properties) as get:
            self.assertEqual(client.get_capital_account_id("LONG_WIN"), "12345")
        get.assert_called_once_with(
            "/pmdj/v2/user-property/list",
            params={"faceCode": "LONG_WIN"},
            referer=f"{QIEMAN.QIEMAN_BASE_URL}/longwin/asset",
        )

    def test_dividend_methods_use_current_values_and_cache_account_lookup(self) -> None:
        client = QIEMAN.QiemanClient(
            access_token=make_token(QIEMAN.time.time() + 3600)
        )
        user_properties = [
            {
                "faceCode": "LONG_WIN",
                "prodCode": "LONG_WIN",
                "capitalAccountId": 12345,
                "userPropertyId": "user-property-id",
            }
        ]
        dividend_methods = [
            {
                "fund": {"fundCode": "000001"},
                "dividendMethod": 0,
                "modifyingDividendMethod": 1,
                "isModifying": True,
                "planDividendMethod": 1,
            },
            {
                "fund": {"fundCode": "000002"},
                "dividendMethod": "1",
                "planDividendMethod": 0,
            },
            {
                "fund": {"fundCode": "000003"},
                "dividendMethod": "unexpected",
            },
        ]

        def fake_get(path: str, **kwargs: object) -> object:
            if path == "/pmdj/v2/user-property/list":
                self.assertEqual(kwargs["params"], {"faceCode": "LONG_WIN"})
                return user_properties
            if path == "/pmdj/v2/long-win/ca/dividend-methods":
                self.assertEqual(kwargs["params"], {"capitalAccountId": "12345"})
                return dividend_methods
            self.fail(f"unexpected path: {path}")

        with patch.object(client, "_get", side_effect=fake_get) as get:
            expected = {"000001": "红利再投", "000002": "现金分红"}
            self.assertEqual(client.get_plan_dividend_methods("LONG_WIN"), expected)
            self.assertEqual(client.get_plan_dividend_methods("LONG_WIN"), expected)

        paths = [call.args[0] for call in get.call_args_list]
        self.assertEqual(paths.count("/pmdj/v2/user-property/list"), 1)
        self.assertEqual(paths.count("/pmdj/v2/long-win/ca/dividend-methods"), 2)


class OrganisePlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.composition = {
            "investedUnit": 10,
            "composition": [
                {
                    "className": "A股",
                    "percent": 0.6,
                    "compList": [
                        {
                            "fund": {"fundCode": "000001", "fundName": "基金一"},
                            "percent": 0.4,
                            "planUnit": 4,
                            "nav": 1.2,
                            "navDate": 1760000000000,
                            "unitValue": 1.0,
                        },
                        {
                            "fund": {"fundCode": "000002", "fundName": "已清仓"},
                            "percent": 0,
                            "planUnit": 0,
                            "nav": 2,
                            "navDate": 1760000000000,
                            "unitValue": None,
                        },
                    ],
                }
            ],
        }
        self.history = [
            {
                "adjustmentId": 9,
                "fund": {"fundCode": "000001", "fundName": "基金一"},
                "orderCode": "022",
                "variety": "基金一",
                "nav": 1.2,
                "navDate": 1760000000000,
                "tradeUnit": 1,
                "adjustTxnDate": 1760000000000,
            },
            {
                "adjustmentId": 8,
                "fund": {"fundCode": "000002", "fundName": "已清仓"},
                "orderCode": "024",
                "variety": "已清仓",
                "nav": 2,
                "navDate": 1750000000000,
                "tradeUnit": -1,
                "adjustTxnDate": 1750000000000,
            },
        ]

    def test_organises_active_holdings_and_limits_adjustments(self) -> None:
        report = QIEMAN.organise_plan(
            "LONG_WIN",
            "测试计划",
            self.composition,
            self.history,
            history_limit=1,
        )
        self.assertEqual(report["active_fund_count"], 1)
        self.assertEqual(len(report["all_funds"]), 2)
        self.assertEqual([item["adjustment_id"] for item in report["recent_adjustments"]], [9])
        self.assertIn("A股 60.00%", QIEMAN.render_plan(report))
        self.assertIn("买入基金一 1份@1.2", QIEMAN.render_plan(report))

    def test_organises_current_dividend_methods(self) -> None:
        report = QIEMAN.organise_plan(
            "LONG_WIN",
            "测试计划",
            self.composition,
            self.history,
            {"000001": "红利再投"},
            history_limit=1,
        )
        self.assertEqual(report["all_funds"][0]["dividend_type"], "红利再投")
        self.assertIsNone(report["all_funds"][1]["dividend_type"])

    def test_notification_includes_failures(self) -> None:
        report = QIEMAN.organise_plan(
            "LONG_WIN", "测试计划", self.composition, self.history, history_limit=1
        )
        content = QIEMAN.render_task_summary(
            [report], "未配置，已跳过", ["计划 B：请求失败"]
        )
        self.assertIn("飞书：未配置，已跳过", content)
        self.assertIn("异常：计划 B：请求失败", content)


class FeishuConfigTest(unittest.TestCase):
    def test_all_feishu_configuration_is_optional(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(QIEMAN.FeishuConfig.from_env())

    def test_partial_feishu_configuration_is_rejected(self) -> None:
        with patch.dict(os.environ, {"FEISHU_APP_ID": "app"}, clear=True):
            with self.assertRaisesRegex(ValueError, "启用时还需配置"):
                QIEMAN.FeishuConfig.from_env()

    def test_complete_feishu_configuration_is_loaded(self) -> None:
        values = {
            "FEISHU_APP_ID": "app",
            "FEISHU_APP_SECRET": "secret",
            "FEISHU_TABLE_TOKEN": "token",
        }
        with patch.dict(os.environ, values, clear=True):
            config = QIEMAN.FeishuConfig.from_env()
        assert config
        self.assertEqual(config.app_token, "token")
        self.assertEqual(config.token_type, "bitable")

    def test_baihu_joined_secrets_are_rejected(self) -> None:
        with patch.dict(
            os.environ,
            {
                "FEISHU_APP_ID": "old-app&new-app",
                "FEISHU_APP_SECRET": "secret",
                "FEISHU_TABLE_TOKEN": "token",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "删除重复项"):
                QIEMAN.FeishuConfig.from_env()


class BaihuPushConfigTest(unittest.TestCase):
    def test_unconfigured_returns_none(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(QIEMAN.BaihuPushConfig.from_env())

    def test_requires_token_and_channel_together(self) -> None:
        with patch.dict(
            os.environ, {"BHPKG_NOTIFY_TOKEN": "test-token"}, clear=True
        ):
            with self.assertRaisesRegex(ValueError, "同时配置"):
                QIEMAN.BaihuPushConfig.from_env()

    def test_uses_default_notify_url(self) -> None:
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ):
            config = QIEMAN.BaihuPushConfig.from_env()
        assert config
        self.assertEqual(config.url, QIEMAN.DEFAULT_BAIHU_NOTIFY_URL)

    def test_joined_notify_token_is_rejected(self) -> None:
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "old-token&new-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ):
            with self.assertRaisesRegex(ValueError, "删除重复项"):
                QIEMAN.BaihuPushConfig.from_env()


class BaihuPushTest(unittest.TestCase):
    def setUp(self) -> None:
        self.config = QIEMAN.BaihuPushConfig(
            "test-token", "channel-1", "http://baihu/api/v1/notify/send"
        )

    def test_success_posts_expected_payload(self) -> None:
        response = unittest.mock.MagicMock()
        response.json.return_value = {"code": 200, "data": {"success": True}}
        with patch.object(QIEMAN.requests, "post", return_value=response) as post:
            self.assertTrue(QIEMAN.push_baihu(self.config, "标题", "内容"))

        payload = post.call_args.kwargs["json"]
        self.assertEqual(post.call_args.kwargs["headers"], {"notify-token": "test-token"})
        self.assertEqual(payload["channel_id"], "channel-1")
        self.assertEqual(payload["title"], "标题")
        self.assertEqual(payload["content"], "内容")
        self.assertEqual(payload["options"], {"format": "markdown"})

    def test_channel_delivery_failure_returns_false(self) -> None:
        response = unittest.mock.MagicMock()
        response.json.return_value = {
            "code": 200,
            "data": {"success": False, "error": "渠道已禁用"},
        }
        with patch.object(QIEMAN.requests, "post", return_value=response):
            self.assertFalse(QIEMAN.push_baihu(self.config, "标题", "内容"))

    def test_failure_is_reported_without_leaking_token(self) -> None:
        logs: list[str] = []
        with patch.object(
            QIEMAN.requests,
            "post",
            side_effect=RuntimeError("request failed with test-token"),
        ):
            self.assertFalse(
                QIEMAN.push_baihu(
                    self.config, "标题", "内容", log_fn=logs.append
                )
            )
        self.assertIn("白虎直推失败", "\n".join(logs))
        self.assertNotIn("test-token", "\n".join(logs))


class TokenExpiryDirectNotifyTest(unittest.TestCase):
    def test_normal_marker_does_not_push(self) -> None:
        with patch.object(QIEMAN, "push_baihu") as push:
            result = QIEMAN.notify_token_expiry(
                "NOTIFY_TOKEN_EXPIRY=0 且慢访问令牌剩余 10 天"
            )
        self.assertEqual(result, 0)
        push.assert_not_called()

    def test_expiry_marker_pushes_once(self) -> None:
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ), patch.object(QIEMAN, "push_baihu", return_value=True) as push:
            result = QIEMAN.notify_token_expiry(
                "NOTIFY_TOKEN_EXPIRY=1 且慢访问令牌将在 7 天后到期",
                log_fn=lambda _message: None,
            )
        self.assertEqual(result, 0)
        push.assert_called_once()

    def test_expiry_without_push_config_keeps_filter_fallback(self) -> None:
        logs: list[str] = []
        with patch.dict(os.environ, {}, clear=True), patch.object(
            QIEMAN, "push_baihu"
        ) as push:
            result = QIEMAN.notify_token_expiry(
                "NOTIFY_TOKEN_EXPIRY=1 且慢访问令牌今天到期，请立即更新",
                log_fn=logs.append,
            )
        self.assertEqual(result, 0)
        self.assertIn("未配置白虎直推", "\n".join(logs))
        push.assert_not_called()

    def test_push_failure_returns_non_zero(self) -> None:
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ), patch.object(QIEMAN, "push_baihu", return_value=False):
            result = QIEMAN.notify_token_expiry(
                "NOTIFY_TOKEN_EXPIRY=1 QIEMAN_ACCESS_TOKEN 格式异常",
                log_fn=lambda _message: None,
            )
        self.assertEqual(result, 1)

    def test_test_notify_does_not_require_qieman_token(self) -> None:
        logs: list[str] = []
        with patch.dict(
            os.environ,
            {
                "BHPKG_NOTIFY_TOKEN": "test-token",
                "BHPKG_NOTIFY_CHANNEL": "channel-1",
            },
            clear=True,
        ), patch.object(QIEMAN, "push_baihu", return_value=True) as push:
            result = QIEMAN.send_test_notification(log_fn=logs.append)
        self.assertEqual(result, 0)
        self.assertIn("白虎直推测试：已发送", "\n".join(logs))
        push.assert_called_once()


class FeishuClientErrorTest(unittest.TestCase):
    def test_invalid_app_secret_error_explains_wiki_token_is_not_involved(self) -> None:
        config = QIEMAN.FeishuConfig("app", "bad-secret", "wikcn-token", "bitable")
        client = QIEMAN.FeishuBitableClient(config)
        with patch.object(QIEMAN.requests, "post") as post:
            post.return_value.json.return_value = {
                "code": 10003,
                "msg": "app secret invalid",
            }
            with self.assertRaisesRegex(RuntimeError, "同一个飞书自建应用") as context:
                client._tenant_token()
        self.assertIn("FEISHU_TABLE_TOKEN 无关", str(context.exception))

    def test_invalid_app_secret_is_redacted_from_error(self) -> None:
        secret = "sensitive-secret"
        config = QIEMAN.FeishuConfig("app", secret, "base-token", "bitable")
        client = QIEMAN.FeishuBitableClient(config)
        response = unittest.mock.MagicMock()
        response.json.return_value = {
            "code": 10003,
            "msg": f"invalid {secret}",
        }
        with patch.object(QIEMAN.requests, "post", return_value=response):
            with self.assertRaises(RuntimeError) as context:
                client._tenant_token()
        message = str(context.exception)
        self.assertNotIn(secret, message)


class TokenExpiryReminderTest(unittest.TestCase):
    def test_notifies_exactly_seven_and_three_days_before_expiry(self) -> None:
        timezone = QIEMAN.ZoneInfo("Asia/Shanghai")
        now = QIEMAN.datetime(2026, 11, 26, 9, 0, tzinfo=timezone)
        for days in (7, 3):
            expires_at = (
                QIEMAN.datetime(2026, 12, 3, 12, 0, tzinfo=timezone)
                if days == 7
                else QIEMAN.datetime(2026, 11, 29, 12, 0, tzinfo=timezone)
            )
            line = QIEMAN.token_expiry_notification(
                make_token(expires_at.timestamp()), now=now
            )
            self.assertTrue(line.startswith("NOTIFY_TOKEN_EXPIRY=1"))
            self.assertIn(f"{days} 天后到期", line)

    def test_does_not_notify_on_other_days(self) -> None:
        timezone = QIEMAN.ZoneInfo("Asia/Shanghai")
        now = QIEMAN.datetime(2026, 11, 26, 9, 0, tzinfo=timezone)
        expires_at = QIEMAN.datetime(2026, 12, 6, 12, 0, tzinfo=timezone)
        line = QIEMAN.token_expiry_notification(
            make_token(expires_at.timestamp()), now=now
        )
        self.assertTrue(line.startswith("NOTIFY_TOKEN_EXPIRY=0"))
        self.assertIn("10 天", line)

    def test_expired_or_missing_tokens_have_explicit_markers(self) -> None:
        timezone = QIEMAN.ZoneInfo("Asia/Shanghai")
        now = QIEMAN.datetime(2026, 11, 26, 9, 0, tzinfo=timezone)
        expired = QIEMAN.datetime(2026, 11, 25, 12, 0, tzinfo=timezone)
        line = QIEMAN.token_expiry_notification(
            make_token(expired.timestamp()), now=now
        )
        self.assertTrue(line.startswith("NOTIFY_TOKEN_EXPIRY=1"))
        self.assertIn("已过期", line)
        self.assertEqual(
            QIEMAN.token_expiry_notification(""),
            "NOTIFY_TOKEN_EXPIRY=0 未配置 QIEMAN_ACCESS_TOKEN",
        )


class MainExitStatusTest(unittest.TestCase):
    def test_returns_nonzero_when_qieman_fetch_fails(self) -> None:
        args = SimpleNamespace(
            plans="LONG_WIN:测试计划",
            history_limit=3,
            no_feishu=True,
            no_notify=False,
            json=False,
        )
        with patch.object(QIEMAN, "parse_args", return_value=args), patch.object(
            QIEMAN.QiemanClient,
            "get_plan_composition",
            side_effect=RuntimeError("上游失败"),
        ):
            self.assertEqual(QIEMAN.main(), 1)


class FeishuSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        config = QIEMAN.FeishuConfig("app", "secret", "base-token", "bitable")
        self.client = QIEMAN.FeishuBitableClient(config)

    def test_ensure_fields_creates_missing_and_never_touches_existing(self) -> None:
        expected = [
            {"name": "基金代码", "type": 1, "desc": "新说明"},
            {"name": "基金名称", "type": 1, "desc": "名称说明"},
        ]
        existing = {
            "基金代码": {
                "field_id": "fld-code",
                "field_name": "基金代码",
                "type": 2,
                "description": {"text": "旧说明"},
            }
        }
        with patch.object(self.client, "list_fields", return_value=existing), patch.object(
            self.client, "request"
        ) as request:
            added = self.client.ensure_fields("tbl-holding", expected)

        self.assertEqual(added, 1)
        request.assert_called_once()
        call = request.call_args
        self.assertEqual(call.args[0], "POST")
        self.assertIn("/tables/tbl-holding/fields", call.args[1])
        self.assertNotIn("fld-code", call.args[1])
        payload = call.kwargs["data"]
        self.assertEqual(payload["field_name"], "基金名称")
        self.assertEqual(payload["description"]["text"], "名称说明")

    def test_create_table_carries_all_initial_fields(self) -> None:
        fields = [
            {"name": "基金代码", "type": 1, "desc": "唯一键"},
            {
                "name": "目标占比",
                "type": 2,
                "desc": "权重",
                "ui_type": "Progress",
                "property": {"formatter": "%"},
            },
        ]
        with patch.object(
            self.client, "request", return_value={"data": {"table_id": "tbl-new"}}
        ) as request:
            self.assertEqual(self.client.create_table("新表", fields), "tbl-new")

        table = request.call_args.kwargs["data"]["table"]
        self.assertEqual(table["name"], "新表")
        self.assertEqual(
            [field["field_name"] for field in table["fields"]], ["基金代码", "目标占比"]
        )
        self.assertEqual(table["fields"][0]["description"]["text"], "唯一键")
        self.assertEqual(table["fields"][1]["ui_type"], "Progress")
        self.assertEqual(table["fields"][1]["property"], {"formatter": "%"})

    def test_sync_report_counts_holdings_and_skips_existing_history(self) -> None:
        report = {
            "code": "LONG_WIN",
            "name": "测试计划",
            "all_funds": [
                {
                    "fund_code": "000001",
                    "fund_name": "基金一",
                    "class_name": "A股",
                    "target_percent": 0.4,
                    "plan_unit": 4,
                    "nav": 1.2,
                    "nav_date": 1760000000000,
                    "unit_value": 1,
                    "dividend_type": "红利再投",
                },
                {
                    "fund_code": "000002",
                    "fund_name": "基金二",
                    "class_name": "债券",
                    "target_percent": 0.2,
                    "plan_unit": 2,
                    "nav": 2,
                    "nav_date": 1760000000000,
                    "unit_value": None,
                    "dividend_type": "现金分红",
                },
            ],
            "history": [
                {
                    "adjustment_id": 9,
                    "fund_code": "000001",
                    "fund_name": "基金一",
                    "order_code": "022",
                    "variety": "基金一",
                    "nav": 1.2,
                    "nav_date": 1760000000000,
                    "trade_unit": 1,
                    "adjust_txn_date": 1760000000000,
                },
                {
                    "adjustment_id": 8,
                    "fund_code": "000002",
                    "fund_name": "基金二",
                    "order_code": "024",
                    "variety": "基金二",
                    "nav": 2,
                    "nav_date": 1750000000000,
                    "trade_unit": -1,
                    "adjust_txn_date": 1750000000000,
                },
            ],
        }
        tables = {"测试计划": "tbl-holding", "测试计划-买卖记录": "tbl-history"}
        records = [
            [{"record_id": "rec-1", "fields": {"基金代码": "000001"}}],
            [
                {
                    "record_id": "rec-history",
                    "fields": {"调仓ID": 9, "基金代码": "000001", "成交净值": 1.2},
                }
            ],
        ]
        with patch.object(self.client, "ensure_fields", return_value=0), patch.object(
            self.client, "list_records", side_effect=records
        ), patch.object(self.client, "batch_create") as batch_create, patch.object(
            self.client, "batch_update"
        ) as batch_update:
            result = self.client.sync_report(report, tables)

        self.assertIn("持仓新增 1、更新 1", result)
        self.assertIn("历史新增 1、补更新 0、跳过 1", result)
        self.assertEqual(len(batch_create.call_args_list[0].args[1]), 1)
        self.assertEqual(len(batch_create.call_args_list[1].args[1]), 1)
        self.assertEqual(len(batch_update.call_args_list[0].args[1]), 1)
        holding_update = batch_update.call_args_list[0].args[1][0]
        self.assertEqual(holding_update["fields"]["分红方式"], "红利再投")
        holding_create = batch_create.call_args_list[0].args[1][0]
        self.assertEqual(holding_create["fields"]["分红方式"], "现金分红")

    def test_sync_report_updates_history_when_nav_is_zero(self) -> None:
        report = {
            "code": "LONG_WIN",
            "name": "测试计划",
            "all_funds": [
                {
                    "fund_code": "000001",
                    "fund_name": "基金一",
                    "class_name": "A股",
                    "target_percent": 0.4,
                    "plan_unit": 4,
                    "nav": 1.2,
                    "nav_date": 1760000000000,
                    "unit_value": 1,
                }
            ],
            "history": [
                {
                    "adjustment_id": 9,
                    "fund_code": "000001",
                    "fund_name": "基金一",
                    "order_code": "022",
                    "variety": "基金一",
                    "nav": 1.2,
                    "nav_date": 1760000000000,
                    "trade_unit": 1,
                    "adjust_txn_date": 1760000000000,
                }
            ],
        }
        tables = {"测试计划": "tbl-holding", "测试计划-买卖记录": "tbl-history"}
        records = [
            [],
            [
                {
                    "record_id": "rec-history",
                    "fields": {"调仓ID": 9, "基金代码": "000001", "成交净值": 0},
                }
            ],
        ]
        with patch.object(self.client, "ensure_fields", return_value=0), patch.object(
            self.client, "list_records", side_effect=records
        ), patch.object(self.client, "batch_create"), patch.object(
            self.client, "batch_update"
        ) as batch_update:
            result = self.client.sync_report(report, tables)

        self.assertIn("持仓新增 1、更新 0", result)
        self.assertIn("历史新增 0、补更新 1、跳过 0", result)
        history_updates = batch_update.call_args_list[1].args[1]
        self.assertEqual(len(history_updates), 1)
        self.assertEqual(history_updates[0]["record_id"], "rec-history")
        self.assertEqual(history_updates[0]["fields"]["成交净值"], 1.2)

    def test_wiki_resolution_logs_mask_tokens(self) -> None:
        wiki_token = "wikcn-sensitive-full-token"
        base_token = "bascn-sensitive-full-token"
        config = QIEMAN.FeishuConfig("app", "secret", wiki_token, "wiki")
        output = io.StringIO()
        with patch.object(
            QIEMAN.FeishuBitableClient,
            "request",
            return_value={
                "data": {"node": {"obj_type": "bitable", "obj_token": base_token}}
            },
        ), redirect_stdout(output):
            client = QIEMAN.FeishuBitableClient(config)

        self.assertEqual(client.app_token, base_token)
        self.assertNotIn(wiki_token, output.getvalue())
        self.assertNotIn(base_token, output.getvalue())
        self.assertIn("Wiki 节点类型 bitable", output.getvalue())


if __name__ == "__main__":
    unittest.main()
