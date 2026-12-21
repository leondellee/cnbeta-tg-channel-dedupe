# -*- coding: utf-8 -*-
"""send_card 回归（离线，不发消息）：Telegraph 标题链接 + 原文按钮，不传 link_preview_options。

2026-12-21 实测：sendMessage 返回无 web_page 不代表没预览（6705 有预览但字段缺失），
所以不再用 web_page 删消息重试；cnbeta 原链接本身不出预览，改由 Telegraph 镜像页
作为标题链接，原文放进 inline 按钮。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import notifier  # noqa: E402

passed = failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed += 1
        print(f"  ✗ {name}" + (f"  ← {detail}" if detail else ""))


def post():
    return SimpleNamespace(
        title="测试标题",
        article_url="https://www.cnbeta.com.tw/articles/tech/1591668.htm",
        summary="",
    )


def run_with(responses, link_url=None):
    calls = []
    sleeps = []
    it = iter(responses)

    def fake_api(token, method, payload, proxy):
        calls.append((method, payload))
        return next(it)

    old_api = notifier._api_call
    old_sleep = notifier.time.sleep
    notifier._api_call = fake_api
    notifier.time.sleep = lambda s: sleeps.append(s)
    try:
        ok = notifier.send_card("token", "chat", post(), link_url=link_url)
    finally:
        notifier._api_call = old_api
        notifier.time.sleep = old_sleep
    return ok, calls, sleeps


def main() -> None:
    print("\n[1] Telegraph link_url：标题链 Telegraph + 原文按钮，不传 link_preview_options")
    tv = "https://telegra.ph/%E6%B5%8B%E8%AF%95-12-21"
    ok, calls, sleeps = run_with([(True, "", {"message_id": 1})], link_url=tv)
    check("send_card 返回成功", ok is True)
    check("只发一次 sendMessage", [c[0] for c in calls] == ["sendMessage"], str([c[0] for c in calls]))
    p = calls[0][1]
    check("标题链接是 Telegraph", f'href="{tv}"' in p["text"], p["text"][:200])
    check("没有传 link_preview_options", "link_preview_options" not in p)
    check("原文按钮指向 cnbeta", p.get("reply_markup", {}).get("inline_keyboard", [[{}]])[0][0].get("url") == post().article_url)

    print("\n[2] 没有 link_url：退回原文链接，无按钮")
    ok, calls, sleeps = run_with([(True, "", {"message_id": 2})])
    check("返回成功", ok is True)
    p = calls[0][1]
    check("标题链接是原文", 'href="https://www.cnbeta.com.tw/articles/tech/1591668.htm"' in p["text"])
    check("没有原文按钮", "reply_markup" not in p)
    check("没有 link_preview_options", "link_preview_options" not in p)

    print("\n[3] 无 web_page 也直接成功，不删消息、不重试")
    ok, calls, sleeps = run_with([(True, "", {"message_id": 3})], link_url=tv)
    check("单次发送即成功", ok is True and len(calls) == 1 and sleeps == [])
    check("不调用 deleteMessage", all(c[0] != "deleteMessage" for c in calls))

    print("\n[4] 429 仍按 retry_after 重试")
    ok, calls, sleeps = run_with([
        (False, "HTTP 429: Too Many Requests: retry after 2", {}),
        (True, "", {"message_id": 4}),
    ])
    check("429 后重试成功", ok is True)
    check("按 retry_after 等 2 秒", sleeps == [2], str(sleeps))
    check("共两次 sendMessage", [c[0] for c in calls] == ["sendMessage", "sendMessage"])

    print("\n[5] 普通失败不重试")
    ok, calls, sleeps = run_with([(False, "HTTP 400: Bad Request", {})])
    check("返回失败", ok is False)
    check("只调用一次 sendMessage", [c[0] for c in calls] == ["sendMessage"] and sleeps == [])

    print(f"\n{'=' * 46}\n通过 {passed} 项，失败 {failed} 项\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
