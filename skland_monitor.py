#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skland_monitor.py — 森空岛线下活动 · 余票监控

轮询 /api/v1/ticket/activity + /api/v1/ticket/sessions：
  - 显示 remainStock / precheck / 每天场次余量
  - 发现有可约场次（selectable 且 remain > 0）→ 响铃 + 提示
  - 可选 --auto-book：发现余票直接下单

用法:
  python3 skland_monitor.py --activity tkc154f5d8a1b3070c
  python3 skland_monitor.py --activity ... --interval 20
  python3 skland_monitor.py --activity ... --once        # 只看一次
  python3 skland_monitor.py --activity ... --auto-book   # 有余票直接约
  python3 skland_monitor.py --city 1                     # 该城市有活动就自动选
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

import skland_ticket as st
import skland_notify

BEEP = "\a"


def _push(title, desp, short=None):
    """Server酱 Max 推送（失败不影响主流程）"""
    try:
        res = skland_notify.notify(title, desp, short=short)
        print("    [推送]", "OK" if res.get("ok") else
              f"FAIL {res.get('status')} {str(res.get('body'))[:120]}")
    except Exception as e:
        print("    [推送] 异常:", e)


def fetch_snapshot(c: st.Client, activity_id: str):
    """拉一次 活动详情 + 每天场次。返回 (detail, {date: [sessions]}, err)"""
    r = c.activity(activity_id)
    if r.get("code") != 0:
        return None, {}, f"{r.get('code')} {r.get('message')}"
    detail = r.get("data") or {}

    dates = detail.get("availableDates") or []
    date_strs = [datetime.fromtimestamp(int(x), st.CST).strftime("%Y-%m-%d") for x in dates]
    if not date_strs:
        date_strs = st.candidate_dates(detail)

    per = {}
    for d in date_strs:
        rr = c.sessions(activity_id, d)
        if rr.get("code") == 0:
            per[d] = (rr.get("data") or {}).get("sessions") or []
    return detail, per, None


def summarize(per):
    """-> (hot, lines)；hot = [(date, session)] 可约的场次"""
    hot, lines = [], []
    for d, ss in per.items():
        ok = [s for s in ss if s.get("selectable") and int(s.get("remain") or 0) > 0]
        remain = sum(int(s.get("remain") or 0) for s in ss)
        lines.append(f"    {d}: {len(ss)} 场 · 可约 {len(ok)} · 余 {remain}")
        hot += [(d, s) for s in ok]
    return hot, lines


def monitor(c: st.Client, activity_id: str, interval: float = 15.0, once: bool = False,
            auto_book: bool = False, count: int = 1) -> int:
    """监控循环；发现余票响铃（--auto-book 时直接下单）"""
    was_hot = False
    while True:
        detail, per, err = fetch_snapshot(c, activity_id)
        now = datetime.now().strftime("%H:%M:%S")
        if err:
            print(f"[{now}] 查询失败: {err}")
        else:
            pre = detail.get("precheck") or {}
            print(f"[{now}] {detail.get('name')} | {detail.get('status')} | "
                  f"remainStock={detail.get('remainStock')} | "
                  f"soldOut={pre.get('soldOut')} | accountLimit={pre.get('accountLimitReached')}")
            hot, lines = summarize(per)
            for ln in lines:
                print(ln)

            if hot:
                if not was_hot:
                    sys.stdout.write(BEEP * 3)
                    sys.stdout.flush()
                    hots = "\n".join(f"- {d} · 场次 {s.get('sessionId')} · 余 {s.get('remain')}"
                                     for d, s in hot)
                    _push("森空岛 有票了！",
                          f"### 森空岛 有票了 🎫\n\n**{detail.get('name')}**\n\n{hots}\n\n"
                          f"> {datetime.now():%Y-%m-%d %H:%M:%S}",
                          short=f"有票了！{len(hot)} 个场次可约")
                print(f"  ★★★ 有票了！{len(hot)} 个可约场次 ★★★")
                for d, s in hot:
                    print(f"    [{d}] 场次 {s.get('sessionId')} 余 {s.get('remain')}")
                was_hot = True

                if auto_book:
                    for d, s in hot:
                        r = c.create_order(activity_id,
                                           [{"sessionId": str(s.get("sessionId")), "count": count}])
                        print("    -> 下单:", json.dumps(r, ensure_ascii=False)[:200])
                        if r.get("code") == 0:
                            ono = (r.get("data") or {}).get("orderNo")
                            print("    [√] 预约成功 orderNo =", ono)
                            _push("森空岛 预约成功 ✅",
                                  f"### 森空岛 预约成功\n\n- 活动: {detail.get('name')}\n"
                                  f"- 场次: {s.get('sessionId')}\n- orderNo: `{ono}`\n\n"
                                  f"> {datetime.now():%Y-%m-%d %H:%M:%S}",
                                  short=f"orderNo={ono}")
                            return 0
                        if r.get("code") in (st.CODE_ACCOUNT_LIMIT, st.CODE_UNAVAILABLE, st.CODE_USER_BANNED):
                            print("    [x] 终止:", r.get("message"))
                            return 1
            else:
                was_hot = False

        if once:
            return 0
        try:
            time.sleep(interval)
        except KeyboardInterrupt:
            print("\n[停止监控]")
            return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="森空岛线下活动 · 余票监控")
    ap.add_argument("--activity", default="", help="activityId（不填则用 --city 自动找）")
    ap.add_argument("--city", default="1", help="cityId（默认 1 上海）")
    ap.add_argument("--interval", type=float, default=15.0, help="轮询间隔秒（默认 15）")
    ap.add_argument("--once", action="store_true", help="只查一次")
    ap.add_argument("--auto-book", action="store_true", help="发现余票直接下单")
    ap.add_argument("--count", type=int, default=1, help="每场预约人数")
    a = ap.parse_args()

    c = st.Client()
    activity_id = a.activity

    if not activity_id:
        r = c.request("GET", "/api/v1/ticket/activities",
                      f"cityId={a.city}&pageToken=&pageSize=20")
        acts = (r.get("data") or {}).get("activities") or []
        if not acts:
            print("该城市没有活动")
            return 1
        if len(acts) == 1:
            activity_id = acts[0]["activityId"]
        else:
            for x in acts:
                print(x.get("activityId"), x.get("status"), x.get("name"))
            print("有多个活动，请用 --activity 指定")
            return 1

    try:
        return monitor(c, activity_id, interval=a.interval, once=a.once,
                       auto_book=a.auto_book, count=a.count)
    except KeyboardInterrupt:
        print("\n[停止监控]")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
