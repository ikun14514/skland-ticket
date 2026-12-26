#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skland_ticket.py — 森空岛线下活动预约（zonai.hypergryph.com /api/v1/ticket/*）自动预约

签名算法（来自 H5 entry_index.js 的 encodeParams）:
    msg  = path + (GET ? query : body) + timestamp
           + json.dumps({"platform":"3","timestamp":ts,"dId":did,"vName":"1.0.0"}, separators=(",",":"))
    sign = md5( hmac_sha256(msg, token).hexdigest() )

    token = WebView localStorage 里的 SK_TOKEN_CACHE_KEY
    did   = localStorage 里的设备 id（请求头 did）

用法:
  # 看活动信息
  python3 skland_ticket.py --activity tkc154f5d8a1b3070c --info

  # 等到 reserveStartAtTs 自动开抢，场次自动选
  python3 skland_ticket.py --activity tkc154f5d8a1b3070c --at auto --date auto --sessions auto

  # 立刻抢指定场次
  python3 skland_ticket.py --activity tkc154f5d8a1b3070c --date 2026-12-27 --sessions 672

  # 指定时间（本地时间）开抢，多场次依次尝试
  python3 skland_ticket.py --activity tkc154f5d8a1b3070c --date 2026-12-25 \
      --sessions 640,641,642 --at "2026-12-25 00:00:00"
