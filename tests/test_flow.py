# -*- coding: utf-8 -*-
"""主流程逻辑回归（离线跑，不发消息、不联网）。

用 fixtures 里的真实页面，把抓取和发送替换成假函数，验证：
- 冷启动只建基线不推送
- 增量轮按时间正序、只发新文章
- 不再发送批次抬头（2026-12-21 删除）
- 单轮上限生效、超出部分留到下一轮
- 全部发送失败会抛错（让 Actions 变红）

跑法：
    python tests/test_flow.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import service  # noqa: E402
from dedupe import Deduper, group_posts  # noqa: E402
from parser import parse  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
CHANNELS = ["cnbeta_com", "cnbeta_com_tech", "cnbeta_com_business",
            "cnbeta_com_media", "cnbeta_com_buzz"]

passed = failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed += 1
        print(f"  ✗ {name}" + (f"  ← {detail}" if detail else ""))


def load_posts():
    out = []
    for ch in CHANNELS:
        out.extend(parse((FIXTURES / f"{ch}.html").read_text(encoding="utf-8")))
    return out


POSTS = load_posts()
GROUPS = group_posts(POSTS)


def base_cfg(**over):
    cfg = {"bot_token": "x", "chat_id": "1", "proxy": "", "dry_run": False,
           "max_push_per_run": 60, "max_age_hours": 36,
           "preview_large_media": True, "silent": True, "pages": 1}
    cfg.update(over)
    return cfg


def run_with(state, cfg, send_ok=True, mirror_url=""):
    """替换网络层，记录发送内容。"""
    sent_cards, sent_msgs = [], []

    def fake_card(token, chat_id, post, channels=None, **kw):
        if not send_ok:
            return False
        sent_cards.append((post.title, tuple(channels or ()), kw.get("link_url") or ""))
        return True

    def fake_msg(token, chat_id, text, **kw):
        sent_msgs.append(text)
        return True

    orig = (service.collect, service.send_card, service.send_message,
            service.make_mirror_url, service.STATE_PATH)
    # run_once 会落盘，测试必须指向临时文件，否则会写脏生产用的 output/state.json
    tmp_state = Path(tempfile.gettempdir()) / "cnbeta_flow_test_state.json"
    service.STATE_PATH = tmp_state
    service.collect = lambda c: (POSTS, [])
    service.send_card = fake_card
    service.send_message = fake_msg
    service.make_mirror_url = lambda post, proxy: mirror_url
    try:
        result = service.run_once(cfg, state, verbose=False)
    finally:
        (service.collect, service.send_card, service.send_message,
         service.make_mirror_url, service.STATE_PATH) = orig
        tmp_state.unlink(missing_ok=True)
    return result, sent_cards, sent_msgs


def main() -> None:
    print("\n[1] 冷启动")
    state: dict = {}
    res, cards, msgs = run_with(state, base_cfg())
    check("只建基线不推卡片", res["mode"] == "seed" and not cards, str(res))
    check("基线 85 篇", len(state["seen"]) == 85, str(len(state["seen"])))
    check("发了一条启动提示", len(msgs) == 1 and "已启动" in msgs[0])

    print("\n[1b] 无 source 的旧 state 首次切 RSS：只建基线")
    old_state = {"version": 2, "initialized": True,
                 "seen": dict(list(state["seen"].items())[:75])}
    res_sw, cards_sw, msgs_sw = run_with(old_state, base_cfg())
    check("切换数据源首轮不推送", res_sw["mode"] == "seed" and not cards_sw,
          str(res_sw))
    check("state 写入 source=rss", old_state.get("source") == "rss",
          str(old_state.get("source")))
    check("切换提示仍发送", len(msgs_sw) == 1 and "已启动" in msgs_sw[0])

    print("\n[2] 增量：单轮上限，无批次抬头")
    groups = sorted(GROUPS, key=lambda g: g.first_ts)
    # 抹掉最新 10 篇的记账，制造 10 条新文章
    state2 = {"version": 2, "initialized": True, "source": "rss",
              "seen": dict(list(state["seen"].items())[:75])}
    for g in groups[-10:]:
        state2["seen"].pop(g.key, None)
    res, cards, msgs = run_with(state2, base_cfg(max_push_per_run=6))
    check("本轮只发 6 条（上限）", res["pushed"] == 6, str(res["pushed"]))
    check("不再发送任何批次抬头", msgs == [], str(msgs))
    check("卡片按时序（最早先发）",
          cards and cards[0][0] == groups[-10].primary.title, cards[0][0][:20] if cards else "")

    print("\n[3] 下一轮接着发剩下的")
    state3 = state2
    res2, cards2, _ = run_with(state3, base_cfg(max_push_per_run=6))
    check("第二轮发出剩余 4 条", res2["pushed"] == 4, str(res2["pushed"]))
    check("两轮合计 10 条不重不漏",
          len({c[0] for c in cards + cards2}) == 10,
          str(len({c[0] for c in cards + cards2})))

    print("\n[4] 单条新文章：只发卡片，无抬头")
    state4 = {"version": 2, "initialized": True, "source": "rss",
              "seen": {k: v for k, v in state3["seen"].items()}}
    for g in groups[-1:]:
        state4["seen"].pop(g.key, None)
    res3, cards3, msgs3 = run_with(state4, base_cfg())
    check("1 条只发一张卡片，无抬头", res3["pushed"] == 1 and not msgs3, str(msgs3))

    print("\n[5] 卡片不再显示分类行")
    from notifier import build_card
    card = build_card(GROUPS[0].primary, ["技术", "商业"])
    check("卡片不含“分类：”行", "分类：" not in card, card[:200])
    check("build_card 仍保留标题原文链接", "<b><a href=" in card, card[:200])

    print("\n[6] 全部发送失败要抛错")
    try:
        run_with({"version": 2, "initialized": True, "source": "rss",
                  "seen": dict(list(state["seen"].items())[:75])},
                 base_cfg(), send_ok=False)
        check("应抛 RuntimeError", False, "没有抛错")
    except RuntimeError as e:
        check("应抛 RuntimeError", "全部发送失败" in str(e), str(e))

    print("\n[7] Telegraph 镜像 URL 传给 send_card")
    state5 = {"version": 2, "initialized": True, "source": "rss",
              "seen": {k: v for k, v in state4["seen"].items()}}
    for g in groups[-1:]:
        state5["seen"].pop(g.key, None)
    res5, cards5, _ = run_with(state5, base_cfg(), mirror_url="https://telegra.ph/test-abcd")
    check("发 1 条并带 Telegraph link_url",
          res5["pushed"] == 1 and cards5 and cards5[0][2] == "https://telegra.ph/test-abcd",
          str(cards5[-1] if cards5 else ""))

    print(f"\n{'=' * 46}\n通过 {passed} 项，失败 {failed} 项\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
