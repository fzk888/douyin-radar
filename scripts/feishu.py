"""Official lark-cli adapter. All temporary payloads live outside the repository."""

import json
import os
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from ledger import DETAIL, WATCH


def executable():
    if os.getenv("LARK_CLI"):
        return os.environ["LARK_CLI"]
    if os.name == "nt":
        native = (
            Path(os.getenv("APPDATA", ""))
            / "npm/node_modules/@larksuite/cli/bin/lark-cli.exe"
        )
        if native.exists():
            return str(native)
    return shutil.which("lark-cli") or "lark-cli"


def letter(i):
    result = ""
    while i:
        i, r = divmod(i - 1, 26)
        result = chr(65 + r) + result
    return result


def value(cell, field):
    bits = cell.get("rich_text", [])
    if field == "商品链接" and bits:
        return next((s["link"] for s in bits if s.get("link")), "")
    if bits and field != "商品主图":
        return "".join(s.get("text", "") for s in bits)
    v = cell.get("value", "")
    if field in ("上新日期", "首次发现", "对照时间", "最近查看") and isinstance(
        v, (int, float)
    ):
        dt = datetime(1899, 12, 30) + timedelta(seconds=round(v * 86400))
        return dt.strftime("%Y-%m-%d" if field == "上新日期" else "%Y-%m-%d %H:%M:%S")
    return str(v) if v is not None else ""


def cell(field, v):
    if v is None or v == "":
        return {}
    if field == "商品链接":
        return {"rich_text": [{"type": "link", "link": v, "text": "打开商品"}]}
    if field == "商品 ID":
        return {"value": str(v), "cell_styles": {"number_format": "@"}}
    if field == "销量变化" and "（" in v:
        base, arrow = v.split("（", 1)
        return {
            "rich_text": [
                {"type": "text", "text": base + "（"},
                {
                    "type": "text",
                    "text": arrow[:-1],
                    "style": {"font_color": "#175DA8", "font_weight": "bold"},
                },
                {"type": "text", "text": "）"},
            ]
        }
    if field in ("首次已售", "最新已售") and str(v).isdecimal():
        return {"value": int(v)}
    return {"value": v}


class Client:
    def __init__(self, book, work):
        self.book = book
        self.work = Path(work)

    def call(self, verb, sid=None, *args):
        cmd = [
            executable(),
            "sheets",
            verb,
            "--spreadsheet-token",
            self.book,
            "--as",
            "user",
        ]
        if sid:
            cmd += ["--sheet-id", sid]
        proc = subprocess.run(
            cmd + list(args), cwd=self.work, capture_output=True, timeout=120
        )
        if proc.returncode:
            raise RuntimeError(
                (proc.stderr or proc.stdout).decode("utf-8", "replace")[:1500]
            )
        reply = json.loads(proc.stdout)
        if not reply.get("ok"):
            raise RuntimeError(str(reply)[:1000])
        return reply.get("data", {})

    def tables(self):
        result = {}

        def visit(obj):
            if isinstance(obj, dict):
                if all(
                    k in obj
                    for k in ("sheet_id", "sheet_name", "row_count", "column_count")
                ):
                    result[obj["sheet_id"]] = obj
                else:
                    for v in obj.values():
                        visit(v)
            elif isinstance(obj, list):
                for v in obj:
                    visit(v)

        visit(self.call("+workbook-info"))
        return result

    def read(self, sid, area):
        receipt = self.call(
            "+cells-get",
            sid,
            "--range",
            area,
            "--include",
            "value,formula,style",
            "--output-path",
            "./read.json",
        )
        data = json.loads((self.work / "read.json").read_text(encoding="utf-8"))
        part = data["ranges"][0]
        if not receipt.get("complete") or data["has_more"] or part["truncated"]:
            raise RuntimeError("读取范围被截断，请减小每次读取范围")
        return {
            int(i): dict(zip(part["col_indices"], r))
            for i, r in zip(part["row_indices"], part["cells"])
        }

    def writes(self, sid, ops, fresh=False):
        for start in range(0, len(ops), 100):
            batch = ops[start : start + 100]
            (self.work / "writes.json").write_text(
                json.dumps(batch, ensure_ascii=False), encoding="utf-8"
            )
            self.call(
                "+cells-set",
                sid,
                "--writes",
                "@./writes.json",
                "--allow-overwrite=" + str(not fresh).lower(),
            )


