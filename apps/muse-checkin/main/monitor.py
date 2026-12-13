#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Muse 工作台 Token 检测与积分提醒（白虎面板版）。"""

from __future__ import annotations

import argparse
import math
import os
from datetime import datetime
from typing import Any, Callable

import requests

from checkin import (
    MuseApiError,
    MuseClient,
    MuseError,
    MuseFormatError,
    normalize_cookie,
    redact,
    session_authenticated,
)


CREDIT_ALERT_THRESHOLD = 100
NOTIFY_MARKER = "NOTIFY_MUSE"
DEFAULT_BAIHU_NOTIFY_URL = "http://localhost:8052/api/v1/notify/send"


def log(message: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}", flush=True)


def credit_from_overview(overview: dict[str, Any]) -> int | float:
    """读取并校验积分概览中的 balance。"""
    balance = overview.get("balance")
    if isinstance(balance, bool) or not isinstance(balance, (int, float)):
        raise MuseFormatError("积分概览中未找到有效的 balance 字段")
    if not math.isfinite(float(balance)):
        raise MuseFormatError("积分概览中的 balance 不是有限数值")
    return balance


def format_credit(balance: int | float) -> str:
    if isinstance(balance, float) and balance.is_integer():
        return str(int(balance))
    return str(balance)


def render_credit_marker(balance: int | float) -> str:
    credit = format_credit(balance)
    if balance > CREDIT_ALERT_THRESHOLD:
        return f"{NOTIFY_MARKER}=1 当前积分：{credit}，超过 {CREDIT_ALERT_THRESHOLD}"
    return f"{NOTIFY_MARKER}=0 当前积分：{credit}，未超过 {CREDIT_ALERT_THRESHOLD}"


def render_failure_marker(message: str) -> str:
    return f"{NOTIFY_MARKER}=1 {message}"


def should_notify(marker: str) -> bool:
    """只有标记为 1 时才允许触发外部通知。"""
    return marker.startswith(f"{NOTIFY_MARKER}=1 ")


