# -*- coding: utf-8 -*-
"""手动补发交付链接：买家付款后没说话、机器人没触发时，用这条命令一键发。

用法：
  python scripts/send_link.py --slug demo --nick "买家昵称" --dry-run
  python scripts/send_link.py --slug demo --nick "买家昵称"
  python scripts/send_link.py --cid 123456

按 --slug 发送对应商品的交付话术和当前网盘链接。
"""
import argparse
import os
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "autoreply_config.json"
LOG_PATH = BASE_DIR / "data" / "send_link.log"
GOOFISH = os.environ.get("GOOFISH_EXE", "goofish")


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=300):
    p = subprocess.run(
        [str(GOOFISH), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def parse_json(text):
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return json.loads(text[i:])
            except json.JSONDecodeError:
                continue
    return None


def find_chat(nick=None, cid=None):
    code, out, err = run(["message", "list-chats", "--format", "json"])
    data = parse_json(out) if out else None
    if not isinstance(data, dict) or "sessions" not in data:
        raise RuntimeError(f"读取会话失败：{code} {err or out[:200]}")
    sessions = [
        s for s in data["sessions"]
        if s.get("session_type") in (0, 1) and str(s.get("peer_nick", "")).strip()
    ]
    if cid:
        for s in sessions:
            if str(s.get("session_id")) == str(cid):
                return s
        raise RuntimeError(f"未找到会话 cid={cid}")
    matches = [s for s in sessions if s.get("peer_nick") == nick]
    if not matches:
        matches = [s for s in sessions if nick and nick in s.get("peer_nick", "")]
    if not matches:
        raise RuntimeError(f"未找到买家昵称：{nick}")
    if len(matches) > 1:
        names = "、".join(f"{s['peer_nick']}({s['session_id']})" for s in matches[:6])
        raise RuntimeError(f"昵称匹配到多个会话，请改用 --cid：{names}")
    return matches[0]


def build_message(slug):
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    links = cfg.get("delivery_links", {})
    rule = next(
        (r for r in cfg.get("product_rules", {}).get(slug, []) if r.get("name") == f"{slug}_paid"),
        None,
    )
    if not rule:
        raise RuntimeError(f"配置里找不到 {slug}_paid 规则")
    return rule["reply"].format(**links), links.get(slug, "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nick")
    ap.add_argument("--cid")
    ap.add_argument("--toid")
    ap.add_argument("--slug", default="demo", help="商品 slug")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.nick and not args.cid:
        print("请提供 --nick 或 --cid")
        return 2

    message, link = build_message(args.slug)
    if not link:
        print(f"配置里没有 delivery_links.{args.slug}，请先运行 refresh_delivery.py")
        return 2

    chat = find_chat(nick=args.nick, cid=args.cid)
    cid = str(chat["session_id"])
    toid = str(args.toid or chat["peer_user_id"])
    nick = chat.get("peer_nick", "")
    log(f"交付对象：{nick} cid={cid} toid={toid}")

    if args.dry_run:
        log("DRY-RUN 将发送：")
        print(message)
        return 0

    code, out, err = run(["message", "send", cid, toid, "--text", message, "--format", "json"])
    if code != 0:
        log(f"发送失败：code={code} {err or out[:300]}")
        return 1
    log(f"交付链接已发送给 {nick}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
