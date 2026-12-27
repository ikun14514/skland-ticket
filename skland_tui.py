#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skland_tui.py — 森空岛线下活动预约 TUI

交互风格参考 ZianTT/BHYG_Legacy: noneprompt(ListPrompt/InputPrompt) + loguru
数据接口复用 skland_ticket.py 的 Client 和签名。

流程: 选城市 → 选活动 → 选日期 → 选场次 → 设置延迟/时长 → 选开始方式 → 确认 → 开抢
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
import time
import urllib.error
from datetime import datetime, timedelta

import noneprompt
from loguru import logger

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)
import skland_ticket as st
import skland_notify

logger.remove()
logger.add(sys.stderr, format="<green>{time:HH:mm:ss}</green> | <level>{level: <7}</level> | {message}",
           level="INFO")
logger.add(os.path.join(BASE_DIR, "skland_tui.log"), level="DEBUG", encoding="utf-8",
           format="{time:YYYY-MM-DD HH:mm:ss} | {level: <7} | {message}", rotation="2 MB")

LAST_FILE = os.path.join(BASE_DIR, "skland_tui_last.json")

REPO_URL = "https://github.com/ikun14514/skland-ticket"


def print_anti_fraud_notice():
    """启动时展示防诈骗提醒，避免有人花钱买到免费开源项目"""
    line = "=" * 72
    print("\n" + line)
    print("【防诈骗提醒】如果你是购买得到的此软件请退款，此软件免费开源")
    print(f"GitHub: {REPO_URL}")
    print(line + "\n")


# ---------------------------------------------------------------- helpers
def _ask_float(question: str, default: float) -> float:
    while True:
        try:
            raw = noneprompt.InputPrompt(question, default_text=str(default)).prompt()
        except noneprompt.CancelledError:
            raise
        s = (raw or "").strip()
        if s == "":
            return default
        try:
            v = float(s)
            if v < 0:
                raise ValueError
            return v
        except ValueError:
            logger.error("输入无效，请输入一个非负数字")


def _ask_int(question: str, default: int, lo: int = 0) -> int:
    while True:
        try:
            raw = noneprompt.InputPrompt(question, default_text=str(default)).prompt()
        except noneprompt.CancelledError:
            raise
        s = (raw or "").strip()
        if s == "":
            return default
        try:
            v = int(s)
            if v < lo:
                raise ValueError
            return v
        except ValueError:
            logger.error(f"输入无效，请输入 ≥{lo} 的整数")


def _fmt_session(s: dict) -> str:
    import datetime as _dt
    def hhmm(ts):
        try:
            return _dt.datetime.fromtimestamp(int(ts), st.CST).strftime("%H:%M")
        except Exception:
            return "?"
    flag = "可约" if s.get("selectable") else "不可选"
    return (f"场次 {s.get('sessionId')} | {hhmm(s.get('startAtTs'))}-{hhmm(s.get('endAtTs'))} "
            f"| 余 {s.get('remain')} | {flag}")


# ---------------------------------------------------------------- steps
def choose_city(c: st.Client):
    r = c.request("GET", "/api/v1/ticket/cities")
    if r.get("code") != 0:
        logger.error("获取城市列表失败: {}", r)
        return None
    cities = (r.get("data") or {}).get("cities") or []
    if not cities:
        logger.error("城市列表为空")
        return None
    try:
        idx = next((i for i, x in enumerate(cities) if x.get("isDefault")), 0)
        ch = noneprompt.ListPrompt(
            "请选择城市",
            choices=[noneprompt.Choice(f"{x.get('name')}  (cityId={x.get('cityId')})", data=x) for x in cities],
            default_select=idx,
        ).prompt()
        return ch.data
    except noneprompt.CancelledError:
        return None


