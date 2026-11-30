# -*- coding: utf-8 -*-
"""闲鱼规则自动回复：轮询会话 -> 匹配关键词 -> 自动发送回复。

由计划任务每 2 分钟调用一次：python scripts/autoreply.py --once
调试：python scripts/autoreply.py --once --dry-run
"""
import argparse
import os
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "autoreply_config.json"
STATE_PATH = BASE_DIR / "data" / "autoreply_state.json"
LOG_PATH = BASE_DIR / "data" / "autoreply.log"
GOOFISH = os.environ.get("GOOFISH_EXE", "goofish")

SYSTEM_PEER_IDS = {"9", "69", "100", "200", "1500", "2000"}


def now_ts():
    return int(time.time() * 1000)


def log(msg):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_goofish(args, timeout=180):
    try:
        p = subprocess.run(
            [str(GOOFISH), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception as e:  # noqa: BLE001
        return -1, "", repr(e)


def parse_json(text):
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return json.loads(text[i:])
            except json.JSONDecodeError:
                continue
    return None


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get_my_uid():
    code, out, err = run_goofish(["auth", "status", "--format", "json"], timeout=60)
    data = parse_json(out) if out else None
    if isinstance(data, dict) and data.get("unb"):
        return str(data["unb"])
    raise RuntimeError(f"auth status failed: {code} {err or out}")


def get_chats():
    code, out, err = run_goofish(["message", "list-chats", "--format", "json"], timeout=240)
    data = parse_json(out) if out else None
    if not isinstance(data, dict) or "sessions" not in data:
        raise RuntimeError(f"list-chats failed: {code} {err or out[:300]}")
    return data["sessions"]


def get_history(cid, limit=8):
    code, out, err = run_goofish(
        ["message", "history", cid, "--limit", str(limit), "--format", "json"], timeout=120
    )
    data = parse_json(out) if out else None
    if not isinstance(data, list):
        raise RuntimeError(f"history {cid} failed: {code} {err or out[:200]}")
    return data


def message_text(msg):
    m = msg.get("message") or {}
    return ((m.get("text") or {}).get("text") or "").strip()


def match_rule(text, rules):
    low = text.lower()
    for rule in rules:
        for kw in rule.get("keywords", []):
            if kw.lower() in low:
                return rule
    return None


def detect_product(text, product_keywords):
    low = text.lower()
    scores = {}
    for name, kws in (product_keywords or {}).items():
        scores[name] = sum(1 for kw in kws if kw.lower() in low)
    if not scores:
        return None
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return None
    top = scores[best]
    if sum(1 for v in scores.values() if v == top) > 1:
        return None
    return best


def render_reply(text, links):
    if not text:
        return text
    try:
        return text.format(**(links or {}))
    except (KeyError, ValueError, IndexError):
        return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="只跑一轮（计划任务用）")
    ap.add_argument("--loop", action="store_true", help="常驻循环")
    ap.add_argument("--dry-run", action="store_true", help="只打印判断，不发送")
    args = ap.parse_args()

    cfg = load_json(CONFIG_PATH, {})
    if not cfg.get("enabled", False):
        log("config enabled=false，退出")
        return 0

    generic_rules = cfg.get("generic_rules", cfg.get("rules", []))
    product_rules = cfg.get("product_rules", {})
    product_keywords = cfg.get("product_keywords", {})
    fallback_by_product = cfg.get("fallback_reply_by_product", {})
    delivery_links = cfg.get("delivery_links", {})
    sensitive = cfg.get("sensitive_keywords", [])
    acks = cfg.get("ack_keywords", [])
    outgoing_block = cfg.get("outgoing_block_keywords", [])
    max_per_run = int(cfg.get("max_replies_per_run", 5))
    chat_cooldown = int(cfg.get("chat_cooldown_seconds", 120)) * 1000
    fallback_cooldown = int(cfg.get("fallback_cooldown_seconds", 43200)) * 1000

    state = load_json(STATE_PATH, {})
    state.setdefault("bootstrapped", False)
    state.setdefault("chats", {})
    state.setdefault("replied_message_ids", [])
    state.setdefault("started_at", now_ts())

    try:
        my_uid = get_my_uid()
        sessions = get_chats()
    except Exception as e:  # noqa: BLE001
        log(f"拉取失败：{e}")
        return 0

    private = [
        s for s in sessions
        if s.get("session_type") in (0, 1)
        and str(s.get("peer_user_id")) not in SYSTEM_PEER_IDS
    ]
    private.sort(key=lambda s: int(s.get("ts") or 0), reverse=True)

    if not state["bootstrapped"]:
        for s in private:
            cid = str(s.get("session_id"))
            state["chats"][cid] = {
                "ts": int(s.get("ts") or 0),
                "last_msg": s.get("last_msg") or "",
                "last_reply_ts": 0,
                "fallback_ts": 0,
            }
        state["bootstrapped"] = True
        state["my_uid"] = my_uid
        if args.dry_run:
            log(f"DRY-RUN 首次初始化：登记 {len(private)} 个私聊会话，不回复")
            return 0
        save_json(STATE_PATH, state)
        log(f"首次初始化完成：登记 {len(private)} 个私聊会话，不回复历史消息")
        return 0

    replied = set(state.get("replied_message_ids", []))
    sent_count = 0

    for s in private:
        cid = str(s.get("session_id"))
        toid = str(s.get("peer_user_id"))
        s_ts = int(s.get("ts") or 0)
        s_last = s.get("last_msg") or ""
        prev = state["chats"].get(cid)

        if prev and prev.get("ts") == s_ts and prev.get("last_msg") == s_last:
            continue

        if sent_count >= max_per_run:
            log(f"本轮达到发送上限 {max_per_run}，剩余会话下轮处理")
            break

        try:
            hist = get_history(cid, 8)
        except Exception as e:  # noqa: BLE001
            log(f"读取会话 {cid} 历史失败：{e}")
            continue
        if not hist:
            state["chats"][cid] = {"ts": s_ts, "last_msg": s_last,
                                   "last_reply_ts": (prev or {}).get("last_reply_ts", 0),
                                   "fallback_ts": (prev or {}).get("fallback_ts", 0)}
            continue

        last = hist[-1]
        last_id = str(last.get("message_id") or "")
        send_uid = str(last.get("send_user_id") or "")
        text = message_text(last)
        m = last.get("message") or {}
        ctype = int(m.get("contentType") or 0)

        prev_reply_ts = int((prev or {}).get("last_reply_ts") or 0)
        prev_fallback_ts = int((prev or {}).get("fallback_ts") or 0)
        now = now_ts()

        reply = None
        reason = ""
        fallback = False

        if send_uid == my_uid:
            reason = "最后一条是我方消息"
        elif last_id in replied:
            reason = "该消息已回复过"
        elif any(k in text for k in sensitive):
            reason = "命中敏感词，转人工"
        elif ctype == 2:
            if now - prev_reply_ts >= chat_cooldown:
                reply = cfg.get("image_reply", "图片收到，稍后回复你～")
                reason = "图片消息"
        elif not text:
            reason = "非文本消息"
        elif text in acks:
            reason = "仅寒暄/确认，不打扰"
        else:
            product = detect_product(text, product_keywords)
            rule = None
            if product:
                rule = match_rule(text, product_rules.get(product, []))
            if not rule:
                rule = match_rule(text, generic_rules)
            if rule:
                if now - prev_reply_ts >= chat_cooldown:
                    reply = render_reply(rule["reply"], delivery_links)
                    reason = f"规则:{rule['name']}"
                else:
                    reason = f"命中规则:{rule['name']}，冷却中"
            else:
                if now - prev_fallback_ts >= fallback_cooldown:
                    reply = render_reply(
                        fallback_by_product.get(product) or cfg.get("fallback_reply"),
                        delivery_links,
                    )
                    reason = f"兜底回复:{product or 'generic'}"
                    fallback = True
                else:
                    reason = "无匹配规则且兜底冷却中"

        log(f"会话 {cid}（{s.get('peer_nick')}）最后消息 {last_id}：{reason}")
        new_state = {
            "ts": s_ts,
            "last_msg": s_last,
            "last_reply_ts": prev_reply_ts,
            "fallback_ts": prev_fallback_ts,
            "fail_count": int((prev or {}).get("fail_count") or 0),
        }

        if not reply:
            state["chats"][cid] = new_state
            continue

        if args.dry_run:
            log(f"DRY-RUN 将回复：{reply}")
            continue

        hit = [k for k in outgoing_block if k.lower() in reply.lower()]
        if hit:
            state["chats"][cid] = new_state
            log(f"回复命中外联词 {hit}，已阻止发送：{cid}")
            save_json(STATE_PATH, state)
            continue

        code, out, err = run_goofish(
            ["message", "send", cid, toid, "--text", reply, "--format", "json"], timeout=120
        )
        if code == 0:
            sent_count += 1
            new_state["last_reply_ts"] = now
            new_state["fail_count"] = 0
            if fallback:
                new_state["fallback_ts"] = now
            state["chats"][cid] = new_state
            state["replied_message_ids"].append(last_id)
            state["replied_message_ids"] = state["replied_message_ids"][-500:]
            log(f"已回复 {cid}：{reply[:40]}...")
            save_json(STATE_PATH, state)
        else:
            new_state["fail_count"] += 1
            if new_state["fail_count"] >= 3:
                state["chats"][cid] = new_state
                log(f"发送连续失败 3 次，转人工：{cid} code={code} {err or out[:200]}")
            else:
                keep = dict(prev) if prev else {"ts": 0, "last_msg": ""}
                keep["last_reply_ts"] = prev_reply_ts
                keep["fallback_ts"] = prev_fallback_ts
                keep["fail_count"] = new_state["fail_count"]
                state["chats"][cid] = keep
                log(f"发送失败，下轮重试（第 {new_state['fail_count']} 次）：{cid} code={code} {err or out[:200]}")
            save_json(STATE_PATH, state)

        time.sleep(2)

    save_json(STATE_PATH, state)
    if sent_count:
        log(f"本轮完成，发送 {sent_count} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
