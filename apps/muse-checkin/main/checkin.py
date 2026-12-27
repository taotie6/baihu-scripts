#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Muse 工作台每日签到（白虎面板版）。"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import requests


API_BASE = "https://muse.hmgpro.shop/api"
COOKIE_NAME = "__Host-muse_sid"
BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "checkin.log"
RETRYABLE_STATUS = frozenset({429})
MAX_ATTEMPTS = 3
NEW_YEAR_CAMPAIGN_TITLE = "元旦限定奖励"


def log(message: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
    print(line, flush=True)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as file:
            file.write(line + "\n")
    except OSError as error:
        print(f"[Muse] 写入日志文件失败：{error}", file=sys.stderr, flush=True)


def redact(text: object, secrets: tuple[str, ...] = ()) -> str:
    """从日志文本中移除 Cookie，防止服务端回显或异常信息泄密。"""
    value = str(text)
    for secret in sorted((item for item in secrets if item), key=len, reverse=True):
        value = value.replace(secret, "[REDACTED]")
    return value


def normalize_cookie(raw: str) -> str:
    """兼容完整 Cookie 请求头、命名 Cookie 和裸 Cookie 值。"""
    value = raw.strip()
    if not value:
        raise ValueError("MUSE_COOKIE 不能为空")
    if "\r" in value or "\n" in value:
        raise ValueError("MUSE_COOKIE 不能包含换行符")
    if value.lower().startswith("cookie:"):
        value = value.split(":", 1)[1].strip()
    if not value:
        raise ValueError("MUSE_COOKIE 中没有 Cookie 值")

    for item in value.split(";"):
        name, separator, cookie_value = item.strip().partition("=")
        if separator and name.strip() == COOKIE_NAME:
            cookie_value = cookie_value.strip().strip('"')
            if not cookie_value or any(char.isspace() for char in cookie_value):
                raise ValueError(f"MUSE_COOKIE 中的 {COOKIE_NAME} 值无效")
            return f"{COOKIE_NAME}={cookie_value}"

    # 用户也可以只粘贴 Cookie 值。Muse 当前会话值是 URL-safe 字符串，
    # 但这里不限制字符集，避免服务端以后调整格式。
    cookie_value = value.strip().strip('"')
    if not cookie_value or any(char.isspace() for char in cookie_value):
        raise ValueError("MUSE_COOKIE 格式无效，请粘贴完整 Cookie 或 Cookie 值")
    return f"{COOKIE_NAME}={cookie_value}"


def _cookie_value(cookie_header: str) -> str:
    return cookie_header.split("=", 1)[1]


def _message_from_payload(payload: Any, status: int) -> str:
    if isinstance(payload, dict):
        message = payload.get("error") or payload.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    return f"HTTP {status} 请求失败"


def _is_already_checked(message: str) -> bool:
    normalized = message.casefold()
    return any(
        marker in normalized
        for marker in (
            "今天已经签到过了",
            "今日已签到",
            "已经签到",
            "已签到",
            "already checked",
            "already signed",
        )
    )


def _is_already_claimed(message: str) -> bool:
    normalized = message.casefold()
    return any(
        marker in normalized
        for marker in (
            "已领取",
            "已经领取",
            "已获得",
            "already claimed",
            "already received",
        )
    )


class MuseError(RuntimeError):
    """Muse 请求失败；消息中不得包含 Cookie。"""


class MuseRequestError(MuseError):
    pass


class MuseApiError(MuseError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class MuseFormatError(MuseError):
    pass


class MuseClient:
    def __init__(
        self,
        cookie_header: str,
        *,
        session: requests.Session | None = None,
        timeout: int = 20,
        log_fn: Callable[[str], None] = log,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cookie_header = cookie_header
        self.cookie_value = _cookie_value(cookie_header)
        self.timeout = timeout
        self.log_fn = log_fn
        self.sleep_fn = sleep_fn
        self.session = session or requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Cookie": cookie_header,
                "Origin": "https://muse.hmgpro.shop",
                "Referer": "https://muse.hmgpro.shop/#/credits",
                "X-Muse-Action": "1",
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/159.0.0.0 Safari/537.36"
                ),
            }
        )

    def _safe(self, value: object) -> str:
        return redact(value, (self.cookie_header, self.cookie_value))

    def _request(self, method: str, path: str) -> dict[str, Any]:
        url = f"{API_BASE}{path}"
        headers = {"Content-Type": "application/json"} if method != "GET" else None
        last_network_error: Exception | None = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self.session.request(
                    method,
                    url,
                    headers=headers,
                    json={} if method != "GET" else None,
                    timeout=self.timeout,
                )
            except requests.RequestException as error:
                last_network_error = error
                if attempt < MAX_ATTEMPTS:
                    self.log_fn(
                        f"[Muse] 网络请求异常（{type(error).__name__}），"
                        f"第 {attempt}/{MAX_ATTEMPTS} 次，准备重试"
                    )
                    self.sleep_fn(attempt)
                    continue
                raise MuseRequestError(
                    f"网络请求失败（{type(error).__name__}），已重试 {MAX_ATTEMPTS} 次"
                ) from None

            status = response.status_code
            retryable = status in RETRYABLE_STATUS or 500 <= status < 600
            if retryable and attempt < MAX_ATTEMPTS:
                self.log_fn(
                    f"[Muse] 服务暂时不可用（HTTP {status}），"
                    f"第 {attempt}/{MAX_ATTEMPTS} 次，准备重试"
                )
                self.sleep_fn(attempt)
                continue

            try:
                payload = response.json()
            except (requests.exceptions.JSONDecodeError, ValueError):
                raise MuseApiError(status, f"HTTP {status} 返回了非 JSON 响应") from None

            if not isinstance(payload, dict):
                raise MuseApiError(status, f"HTTP {status} 返回格式异常")
            if not response.ok:
                raise MuseApiError(status, _message_from_payload(payload, status))
            return payload

        # 循环只会在网络异常已处理的分支外结束，此行为防御性兜底。
        raise MuseRequestError(f"网络请求失败（{type(last_network_error).__name__}）")


    def validate_session(self) -> dict[str, Any]:
        return self._request("GET", "/session")

    def get_checkins(self) -> dict[str, Any]:
        return self._request("GET", "/credits/checkins")

    def checkin(self) -> dict[str, Any]:
        return self._request("POST", "/credits/checkin")

    def get_overview(self) -> dict[str, Any]:
        return self._request("GET", "/overview")

    def claim_campaign(self, campaign_id: str) -> dict[str, Any]:
        if not campaign_id.strip():
            raise MuseFormatError("活动 ID 不能为空")
        encoded_id = quote(campaign_id, safe="")
        return self._request("POST", f"/credits/campaigns/{encoded_id}/claim")


