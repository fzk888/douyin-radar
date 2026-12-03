"""Create/initialize the two dedicated tabs, or attach to matching existing tabs."""

import argparse
import json
from tempfile import TemporaryDirectory

from feishu import Client, letter, value
from ledger import DETAIL, WATCH, folder, save


def setup(shop, book, detail, watch):
    if detail == watch:
        raise ValueError("两张工作表需要不同的名称")
    config = {"shop": shop, "spreadsheet_token": book}
    with TemporaryDirectory() as tmp:
        cli = Client(book, tmp)
        for key, name, fields in [("detail", detail, DETAIL), ("watch", watch, WATCH)]:
            available = cli.tables()
            matches = [m for m in available.values() if m["sheet_name"] == name]
            if not matches:
                cli.call(
                    "+sheet-create",
                    None,
                    "--title",
                    name,
                    "--row-count",
                    "100",
                    "--col-count",
                    str(len(fields)),
                )
                matches = [m for m in cli.tables().values() if m["sheet_name"] == name]
            (meta,) = matches
            sid = meta["sheet_id"]
            header = cli.read(sid, "A1:" + letter(meta["column_count"]) + "1").get(
                1, {}
            )
            names = [value(c, "") for c in header.values()]
            if not any(names):
                for start in range(2, meta["row_count"] + 1, 200):
                    data = cli.read(
                        sid,
                        f"A{start}:{letter(meta['column_count'])}{min(start + 199, meta['row_count'])}",
                    )
                    if any(
                        c.get("value") not in ("", None)
                        or c.get("formula")
                        or c.get("rich_text")
                        for row in data.values()
                        for c in row.values()
                    ):
                        raise ValueError("无表头但已有数据，请核对工作表")
                cli.writes(
                    sid,
                    [dict(range="A1", cells=[[{"value": v} for v in fields]])],
                    fresh=True,
                )
                cli.call("+dim-freeze", sid, "--rows", "1")
                cli.call(
                    "+filter-create",
                    sid,
                    "--range",
                    f"A1:{letter(len(fields))}{meta['row_count']}",
                )
                cli.call(
                    "+cells-set-style",
                    sid,
                    "--range",
                    "A1:" + letter(len(fields)) + "1",
                    "--background-color",
                    "#244956",
                    "--font-color",
                    "#FFFFFF",
                    "--font-weight",
                    "bold",
                )
                widths = (
                    {
                        "A": 182,
                        "B": 130,
                        "C": 450,
                        "D": 195,
                        "E": 190,
                        "F:G": 175,
                        "H": 95,
                        "I": 185,
                    }
                    if key == "watch"
                    else {
                        "A": 450,
                        "B:C": 135,
                        "D": 175,
                        "E:F": 110,
                        "G": 175,
                        "H": 95,
                        "I": 185,
                    }
                )
                cli.call("+cols-resize", sid, "--widths", json.dumps(widths))
                header = cli.read(sid, "A1:" + letter(len(fields)) + "1")[1]
                names = [value(c, "") for c in header.values()]
            if not all(names.count(k) == 1 for k in fields):
                raise ValueError("目标表已有不兼容的表头：" + name)
            config[key] = {"id": sid, "name": name}
    target = folder(shop) / "config.local.json"
    save(target, config)
    print(target)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("shop", "book", "detail", "watch"):
        p.add_argument("--" + k, required=True)
    a = p.parse_args()
    setup(a.shop, a.book, a.detail, a.watch)
