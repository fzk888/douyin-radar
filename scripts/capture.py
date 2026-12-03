"""Read product cards from the independent Douyin Mall Android app via USB."""

import argparse
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ledger import folder, now, overlap

PACKAGE = "com.ss.android.ugc.livelite"


def bounds(node):
    return tuple(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))


def label(node):
    return (
        (node.get("text") or node.get("content-desc") or "")
        .replace("\u200b", "")
        .strip()
    )


def verify(tree, shop):
    words = [label(n) for n in tree.iter("node")]
    if any(
        w in ("安全验证", "请完成验证", "请先登录", "拖动滑块完成验证") for w in words
    ):
        raise ValueError("商城要求人工验证，请完成后续采")
    if shop not in words or not any(w in ("新品", "上新") for w in words):
        raise ValueError("请打开完整店名匹配的店铺，进入全部商品并选择新品（上新）")


def card_nodes(container):
    titles = [n for n in container.iter("node") if "\u200b" in n.get("text", "")]
    if len(titles) == 1:
        yield container, titles[0]
    elif titles:
        for child in container:
            yield from card_nodes(child)


def cards(tree, shop):
    verify(tree, shop)
    for grid in tree.iter("node"):
        if not grid.get("class", "").endswith("RecyclerView"):
            continue
        result = []
        for item, title in (pair for child in grid for pair in card_nodes(child)):
            words = [label(n) for n in item.iter("node") if n is not title]
            sale = next(
                (
                    m[1]
                    for w in words
                    if (m := re.fullmatch(r"已售\s*([\d,.]+[千万]?\+?)\s*件?", w))
                ),
                None,
            )
            tag = next(
                (
                    w
                    for w in words
                    if len(w) <= 14
                    and (w.endswith("上新") or w in ("今日新品", "本周新品"))
                ),
                "",
            )
            result.append(dict(title=label(title), sale=sale, tag=tag))
        if result:
            return result, any(
                label(n) in ("没有更多", "没有更多了", "已经到底了", "到底了")
                for n in grid.iter("node")
            )
    raise ValueError("未识别商品卡，请核对页面布局；本屏未入账")


class Device:
    def __init__(self, serial):
        self.cmd = [os.getenv("ADB", "adb")] + (["-s", serial] if serial else ["-d"])

    def run(self, *args):
        return subprocess.check_output(
            self.cmd + list(args), timeout=20, stderr=subprocess.PIPE
        )

    def foreground(self):
        windows = (
            self.run("shell", "dumpsys", "window").decode(errors="replace").splitlines()
        )
        if not any("mCurrentFocus=" in w and PACKAGE + "/" in w for w in windows):
            raise ValueError("手机已锁屏、验证弹窗或已切换应用，请检查手机后续采")

    def tree(self):
        self.foreground()
        remote = "/data/local/tmp/douyin-radar-window.xml"
        status = self.run("shell", "uiautomator", "dump", remote)
        if b"dumped" not in status.lower():
            raise ValueError("当前页面无法稳定读取，可用 Skill 中的快速读取器")
        tree = ET.fromstring(self.run("exec-out", "cat", remote))
        self.foreground()
        return tree

    def swipe(self, tree):
        boxes = [bounds(n) for n in tree.iter("node") if n.get("bounds")]
        width = max(b[2] for b in boxes)
        height = max(b[3] for b in boxes)
        self.foreground()
        self.run(
            "shell",
            "input",
            "swipe",
            str(width // 2),
            str(int(height * 0.78)),
            str(width // 2),
            str(int(height * 0.40)),
            "480",
        )


def scan(shop, path, dev, reader):
    tail = None
    start = 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            tail = json.loads(line)
        if tail and tail["bottom"]:
            raise ValueError("此次采集已到底，开始复查请新建一次采集")
    stagnant = 0
    if not tail:
        tree = reader()
        verify(tree, shop)
        tabs = [
            n
            for n in tree.iter("node")
            if label(n) in ("新品", "上新") and n.get("text") in ("新品", "上新")
        ]
        if len(tabs) != 1:
            raise ValueError("无法唯一定位新品排序，请核对店铺页面")
        x, y, right, bottom = bounds(tabs[0])
        dev.foreground()
        dev.run("shell", "input", "tap", str((x + right) // 2), str((y + bottom) // 2))
        time.sleep(0.7)
    with path.open("a", encoding="utf-8") as log:
        while True:
            tree = reader()
            found, bottom = cards(tree, shop)
            if tail:
                old = [c["title"] for c in tail["cards"]]
                new = [c["title"] for c in found]
                n = overlap(old, new)
                if not n:
                    raise ValueError("页面未重叠，请回到上次末尾商品附近：" + old[-1])
                start = tail["start"] + len(old) - n
                stagnant = stagnant + 1 if old == new else 0
            page = dict(shop=shop, time=now(), start=start, cards=found, bottom=bottom)
            log.write(json.dumps(page, ensure_ascii=False) + "\n")
            log.flush()
            print(start + len(found), found[-1]["title"], flush=True)
            if bottom:
                print("已确认列表底部")
                return
            if stagnant >= 3:
                raise ValueError("连续重复页面，覆盖范围待核实；已保存断点")
            tail = page
            dev.swipe(tree)
            time.sleep(0.55)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shop", required=True)
    ap.add_argument("--serial")
    ap.add_argument("--resume", help="先前输出的 scan- 文件名")
    ap.add_argument("--fast", action="store_true", help="使用已构建并推送的屏幕读取器")
    args = ap.parse_args()
    directory = folder(args.shop)
    name = args.resume or "scan-" + now().replace(":", "").replace(" ", "T") + ".jsonl"
    if Path(name).name != name or not re.fullmatch(r"scan-[\dT-]+\.jsonl", name):
        ap.error("断点文件名无效")
    path = directory / name
    if args.resume and not path.is_file():
        ap.error("断点不存在")
    if not args.resume and path.exists():
        ap.error("采集文件已存在，请稍后重试")
    print("断点", path, flush=True)
    dev = Device(args.serial)
    if args.fast:
        from fast_reader import reader

        with reader(dev) as take:
            scan(args.shop, path, dev, take)
    else:
        scan(args.shop, path, dev, dev.tree)


if __name__ == "__main__":
    main()
