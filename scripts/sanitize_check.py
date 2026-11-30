# -*- coding: utf-8 -*-
"""脱敏检查与清理：扫描文件夹或 ZIP 中的个人信息，发布前必须通过。

用法：
  python sanitize_check.py --check "products\\AI漫剧工作流"
  python sanitize_check.py --check "products\\AI漫剧工作流\\交付包\\xxx.zip"
  python sanitize_check.py --clean "输入.zip" --out "输出_脱敏.zip"

检查范围：md/txt/json/html/css/js/py/ps1/bat/cmd/yml/ini/csv，以及文件名。
图片不直接识别文字，发布图片必须由已脱敏的 HTML 生成，并去掉 EXIF。
"""
import argparse
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

TEXT_EXT = {".md", ".txt", ".json", ".html", ".css", ".js", ".py", ".ps1",
            ".bat", ".cmd", ".yml", ".yaml", ".ini", ".csv"}

# 以下均为示例值，使用前请替换成你自己的敏感词（真实姓名、闲鱼号、Windows 用户名等）
PATTERNS = [
    ("真实姓名", re.compile(r"示例姓名")),
    ("闲鱼号", re.compile(r"xy1234567890")),
    ("Windows用户名", re.compile(r"\bExampleUser\b")),
    ("用户目录", re.compile(r"[A-Za-z]:[\\/]Users[\\/](ExampleUser|Administrator)")),
    ("桌面路径", re.compile(r"[A-Za-z]:\\YourFiles\\Desktop|D:\\YourWorkDir|D:\\YourTools")),
    ("手机号", re.compile(r"(?<![0-9A-Za-z])1[3-9]\d{9}(?![0-9A-Za-z])")),
    ("GitHub用户名", re.compile(r"\bexample-github\b")),
    ("APIKey", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("敏感字段", re.compile(r"(?i)(api[_-]?key|cookie|access[_-]?token|secret)\s*[:=]\s*\S+")),
    ("邮箱", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("局域网IP", re.compile(r"192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+")),
]

REPLACEMENTS = [
    (re.compile(r"示例姓名"), "User"),
    (re.compile(r"xy1234567890"), "XianyuID"),
    (re.compile(r"\bExampleUser\b"), "User"),
    (re.compile(r"([A-Za-z]:[\\/]Users[\\/])(ExampleUser|Administrator)"), r"\1User"),
    (re.compile(r"[A-Za-z]:\\YourFiles\\Desktop\\YourWorkDir"), "<工作流根目录>"),
    (re.compile(r"[A-Za-z]:\\YourFiles\\Desktop\\Output"), "<输出目录>"),
    (re.compile(r"[A-Za-z]:\\YourFiles\\Desktop"), "<桌面>"),
    (re.compile(r"D:\\YourWorkDir"), "<工作流根目录>"),
    (re.compile(r"D:\\YourTools"), "<工具目录>"),
    (re.compile(r"D:\\ComfyUI"), "<ComfyUI目录>"),
    (re.compile(r"\bexample-github\b"), "GitHubUser"),
    (re.compile(r"sk-[A-Za-z0-9]{16,}"), "<API_KEY>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<邮箱>"),
    (re.compile(r"192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+"), "<局域网IP>"),
]


def scan_text(name, text):
    hits = []
    for label, pat in PATTERNS:
        for m in pat.finditer(text):
            s = max(0, m.start() - 30)
            e = min(len(text), m.end() + 30)
            hits.append((name, label, text[s:e].replace("\n", " ")))
    return hits


def scan_folder(folder):
    hits = []
    for p in sorted(Path(folder).rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(folder))
        for label, pat in PATTERNS:
            if pat.search(rel):
                hits.append((rel, label, "文件名：" + rel))
        if p.suffix.lower() not in TEXT_EXT:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        hits.extend(scan_text(rel, text))
    return hits


def scan_zip(zip_path):
    hits = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename
            for label, pat in PATTERNS:
                if pat.search(name):
                    hits.append((name, label, "文件名：" + name))
            if Path(name).suffix.lower() not in TEXT_EXT:
                continue
            try:
                text = z.read(info).decode("utf-8", errors="ignore")
            except Exception:
                continue
            hits.extend(scan_text(name, text))
    return hits


def clean_folder(src, dst):
    src, dst = Path(src), Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    changed = 0
    for p in dst.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in TEXT_EXT:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        new = text
        for pat, rep in REPLACEMENTS:
            new = pat.sub(rep, new)
        if new != text:
            p.write_text(new, encoding="utf-8")
            changed += 1
    return changed


def clean_zip(src, dst):
    src, dst = Path(src), Path(dst)
    if dst.exists():
        dst.unlink()
    changed = 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info)
            name = info.filename
            if Path(name).suffix.lower() in TEXT_EXT:
                try:
                    text = data.decode("utf-8")
                    new = text
                    for pat, rep in REPLACEMENTS:
                        new = pat.sub(rep, new)
                    if new != text:
                        changed += 1
                    data = new.encode("utf-8")
                except UnicodeDecodeError:
                    pass
            zout.writestr(info, data)
    return changed


def print_hits(hits):
    print(f"命中 {len(hits)} 处")
    for name, label, snippet in hits[:200]:
        print(f"[{label}] {name} :: {snippet[:180]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check")
    ap.add_argument("--clean")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.check:
        p = Path(args.check)
        hits = scan_zip(p) if p.is_file() and p.suffix.lower() == ".zip" else scan_folder(p)
        print_hits(hits)
        return 1 if hits else 0

    if args.clean:
        if not args.out:
            print("--clean 需要同时给 --out")
            return 2
        src = Path(args.clean)
        if src.is_file() and src.suffix.lower() == ".zip":
            changed = clean_zip(src, args.out)
        else:
            changed = clean_folder(src, args.out)
        print(f"已清理，修改 {changed} 个文本文件 -> {args.out}")
        return 0

    print("请使用 --check 或 --clean")
    return 2


if __name__ == "__main__":
    sys.exit(main())
