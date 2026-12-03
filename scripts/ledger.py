"""Shop-scoped, portable observation ledger. Times are China local time."""

import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

CN = timezone(timedelta(hours=8))
DETAIL = [
    "商品名称",
    "初见上新标签",
    "上新日期",
    "首次发现",
    "首次已售",
    "最新已售",
    "最近查看",
    "商品链接",
    "商品 ID",
]
WATCH = [
    "关注原因",
    "商品主图",
    "商品名称",
    "销量变化",
    "上新依据",
    "对照时间",
    "最近查看",
    "商品链接",
    "商品 ID",
]


def now():
    return datetime.now(CN).isoformat(sep=" ", timespec="seconds")[:19]


def folder(shop):
    root = Path(os.getenv("DOUYIN_RADAR_HOME", Path.home() / ".douyin-radar"))
    target = root / hashlib.sha256(shop.encode()).hexdigest()[:20]
    target.mkdir(parents=True, exist_ok=True)
    return target


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def overlap(old, new):
    for n in range(min(len(old), len(new)), 0, -1):
        if old[-n:] == new[:n]:
            return n
    return 0


def count(raw):
    m = re.fullmatch(
        r"(\d+(?:\.\d+)?)([千万]?)(\+?)", str(raw).replace(",", "").strip()
    )
    if m:
        return int(Decimal(m[1]) * {"": 1, "千": 1000, "万": 10000}[m[2]])


def exact(raw):
    return raw is not None and str(raw).replace(",", "").isdecimal()


def tag_interval(tag, stamp):
    day = date.fromisoformat(stamp[:10])
    if tag in ("今日上新", "今天上新"):
        return day, day
    if tag == "昨日上新":
        return (day - timedelta(days=1),) * 2
    if tag == "本周上新":
        return day - timedelta(days=day.weekday()), day
    m = re.fullmatch(r"(\d+)天前上新", tag)
    if m:
        return (day - timedelta(days=int(m[1])),) * 2
    return None


def observations(directory):
    """Reconstruct positions within each scan before matching titles across scans."""
    records = defaultdict(list)
    links = read(directory / "links.json", {})
    pending = []
    for path in sorted(directory.glob("scan-*.jsonl")):
        positions = []
        for line in path.read_text(encoding="utf-8").splitlines():
            page = json.loads(line)
            for i, card in enumerate(page["cards"], page["start"]):
                if i == len(positions):
                    positions.append([])
                if (
                    i > len(positions)
                    or positions[i]
                    and positions[i][-1]["title"] != card["title"]
                ):
                    raise ValueError("Checkpoint positions conflict: " + path.name)
                positions[i].append(dict(card, time=page["time"]))
        names = Counter(cs[0]["title"] for cs in positions)
        for pos, cs in enumerate(positions):
            title = cs[0]["title"]
            pair = links.get(f"{path.stem}:{pos}", {})
            if not pair and names[title] == 1:
                pair = links.get(title, {})
            if names[title] > 1 and not pair.get("id"):
                pending.append(
                    dict(scan=path.stem, position=pos, title=title, observations=cs)
                )
                continue
            key = pair.get("id") or title
            records[key].extend(
                dict(c, id=pair.get("id", ""), url=pair.get("url", "")) for c in cs
            )
    return records, pending


def summarize(records, day):
    rows, watched = [], []
    for history in records.values():
        hs = sorted(
            (h for h in history if h["time"][:10] <= day.isoformat()),
            key=lambda h: h["time"],
        )
        if not hs:
            continue
        first, last = hs[0], hs[-1]
        labeled = [h for h in hs if h.get("tag")]
        dated = [(h, tag_interval(h["tag"], h["time"])) for h in labeled]
        precise = next(
            (
                span[0].isoformat()
                for h, span in dated
                if span and span[0] == span[1] and h["tag"] != "本周上新"
            ),
            "",
        )
        sales = [h for h in hs if h.get("sale") is not None]
        latest = sales[-1] if sales else last
        row = dict(
            zip(
                DETAIL,
                [
                    last["title"],
                    labeled[0]["tag"] if labeled else "上新时间待核实",
                    precise,
                    first["time"],
                    first.get("sale"),
                    latest.get("sale"),
                    latest["time"],
                    last["url"],
                    last["id"],
                ],
            )
        )
        rows.append(row)
        if not sales or latest["time"][:10] != day.isoformat():
            continue
        n = count(latest["sale"])
        if n is None:
            continue
        proof = next(
            (
                h
                for h, span in reversed(dated)
                if span and day - timedelta(days=6) <= span[0] <= span[1] <= day
            ),
            None,
        )
        earlier = [
            h
            for h in sales[:-1]
            if h["time"] < latest["time"] and count(h["sale"]) is not None
        ]
        # Keep the actual comparison observation, including a rounded count.
        prev = next(
            (h for h in reversed(earlier) if h["time"][:10] < day.isoformat()),
            earlier[0] if earlier else None,
        )
        diff = n - count(prev["sale"]) if prev and exact(prev["sale"]) else 0
        if proof and n >= 100:
            rank, why = 0, "7天内已达百件"
        elif proof and n >= 10 and diff > 0:
            rank, why = 1, "近期上新 · 销量增长"
        elif (
            not proof
            and prev
            and exact(prev["sale"])
            and count(prev["sale"]) < 100 <= n
        ):
            rank, why = 2, "刚破百 · 核实日期"
        elif not proof and 90 <= n < 100 and diff > 0:
            rank, why = 3, "接近百件 · 核实日期"
        else:
            continue
        change = str(latest["sale"])
        if prev:
            arrow = "↑" if diff > 0 else "↓"
            delta = (
                "持平"
                if diff == 0 and exact(prev["sale"]) and exact(latest["sale"])
                else "变化待核实"
            )
            if diff and (exact(latest["sale"]) or diff > 0):
                delta = (
                    arrow + ("" if exact(latest["sale"]) else "至少") + str(abs(diff))
                )
            change = f"{prev['sale']} → {latest['sale']}（{delta}）"
        w = dict(
            zip(
                WATCH,
                [
                    why,
                    "",
                    last["title"],
                    change,
                    proof["time"][:10] + " " + proof["tag"]
                    if proof
                    else "上新时间待核实",
                    prev["time"] if prev else "",
                    latest["time"],
                    last["url"],
                    last["id"],
                ],
            )
        )
        watched.append((rank, -diff, -n, last["title"], w))
    rows.sort(
        key=lambda r: (
            {"今日上新": 0, "今天上新": 0, "本周上新": 1, "上新时间待核实": 3}.get(
                r[DETAIL[1]], 2
            ),
            r[DETAIL[0]],
        )
    )
    watched.sort(key=lambda t: t[:4])
    return rows, [v[-1] for v in watched if v[0] == 0] + [
        v[-1] for v in watched if v[0] == 1
    ][:5] + [v[-1] for v in watched if v[0] >= 2][:3]
