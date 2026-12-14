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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    parse_args(argv)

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
        print(f"[BHP_VAR] muse_message={marker}", flush=True)
        return 0

    client = MuseClient(cookie_header)
    marker = check_credits(client)
    print(marker, flush=True)
    print(f"[BHP_VAR] muse_message={marker}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
