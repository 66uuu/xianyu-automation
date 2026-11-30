# -*- coding: utf-8 -*-
"""闲鱼关键词监控：调用 goofish search items，去重后落盘，可选 Webhook 通知。"""
import argparse
import json
import os
import re
import subprocess
from datetime import datetime

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(BASE, "config.json")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def safe_name(s):
    return re.sub(r"[^\w\u4e00-\u9fff-]+", "_", s).strip("_")[:40] or "kw"


def parse_price(s):
    if not s:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(s).replace(",", ""))
    return float(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser(description="闲鱼关键词监控")
    ap.add_argument("--keyword", action="append", default=[], help="临时关键词，可重复")
    ap.add_argument("--limit", type=int, default=None, help="每个关键词抓取条数")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写数据")
    args = ap.parse_args()

    cfg = load_json(CONFIG, {})
    keywords = [k.strip() for k in (args.keyword or cfg.get("keywords", [])) if str(k).strip()]
    if not keywords:
        print("没有配置关键词：请在 config.json 的 keywords 中填入，或用 --keyword 临时指定。")
        return 0

    data_dir = os.path.join(BASE, cfg.get("output_dir", "data"))
    seen_path = os.path.join(data_dir, "seen.json")
    seen = load_json(seen_path, {})
    exe = cfg.get("goofish_exe") or "goofish"
    limit = args.limit or int(cfg.get("limit", 20))
    pages = int(cfg.get("pages", 1))
    max_price = cfg.get("max_price")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    new_all = []

    for kw in keywords:
        cmd = [exe, "search", "items", kw, "--limit", str(limit),
               "--pages", str(pages), "--format", "json"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=int(cfg.get("timeout_sec", 180)))
        except Exception as e:
            print(f"[{kw}] 调用失败：{e}")
            continue
        if r.returncode != 0:
            print(f"[{kw}] 退出码 {r.returncode}：{(r.stderr or '')[:200]}")
            continue
        try:
            data = json.loads(r.stdout)
        except Exception:
            print(f"[{kw}] 输出不是 JSON：{r.stdout[:200]}")
            continue

        items = data.get("items", [])
        matched = []
        for it in items:
            p = parse_price(it.get("price"))
            if max_price is not None and p is not None and p > float(max_price):
                continue
            matched.append(it)
        new = [it for it in matched if str(it.get("item_id")) not in seen]
        new_all.extend(new)
        print(f"[{kw}] 抓取={len(items)} 命中={len(matched)} 新增={len(new)}")

        if args.dry_run:
            for it in new[:5]:
                print("  ", it.get("price"), it.get("title", "")[:40], it.get("location"), it.get("url"))
            continue

        save_json(os.path.join(data_dir, f"search_{safe_name(kw)}_{ts}.json"), data)
        with open(os.path.join(data_dir, "items.jsonl"), "a", encoding="utf-8") as f:
            for it in new:
                f.write(json.dumps({"keyword": kw, "fetched_at": now, **it}, ensure_ascii=False) + "\n")
        for it in new:
            seen[str(it.get("item_id"))] = {
                "first_seen": now, "keyword": kw, "title": it.get("title"),
                "price": it.get("price"), "url": it.get("url"),
            }

    if not args.dry_run:
        save_json(seen_path, seen)

    webhook = cfg.get("webhook_url")
    if new_all and webhook:
        import urllib.request
        payload = json.dumps({"text": f"闲鱼监控：{len(new_all)} 条新结果", "items": new_all[:20]},
                             ensure_ascii=False).encode("utf-8")
        try:
            req = urllib.request.Request(webhook, data=payload,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            print("webhook 已发送")
        except Exception as e:
            print("webhook 失败：", e)

    print(f"完成：新增 {len(new_all)} 条" + ("（dry-run 未落盘）" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