def checked_today(status: dict[str, Any]) -> bool:
    checked = status.get("checked")
    if isinstance(checked, bool):
        return checked

    days = status.get("days")
    if isinstance(days, list):
        for day in days:
            if isinstance(day, dict) and day.get("today") is True:
                if isinstance(day.get("checked"), bool):
                    return day["checked"]
    raise MuseFormatError("签到状态返回格式异常，未找到 checked 字段")


def session_authenticated(session: dict[str, Any]) -> bool:
    """即使接口返回 200，也必须包含非空 user 才算登录成功。"""
    user = session.get("user")
    return isinstance(user, dict) and bool(user)


def _new_year_campaign(overview: dict[str, Any]) -> dict[str, Any] | None:
    campaign = overview.get("campaign")
    if campaign is None:
        return None
    if not isinstance(campaign, dict):
        raise MuseFormatError("活动信息返回格式异常")
    if campaign.get("title") != NEW_YEAR_CAMPAIGN_TITLE:
        return None
    return campaign


def _log_overview(client: MuseClient, log_fn: Callable[[str], None]) -> None:
    try:
        overview = client.get_overview()
    except MuseError as error:
        log_fn(f"[Muse] WARN: 获取签到后概览失败：{client._safe(error)}")
        return

    parts: list[str] = []
    if "balance" in overview:
        parts.append(f"当前积分：{overview.get('balance')}")
    if "streak" in overview:
        parts.append(f"连续签到：{overview.get('streak')} 天")
    if "checked_days" in overview:
        parts.append(f"本月签到：{overview.get('checked_days')} 天")
    if parts:
        log_fn("[Muse] " + "，".join(parts))


def _auth_error(error: MuseApiError) -> bool:
    return error.status in (401, 403)