"""
from __future__ import annotations

import argparse
import os
import hashlib
import hmac
import json
import random
import socket
import struct
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

BASE = "https://zonai.hypergryph.com"
ORIGIN = "https://game.skland.com"
UA = ("Mozilla/5.0 (Linux; Android 16; 23113RKC6C Build/BP2A.250605.031.A3; wv) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/159.0.8154.107 "
      "Mobile Safari/537.36; SKLand/1.62.0")

# ==== 凭证（来自抓包 + localStorage）====
# 凭证不写死在源码里 —— 来自 skland_session.json（登录后生成）
CRED = ""
TOKEN = ""
DID = ""
VNAME = "1.0.0"
PLATFORM = "3"

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SESSION_FILE = os.path.join(BASE_DIR, "skland_session.json")


def load_session() -> dict:
    try:
        return json.load(open(SESSION_FILE, encoding="utf-8"))
    except Exception:
        return {}


def save_session(d: dict):
    with open(SESSION_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)


CST = timezone(timedelta(hours=8))

# 业务码
CODE_OK = 0
CODE_BUSY = 22001
CODE_NOT_START = 22002
CODE_SOLD_OUT = 22003
CODE_ACCOUNT_LIMIT = 22004
CODE_UNAVAILABLE = 22009
CODE_USER_BANNED = 14010

MSG = {
    CODE_BUSY: "前方网络拥挤，稍后重试",
    CODE_NOT_START: "预约未开始",
    CODE_SOLD_OUT: "已售罄",
    CODE_ACCOUNT_LIMIT: "账号已达报名人次上限",
    CODE_UNAVAILABLE: "活动或场次已不可预约",
    CODE_USER_BANNED: "账号已被封禁",
}


def make_sign(path: str, method: str, query: str, body: str, ts: str, did: str, token: str) -> str:
    h = {"platform": PLATFORM, "timestamp": ts, "dId": did, "vName": VNAME}
    msg = path + (query if method == "GET" else body) + ts + json.dumps(
        h, separators=(",", ":"), ensure_ascii=False)
    return hashlib.md5(
        hmac.new(token.encode(), msg.encode(), hashlib.sha256).hexdigest().encode()
    ).hexdigest()


class Client:
    def __init__(self, cred=None, token=None, did=None):
        s = load_session()
        self.cred = cred or s.get("cred") or CRED
        self.token = token or s.get("token") or TOKEN
        self.did = did or s.get("did") or DID
        self.offset = 0.0          # 服务器时间 - 本地时间

    def _now(self) -> str:
        return str(int(time.time() + self.offset))

    def request(self, method: str, path: str, query: str = "", body_obj=None):
        body = "" if body_obj is None else json.dumps(body_obj, separators=(",", ":"), ensure_ascii=False)
        ts = self._now()
        headers = {
            "cred": self.cred,
            "timestamp": ts,
            "sign": make_sign(path, method, query, body, ts, self.did, self.token),
            "did": self.did,
            "vname": VNAME,
            "platform": PLATFORM,
            "content-type": "application/json",
            "accept": "*/*",
            "origin": ORIGIN,
            "referer": ORIGIN + "/",
            "x-requested-with": "com.hypergryph.skland",
            "user-agent": UA,
            "accept-language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        url = BASE + path + (("?" + query) if query else "")
        data = body.encode("utf-8") if method != "GET" else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
        except Exception as e:  # 网络层错误
            return {"code": -1, "message": f"network: {e}"}
        try:
            return json.loads(raw)
        except Exception:
            return {"code": -1, "message": raw[:200]}

    def sync_ntp(self, hosts=None, timeout: float = 3.0):
        """NTP 校时，成功则更新 self.offset 并返回 (host, offset, rtt)"""
        res = ntp_sync(hosts, timeout)
        if res:
            self.offset = res[1]
        return res

    # ---- 业务接口 ----
    def activity(self, activity_id: str):
        return self.request("GET", "/api/v1/ticket/activity",
                            "activityId=" + urllib.parse.quote(activity_id))

    def activities(self, city_id: int = 1, page_size: int = 20):
        return self.request("GET", "/api/v1/ticket/activities",
                            f"cityId={city_id}&pageToken=&pageSize={page_size}")

    def sessions(self, activity_id: str, date: str):
        return self.request("GET", "/api/v1/ticket/sessions",
                            f"activityId={urllib.parse.quote(activity_id)}&date={date}")

    def create_order(self, activity_id: str, sessions):
        return self.request("POST", "/api/v1/ticket/order",
                            body_obj={"activityId": activity_id, "sessions": sessions})

    def order(self, order_no: str):
        return self.request("GET", "/api/v1/ticket/order", "orderNo=" + order_no)


AS_BASE = "https://as.hypergryph.com"
SKLAND_BASE = "https://zonai.skland.com"
APP_CODE = "4ca99fa6b56cc2ba"


class LoginError(Exception):
    pass


def _post_json(url: str, obj, timeout: float = 10.0):
    req = urllib.request.Request(
        url, data=json.dumps(obj).encode(),
        headers={"Content-Type": "application/json", "Accept": "*/*", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _hg_token_to_session(hg_token: str) -> dict:
    """鹰角通行证 token -> oauth2 code -> 森空岛 cred + sign token，并存盘"""
    g = _post_json(AS_BASE + "/user/oauth2/v2/grant",
                   {"token": hg_token, "appCode": APP_CODE, "type": 0})
    if g.get("status") != 0:
        raise LoginError(f'OAuth 授权失败: {g.get("msg") or g}')
    code = (g.get("data") or {}).get("code")

    c = _post_json(SKLAND_BASE + "/api/v1/user/auth/generate_cred_by_code",
                   {"kind": 1, "code": code})
    if c.get("code") != 0:
        raise LoginError(f'换 cred 失败: {c.get("code")} {c.get("message")}')

    d = c.get("data") or {}
    sess = load_session()
    sess.update({"cred": d.get("cred"), "token": d.get("token") or sess.get("token") or TOKEN,
                 "did": sess.get("did") or DID, "hg_token": hg_token})
    save_session(sess)
    return {"session": sess, "raw": d}


def login_by_token(hg_token: str) -> dict:
    """用鹰角通行证 token 换取森空岛 cred + 签名 token，并存盘"""
    return _hg_token_to_session(hg_token.strip())


def load_session_from_text(raw: str) -> dict | None:
    """解析粘贴的会话凭证，支持 JSON / key=value / 逗号分隔；无法识别返回 None。
    返回 None 表示输入不是会话凭证，应尝试当作鹰角通行证 token 处理。"""
    raw = (raw or "").strip()
    if not raw:
        return None
    cred = token = did = ""
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict):
            cred = str(obj.get("cred") or "")
            token = str(obj.get("token") or "")
            did = str(obj.get("did") or "")
    except Exception:
        pass
    if not (cred and token):
        parts = [p.strip() for p in re.split(r"[,，&;\s]+", raw) if p.strip()]
        kv = {}
        for p in parts:
            m = re.match(r"^(cred|token|did)\s*[:=]\s*(.+)$", p, re.I)
            if m:
                kv[m.group(1).lower()] = m.group(2).strip().strip('"\'')
        if kv:
            cred, token, did = kv.get("cred", ""), kv.get("token", ""), kv.get("did", "")
        elif len(parts) == 3 and all("=" not in p and ":" not in p for p in parts):
            cred, token, did = parts
    if not (cred and token):
        return None
    existing = load_session()
    out = {"cred": cred, "token": token, "did": did or existing.get("did") or DID}
    if existing.get("hg_token"):
        out["hg_token"] = existing["hg_token"]
    return out


def saved_hg_token() -> str:
    """读取本地已保存的鹰角通行证 token（用于免验证码刷新会话）"""
    return load_session().get("hg_token") or ""


def login_by_password(phone: str, password: str) -> dict:
    """鹰角账号 手机号+密码登录"""
    r = _post_json(AS_BASE + "/user/auth/v1/token_by_phone_password",
                   {"phone": phone, "password": password})
    if r.get("status") != 0:
        raise LoginError(f'登录失败: {r.get("msg") or r}')
    hg_token = (r.get("data") or {}).get("token")
    if not hg_token:
        raise LoginError(f'登录响应里没有 token: {str(r)[:300]}')
    return _hg_token_to_session(hg_token)


def send_phone_code(phone: str, type_: int = 2) -> dict:
    """发送短信验证码。type: 1=登录 2=登录或注册（H5 用的 2）"""
    return _post_json(AS_BASE + "/general/v1/send_phone_code",
                      {"phone": phone, "type": type_})


def login_by_phone_code(phone: str, code: str) -> dict:
    """鹰角账号 手机号+验证码登录"""
    r = _post_json(AS_BASE + "/user/auth/v2/token_by_phone_code",
                   {"phone": phone, "code": code, "appCode": APP_CODE})
    if r.get("status") != 0:
        raise LoginError(f'验证码登录失败: {r.get("msg") or r}')
    hg_token = (r.get("data") or {}).get("token")
    if not hg_token:
        raise LoginError(f'登录响应里没有 token: {str(r)[:300]}')
    return _hg_token_to_session(hg_token)


def candidate_dates(detail: dict):
    """availableDates 为空时，从活动信息解析候选日期（YYYY-MM-DD 列表）。
    优先 firstSessionStartAtTs ~ lastSessionStartAtTs，没有就退 displayStartAtTs ~ displayEndAtTs。"""
    def _d(ts):
        try:
            return datetime.fromtimestamp(int(ts), CST).date()
        except Exception:
            return None

    a, b = _d(detail.get("firstSessionStartAtTs")), _d(detail.get("lastSessionStartAtTs"))
    if not (a and b):
        a, b = _d(detail.get("displayStartAtTs")), _d(detail.get("displayEndAtTs"))
    if not (a and b) or b < a:
        return []
    out, cur = [], a
    while cur <= b:
        out.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    return out


def ts2str(ts) -> str:
    try:
        return datetime.fromtimestamp(int(ts), CST).strftime("%m-%d %H:%M:%S")
    except Exception:
        return str(ts)


NTP_HOSTS = ["ntp.aliyun.com", "ntp1.aliyun.com", "cn.pool.ntp.org",
             "ntp.tuna.tsinghua.edu.cn", "time.cloudflare.com"]


def ntp_query(host: str, timeout: float = 3.0):
    """SNTP 单包查询（RFC 4330）。返回 (offset, rtt)：
    offset = NTP时间 - 本地时间（已用收发中点抵消 RTT）"""
    infos = socket.getaddrinfo(host, 123, socket.AF_INET, socket.SOCK_DGRAM)
    ip = infos[0][4][0]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t0 = time.time()
        s.sendto(b"\x1b" + 47 * b"\0", (ip, 123))
        data, _ = s.recvfrom(1024)
        t3 = time.time()
    if len(data) < 48:
        raise OSError("NTP 回复太短")
    secs, frac = struct.unpack("!II", data[40:48])
    if secs == 0:
        raise OSError("NTP 时间戳无效")
    server = secs - 2208988800 + frac / 4294967296.0
    return server - (t0 + t3) / 2.0, t3 - t0


def ntp_sync(hosts=None, timeout: float = 3.0, tries: int = 2):
    """依次试 NTP 服务器，返回 (host, offset, rtt) 或 None"""
    for host in (hosts or NTP_HOSTS):
        for _ in range(tries):
            try:
                off, rtt = ntp_query(host, timeout)
                return host, off, rtt
            except Exception:
                continue
    return None


def sync_time(c: Client, act: dict, midpoint: float | None = None):
    """用活动详情里的 serverTimeMs 校时"""
    stm = act.get("serverTimeMs")
    if stm:
        base = midpoint if midpoint is not None else time.time()
        c.offset = float(stm) / 1000.0 - base
        print(f"[*] 服务器时间 {ts2str(float(stm)/1000)}（偏移 {c.offset:+.2f}s）")


def pick_sessions(c: Client, activity_id: str, date: str, want_ids=None):
    """取某天的场次 → 返回 [(sessionId, remain, selectable, startAtTs)]"""
    r = c.sessions(activity_id, date)
    if r.get("code") != 0:
        print("[!] 查场次失败:", r.get("code"), r.get("message"))
        return []
    data = r.get("data") or {}
    print(f"[*] {date}: 账号限 {data.get('accountLimit')} / 场次限 {data.get('sessionLimit')}"
          f" / 已占 {data.get('occupiedCount')}")
    out = []
    for s in data.get("sessions", []):
        sid = str(s.get("sessionId"))
        out.append(dict(sessionId=sid, remain=s.get("remain"), selectable=s.get("selectable"),
                        startAtTs=s.get("startAtTs")))
    if want_ids:
        want = set(map(str, want_ids))
        out = [x for x in out if x["sessionId"] in want]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--activity", default="", help="activityId")
    ap.add_argument("--list", action="store_true", help="列出可约活动")
    ap.add_argument("--date", default="auto", help="日期 YYYY-MM-DD，或 auto（取 availableDates 的第一个）")
    ap.add_argument("--sessions", default="auto", help="sessionId 列表(逗号分隔)，或 auto")
    ap.add_argument("--count", type=int, default=1, help="每个场次约几人（受 sessionLimit 限制）")
    ap.add_argument("--at", default="", help='"auto"=用 reserveStartAtTs；或本地时间 "YYYY-MM-DD HH:MM:SS"；空=立刻')
    ap.add_argument("--interval", type=float, default=0.35, help="重试间隔（秒）")
    ap.add_argument("--duration", type=float, default=300, help="最长抢多久（秒）")
    ap.add_argument("--info", action="store_true", help="只打印活动信息")
    ap.add_argument("--dry-run", action="store_true", help="只做 GET / 打印签名，不下单")
    ap.add_argument("--ntp", action="store_true", help="用 NTP（UDP 123）校时，替代 serverTimeMs 校时")
    a = ap.parse_args()

    c = Client()

    if a.list:
        r = c.activities(1)
        if r.get("code") != 0:
            print("[!] 活动列表失败:", r); return 1
        for x in (r.get("data") or {}).get("activities", []):
            print(f'{x.get("activityId")}  {x.get("status"):32} {x.get("name")}')
            print(f'    展示: {ts2str(x.get("displayStartAtTs"))} ~ {ts2str(x.get("displayEndAtTs"))}')
        return 0

    if not a.activity:
        print("需要 --activity，或用 --list 查看活动"); return 2

    # 1) 活动详情（顺便校时：用收发中点抵消 RTT）
    t_mid0 = time.time()
    r = c.activity(a.activity)
    t_mid1 = time.time()
    if r.get("code") != 0:
        print("[!] 活动详情失败:", r)
        return 1
    act = r["data"]
    sync_time(c, act, (t_mid0 + t_mid1) / 2)
    if a.ntp:
        res = ntp_sync()
        if res:
            host, off, rtt = res
            c.offset = off
            print(f"[*] NTP 校时 {host}: 偏移 {off:+.3f}s, rtt {rtt*1000:.0f}ms")
        else:
            print("[!] NTP 校时失败，沿用 serverTimeMs 的偏移")
    print(f"[*] 活动: {act.get('name')}")
    print(f"[*] 状态: {act.get('status')}  reserveStart={ts2str(act.get('reserveStartAtTs'))}"
          f"  remainStock={act.get('remainStock')}  precheck={act.get('precheck')}")
    if a.info:
        print(json.dumps({k: v for k, v in act.items() if k not in ("detail", "rules")},
                         ensure_ascii=False, indent=2)[:4000])
        return 0

    # 2) 解析日期
    date = a.date
    if date == "auto":
        av = act.get("availableDates") or []
        if not av:
            print("[!] availableDates 为空"); return 1
        date = datetime.fromtimestamp(int(av[0]), CST).strftime("%Y-%m-%d")
    print("[*] 目标日期:", date)

    # 3) 场次
    sessions = []
    if a.sessions != "auto":
        sessions = pick_sessions(c, a.activity, date, a.sessions.split(","))
    else:
        sessions = pick_sessions(c, a.activity, date)

    if not sessions:
        print("[!] 没找到可用场次"); return 1

    auto_pick = a.sessions == "auto"

    def choose():
        """auto 模式下每次挑 still-alive 的场次"""
        cand = [s for s in sessions if s.get("_alive", True)]
        if not cand:
            return None
        if auto_pick:
            cand.sort(key=lambda x: (not x.get("selectable"), -(x.get("remain") or 0)))
        return cand[0]

    # 4) 定时间
    target = 0.0
    if a.at == "auto":
        target = float(act.get("reserveStartAtTs") or 0)
    elif a.at:
        target = datetime.strptime(a.at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=CST).timestamp()
    if target:
        left = target - (time.time() + c.offset)
        print(f"[*] 开抢时刻: {ts2str(target)}  ({left:+.1f}s)")
        # 目标前 2 秒刷新一次场次（看剩余）
        while True:
            left = target - (time.time() + c.offset)
            if left <= 2.0:
                break
            print(f"    ...还差 {left:.0f}s", end="\r", flush=True)
            time.sleep(min(left - 2.0, 5.0))
        print("    [*] 进入最后待命")
        if auto_pick:
            try:
                sessions[:] = pick_sessions(c, a.activity, date) or sessions
            except Exception:
                pass
        while True:
            left = target - (time.time() + c.offset)
            if left <= 0:
                break
            time.sleep(0.01 if left < 0.2 else 0.05)

    # 5) 开抢
    t0 = time.time()
    n = 0
    while time.time() - t0 < a.duration:
        s = choose()
        if s is None:
            print("[x] 没有可选场次了")
            return 1
        payload = [{"sessionId": s["sessionId"], "count": a.count}]
        n += 1
        if a.dry_run:
            print(f"[dry] POST /api/v1/ticket/order {payload}")
            return 0
        r = c.create_order(a.activity, payload)
        code = r.get("code")
        msg = r.get("message") or MSG.get(code, "")
        print(f"[{n:03d}] {(time.time()-t0):6.2f}s  session={s['sessionId']}  code={code}  {msg}")
        if code == CODE_OK:
            order_no = (r.get("data") or {}).get("orderNo")
            print(f"\n[√] 预约成功!  orderNo={order_no}")
            print("    ", json.dumps(r.get("data"), ensure_ascii=False)[:300])
            with open(os.path.join(BASE_DIR, "skland_order_result.json"), "w") as f:
                json.dump(r, f, ensure_ascii=False)
            return 0
        if code == CODE_SOLD_OUT:
            s["_alive"] = False
            continue
        if code in (CODE_ACCOUNT_LIMIT, CODE_UNAVAILABLE, CODE_USER_BANNED):
            print("[x] 终止:", msg)
            return 1
        if code == CODE_NOT_START:
            time.sleep(min(a.interval, 0.1))
            continue
        if code == CODE_BUSY:
            time.sleep(a.interval + random.uniform(0, 0.15))
            continue
        # 其它错误（例如 10004 token 过期）：打印后稍等再试
        time.sleep(a.interval)
    print("[x] 超时未成功")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
