#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YeeMagine 每日签到与 Credit 余额查询（白虎面板版）。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import requests


DEFAULT_BASE_URL = "https://demo.yeelo.fun"
BASE_DIR = Path(__file__).resolve().parent
LOG_FILE = BASE_DIR / "checkin.log"
TIMEOUT = 20


@dataclass(frozen=True)
class Account:
    label: str
    token: str


def log(message: str, *, error: bool = False) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
    print(line, file=sys.stderr if error else sys.stdout, flush=True)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as file:
            file.write(line + "\n")
    except OSError as exc:
        print(f"[YeeMagine] 写入日志文件失败：{exc}", file=sys.stderr, flush=True)


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:8]


def _account_from_entry(entry: Any, index: int) -> Account:
    if isinstance(entry, str):
        token = entry.strip()
        label = f"账号{index}"
    elif isinstance(entry, dict):
        token = str(entry.get("token") or entry.get("accessToken") or "").strip()
        label = str(entry.get("label") or entry.get("name") or f"账号{index}").strip()
    else:
        raise ValueError(f"第 {index} 项必须是 token 字符串或 JSON 对象")

    if not token:
        raise ValueError(f"第 {index} 项缺少 token")
    if any(char.isspace() for char in token):
        raise ValueError(f"第 {index} 项 token 不能包含空白字符")
    return Account(label or f"账号{index}", token)


def load_accounts() -> list[Account]:
    """读取白虎机密变量；支持单个裸 token、JSON 对象或对象数组。"""
    raw = os.environ.get("YEEMAGINE_TOKENS", "").strip()
    if not raw:
        raise ValueError("未配置 YEEMAGINE_TOKENS")

    entries: Any
    if raw.startswith("[") or raw.startswith("{"):
        try:
            entries = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"YEEMAGINE_TOKENS 不是合法 JSON：{exc.msg}") from exc
    else:
        entries = raw

    source = entries if isinstance(entries, list) else [entries]
    accounts: list[Account] = []
    seen: set[str] = set()
    for index, entry in enumerate(source, start=1):
        account = _account_from_entry(entry, index)
        fingerprint = _token_fingerprint(account.token)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        accounts.append(account)
    return accounts


def make_session(token: str) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "baihu-yeemagine-checkin/0.1.0",
            "Authorization": f"Bearer {token}",
        }
    )
    return session


def _api_url(path: str) -> str:
    base = os.environ.get("YEEMAGINE_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
    if not base:
        raise ValueError("YEEMAGINE_BASE_URL 不能为空")
    return f"{base}/api{path}"


def _safe_error(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        message = payload.get("error") or payload.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()[:300]
    return f"HTTP {response.status_code}"


def request_json(
    session: requests.Session,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    response = session.request(
        method,
        _api_url(path),
        json=json_body,
        timeout=TIMEOUT,
    )
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError(f"HTTP {response.status_code} 返回了非 JSON 响应") from exc

    if not isinstance(payload, dict):
        raise RuntimeError(f"HTTP {response.status_code} 返回格式异常")
    if not response.ok:
        raise RuntimeError(_safe_error(response))
    return payload


def _balance(payload: dict[str, Any]) -> str:
    value = payload.get("balance")
    if value is None:
        value = payload.get("credit")
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "未知"


def _reward(payload: dict[str, Any]) -> str:
    value = payload.get("rewardCredit")
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return "未知"


def checkin_account(
    account: Account,
    *,
    session_factory: Callable[[str], requests.Session] = make_session,
) -> tuple[bool, str]:
    """执行单账号签到，返回成功状态和供通知使用的摘要。"""
    session = session_factory(account.token)
    try:
        status = request_json(session, "GET", "/daily-checkin/status")
        if bool(status.get("checkedInToday")):
            balance = _balance(status)
            log(f"[{account.label}] 今日已签到，Credit 余额：{balance}")
            return True, f"{account.label}：今日已签到，余额 {balance} Credit"

        result = request_json(
            session,
            "POST",
            "/daily-checkin",
            json_body={"mode": "fixed"},
        )
        balance = _balance(result)
        reward = _reward(result)
        message = str(result.get("message") or "签到成功")
        log(f"[{account.label}] {message}，获得 {reward} Credit，余额：{balance}")
        return True, f"{account.label}：签到成功，+{reward} Credit，余额 {balance} Credit"
    except (requests.RequestException, RuntimeError, ValueError) as exc:
        log(f"[{account.label}] 签到失败：{exc}", error=True)
        return False, f"{account.label}：签到失败：{exc}"


def main() -> int:
    try:
        accounts = load_accounts()
    except ValueError as exc:
        log(f"ERROR: 加载凭证失败：{exc}", error=True)
        return 1

    results: list[bool] = []
    summaries: list[str] = []
    for index, account in enumerate(accounts, start=1):
        log(f"===== 账号 {index}: {account.label} =====")
        success, summary = checkin_account(account)
        results.append(success)
        summaries.append(summary)

    success_count = sum(results)
    log(f"[YeeMagine] 执行完成：成功 {success_count}/{len(results)}")
    print(f"[BHP_VAR] summary={'；'.join(summaries)}", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