def run_checkin(
    client: MuseClient,
    log_fn: Callable[[str], None] = log,
) -> bool:
    try:
        session = client.validate_session()
    except MuseApiError as error:
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 登录态校验失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 登录态校验失败：{client._safe(error)}")
        return False

    if not session_authenticated(session):
        log_fn(
            "[Muse] ERROR: Cookie 无效或已过期，"
            f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
        )
        return False

    log_fn("[Muse] 登录态有效")

    try:
        status = client.get_checkins()
        already_checked = checked_today(status)
    except MuseApiError as error:
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 查询签到状态失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 查询签到状态失败：{client._safe(error)}")
        return False

    if already_checked:
        log_fn("[Muse] 今日已签到")
        _log_overview(client, log_fn)
        return True

    try:
        result = client.checkin()
    except MuseApiError as error:
        if error.status in (400, 409) and _is_already_checked(error.message):
            log_fn("[Muse] 今日已签到（服务端返回已领取）")
            _log_overview(client, log_fn)
            return True
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 签到失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 签到失败：{client._safe(error)}")
        return False

    if _is_already_checked(str(result.get("error") or result.get("message") or "")):
        log_fn("[Muse] 今日已签到（服务端返回已领取）")
    elif result.get("reward") is not None:
        log_fn(f"[Muse] 签到成功，获得积分：{result.get('reward')}")
    else:
        log_fn("[Muse] 签到成功")

    _log_overview(client, log_fn)
    return True


def run_new_year_campaign(
    client: MuseClient,
    log_fn: Callable[[str], None] = log,
) -> bool:
    """在活动开放期间领取元旦限定奖励；未开放或已领取均视为幂等成功。"""
    try:
        session = client.validate_session()
    except MuseApiError as error:
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 登录态校验失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 登录态校验失败：{client._safe(error)}")
        return False

    if not session_authenticated(session):
        log_fn(
            "[Muse] ERROR: Cookie 无效或已过期，"
            f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
        )
        return False

    try:
        overview = client.get_overview()
        campaign = _new_year_campaign(overview)
    except MuseApiError as error:
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 查询元旦活动失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 查询元旦活动失败：{client._safe(error)}")
        return False

    if campaign is None:
        log_fn(f"[Muse] 未发现{NEW_YEAR_CAMPAIGN_TITLE}，跳过")
        return True

    state = campaign.get("state")
    if state == "claimed":
        log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}已领取，跳过")
        return True
    if state != "active":
        log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}当前状态：{state or '未知'}，跳过")
        return True

    campaign_id = campaign.get("id")
    if not isinstance(campaign_id, str) or not campaign_id.strip():
        log_fn(f"[Muse] ERROR: {NEW_YEAR_CAMPAIGN_TITLE}缺少有效活动 ID")
        return False

    try:
        result = client.claim_campaign(campaign_id)
    except MuseApiError as error:
        if error.status in (400, 409) and _is_already_claimed(error.message):
            log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}已领取（服务端返回已领取）")
            return True
        if _auth_error(error):
            log_fn(
                "[Muse] ERROR: Cookie 无效或已过期，"
                f"请重新获取 {COOKIE_NAME} 后更新 MUSE_COOKIE"
            )
        else:
            log_fn(f"[Muse] ERROR: 元旦活动领取失败：{client._safe(error)}")
        return False
    except MuseError as error:
        log_fn(f"[Muse] ERROR: 元旦活动领取失败：{client._safe(error)}")
        return False

    if _is_already_claimed(str(result.get("error") or result.get("message") or "")):
        log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}已领取（服务端返回已领取）")
    elif result.get("reward") is not None:
        log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}领取成功，获得积分：{result.get('reward')}")
    else:
        log_fn(f"[Muse] {NEW_YEAR_CAMPAIGN_TITLE}领取成功")

    _log_overview(client, log_fn)
    return True


def main() -> int:
    log("=" * 50)
    log("[Muse] 开始每日签到")
    log("=" * 50)

    raw_cookie = os.environ.get("MUSE_COOKIE", "")
    try:
        cookie_header = normalize_cookie(raw_cookie)
    except ValueError as error:
        log(f"[Muse] ERROR: {error}")
        return 1

    client = MuseClient(cookie_header)
    success = run_checkin(client)
    log(f"[Muse] 执行完成：{'成功' if success else '失败'}")
    print(f"[BHP_VAR] summary={'成功' if success else '失败'}", flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