def choose_activity(c: st.Client, city: dict):
    r = c.request("GET", "/api/v1/ticket/activities",
                  f"cityId={city['cityId']}&pageToken=&pageSize=20")
    if r.get("code") != 0:
        logger.error("获取活动列表失败: {}", r)
        return None
    acts = (r.get("data") or {}).get("activities") or []
    if not acts:
        logger.warning("这个城市暂时没有活动")
        return None
    try:
        ch = noneprompt.ListPrompt(
            "请选择活动",
            choices=[
                noneprompt.Choice(
                    f"{a.get('name')}  [{a.get('status','').replace('PLAYER_ACTIVITY_STATUS_', '')}]  "
                    f"{st.ts2str(a.get('displayStartAtTs'))} ~ {st.ts2str(a.get('displayEndAtTs'))}",
                    data=a)
                for a in acts
            ],
        ).prompt()
        return ch.data
    except noneprompt.CancelledError:
        return None


_WEEKDAY = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def _candidate_dates(detail: dict):
    return st.candidate_dates(detail)


def choose_date(c: st.Client, activity_id: str, detail: dict) -> str | None:
    """返回 'YYYY-MM-DD'：优先 availableDates；空则从活动信息解析候选日期"""
    dates = detail.get("availableDates") or []
    options = [datetime.fromtimestamp(int(x), st.CST).strftime("%Y-%m-%d") for x in dates]

    if not options:
        options = _candidate_dates(detail)
        if options:
            logger.info("availableDates 为空 → 从活动信息解析出候选日期: {}", ", ".join(options))

    if not options:
        logger.warning("活动信息里也没有日期字段，只能手动输入")
        while True:
            try:
                s = noneprompt.InputPrompt("手动输入日期 (YYYY-MM-DD)").prompt().strip()
            except noneprompt.CancelledError:
                return None
            try:
                return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
            except ValueError:
                logger.error("格式不对，应为 YYYY-MM-DD")

    # 给每个候选日期标上当天场次信息
    labels = []
    for d in options:
        wd = _WEEKDAY[datetime.strptime(d, "%Y-%m-%d").weekday()]
        try:
            r = c.sessions(activity_id, d)
            if r.get("code") == 0:
                ss = (r.get("data") or {}).get("sessions") or []
                n_ok = sum(1 for x in ss if x.get("selectable"))
                total_remain = sum(int(x.get("remain") or 0) for x in ss)
                labels.append(f"{d} {wd} · {len(ss)} 场 · 可约 {n_ok} · 余 {total_remain}")
            else:
                labels.append(f"{d} {wd} · 场次获取失败({r.get('code')})")
        except Exception:
            labels.append(f"{d} {wd}")

    try:
        ch = noneprompt.ListPrompt(
            "请选择日期",
            choices=[noneprompt.Choice(labels[i], data=options[i]) for i in range(len(options))],
            default_select=0,
        ).prompt()
        return ch.data
    except noneprompt.CancelledError:
        return None


def _order_sessions(picked: list) -> list:
    """确认场次尝试顺序：默认按时间顺序，也可让用户逐个选择自定义优先级。
    取消时返回空列表。"""
    if len(picked) <= 1:
        return picked
    try:
        custom = noneprompt.ListPrompt(
            "是否自定义尝试优先级？",
            choices=[
                noneprompt.Choice("按时间顺序（默认）", data=False),
                noneprompt.Choice("自定义优先级（逐个选择顺序）", data=True),
            ],
            default_select=0,
        ).prompt().data
    except noneprompt.CancelledError:
        return []

    if not custom:
        return picked

    ordered = []
    rest = list(picked)
    while rest:
        try:
            ch = noneprompt.ListPrompt(
                "请选择第 {} 优先级场次（↑↓ 移动，回车确认）".format(len(ordered) + 1),
                choices=[noneprompt.Choice(_fmt_session(s), data=s) for s in rest],
                default_select=0,
            ).prompt()
        except noneprompt.CancelledError:
            return []
        ordered.append(ch.data)
        rest.remove(ch.data)
    logger.info("自定义优先级: {}", " → ".join(str(s.get("sessionId")) for s in ordered))
    return ordered