def _env_value(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _single_env_value(name: str, default: str = "") -> str:
    """读取单个通知凭证；同名记录被拼接时拒绝猜测。"""
    value = _env_value(name, default)
    if "&" in value:
        raise ValueError(
            f"{name} 检测到白虎同名变量拼接符 '&'。"
            "请在“变量机密”页面删除重复项，只保留一条有效记录。"
        )
    return value


class BaihuPushConfig:
    """白虎脚本直推配置；Token 与渠道 ID 必须同时存在。"""

    def __init__(self, token: str, channel: str, url: str) -> None:
        self.token = token
        self.channel = channel
        self.url = url

    @classmethod
    def from_env(cls) -> "BaihuPushConfig | None":
        token = _single_env_value("BHPKG_NOTIFY_TOKEN")
        channel = _single_env_value("BHPKG_NOTIFY_CHANNEL")
        if not token and not channel:
            return None
        if not token or not channel:
            raise ValueError(
                "白虎直推需要同时配置 BHPKG_NOTIFY_TOKEN 与 "
                "BHPKG_NOTIFY_CHANNEL"
            )
        url = _env_value("BHPKG_NOTIFY_URL", DEFAULT_BAIHU_NOTIFY_URL)
        if not url:
            raise ValueError("BHPKG_NOTIFY_URL 不能为空")
        return cls(token, channel, url)


def _truncate(content: str, limit: int = 3500) -> str:
    if len(content) > limit:
        return content[: max(1, limit - 8)].rstrip() + "\n…内容已截断"
    return content


def push_baihu(
    config: BaihuPushConfig,
    title: str,
    content: str,
    *,
    log_fn: Callable[[str], None] = log,
) -> bool:
    """通过白虎通知 API 直推一条 Markdown 消息，失败只记录脱敏错误。"""
    try:
        response = requests.post(
            config.url,
            headers={"notify-token": config.token},
            json={
                "channel_id": config.channel,
                "title": title,
                "content": _truncate(content),
                "options": {"format": "markdown"},
            },
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("code") != 200:
            code = data.get("code") if isinstance(data, dict) else "未知"
            message = data.get("msg") if isinstance(data, dict) else ""
            raise RuntimeError(message or f"返回代码 {code}")
        result = data.get("data")
        if isinstance(result, dict) and result.get("success") is False:
            raise RuntimeError(result.get("error") or "通知渠道发送失败")
        return True
    except Exception as error:
        detail = redact(error, (config.token,))
        log_fn(f"[Muse] ERROR: 白虎直推失败：{detail}")
        return False


def alert_title(marker: str) -> str:
    if "当前积分" in marker:
        return f"Muse 积分超过 {CREDIT_ALERT_THRESHOLD}"
    return "Muse Token/Cookie 异常"


def alert_content(marker: str) -> str:
    return f"{marker}\n\n检测时间：{datetime.now():%Y-%m-%d %H:%M:%S}"


def send_test_notification(log_fn: Callable[[str], None] = log) -> int:
    try:
        config = BaihuPushConfig.from_env()
    except ValueError as error:
        log_fn(f"[Muse] ERROR: {error}")
        return 1
    if config is None:
        log_fn(
            "[Muse] ERROR: 未配置 BHPKG_NOTIFY_TOKEN 与 "
            "BHPKG_NOTIFY_CHANNEL，无法测试直推"
        )
        return 1

    if not push_baihu(
        config,
        "Muse 通知测试",
        "如果你收到这条消息，说明白虎脚本直推配置正确。",
        log_fn=log_fn,
    ):
        return 1
    log_fn("[Muse] 白虎直推测试：已发送")
    return 0


def notify_if_needed(
    marker: str,
    log_fn: Callable[[str], None] = log,
) -> int:
    """需要提醒时直推；未配置直推时保留任务通知过滤的兼容路径。"""
    if not should_notify(marker):
        return 0

    try:
        config = BaihuPushConfig.from_env()
    except ValueError as error:
        log_fn(f"[Muse] ERROR: {error}")
        return 1

    if config is None:
        log_fn(
            "[Muse] WARN: 当前需要提醒，但未配置白虎直推；"
            "请配置 BHPKG_NOTIFY_TOKEN 与 BHPKG_NOTIFY_CHANNEL"
        )
        return 0

    if not push_baihu(
        config,
        alert_title(marker),
        alert_content(marker),
        log_fn=log_fn,
    ):
        return 1
    log_fn("[Muse] 白虎直推：已发送")
    return 0


def _safe_error(client: MuseClient, error: object) -> str:
    return redact(error, (client.cookie_header, client.cookie_value))


def check_credits(
    client: MuseClient,
    log_fn: Callable[[str], None] = log,
) -> str:
    """检测登录态和积分，返回供白虎通知过滤的稳定标记行。"""
    try:
        session = client.validate_session()
    except MuseApiError as error:
        if error.status in (401, 403):
            log_fn("[Muse] ERROR: Token/Cookie 无效或已过期")
            return render_failure_marker(
                "Cookie 无效或已过期，请更新 MUSE_COOKIE"
            )
        detail = _safe_error(client, error)
        log_fn(f"[Muse] ERROR: Token 检测失败：{detail}")
        return render_failure_marker(f"Token 检测失败：{detail}")
    except MuseError as error:
        detail = _safe_error(client, error)
        log_fn(f"[Muse] ERROR: Token 检测失败：{detail}")
        return render_failure_marker(f"Token 检测失败：{detail}")

    if not session_authenticated(session):
        log_fn("[Muse] ERROR: Token/Cookie 无效或已过期")
        return render_failure_marker(
            "Cookie 无效或已过期，请更新 MUSE_COOKIE"
        )

    log_fn("[Muse] Token/Cookie 有效")

    try:
        overview = client.get_overview()
        balance = credit_from_overview(overview)
    except MuseApiError as error:
        if error.status in (401, 403):
            log_fn("[Muse] ERROR: Token/Cookie 无效或已过期")
            return render_failure_marker(
                "Cookie 无效或已过期，请更新 MUSE_COOKIE"
            )
        detail = _safe_error(client, error)
        log_fn(f"[Muse] ERROR: 积分查询失败：{detail}")
        return render_failure_marker(f"积分查询失败：{detail}")
    except MuseError as error:
        detail = _safe_error(client, error)
        log_fn(f"[Muse] ERROR: 积分读取失败：{detail}")
        return render_failure_marker(f"积分读取失败：{detail}")

    log_fn(f"[Muse] 当前积分：{format_credit(balance)}")
    return render_credit_marker(balance)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Muse Token 检测与积分提醒")
    parser.add_argument(
        "--test-notify",
        action="store_true",
        help="只发送一条白虎通知测试消息，不检测 Muse Token",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.test_notify:
        return send_test_notification()

    log("=" * 50)
    log("[Muse] 开始 Token 检测与积分提醒")
    log("=" * 50)

    raw_cookie = os.environ.get("MUSE_COOKIE", "")
    try:
        cookie_header = normalize_cookie(raw_cookie)
    except ValueError as error:
        log(f"[Muse] ERROR: {error}")
        marker = render_failure_marker(str(error))
        print(marker, flush=True)
        return notify_if_needed(marker)

    client = MuseClient(cookie_header)
    marker = check_credits(client)
    print(marker, flush=True)
    return notify_if_needed(marker)


if __name__ == "__main__":
    raise SystemExit(main())
