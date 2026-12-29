# -*- coding: utf-8 -*-
"""Telegraph 正文转换回归（离线，不联网）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import telegraph  # noqa: E402

passed = failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed += 1
        print(f"  ✗ {name}" + (f"  ← {detail}" if detail else ""))


def make_post():
    return SimpleNamespace(
        title="测试标题",
        summary="RSS 摘要",
        article_url="https://www.cnbeta.com.tw/articles/tech/1591738.htm",
        image_url="",
    )


HTML = """
<div class="article-content" id="artibody">
  <div class="article-global"></div>
  <p>第一段 <a href="https://example.com/x">链接文字</a></p>
  <p><img src="//img.example/a.jpg" alt="图"></p>
  <script>var bad = 1;</script>
  <p>第二段<br>换行</p>
</div>
<div class="main__left">正文之外</div>
"""


def main() -> None:
    print("\n[1] artibody 解析")
    nodes = telegraph.parse_article_body(HTML)
    check("解析出 3 个节点（2 段 + 1 图）", len(nodes) == 3, str([n["tag"] for n in nodes]))
    check("script 被跳过、正文外内容不混入",
          "bad" not in json.dumps(nodes, ensure_ascii=False) and "正文之外" not in json.dumps(nodes, ensure_ascii=False))
    check("图片 src 转成 https", nodes[1]["children"][0]["attrs"]["src"] == "https://img.example/a.jpg")
    check("br 保留换行", nodes[2]["children"][0] == "第二段\n换行", repr(nodes[2]["children"][0]))

    print("\n[2] extract_content 附加原文链接")
    content = telegraph.extract_content(make_post(), HTML)
    s = json.dumps(content, ensure_ascii=False)
    check("末尾追加原文链接", content[-1]["tag"] == "p" and make_post().article_url in s)
    check("没有重复添加 caption", len(content) == 4, str(len(content)))

    print("\n[3] 没有 artibody 时用 RSS 摘要兜底")
    fallback = telegraph.extract_content(make_post(), "<html><body>无正文</body></html>")
    check("摘要进入段落", "RSS 摘要" in json.dumps(fallback, ensure_ascii=False))

    print("\n[4] Telegraph 偶发失败重试 3 次（3s/6s）")
    calls, sleeps = [], []
    orig_once, orig_sleep = telegraph._make_mirror_once, telegraph.time.sleep

    def flaky(post, proxy):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("Telegraph createPage HTTP 404")
        return "https://telegra.ph/ok"

    telegraph._make_mirror_once = flaky
    telegraph.time.sleep = lambda s: sleeps.append(s)
    try:
        got = telegraph.make_mirror(make_post())
    finally:
        telegraph._make_mirror_once, telegraph.time.sleep = orig_once, orig_sleep
    check("第 3 次成功返回", got == "https://telegra.ph/ok")
    check("共尝试 3 次", len(calls) == 3, str(len(calls)))
    check("退避 3s、6s", sleeps == [3, 6], str(sleeps))

    print("\n[5] 建页后 GET 预热页面")
    warmed = []
    orig = (telegraph._article_html, telegraph._account, telegraph._api,
            telegraph._warm_page)
    telegraph._article_html = lambda url, proxy: HTML
    telegraph._account = lambda proxy: "token"
    telegraph._api = lambda method, data, proxy: {"url": "https://telegra.ph/abc"}
    telegraph._warm_page = lambda url, proxy: warmed.append(url) or True
    try:
        got2 = telegraph._make_mirror_once(make_post(), None)
    finally:
        (telegraph._article_html, telegraph._account, telegraph._api,
         telegraph._warm_page) = orig
    check("返回编码后的 URL", got2 == "https://telegra.ph/abc")
    check("预热调用了一次", len(warmed) == 1, str(warmed))

    print(f"\n{'=' * 46}\n通过 {passed} 项，失败 {failed} 项\n")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
