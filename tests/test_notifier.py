# -*- coding: utf-8 -*-
"""send_card 回归（离线，不发消息）：预览缺失时删掉重发，6s/12s 最多 3 次。

实测：sendMessage 首次几乎总是不带 web_page；不重发时 Telegram 不会事后补。
所以首次缺失要删除重发，给 Telegram 时间抓预览；3 次都没有就保留最后消息。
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
        if method == "deleteMessage":
            return True, "", {}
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
    print("\n[1] 首次缺 web_page，6 秒后重发成功")
    ok, calls, sleeps = run_with([
        (True, "", {"message_id": 11}),
        (True, "", {"message_id": 12, "web_page": {"url": "x"}}),
    ])
    check("send_card 返回成功", ok is True)
    check("send → delete → send",
          [c[0] for c in calls] == ["sendMessage", "deleteMessage", "sendMessage"],
          str([c[0] for c in calls]))
    check("首次缺失等 6 秒", sleeps == [6], str(sleeps))

    print("\n[2] 连续 3 次都没有 web_page：6s、12s 后保留最后消息")
    ok, calls, sleeps = run_with([
        (True, "", {"message_id": 21}),
        (True, "", {"message_id": 22}),
        (True, "", {"message_id": 23}),
    ])
    check("仍返回成功（消息已保留）", ok is True)
    check("共 3 次 sendMessage、前两次 delete",
          [c[0] for c in calls] == ["sendMessage", "deleteMessage", "sendMessage",
                                    "deleteMessage", "sendMessage"],
          str([c[0] for c in calls]))
    check("退避为 6s、12s", sleeps == [6, 12], str(sleeps))
    check("最后一次不删除", calls[-1][0] == "sendMessage")

    print("\n[3] web_page 存在：正常发送一次")
    ok, calls, sleeps = run_with([
        (True, "", {"message_id": 31, "web_page": {"url": "x"}}),
    ])
    check("有预览时返回成功", ok is True)
    check("有预览时只发一次、不 sleep",
          [c[0] for c in calls] == ["sendMessage"] and sleeps == [])

    print("\n[4] 429 仍按 retry_after 重试")
    ok, calls, sleeps = run_with([
        (False, "HTTP 429: Too Many Requests: retry after 2", {}),
        (True, "", {"message_id": 41, "web_page": {"url": "x"}}),
    ])
    check("429 后重试成功", ok is True)
    check("按 retry_after 等 2 秒", sleeps == [2], str(sleeps))
    check("共两次 sendMessage，没有删除",
          [c[0] for c in calls] == ["sendMessage", "sendMessage"],
          str([c[0] for c in calls]))

    print("\n[5] 普通失败不再重试")
    ok, calls, sleeps = run_with([(False, "HTTP 400: Bad Request", {})])
    check("返回失败", ok is False)
    check("只调用一次 sendMessage", [c[0] for c in calls] == ["sendMessage"] and sleeps == [])

    print(f"\n{'=' * 46}\n通过 {passed} 项，失败 {failed} 项\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
