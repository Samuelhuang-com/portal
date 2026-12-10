#!/usr/bin/env python3
"""從 CPMS 分析工具（https://cpms.evoasis.com.tw/admin/analytics-tool）取得充電椿每日用電量，輸出 CSV。

輸出格式：Period,能量（千瓦時）（每日一列，與 utility_import_ev_csv.py 相容）。
流程：登入 → Metrics 選「能量（千瓦時）」→ Period 選「上個月」→ 攔截 laravel-reports/data 回應 → 寫 CSV。
帳密讀取 backend/.env 的 CPMS_USER、CPMS_PASSWORD，不會印出。

需要（Portal 的 Python 環境）：pip install playwright && playwright install chromium

用法（在 backend 目錄）：
  python scripts/utility_fetch_ev_cpms.py --out "C:\\path\\cpms_2026-11.csv"
  python scripts/utility_fetch_ev_cpms.py --period 2026-11 --out "..." --headed   # 首次除錯可開視窗
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, timedelta
from zoneinfo import ZoneInfo

BASE = "https://cpms.evoasis.com.tw"
ANALYTICS = f"{BASE}/admin/analytics-tool"
METRIC = "能量（千瓦時）"
PERIOD_OPTION = "上個月"
DATA_PATH = "laravel-reports/data"
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def load_env(path: str) -> dict:
    env: dict = {}
    if not os.path.exists(path):
        return env
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def previous_month(today: date) -> str:
    first = today.replace(day=1)
    last_prev = first - timedelta(days=1)
    return last_prev.strftime("%Y-%m")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="輸出 CSV 路徑")
    ap.add_argument("--period", help="期間 YYYY-MM；預設為台北時間的上個月")
    ap.add_argument("--headed", action="store_true", help="顯示瀏覽器視窗（除錯用）")
    ap.add_argument("--timeout", type=int, default=60, help="等待資料的秒數")
    a = ap.parse_args()

    period = a.period or previous_month(__import__("datetime").datetime.now(ZoneInfo("Asia/Taipei")).date())
    if not re.fullmatch(r"\d{4}-\d{2}", period):
        raise SystemExit("--period 格式需為 YYYY-MM")

    env = load_env(os.path.join(BACKEND_DIR, ".env"))
    user, pwd = env.get("CPMS_USER", ""), env.get("CPMS_PASSWORD", "")
    if not user or not pwd:
        raise SystemExit("缺少 CPMS_USER 或 CPMS_PASSWORD（請設定於 backend/.env）")

    from playwright.sync_api import sync_playwright  # 延後匯入，讓一般 Portal 執行不需要 playwright

    captured: list = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not a.headed)
        try:
            ctx = browser.new_context(accept_downloads=True)
            page = ctx.new_page()

            def on_response(resp):
                if DATA_PATH in resp.url and resp.request.method == "POST" and resp.ok:
                    try:
                        captured.append(resp.json())
                    except Exception:
                        pass

            page.on("response", on_response)
            page.goto(ANALYTICS, wait_until="domcontentloaded")
            if "/login" in page.url:
                page.get_by_label("Email address").fill(user)
                page.get_by_label("Password").fill(pwd)
                page.get_by_role("button", name="Log in").click()
                page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
                page.goto(ANALYTICS, wait_until="domcontentloaded")

            # 1) Metrics → 能量（千瓦時）
            page.get_by_role("combobox").nth(0).click()
            page.get_by_role("option", name=METRIC, exact=True).click()
            # 2) Period → 上個月（改為指定月份時需另行調整；目前僅支援上個月）
            page.get_by_role("combobox").nth(1).click()
            page.get_by_role("option", name=PERIOD_OPTION, exact=True).click()

            # 頁面載入時會先回傳「本月」資料，需等到回應的日期確實屬於目標期間才採用
            def target_ready() -> bool:
                for body in captured:
                    series = body.get("data") or []
                    if series and series[0] and str(series[0][0].get("grain", "")).startswith(period):
                        return True
                return False

            deadline = a.timeout
            while not target_ready() and deadline > 0:
                page.wait_for_timeout(1000)
                deadline -= 1
        finally:
            browser.close()

    matching = [b for b in captured if (b.get("data") or [[]])[0] and str((b["data"][0][0]).get("grain", "")).startswith(period)]
    if not matching:
        raise SystemExit("未取得目標期間的 CPMS 資料回應（登入或頁面結構可能已變更，可用 --headed 檢查）")
    body = matching[-1]
    series = body.get("data") or []
    if not series:
        raise SystemExit("CPMS 回應沒有資料列")
    rows = series[0]
    daily = []
    for item in rows:
        grain = str(item.get("grain", ""))
        if not grain.startswith(period):
            raise SystemExit(f"CPMS 回傳日期 {grain} 不屬於 {period}，已中止（請確認 Period 選項）")
        daily.append((grain[:10], float(item.get("value") or 0)))
    total = round(sum(v for _, v in daily), 3)
    if body.get("total") is not None and abs(float(body["total"]) - total) > 0.01:
        raise SystemExit(f"每日加總 {total} 與 CPMS total {body['total']} 不一致，已中止")

    with open(a.out, "w", encoding="utf-8-sig", newline="") as f:
        f.write(f"Period,{METRIC}\n")
        for d, v in daily:
            f.write(f"{d},{v}\n")
    print(f"已寫入 {a.out}：{period} 共 {len(daily)} 天，合計 {total} kWh")


if __name__ == "__main__":
    main()