def choose_sessions(c: st.Client, activity_id: str, date: str):
    r = c.sessions(activity_id, date)
    if r.get("code") != 0:
        logger.error("获取场次失败: code={} {}", r.get("code"), r.get("message"))
        return [], {}
    data = r.get("data") or {}
    sessions = data.get("sessions") or []
    if not sessions:
        logger.warning("这一天没有场次")
        return [], data
    logger.info("账号限 {} 人 / 场次限 {} 人 / 已占 {} 人", data.get("accountLimit"),
                data.get("sessionLimit"), data.get("occupiedCount"))
    try:
        chosen = noneprompt.CheckboxPrompt(
            "请选择场次（↑↓ 移动，空格多选，回车确认）",
            choices=[noneprompt.Choice(_fmt_session(s), data=s) for s in sessions],
            default_select=[next((i for i, s in enumerate(sessions) if s.get("selectable")), 0)],
            validator=lambda items: len(items) > 0,
            error_message="请至少选择一个场次（按空格选中）",
        ).prompt()
    except noneprompt.CancelledError:
        return [], data

    # 默认按当天场次的时间顺序排列，可再逐个选择自定义优先级
    picked = [ch.data for ch in chosen]
    picked.sort(key=lambda s: next((i for i, x in enumerate(sessions) if x is s), 999))
    return _order_sessions(picked), data


# ---------------------------------------------------------------- race
def run_race(c: st.Client, activity_id: str, sessions: list, count: int,
             co_delay: float, duration: float, at: float, act_name: str = "") -> int:
    """at: 0 = 立即；>0 = 该时间戳开抢。
    按所选时间段的顺序依次尝试；售罄或连续失败后自动切到下一个时间段。"""
    # 校时：活动 serverTimeMs（收发中点抵消 RTT）
    t0 = time.time()
    r = c.activity(activity_id)
    t1 = time.time()
    if r.get("code") == 0 and (r.get("data") or {}).get("serverTimeMs"):
        stm = float(r["data"]["serverTimeMs"]) / 1000.0
        c.offset = stm - (t0 + t1) / 2
        logger.info("服务器时间 {}，本地偏移 {:+.2f}s", st.ts2str(stm), c.offset)

    # NTP 校时（更准；UDP 123 不通就跳过）
    ntp = st.ntp_sync()
    if ntp:
        host, off, rtt = ntp
        logger.info("NTP 校时 {}: 偏移 {:+.3f}s，rtt {:.0f}ms", host, off, rtt * 1000)
        c.offset = off
    else:
        logger.info("NTP 不可用，沿用 serverTimeMs 偏移")

    if at > 0:
        left = at - (time.time() + c.offset)
        if left > 0:
            logger.info("等待开抢: {}（{:.1f}s 后）", st.ts2str(at), left)
            while True:
                left = at - (time.time() + c.offset)
                if left <= 1.5:
                    break
                time.sleep(min(left - 1.5, 5.0))
            logger.info("进入待命，倒计时 {:.2f}s".format(max(0, left)))
            while True:
                left = at - (time.time() + c.offset)
                if left <= 0:
                    break
                time.sleep(0.01 if left < 0.2 else 0.05)

    t0 = time.time()
    n = 0
    alive = [s for s in sessions]
    fails = 0            # 当前时间段连续异常次数
    max_fails = 5        # 非拥挤/未开始的异常连续这么多次后切换
    rounds = 0

    def _next_alive():
        return next((x for x in alive if x.get("_alive", True)), None)

    while time.time() - t0 < duration:
        s = _next_alive()
        if s is None:
            rounds += 1
            logger.warning("第 {} 轮时间段已全部尝试完，重新从第一个开始（剩余 {:.1f}s）",
                           rounds, max(0, duration - (time.time() - t0)))
            for x in alive:
                x["_alive"] = True
            fails = 0
            continue
        n += 1
        r = c.create_order(activity_id, [{"sessionId": str(s.get("sessionId")), "count": count}])
        code = r.get("code")
        msg = r.get("message") or st.MSG.get(code, "")
        logger.info("[{:03d}] {:.2f}s session={} code={} {}", n, time.time() - t0,
                    s.get("sessionId"), code, msg)

        if code == st.CODE_OK:
            order_no = (r.get("data") or {}).get("orderNo")
            logger.success("预约成功! orderNo = {}", order_no)
            try:
                rn = skland_notify.notify(
                    "森空岛 预约成功 ✅",
                    f"### 森空岛 预约成功\n\n- 活动: {act_name or activity_id}\n"
                    f"- 场次: {s.get('sessionId')}\n- orderNo: `{order_no}`\n\n"
                    f"> {datetime.now():%Y-%m-%d %H:%M:%S}",
                    short=f"orderNo={order_no} 场次 {s.get('sessionId')}")
                logger.info("Server酱 推送: {}", "成功" if rn.get("ok") else
                            f"失败 {rn.get('status')} {str(rn.get('body'))[:120]}")
            except Exception as e:
                logger.warning("Server酱 推送异常: {}", e)
            try:
                with open(os.path.join(BASE_DIR, "skland_order_result.json"), "w") as f:
                    json.dump(r, f, ensure_ascii=False)
            except Exception:
                pass
            return 0
        if code == st.CODE_SOLD_OUT:
            s["_alive"] = False
            fails = 0
            nxt = _next_alive()
            if nxt:
                logger.info("该时间段售罄，自动切换下一个时间段: {}", _fmt_session(nxt))
            continue
        if code in (st.CODE_ACCOUNT_LIMIT, st.CODE_UNAVAILABLE, st.CODE_USER_BANNED):
            logger.error("终止: {}", msg)
            return 1
        if code == st.CODE_NOT_START:
            time.sleep(min(co_delay, 0.1))
            continue
        if code == st.CODE_BUSY:
            time.sleep(co_delay + random.uniform(0, 0.15))
            continue
        fails += 1
        if fails >= max_fails:
            s["_alive"] = False
            fails = 0
            nxt = _next_alive()
            if nxt:
                logger.warning("该时间段连续失败 {} 次，自动切换下一个时间段: {}",
                               max_fails, _fmt_session(nxt))
            continue
        time.sleep(co_delay)

    logger.error("超时，未抢到")
    return 1


