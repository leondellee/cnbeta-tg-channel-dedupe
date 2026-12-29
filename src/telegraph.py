# -*- coding: utf-8 -*-
"""cnBeta 文章 → Telegraph 镜像页。

为什么要镜像：Telegram 对 cnbeta.com.tw 的链接预览整体失效（2026-12-21 实测），
而 Telegraph 页面有可用的自动预览 / Instant View。消息标题改链 Telegraph 镜像页，
cnbeta 原文放进 inline keyboard 按钮里。
"""

from __future__ import annotations

import html as html_mod
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

API = "https://api.telegra.ph"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
SKIP_TAGS = {"script", "style", "noscript", "template"}
BLOCK_TAGS = {"p", "div", "section", "blockquote", "h1", "h2", "h3", "h4",
              "ul", "ol", "li", "table", "tr", "td", "th"}

_account_token = ""


class _BodyParser(HTMLParser):
    """把 artibody 内的 HTML 转成 Telegraph 允许的节点（段落 + 图片）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.nodes: list[dict] = []
        self.buf: list[str] = []
        self.skip = 0

    def flush(self) -> None:
        text = "".join(self.buf)
        self.buf = []
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r" *\n *", "\n", text).strip()
        if text:
            self.nodes.append({"tag": "p", "children": [text]})

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        if self.skip:
            return
        a = dict(attrs)
        if tag == "img":
            self.flush()
            src = (a.get("src") or "").strip()
            if src.startswith("//"):
                src = "https:" + src
            if src.startswith("http://") or src.startswith("https://"):
                self.nodes.append({
                    "tag": "figure",
                    "children": [{"tag": "img", "attrs": {"src": src}}],
                })
        elif tag == "br":
            self.buf.append("\n")
        elif tag in BLOCK_TAGS:
            self.flush()

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            if self.skip:
                self.skip -= 1
            return
        if self.skip:
            return
        if tag in BLOCK_TAGS:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def _artibody(html_text: str) -> str:
    """取 <div ... id="artibody"> 的内部 HTML；没有则返回空串。"""
    m = re.search(r'<div\b[^>]*\bid=["\']artibody["\'][^>]*>', html_text, re.I)
    if not m:
        return ""
    start = m.end()
    depth = 1
    pos = start
    tok = re.compile(r"<(/?)div\b[^>]*>", re.I)
    while True:
        mm = tok.search(html_text, pos)
        if not mm:
            return ""
        pos = mm.end()
        if mm.group(1):
            depth -= 1
            if depth == 0:
                return html_text[start:mm.start()]
        else:
            depth += 1


def parse_article_body(html_text: str) -> list[dict]:
    fragment = _artibody(html_text)
    if not fragment:
        return []
    p = _BodyParser()
    p.feed(fragment)
    p.flush()
    return p.nodes


def extract_content(post, html_text: str) -> list[dict]:
    """文章正文 + 原文链接；正文为空时用 RSS 摘要兜底。"""
    nodes = parse_article_body(html_text)
    if not any(n.get("tag") == "p" for n in nodes):
        summary = (getattr(post, "summary", "") or "").strip()
        nodes.insert(0, {"tag": "p", "children": [summary or post.title]})
    if not any(n.get("tag") == "figure" for n in nodes):
        image = (getattr(post, "image_url", "") or "").strip()
        if image.startswith("http"):
            nodes.insert(0, {
                "tag": "figure",
                "children": [{"tag": "img", "attrs": {"src": image}}],
            })
    orig = (getattr(post, "article_url", "") or "").strip()
    if orig.startswith(("http://", "https://")):
        nodes.append({"tag": "p", "children": [
            "原文：", {"tag": "a", "attrs": {"href": orig}, "children": [orig]},
        ]})
    # Telegraph 单页内容有上限；只保留前 30KB 的合法 JSON 节点
    kept, total = [], 0
    for n in nodes:
        size = len(json.dumps(n, ensure_ascii=False))
        if total + size > 30000:
            break
        kept.append(n)
        total += size
    return kept or [{"tag": "p", "children": [(post.summary or post.title or "").strip()]}]


def _opener(proxy: str | None):
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({} if not proxy
                                    else {"http": proxy, "https": proxy}))


def _api(method: str, data: dict, proxy: str | None) -> dict:
    body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(
        f"{API}/{method}", data=body,
        headers={"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with _opener(proxy).open(req, timeout=45) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "ignore")[:160]
        raise RuntimeError(f"Telegraph {method} HTTP {e.code}: {detail}") from e
    if not d.get("ok"):
        raise RuntimeError(f"Telegraph {method} failed: {str(d.get('error'))[:200]}")
    return d.get("result") or {}


def _account(proxy: str | None) -> str:
    """返回 Telegraph access_token：优先用环境变量，否则临时建账号。"""
    global _account_token
    if _account_token:
        return _account_token
    env_token = os.environ.get("TELEGRAPH_TOKEN", "").strip()
    if env_token:
        _account_token = env_token
        return env_token
    # 每次进程只建一个账号，随机短名避免冲突
    result = _api("createAccount", {
        "short_name": "cnbeta-dedupe-" + secrets.token_hex(3),
        "author_name": "cnBeta 聚合",
    }, proxy)
    _account_token = result.get("access_token", "")
    if not _account_token:
        raise RuntimeError("Telegraph createAccount 未返回 access_token")
    return _account_token


def _article_html(url: str, proxy: str | None) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                "Accept-Language": "zh-CN,zh;q=0.9"})
    with _opener(proxy).open(req, timeout=45) as r:
        return r.read().decode("utf-8", "ignore")


def _warm_page(url: str, proxy: str | None) -> bool:
    """建页后立即 GET 一次，预热 Telegraph/Telegram 的 Instant View 缓存。

    2026-12-29 排查：新 Telegraph 页创建后直接发消息，多数没有预览；而我们手动
    GET 过的 6707 页面当时能显示预览。已知问题里也提到 Instant View 需要页面先被
    加载一次。失败只写日志，不影响已经存在的页面。
    """
    try:
        with _opener(proxy).open(
                urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            r.read()
        return True
    except Exception as e:
        print(f"    Telegraph 预热失败（忽略）：{type(e).__name__} {str(e)[:120]}")
        return False


def _make_mirror_once(post, proxy: str | None) -> str:
    """抓原文 → 建 Telegraph 页 → 返回百分号编码后的页面 URL。"""
    try:
        html_text = _article_html(post.article_url, proxy)
    except Exception as e:
        # 文章页偶发 404/超时：用 RSS 摘要也能建一个可预览的 Telegraph 页
        print(f"    原文抓取失败，改用 RSS 摘要建页：{type(e).__name__} {str(e)[:120]}")
        html_text = ""
    content = extract_content(post, html_text)
    token = _account(proxy)
    title = re.sub(r"\s+", " ", post.title or "").strip()[:256]
    result = _api("createPage", {
        "access_token": token,
        "title": title,
        "author_name": "cnBeta 聚合",
        "content": json.dumps(content, ensure_ascii=False),
    }, proxy)
    url = (result.get("url") or "").strip()
    if not url:
        raise RuntimeError("Telegraph createPage 未返回 url")
    # 6705/6707 实测：%E 编码后的路径在 Telegram 里能出自动预览
    out = urllib.parse.quote(url, safe=":/")
    _warm_page(out, proxy)
    return out


def make_mirror(post, proxy: str | None = None) -> str:
    """生成 Telegraph 镜像；Telegraph 偶发 404 等瞬时错误重试 3 次（3s/6s）。"""
    last = None
    for attempt in range(3):
        try:
            return _make_mirror_once(post, proxy)
        except Exception as e:
            last = e
            if attempt < 2:
                print(f"    Telegraph 镜像失败（{attempt + 1}/3），重试：{type(e).__name__} {str(e)[:120]}")
                time.sleep(3 * (attempt + 1))
    raise last