def contents(client, meta, fields):
    sid = meta["sheet_id"]
    lastcol = letter(meta["column_count"])
    header = client.read(sid, "A1:" + lastcol + "1").get(1, {})
    cols = {}
    for col, c in header.items():
        k = value(c, "")
        if k in fields:
            if k in cols:
                raise ValueError("重复列名 " + k)
            cols[k] = col
    if set(cols) != set(fields):
        raise ValueError("请核对表头，缺少 " + str(set(fields) - set(cols)))
    rows = {}
    for start in range(2, meta["row_count"] + 1, 200):
        batch = client.read(
            sid, f"A{start}:{lastcol}{min(start + 199, meta['row_count'])}"
        )
        rows.update(
            {
                i: r
                for i, r in batch.items()
                if any(
                    c.get("formula")
                    or c.get("rich_text")
                    or c.get("value") not in ("", None)
                    for c in r.values()
                )
            }
        )
    return cols, rows


def details_plan(items, cols, rows):
    ids = defaultdict(list)
    names = defaultdict(list)
    for pos, r in rows.items():
        pid = value(r.get(cols["商品 ID"], {}), "商品 ID")
        if pid:
            ids[pid].append(pos)
        names[value(r.get(cols["商品名称"], {}), "商品名称")].append(pos)
    last = max(rows, default=1)
    seen = set()
    ops = []
    new = []
    changed = set()
    pending = []
    for item in items:
        title = item["商品名称"]
        pid = item["商品 ID"]
        matches = ids.get(pid, []) if pid else []
        if not matches:
            matches = [
                p
                for p in names[title]
                if not pid or not value(rows[p].get(cols["商品 ID"], {}), "商品 ID")
            ]
        if len(matches) > 1 or (matches and matches[0] in seen):
            pending.append(title)
            continue
        pos = matches[0] if matches else None
        if not pos:
            last += 1
            pos = last
            new.append(pos)
            fields = DETAIL
        else:
            seen.add(pos)
            old = rows[pos]
            fields = []
            stamp = value(old.get(cols["最近查看"], {}), "最近查看")
            if item["最近查看"] >= stamp and item["最新已售"] is not None:
                fields += ["最新已售", "最近查看"]
            fields += [
                k
                for k in ("商品链接", "商品 ID", "上新日期")
                if not value(old.get(cols[k], {}), k)
            ]
            if value(old.get(cols["初见上新标签"], {}), "初见上新标签") in (
                "",
                "上新时间待核实",
            ):
                fields.append("初见上新标签")
        for k in fields:
            v = item[k]
            if v in (None, "") or value(rows.get(pos, {}).get(cols[k], {}), k) == str(
                v
            ):
                continue
            ops.append((pos, k, v))
            if pos not in new:
                changed.add(pos)
    return ops, new, changed, pending