# ---------------------------------------------------------------- main
def do_notify():
    """Server酱 Max：设置 SendKey + 发测试推送"""
    k = skland_notify.get_sendkey()
    if k:
        logger.info("当前 SendKey: {}…（已配置）", k[:8])
    else:
        logger.warning("未配置 Server酱 Max SendKey（环境变量 SERVERCHAN_SENDKEY 或 skland_notify.json）")
        try:
            nk = noneprompt.InputPrompt(
                "粘贴 Server酱 Max SendKey (scx-<uid>-...)，留空跳过").prompt().strip()
        except noneprompt.CancelledError:
            return
        if not nk:
            return
        try:
            skland_notify.parse_uid(nk)
        except Exception as e:
            logger.error("{}", e)
            return
        skland_notify.save_sendkey(nk)
        k = nk
        logger.success("已保存到 skland_notify.json")

    try:
        ans = noneprompt.ConfirmPrompt("发送一条测试推送？", default_choice=True).prompt()
    except noneprompt.CancelledError:
        return
    if not ans:
        return

    res = skland_notify.scmax_send(
        "森空岛 TUI 测试推送",
        "### Server酱 Max 接入成功 ✅\n\n收到这条说明推送配置 OK。")
    if res.get("ok"):
        logger.success("推送已受理: {}", str(res.get("body"))[:120])
    else:
        logger.error("推送失败: {} {}", res.get("status"), str(res.get("body"))[:200])


