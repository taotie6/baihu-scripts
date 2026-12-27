#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Muse 元旦限定奖励领取（白虎面板版）。"""

from __future__ import annotations

import os

from checkin import MuseClient, log, normalize_cookie, run_new_year_campaign


def main() -> int:
    log("=" * 50)
    log("[Muse] 开始检查元旦限定奖励")
    log("=" * 50)

    raw_cookie = os.environ.get("MUSE_COOKIE", "")
    try:
        cookie_header = normalize_cookie(raw_cookie)
    except ValueError as error:
        log(f"[Muse] ERROR: {error}")
        print("[BHP_VAR] summary=失败", flush=True)
        return 1

    client = MuseClient(cookie_header)
    success = run_new_year_campaign(client)
    log(f"[Muse] 元旦活动执行完成：{'成功' if success else '失败'}")
    print(f"[BHP_VAR] summary={'成功' if success else '失败'}", flush=True)
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