def run_details(cli, meta, items, apply):
    cols, rows = contents(cli, meta, DETAIL)
    ops, new, updated, pending = details_plan(items, cols, rows)
    print(
        "明细计划", len(new), "新增", len(updated), "更新", len(pending), "待人工核对"
    )
    if not apply or not ops:
        return
    sid = meta["sheet_id"]
    end = max(i for i, _, _ in ops)
    if end > meta["row_count"]:
        cli.call(
            "+dim-insert",
            sid,
            "--position",
            str(meta["row_count"] + 1),
            "--count",
            str(end - meta["row_count"]),
        )
    fresh = set(new)
    fresh_rows = {}
    updates = []
    for i, k, v in ops:
        if i in fresh:
            row = fresh_rows.setdefault(i, [{} for _ in range(meta["column_count"])])
            col_index = next(j for j in range(len(row)) if letter(j + 1) == cols[k])
            row[col_index] = cell(k, v)
        else:
            updates.append(dict(range=f"{cols[k]}{i}", cells=[[cell(k, v)]]))
    cli.writes(
        sid, [dict(range=f"A{i}", cells=[r]) for i, r in fresh_rows.items()], fresh=True
    )
    cli.writes(sid, updates)
    final = {}
    for start in sorted({(i - 1) // 100 * 100 + 1 for i, _, _ in ops}):
        final.update(
            cli.read(
                sid,
                f"A{start}:{letter(meta['column_count'])}{min(max(meta['row_count'], end), start + 99)}",
            )
        )
    for i, k, v in ops:
        c = final[i][cols[k]]
        if value(c, k) != str(v) or (
            k == "商品 ID" and not isinstance(c.get("value"), str)
        ):
            raise RuntimeError(f"回读不匹配 {cols[k]}{i}")
    print("明细回读通过", len(new), "新增", len(updated), "更新")


def prioritize(cli, meta):
    cols, rows = contents(cli, meta, DETAIL)
    if not rows:
        return
    if sorted(rows) != list(range(2, max(rows) + 1)) or any(
        not value(r.get(cols["商品名称"], {}), "商品名称") for r in rows.values()
    ):
        print("明细含空行或附注，保留原有行序")
        return

    def group(r):
        tag = value(r.get(cols["初见上新标签"], {}), "初见上新标签")
        return {
            "今日上新": 0,
            "今天上新": 0,
            "本周上新": 1,
            "上新时间待核实": 3,
            "": 3,
        }.get(tag, 2)

    order = [group(rows[i]) for i in sorted(rows)]
    desired = sorted(order)
    sid = meta["sheet_id"]
    if desired == order:
        return
    i = 0
    while i < len(order):
        if order[i] == desired[i]:
            i += 1
            continue
        start = order.index(desired[i], i + 1)
        end = start + 1
        while end < len(order) and order[end] == order[start]:
            end += 1
        cli.call(
            "+dim-move",
            sid,
            "--source-range",
            f"{start + 2}:{end + 1}",
            "--target",
            str(i + 2),
        )
        block = order[start:end]
        del order[start:end]
        order[i:i] = block
        i += len(block)
    _, after = contents(cli, meta, DETAIL)
    if [group(after[p]) for p in sorted(after)] != desired:
        raise RuntimeError("明细排序回读不符")


def run_watch(cli, meta, items, directory, apply):
    cols, rows = contents(cli, meta, WATCH)
    sid = meta["sheet_id"]
    # This sheet is a derived view. Only manage the named columns.
    print("潜力表计划", len(items), "款")
    if not apply:
        return
    end = len(items) + 1
    if end > meta["row_count"]:
        cli.call(
            "+dim-insert",
            sid,
            "--position",
            str(meta["row_count"] + 1),
            "--count",
            str(end - meta["row_count"]),
        )
    ops = []
    images = []
    clears = []
    for i, r in enumerate(items, 2):
        old = rows.get(i, {})
        for k in WATCH:
            c = old.get(cols[k], {})
            v = r[k]
            addr = f"{cols[k]}{i}"
            if k == "商品主图":
                pid = r["商品 ID"]
                same = (
                    value(old.get(cols["商品 ID"], {}), "商品 ID") == pid
                    and value(old.get(cols["商品名称"], {}), "商品名称")
                    == r["商品名称"]
                )
                embedded = any(
                    s.get("type") == "embed-image" for s in c.get("rich_text", [])
                )
                if same and embedded:
                    continue
                path = next(
                    (
                        directory / (pid + ext)
                        for ext in (".png", ".jpg")
                        if pid.isdecimal() and (directory / (pid + ext)).is_file()
                    ),
                    None,
                )
                if path:
                    images.append((addr, path))
                if embedded:
                    clears.append(addr)
            elif v and value(c, k) != str(v):
                ops.append(dict(range=addr, cells=[[cell(k, v)]]))
            elif not v and value(c, k):
                clears.append(addr)
    for i, old in rows.items():
        if i > end:
            for col in cols.values():
                c = old.get(col, {})
                if c.get("rich_text") or c.get("value") not in ("", None):
                    clears.append(f"{col}{i}")
    # Remove or replace an old image before assigning a different product to that row.
    for addr in clears:
        cli.call("+cells-clear", sid, "--range", addr, "--scope", "content", "--yes")
    cli.writes(sid, ops)
    for addr, path in images:
        dst = cli.work / path.name
        shutil.copyfile(path, dst)
        cli.call(
            "+cells-set-image",
            sid,
            "--range",
            addr,
            "--image",
            "./" + dst.name,
            "--name",
            dst.name,
        )
    for i, item in enumerate(items, 2):
        bg = "#FBE0BF" if "核实" in item["关注原因"] else "#D8EFE5"
        cli.call(
            "+cells-set-style",
            sid,
            "--range",
            f"{cols['关注原因']}{i}",
            "--background-color",
            bg,
        )
    if items:
        cli.call("+rows-resize", sid, "--range", f"2:{end}", "--height", "84")
        cli.call("+cols-resize", sid, "--range", cols["商品主图"], "--width", "130")
    border = {
        "right": {"style": "solid", "weight": "medium", "color": "#84969C"},
        "bottom": {"style": "solid", "weight": "thin", "color": "#A5B4B9"},
    }
    col = cols["关注原因"]
    cli.call(
        "+cells-set-style",
        sid,
        "--range",
        f"{col}1:{col}{end}",
        "--border-styles",
        json.dumps(border),
    )
    _, final = contents(cli, dict(meta, row_count=max(meta["row_count"], end)), WATCH)
    for i, r in enumerate(items, 2):
        for k in WATCH:
            if k != "商品主图" and value(final[i].get(cols[k], {}), k) != str(r[k]):
                raise RuntimeError(f"潜力表回读不符 {cols[k]}{i}")
    for addr, _ in images:
        if not any(
            s.get("type") == "embed-image"
            for row in cli.read(sid, addr).values()
            for c in row.values()
            for s in c.get("rich_text", [])
        ):
            raise RuntimeError("图片回读不符 " + addr)
    if any(
        i > end
        and any(
            value(row.get(col, {}), "") or row.get(col, {}).get("rich_text")
            for col in cols.values()
        )
        for i, row in final.items()
    ):
        raise RuntimeError("潜力表尾部有残留商品")
    print("潜力表回读通过", len(items), "款")


def main():
    import argparse
    from datetime import date

    from ledger import folder, now
    from report import build

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--date", default=now()[:10])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", choices=["detail", "watch", "both"], default="both")
    a = ap.parse_args()
    conf = json.loads(a.config.read_text(encoding="utf-8-sig"))
    shop = conf["shop"]
    data = build(shop, date.fromisoformat(a.date))
    if not data["detail"]:
        raise ValueError("当前店铺没有可同步的本地观测")
    if conf["detail"]["id"] == conf["watch"]["id"]:
        raise ValueError("明细表和潜力表必须分开")
    with TemporaryDirectory() as tmp:
        cli = Client(conf["spreadsheet_token"], tmp)
        tables = cli.tables()
        targets = ["detail", "watch"] if a.only == "both" else [a.only]
        for key in targets:
            spec = conf[key]
            if tables[spec["id"]]["sheet_name"] != spec["name"]:
                raise ValueError("工作表名称或 ID 不匹配")
        for key in targets:
            meta = tables[conf[key]["id"]]
            if key == "detail":
                run_details(cli, meta, data[key], a.apply)
                if a.apply:
                    prioritize(cli, cli.tables()[meta["sheet_id"]])
            else:
                if not (data["coverage"] and data["coverage"][-1]["bottom"]):
                    action = "已保留" if a.apply else "将保留"
                    print(f"此批次尚未确认到底，{action}现有潜力表")
                    continue
                run_watch(cli, meta, data[key], folder(shop), a.apply)
    if data["pending"]:
        print("同名待核对卡片", len(data["pending"]), "详见本地报告")


if __name__ == "__main__":
    main()
