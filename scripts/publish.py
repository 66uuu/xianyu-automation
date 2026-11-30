# -*- coding: utf-8 -*-
"""一句话上新：读取商品 brief.json，校验素材后调用 goofish 发布。

用法：
  python publish.py --brief "products\\AI漫剧工作流\\brief.json" --dry-run
  python publish.py --brief "products\\AI漫剧工作流\\brief.json" --publish

brief.json 字段：
  title       商品标题（必填，30 字内）
  desc        商品描述（必填）
  price       价格（必填）
  images      图片路径数组（相对 brief 所在目录，1-9 张）
  delivery    包邮 / 按距离计费 / 一口价 / 无需邮寄（默认 无需邮寄）
  original_price  可选
  post_price      可选，一口价邮费
  category_json   可选，goofish 类目 DTO
  location_json   可选，goofish 地址 DTO
"""
import argparse
import os
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_PATH = BASE_DIR / "data" / "publish.log"
CHECKER = BASE_DIR / "scripts" / "sanitize_check.py"
STAGING_DIR = BASE_DIR / "data" / "publish_staging"
GOOFISH = os.environ.get("GOOFISH_EXE", "goofish")


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def parse_json(text):
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return json.loads(text[i:])
            except json.JSONDecodeError:
                continue
    return None


def sanitize_check(path):
    """调用脱敏检查，返回 (通过与否, 输出)。"""
    p = subprocess.run(
        [sys.executable, str(CHECKER), "--check", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    return p.returncode == 0, ((p.stdout or "") + (p.stderr or "")).strip()


def strip_exif(images):
    """把待发布图片复制到 staging 并去掉 EXIF / 文本块，返回新路径。"""
    from PIL import Image

    if STAGING_DIR.exists():
        for f in STAGING_DIR.iterdir():
            if f.is_file():
                f.unlink()
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for src in images:
        src_p = Path(src)
        dst = STAGING_DIR / src_p.name
        with Image.open(src_p) as im:
            im.load()
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGB")
            if src_p.suffix.lower() in (".jpg", ".jpeg"):
                im.save(dst, "JPEG", quality=92, optimize=True)
            else:
                im.save(dst, "PNG", optimize=True)
        out.append(str(dst))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brief", required=True)
    ap.add_argument("--publish", action="store_true", help="真正发布；不加只做校验")
    ap.add_argument("--dry-run", action="store_true", help="只校验并打印命令")
    args = ap.parse_args()

    brief_path = Path(args.brief).resolve()
    if not brief_path.exists():
        print(f"brief 不存在：{brief_path}")
        return 2
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    folder = brief_path.parent

    title = str(brief.get("title", "")).strip()
    desc = str(brief.get("desc", "")).strip()
    price = brief.get("price")
    if not title or not desc or price is None:
        print("brief 缺少 title / desc / price")
        return 2
    if len(title) > 30:
        print(f"警告：标题 {len(title)} 字，超过闲鱼建议的 30 字")

    images = []
    for item in brief.get("images", []):
        p = (folder / item).resolve()
        if not p.exists():
            print(f"图片不存在：{p}")
            return 2
        images.append(str(p))
    if not 1 <= len(images) <= 9:
        print("图片数量必须是 1-9 张")
        return 2

    # 强制脱敏闸门：素材目录 + 交付 ZIP 都必须 0 命中
    ok, detail = sanitize_check(folder)
    if not ok:
        log("商品素材目录未通过脱敏检查，禁止发布。\n" + detail[:1000])
        return 3
    log("脱敏检查：商品素材目录 0 命中")

    delivery_zip = str(brief.get("delivery_zip") or "").strip()
    if delivery_zip:
        zip_path = (folder / delivery_zip).resolve()
        if not zip_path.exists():
            log(f"交付包不存在：{zip_path}")
            return 2
        ok, detail = sanitize_check(zip_path)
        if not ok:
            log("交付包未通过脱敏检查，禁止发布。\n" + detail[:1000])
            return 3
        log("脱敏检查：交付包 0 命中")

    if brief.get("image_text_reviewed") is not True:
        if args.publish:
            log("图片文字尚未人工确认（brief.image_text_reviewed 不为 true），禁止发布")
            return 4
        log("提醒：图片文字尚未人工确认，--publish 会被拒绝")

    if args.publish:
        images = strip_exif(images)
        log(f"已生成去 EXIF 发布副本：{STAGING_DIR}")

    cmd = [str(GOOFISH), "item", "publish", title, desc, *images, str(price),
           "--delivery", str(brief.get("delivery", "无需邮寄"))]
    if brief.get("original_price"):
        cmd += ["--original-price", str(brief["original_price"])]
    if brief.get("post_price"):
        cmd += ["--post-price", str(brief["post_price"])]
    if brief.get("category_json"):
        cmd += ["--category-json", json.dumps(brief["category_json"], ensure_ascii=False)]
    if brief.get("location_json"):
        cmd += ["--location-json", json.dumps(brief["location_json"], ensure_ascii=False)]
    cmd += ["--format", "json"]

    log(f"商品：{title} | 价格：{price} | 图片：{len(images)} 张")
    for p in images:
        log(f"  - {Path(p).name}")

    if not args.publish:
        log("DRY-RUN：未发布。确认后加 --publish")
        return 0

    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=600)
    out = (p.stdout or "").strip()
    err = (p.stderr or "").strip()
    data = parse_json(out) if out else None

    if p.returncode != 0 or not isinstance(data, dict) or not data.get("ok"):
        log(f"发布失败：code={p.returncode} {err or out[:400]}")
        return 1

    receipt = {
        "published_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "item_id": data.get("item_id"),
        "title": data.get("title"),
        "price": data.get("price"),
        "cat_name": data.get("cat_name"),
        "status": data.get("status"),
        "images": [Path(x).name for x in images],
    }
    (folder / "上架回执.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    brief["last_publish"] = receipt
    brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"发布成功：item_id={receipt['item_id']} 类目={receipt['cat_name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
