# -*- coding: utf-8 -*-
"""刷新数字交付链接：把所有带 delivery_zip 的商品包上传到 gofile，更新自动回复链接。

由计划任务每周运行一次，避免 gofile 免费空间 10 天不活跃被清理。
用法：python scripts/refresh_delivery.py
"""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PRODUCTS_DIR = BASE_DIR / "products"
CONFIG_PATH = BASE_DIR / "autoreply_config.json"
LOG_PATH = BASE_DIR / "data" / "delivery_refresh.log"
CHECKER = BASE_DIR / "scripts" / "sanitize_check.py"


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def curl(args, timeout=180):
    p = subprocess.run(["curl.exe", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def upload_zip(zip_path):
    code, out, err = curl(["-sS", "--max-time", "30", "https://api.gofile.io/servers"], timeout=60)
    if code != 0:
        raise RuntimeError(f"获取 gofile 服务器失败：{err or out}")
    server = json.loads(out)["data"]["servers"][0]["name"]
    code, out, err = curl(
        ["-sS", "--max-time", "180", "-F", f"file=@{zip_path}",
         f"https://{server}.gofile.io/contents/uploadfile"],
        timeout=240,
    )
    if code != 0:
        raise RuntimeError(f"上传失败：{err or out}")
    page = json.loads(out)["data"]["downloadPage"]
    if not page.startswith("https://gofile.io/d/"):
        raise RuntimeError(f"上传结果异常：{page}")
    return page


def main():
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    links = cfg.setdefault("delivery_links", {})
    updated = 0
    for brief_path in sorted(PRODUCTS_DIR.glob("*/brief.json")):
        brief = json.loads(brief_path.read_text(encoding="utf-8"))
        slug = brief.get("slug")
        rel_zip = str(brief.get("delivery_zip") or "").strip()
        if not slug or not rel_zip:
            continue
        zip_path = brief_path.parent / rel_zip
        if not zip_path.exists():
            log(f"[{slug}] 交付包不存在：{zip_path}")
            continue
        check = subprocess.run(
            [sys.executable, str(CHECKER), "--check", str(zip_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        if check.returncode != 0:
            log(f"[{slug}] 脱敏未通过，跳过：\n" + (check.stdout or "")[:600])
            continue
        try:
            page = upload_zip(zip_path)
        except Exception as e:  # noqa: BLE001
            log(f"[{slug}] 刷新失败：{e}")
            continue
        links[slug] = page
        brief["delivery_link"] = page
        brief["auto_delivery"] = "auto_reply"
        brief["delivery_link_updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"[{slug}] 链接已更新：{page}")
        updated += 1

    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"本轮更新 {updated} 个产品")
    return 0 if updated else 1


if __name__ == "__main__":
    sys.exit(main())