def do_ntp():
    """NTP 校时：查询本机时钟偏差"""
    logger.info("NTP 校时中……")
    res = st.ntp_sync()
    if not res:
        logger.error("NTP 校时失败（UDP 123 被挡？可用 --ntp 的 serverTimeMs 兜底）")
        return
    host, off, rtt = res
    logger.success("NTP {}: 本地时钟偏差 {:+.3f}s，往返 {:.1f}ms", host, off, rtt * 1000)
    logger.info("本机时间 {} → 校正后 {}", st.ts2str(time.time()),
                st.ts2str(time.time() + off))


def do_monitor():
    """余票监控：选城市 → 选活动 → 输入间隔 → 轮询"""
    c = st.Client()
    city = choose_city(c)
    if not city:
        return
    act = choose_activity(c, city)
    if not act:
        return
    aid = act.get("activityId")
    try:
        interval = _ask_float("监控间隔（秒）", 15)
    except noneprompt.CancelledError:
        return
    logger.info("开始监控 {}（每 {}s 查一次，Ctrl-C 停止）", aid, interval)
    try:
        import skland_monitor
        skland_monitor.monitor(c, aid, interval=interval)
    except KeyboardInterrupt:
        logger.info("已停止监控")


def do_login_token():
    """Token 登录：优先复用本地已保存的鹰角 token，否则粘贴新 token / 会话凭证"""
    saved = st.saved_hg_token()
    raw = ""
    if saved:
        try:
            source = noneprompt.ListPrompt(
                "Token 来源",
                choices=[
                    noneprompt.Choice("使用本地已保存的鹰角 token（免验证码刷新会话）", data="saved"),
                    noneprompt.Choice("粘贴新的 token 或会话凭证", data="paste"),
                ],
                default_select=0,
            ).prompt().data
        except noneprompt.CancelledError:
            return None
        if source == "saved":
            raw = saved
            logger.info("使用本地已保存的鹰角 token 刷新会话……")

    if not raw:
        logger.info("支持：鹰角通行证 token，或 cred/token/did 会话凭证（JSON / key=value）")
        try:
            raw = noneprompt.InputPrompt("请粘贴 token 或会话凭证", is_password=True).prompt().strip()
        except noneprompt.CancelledError:
            return None
        if not raw:
            logger.error("输入为空")
            return None

    sess = st.load_session_from_text(raw)
    if sess is not None:
        st.save_session(sess)
        logger.success("会话凭证已写入 {} (cred={}… token={}… did={})",
                       st.SESSION_FILE, str(sess["cred"])[:8], str(sess["token"])[:8],
                       "有" if sess.get("did") else "无")
        if not sess.get("did"):
            logger.warning("未提供 did，签名可能失败，建议补上 did")
        return sess

    # 常见误操作：把森空岛 cred（32 位字母数字）当成鹰角通行证 token
    if re.fullmatch(r"[A-Za-z0-9]{32}", raw):
        if raw == st.load_session().get("cred"):
            logger.warning("这就是当前 skland_session.json 里已保存的 cred，无需重复登录")
        else:
            logger.error("这看起来是森空岛 cred（32 位字母数字），不是鹰角通行证 token；"
                         "请粘贴完整的 cred/token/did 会话凭证，或用手机号登录")
        return None

    try:
        logger.info("识别为鹰角通行证 token，正在换取 cred / token / did……")
        res = st.login_by_token(raw)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            logger.error("token 登录失败: 401 未授权 —— 粘贴的内容不是有效的鹰角通行证 token"
                         "（cred / 签名 token 都不是鹰角 token；请走手机号登录，或粘贴完整 cred/token/did）")
        else:
            logger.error("token 登录失败: HTTP {}", e.code)
        logger.opt(exception=True).debug("token login traceback")
        return None
    except Exception as e:
        logger.error("token 登录失败: {}", repr(e))
        logger.opt(exception=True).debug("token login traceback")
        return None
    s = res["session"]
    logger.success("登录成功  cred={}…  token={}…", str(s.get("cred"))[:8], str(s.get("token"))[:8])
    if s.get("hg_token"):
        logger.info("鹰角 token 已保存到本地，下次可直接复用")
    if not s.get("token"):
        logger.warning("响应里没有 token 字段，原始返回: {}", str(res.get("raw"))[:300])
    return s


