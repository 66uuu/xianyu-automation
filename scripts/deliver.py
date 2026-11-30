# -*- coding: utf-8 -*-
"""一键交付：把做好的效果图发给闲鱼买家。

用法：
  python scripts/deliver.py --nick "买家昵称" --images "图1.jpg" "图2.jpg"
  python scripts/deliver.py --cid 123456 --images "图1.jpg" --text "自定义话术"
  python scripts/deliver.py --nick "买家昵称" --images "图1.jpg" --dry-run

说明：图片会先上传到闲鱼媒体库，再以聊天图片发送；交付是手动触发，不做全自动。
"""
import argparse
import os
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_PATH = BASE_DIR / "data" / "delivery.log"
GOOFISH = os.environ.get("GOOFISH_EXE", "goofish")

DEFAULT_TEXT = "效果图已出，共 {n} 张，请查收～\n每单含 1 次免费修改，有需要直接说；满意的话麻烦确认收货，谢谢！"


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(args, timeout=240):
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
    code, out, err = run(["message", "list-chats", "--format", "json"], timeout=300)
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nick")
    ap.add_argument("--cid")
    ap.add_argument("--toid")
    ap.add_argument("--images", nargs="+", required=True)
    ap.add_argument("--text")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.nick and not args.cid:
        print("请提供 --nick 或 --cid")
        return 2

    images = [Path(p) for p in args.images]
    missing = [str(p) for p in images if not p.exists()]
    if missing:
        print("图片不存在：" + "；".join(missing))
        return 2

    chat = find_chat(nick=args.nick, cid=args.cid)
    cid = str(chat["session_id"])
    toid = str(args.toid or chat["peer_user_id"])
    nick = chat.get("peer_nick", "")
    log(f"交付对象：{nick} cid={cid} toid={toid} 图片 {len(images)} 张")

    if args.dry_run:
        log("DRY-RUN：不发送，仅校验完成")
        return 0

    receipts = []
    for p in images:
        code, out, err = run(["media", "upload", str(p), "--format", "json"], timeout=300)
        data = parse_json(out) if out else None
        if code != 0 or not isinstance(data, dict) or not data.get("url"):
            log(f"上传失败：{p.name} code={code} {err or out[:200]}")
            return 1
        receipts.append(data)
        log(f"已上传：{p.name} -> {data['width']}x{data['height']}")

    text = args.text or DEFAULT_TEXT.format(n=len(receipts))
    code, out, err = run(["message", "send", cid, toid, "--text", text, "--format", "json"])
    if code != 0:
        log(f"文字发送失败：code={code} {err or out[:200]}")
        return 1
    log("文字已发送")

    for data in receipts:
        code, out, err = run([
            "message", "send", cid, toid, "--kind", "image",
            "--image-url", data["url"],
            "--image-width", str(data["width"]),
            "--image-height", str(data["height"]),
            "--format", "json",
        ])
        if code != 0:
            log(f"图片发送失败：code={code} {err or out[:200]}")
            return 1
        log(f"图片已发送：{data['url']}")

    log("交付完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
