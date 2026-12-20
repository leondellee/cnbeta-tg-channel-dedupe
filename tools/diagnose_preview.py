# -*- coding: utf-8 -*-
"""诊断：为什么部分卡片没有链接预览。

Telegram 抓预览时用 `TelegramBot (like TwitterBot)` 这个 UA。这里从
cnBeta 官网 RSS 取最新文章（正确栏目链接），看状态码、最终地址、有无
og:title / og:description / og:image。
"""

import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from service import collect, load_config  # noqa: E402

TG_UA = "TelegramBot (like TwitterBot)"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def opener(proxy):
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({} if not proxy
                                    else {"http": proxy, "https": proxy}))


def probe(url, ua, proxy):
    req = urllib.request.Request(url, headers={"User-Agent": ua,
                                               "Accept-Language": "zh-CN,zh;q=0.9"})
    try:
        r = opener(proxy).open(req, timeout=25)
        return r.status, r.geturl(), r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")
        except Exception:
            pass
        return e.code, getattr(e, "url", url), body
    except Exception as e:
        return 0, url, f"{type(e).__name__}: {e}"


def og(html, tag):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']' + tag + r'["\'][^>]*content=["\']([^"\']*)',
                  html, re.I)
    return m.group(1).strip() if m else ""


def main():
    cfg = load_config()
    proxy = cfg.get("proxy") or None
    posts, _failed = collect(cfg)
    print(f"{'文章':>8}  {'UA':8} {'状态':>5}  {'og:title':9} {'og:desc':7} {'og:image':8} 最终地址")
    print("-" * 104)
    for p in posts[:5]:
        print(f"[{p.msg_id}] {p.title[:60]}")
        for label, ua in (("TG", TG_UA), ("浏览器", BROWSER_UA)):
            code, final, body = probe(p.article_url, ua, proxy)
            print(f"{p.msg_id:>8}  {label:8} {code:>5}  "
                  f"{'有' if og(body, 'og:title') else '无':9} "
                  f"{'有' if og(body, 'og:description') else '无':7} "
                  f"{'有' if og(body, 'og:image') else '无':8} "
                  f"{final.replace('https://www.cnbeta.com.tw', '')[:60]}")
        print()


if __name__ == "__main__":
    main()