def do_login():
    """手机号 + 密码 / 验证码 / Token 登录 → 写 skland_session.json"""
    try:
        method = noneprompt.ListPrompt(
            "登录方式",
            choices=[
                noneprompt.Choice("手机号 + 密码", data="password"),
                noneprompt.Choice("手机号 + 验证码", data="code"),
                noneprompt.Choice("Token 登录", data="token"),
            ],
            default_select=0,
        ).prompt().data
    except noneprompt.CancelledError:
        return None

    if method == "token":
        return do_login_token()

    try:
        phone = noneprompt.InputPrompt(
            "手机号", validator=lambda x: x.isdigit() and len(x) == 11,
            error_message="请输入 11 位手机号").prompt()
    except noneprompt.CancelledError:
        return None

    try:
        if method == "password":
            password = noneprompt.InputPrompt("密码", is_password=True).prompt()
            logger.info("登录中……")
            res = st.login_by_password(phone, password)
        else:
            logger.info("发送验证码中……")
            r = st.send_phone_code(phone, 2)
            if r.get("status") != 0:
                logger.error("发送验证码失败: {}", str(r)[:300])
                if r.get("status") == 102:
                    logger.warning("短信被限流（102），等 1~2 分钟再试")
                return None
            logger.success("验证码已发送，请看短信")
            code = noneprompt.InputPrompt(
                "短信验证码", validator=lambda x: x.isdigit() and len(x) in (4, 5, 6),
                error_message="请输入短信验证码").prompt()
            logger.info("登录中……")
            res = st.login_by_phone_code(phone, code)
    except noneprompt.CancelledError:
        return None
    except Exception as e:
        logger.error("登录失败: {}", repr(e))
        logger.opt(exception=True).debug("login traceback")
        return None

    s = res["session"]
    logger.success("登录成功  cred={}…  token={}…", str(s.get("cred"))[:8], str(s.get("token"))[:8])
    if s.get("hg_token"):
        logger.info("鹰角 token 已保存到本地，下次可用「Token 登录」直接复用")
    if not s.get("token"):
        logger.warning("响应里没有 token 字段，原始返回: {}", str(res.get("raw"))[:300])
    return s


