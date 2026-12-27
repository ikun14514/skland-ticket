#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skland_notify.py — Server酱 Max (SCMax) 推送

文档: https://doc.max.ft07.com/api/send.md
    POST https://<uid>.max.ft07.com/v1/send
    Authorization: Bearer scx-<uid>-<24位base62>

SendKey 来源（按顺序）:
  1) 环境变量 SERVERCHAN_SENDKEY
  2) 本地文件 skland_notify.json: {"sendkey": "scx-..."}   (已在 .gitignore)

用法:
  python3 skland_notify.py --test
  python3 skland_notify.py --title "标题" --desp "内容"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SENDKEY_ENV = "SERVERCHAN_SENDKEY"
KEY_FILE = os.path.join(BASE_DIR, "skland_notify.json")


def get_sendkey() -> str:
    """从环境变量或本地 skland_notify.json 读 SendKey；没有返回 ''"""
    k = (os.environ.get(SENDKEY_ENV) or "").strip()
    if k:
        return k
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            return (json.load(f).get("sendkey") or "").strip()
    except Exception:
        return ""


def save_sendkey(key: str):
    """把 SendKey 存进本地 skland_notify.json（不入 git）"""
    with open(KEY_FILE, "w", encoding="utf-8") as f:
        json.dump({"sendkey": key.strip()}, f, ensure_ascii=False, indent=1)
    try:
        os.chmod(KEY_FILE, 0o600)
    except Exception:
        pass


def parse_uid(key: str) -> str:
    """scx-<uid>-<24位base62> → uid"""
    m = re.match(r"^scx-(\d+)-[0-9A-Za-z]+$", key.strip())
    if not m:
        raise ValueError("SendKey 格式不对，应为 scx-<uid>-<24位base62>")
    return m.group(1)


def scmax_send(title: str, desp: str = "", short: str | None = None,
               tags=None, timeout: float = 10.0) -> dict:
    """发一条 Server酱 Max 推送。返回 {"ok": bool, "status": int, "body": str}"""
    key = get_sendkey()
    if not key:
        return {"ok": False, "status": 0, "body": "未配置 SERVERCHAN_SENDKEY / skland_notify.json"}

    uid = parse_uid(key)
    url = f"https://{uid}.max.ft07.com/v1/send"

    payload = {"title": (title or "")[:100], "desp": (desp or "")[:32000]}
    if short:
        payload["short"] = short[:200]
    if tags:
        tags = tags.split("|") if isinstance(tags, str) else list(tags)
        payload["tags"] = [t for t in tags if t][:10]

    req = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            return {"ok": True, "status": r.status, "body": body}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        return {"ok": False, "status": e.code, "body": body,
                "retry_after": e.headers.get("Retry-After")}
    except Exception as e:
        return {"ok": False, "status": 0, "body": repr(e)}


def notify(title: str, desp: str = "", **kw) -> dict:
    """永不抛异常的版本（给 TUI / monitor 用）"""
    try:
        return scmax_send(title, desp, **kw)
    except Exception as e:
        return {"ok": False, "status": 0, "body": repr(e)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Server酱 Max 测试推送")
    ap.add_argument("--test", action="store_true", help="发一条测试推送")
    ap.add_argument("--title", default="", help="标题")
    ap.add_argument("--desp", default="", help="正文 (Markdown)")
    a = ap.parse_args()

    if a.test:
        a.title = a.title or "森空岛 TUI 测试推送"
        a.desp = a.desp or "### Server酱 Max 接入成功 ✅\n\n这是一条来自 `skland_notify.py --test` 的测试消息。"

    if not a.title:
        ap.print_help()
        return 2

    r = scmax_send(a.title, a.desp)
    print(("OK  " if r.get("ok") else "FAIL"), r.get("status"), r.get("body", "")[:300])
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
