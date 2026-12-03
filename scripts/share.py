"""Bind a user-copied Mall share link to an observed product and save its official cover."""

import argparse
import json
import re
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from ledger import folder, read, save


def bind(shop, title, url, position=None):
    if urlsplit(url).scheme != "https" or urlsplit(url).hostname != "v.douyin.com":
        raise ValueError("需要商城 App 复制的抖音商品分享短链")
    with urlopen(url, timeout=20) as resp:
        p = urlsplit(resp.url)
    if (
        p.scheme != "https"
        or p.hostname != "haohuo.jinritemai.com"
        or "/trade/detail" not in p.path
    ):
        raise ValueError("分享链接未指向商城商品详情")
    q = parse_qs(p.query)
    pid = q["id"][0]
    if not re.fullmatch(r"\d+", pid):
        raise ValueError("商品 ID 无效")
    detail = json.loads(q["goods_detail"][0])
    if detail["title"] != title:
        raise ValueError("分享商品和选中商品的完整标题不一致")
    directory = folder(shop)
    links = read(directory / "links.json", {})
    key = position or title
    if key in links and links[key]["id"] != pid:
        raise ValueError("同名不同 ID，请通过 scan-文件名:位置 指定本次商品卡")
    links[key] = {"id": pid, "url": url, "title": title}
    save(directory / "links.json", links)
    for src in detail.get("img", {}).get("url_list", []):
        p = urlsplit(src)
        if p.scheme != "https" or not (p.hostname or "").endswith(".ecombdimg.com"):
            continue
        try:
            with urlopen(src, timeout=20) as r:
                data = r.read(30 * 1024 * 1024 + 1)
            ext = (
                "png"
                if data.startswith(b"\x89PNG\r\n\x1a\n")
                else "jpg"
                if data.startswith(b"\xff\xd8\xff")
                else ""
            )
            if ext and len(data) <= 30 * 1024 * 1024:
                (directory / (pid + "." + ext)).write_bytes(data)
                return pid, ext
        except OSError:
            continue
    return pid, ""


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("shop", "title", "url"):
        ap.add_argument("--" + key, required=True)
    ap.add_argument("--position")
    a = ap.parse_args()
    print(bind(a.shop, a.title, a.url, a.position))
