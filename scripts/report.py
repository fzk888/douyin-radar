import argparse
import json
from datetime import date

from ledger import DETAIL, WATCH, folder, now, observations, save, summarize


def build(shop, day):
    directory = folder(shop)
    records, pending = observations(directory)
    rows, watch = summarize(records, day)
    coverage = []
    for path in sorted(directory.glob("scan-*.jsonl")):
        with path.open(encoding="utf-8") as stream:
            tail = None
            for line in stream:
                tail = json.loads(line)
        if tail and tail["time"][:10] == day.isoformat():
            coverage.append(
                {
                    "scan": path.name,
                    "bottom": tail["bottom"],
                    "last": tail["cards"][-1]["title"],
                    "time": tail["time"],
                }
            )
    return dict(
        shop=shop,
        day=day.isoformat(),
        detail=rows,
        watch=watch,
        pending=pending,
        coverage=coverage,
    )


def excel(data, path):
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, fields, rows in [
        ("新品明细", DETAIL, data["detail"]),
        ("潜力商品", WATCH, data["watch"]),
    ]:
        ws = wb.create_sheet(name)
        ws.append(fields)
        for row in rows:
            ws.append([row.get(k) for k in fields])
            for cell in ws[ws.max_row]:
                if cell.data_type == "f":
                    cell.data_type = "s"
            url = row.get("商品链接")
            if url:
                ws.cell(ws.max_row, fields.index("商品链接") + 1).hyperlink = url
            ws.cell(ws.max_row, fields.index("商品 ID") + 1).number_format = "@"
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    if data["pending"]:
        ws = wb.create_sheet("同名待核对")
        ws.append(["采集批次", "卡片位置", "商品名称", "观测时间", "上新标签", "已售"])
        for row in data["pending"]:
            for h in row["observations"]:
                ws.append(
                    [
                        row["scan"],
                        row["position"],
                        row["title"],
                        h["time"],
                        h.get("tag"),
                        h.get("sale"),
                    ]
                )
                for cell in ws[ws.max_row]:
                    if cell.data_type == "f":
                        cell.data_type = "s"
    wb.save(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--shop", required=True)
    ap.add_argument("--date", default=now()[:10])
    ap.add_argument("--xlsx", action="store_true")
    a = ap.parse_args()
    data = build(a.shop, date.fromisoformat(a.date))
    base = folder(a.shop) / ("report-" + a.date)
    save(base.with_suffix(".json"), data)
    if a.xlsx:
        excel(data, base.with_suffix(".xlsx"))
    print(
        base,
        "明细",
        len(data["detail"]),
        "潜力",
        len(data["watch"]),
        "同名待核对",
        len(data["pending"]),
    )