def main() -> int:
    print(r"""
   ____  _    _                 _     _____ ___ _  _ _____
  / ___|| | _| | __ _ _ __   __| |   |_   _|_ _/ |/ /_   _|
  \___ \| |/ / |/ _` | '_ \ / _` |     | |  | | |' /  | |
   ___) |   <| | (_| | | | | (_| |     | |  | | . \  | |
  |____/|_|\_\_|\__,_|_| |_|\__,_|     |_| |___|_|\_\ |_|   森空岛 · 线下活动预约 TUI
""".rstrip())
    print_anti_fraud_notice()
    while True:
        try:
            action = noneprompt.ListPrompt(
                "请选择操作",
                choices=[
                    noneprompt.Choice("开始预约", data="book"),
                    noneprompt.Choice("余票监控", data="monitor"),
                    noneprompt.Choice("NTP 校时", data="ntp"),
                    noneprompt.Choice("Server酱 推送", data="notify"),
                    noneprompt.Choice("登录 / 切换账号", data="login"),
                    noneprompt.Choice("退出", data="quit"),
                ],
                default_select=0,
            ).prompt().data
        except noneprompt.CancelledError:
            return 0
        if action == "quit":
            return 0
        if action == "login":
            do_login()
            continue
        if action == "monitor":
            do_monitor()
            continue
        if action == "ntp":
            do_ntp()
            continue
        if action == "notify":
            do_notify()
            continue
        break

    c = st.Client()
    # 会话凭证缺失但本地存有鹰角 token 时，自动刷新，免验证码
    if (not c.cred or not c.token) and st.saved_hg_token():
        logger.info("会话缺失，用本地已保存的鹰角 token 自动登录……")
        try:
            st.login_by_token(st.saved_hg_token())
            c = st.Client()
        except Exception as e:
            logger.warning("自动刷新失败: {}", repr(e))
    logger.info("会话: cred={}…  token={}…", str(c.cred)[:8], str(c.token)[:8])

    # 1) 城市
    city = choose_city(c)
    if not city:
        logger.info("已取消")
        return 0
    logger.info("城市: {}", city.get("name"))

    # 2) 活动
    act = choose_activity(c, city)
    if not act:
        return 0
    activity_id = act.get("activityId")
    logger.info("活动: {}  ({})", act.get("name"), activity_id)

    # 3) 活动详情
    rd = c.activity(activity_id)
    if rd.get("code") != 0:
        logger.error("活动详情失败: {}", rd)
        return 1
    detail = rd["data"]
    logger.info("状态: {} | 开约: {} | 余量: {} | precheck: {}",
                detail.get("status"), st.ts2str(detail.get("reserveStartAtTs")),
                detail.get("remainStock"), detail.get("precheck"))
    if detail.get("reserveStartAtTs"):
        left = float(detail["reserveStartAtTs"]) - time.time()
        logger.info("距离开约: {:+.0f}s", left)

    # 4) 日期
    date = choose_date(c, activity_id, detail)
    if not date:
        return 0
    logger.info("日期: {}", date)

    # 5) 场次
    sessions, sd = choose_sessions(c, activity_id, date)
    if not sessions:
        return 0
    for s in sessions:
        logger.info("已选: {}", _fmt_session(s))

    # 6) 延迟 / 时长 / 人数
    co_delay = _ask_float("下单请求延迟（秒，越大越慢）", 0.35)
    duration = _ask_float("最长抢购时长（秒）", 300)
    count = _ask_int("每场预约人数", 1, 1)
    logger.info("延迟={}s 时长={}s 人数={}", co_delay, duration, count)

    # 7) 开始方式
    try:
        when = noneprompt.ListPrompt(
            "开始方式",
            choices=[
                noneprompt.Choice("自动：等到 reserveStartAtTs 开抢", data="auto"),
                noneprompt.Choice("立即开始", data="now"),
                noneprompt.Choice("手动指定时间", data="manual"),
            ],
            default_select=0,
        ).prompt().data
    except noneprompt.CancelledError:
        return 0

    at = 0.0
    if when == "auto":
        at = float(detail.get("reserveStartAtTs") or 0)
        logger.info("开约时间: {}", st.ts2str(at))
    elif when == "manual":
        while True:
            try:
                s = noneprompt.InputPrompt("输入开抢时间 (YYYY-MM-DD HH:MM:SS)").prompt().strip()
                at = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=st.CST).timestamp()
                break
            except noneprompt.CancelledError:
                return 0
            except ValueError:
                logger.error("格式不对")

    # 8) 确认
    try:
        ok = noneprompt.ConfirmPrompt("确认开始抢购？", default_choice=True).prompt()
    except noneprompt.CancelledError:
        return 0
    if not ok:
        logger.info("已取消")
        return 0

    # 保存本次选择
    try:
        json.dump({"activityId": activity_id, "date": date,
                   "sessions": [str(s.get("sessionId")) for s in sessions],
                   "co_delay": co_delay, "duration": duration, "count": count},
                  open(LAST_FILE, "w"), ensure_ascii=False)
    except Exception:
        pass

    return run_race(c, activity_id, sessions, count, co_delay, duration, at, detail.get("name") or "")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except noneprompt.CancelledError:
        print("\n已取消")
    except KeyboardInterrupt:
        print("\n已中断")
