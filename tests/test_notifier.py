# -*- coding: utf-8 -*-
"""send_card 回归（离线，不发消息）：web_page 缺失时不能删消息重发。

背景：Telegram 的链接预览可能异步生成。旧逻辑只要第一次结果没有 web_page
就 deleteMessage + 6 秒后重发；会导致部分消息永远没有预览。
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


def run_with(responses):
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
        ok = notifier.send_card("token", "chat", post())
    finally:
        notifier._api_call = old_api
        notifier.time.sleep = old_sleep
    return ok, calls, sleeps


def main() -> None:
    print("\n[1] web_page 缺失：保留消息，不删除、不等 6 秒")
    ok, calls, sleeps = run_with([(True, "", {"message_id": 11})])
    check("send_card 返回成功", ok is True)
    check("只调用一次 sendMessage", [c[0] for c in calls] == ["sendMessage"], str([c[0] for c in calls]))
    check("没有 deleteMessage", all(c[0] != "deleteMessage" for c in calls), str([c[0] for c in calls]))
    check("没有 sleep(6)", sleeps == [], str(sleeps))

    print("\n[2] web_page 存在：正常发送一次")
    ok, calls, sleeps = run_with([(True, "", {"message_id": 12, "web_page": {"url": "x"}})])
    check("有预览时返回成功", ok is True)
    check("有预览时也只发一次", len(calls) == 1 and calls[0][0] == "sendMessage")

    print("\n[3] 429 仍按 retry_after 重试")
    ok, calls, sleeps = run_with([
        (False, "HTTP 429: Too Many Requests: retry after 2", {}),
        (True, "", {"message_id": 13}),
    ])
    check("429 后重试成功", ok is True)
    check("按 retry_after 等 2 秒", sleeps == [2], str(sleeps))
    check("共调用两次 sendMessage", [c[0] for c in calls] == ["sendMessage", "sendMessage"])

    print("\n[4] 普通失败不删除、不睡 6 秒")
    ok, calls, sleeps = run_with([(False, "HTTP 400: Bad Request", {})])
    check("返回失败", ok is False)
    check("不重试、不删消息", [c[0] for c in calls] == ["sendMessage"] and sleeps == [])

    print(f"\n{'=' * 46}\n通过 {passed} 项，失败 {failed} 项\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
