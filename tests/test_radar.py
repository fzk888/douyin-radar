import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from capture import cards, scan
from feishu import letter, main as feishu_main, run_details, value
from ledger import DETAIL, count, observations, summarize
from report import excel

SHOP = "示例旗舰店"


def tree(names=("新品壳", "另一款"), sold=("0", "100+"), shop=SHOP, bottom=False):
    doc = ET.Element("hierarchy")
    root = ET.SubElement(doc, "node", {"text": shop, "bounds": "[0,0][400,900]"})
    ET.SubElement(root, "node", {"text": "上新", "bounds": "[50,20][90,40]"})
    grid = ET.SubElement(
        root, "node", {"class": "androidx.recyclerview.widget.RecyclerView"}
    )
    for name, s in zip(names, sold):
        box = ET.SubElement(grid, "node")
        for t in ("\u200b".join(name), "今日上新", "已售" + s):
            ET.SubElement(box, "node", {"text": t})
    if bottom:
        ET.SubElement(grid, "node", {"text": "没有更多了"})
    return doc


class Device:
    def foreground(self):
        pass

    def swipe(self, _):
        pass

    def run(self, *_):
        pass


def obs(stamp, sale, tag="", title="双层壳"):
    return dict(
        time=stamp,
        sale=sale,
        tag=tag,
        title=title,
        id="1234567890123456789",
        url="https://example.org/item",
    )


class Tests(unittest.TestCase):
    def test_two_column_container(self):
        doc = tree()
        grid = next(
            n for n in doc.iter("node") if n.get("class", "").endswith("RecyclerView")
        )
        items = list(grid)
        row = ET.Element("node")
        for item in items:
            grid.remove(item)
            row.append(item)
        grid.append(row)
        self.assertEqual([r["sale"] for r in cards(doc, SHOP)[0]], ["0", "100+"])

    def test_already_crossed_yesterday(self):
        hs = [
            obs("2026-01-02 10:00:00", "99"),
            obs("2026-01-03 11:00:00", "100+"),
            obs("2026-01-04 09:00:00", "100+"),
        ]
        self.assertEqual(summarize({"a": hs}, date(2026, 1, 4))[1], [])

    def test_card_scoping(self):
        c, end = cards(tree(), SHOP)
        self.assertEqual(
            [(r["title"], r["sale"]) for r in c], [("新品壳", "0"), ("另一款", "100+")]
        )
        self.assertFalse(end)
        with self.assertRaises(ValueError):
            cards(tree(shop="相似旗舰店"), SHOP)

    @patch("capture.time.sleep")
    def test_pause_and_resume(self, _):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            p = Path(tmp) / "scan-2026-01-01T101000.jsonl"
            source = iter([tree(), tree(), tree(("不重叠", "第三款"))])
            with self.assertRaisesRegex(ValueError, "未重叠"):
                scan(SHOP, p, Device(), lambda: next(source))
            scan(
                SHOP,
                p,
                Device(),
                lambda: tree(("另一款", "第三款"), ("100+", "3"), bottom=True),
            )
            result, pending = observations(Path(tmp))
            self.assertEqual(len(result), 3)
            self.assertFalse(pending)
            self.assertTrue(
                json.loads(p.read_text(encoding="utf8").splitlines()[-1])["bottom"]
            )

    def test_uncertain_and_recent(self):
        hs = [
            obs("2026-01-02 10:00:00", "99", "今日上新"),
            obs("2026-01-04 09:00:00", "100+"),
        ]
        rows, watch = summarize({"a": hs}, date(2026, 1, 4))
        self.assertEqual(rows[0]["首次已售"], "99")
        self.assertEqual(watch[0]["关注原因"], "7天内已达百件")
        self.assertIn("↑至少1", watch[0]["销量变化"])
        for h in hs:
            h["tag"] = ""
        _, watch = summarize({"a": hs}, date(2026, 1, 4))
        self.assertIn("核实日期", watch[0]["关注原因"])

    def test_week_range_and_unknown_sales(self):
        hs = [
            obs("2026-01-04 11:00:00", "100+", "本周上新"),
            obs("2026-01-05 11:00:00", "100+"),
        ]
        rows, watch = summarize({"a": hs}, date(2026, 1, 5))
        self.assertEqual(rows[0]["上新日期"], "")
        self.assertFalse(watch)
        hs = [obs("2026-01-04 11:00:00", None)]
        row = summarize({"a": hs}, date(2026, 1, 4))[0][0]
        self.assertIsNone(row["最新已售"])
        self.assertEqual(count("1.2万+"), 12000)

    def test_same_title_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "scan-1.jsonl"
            h = obs("2026-01-02 00:00:00", "0")
            p.write_text(
                json.dumps(dict(start=0, time=h["time"], cards=[h, h])), encoding="utf8"
            )
            rec, pending = observations(p.parent)
            self.assertFalse(rec)
            self.assertEqual(len(pending), 2)
            (p.parent / "links.json").write_text(
                json.dumps(
                    {
                        "scan-1:0": {"id": "001", "url": ""},
                        "scan-1:1": {"id": "002", "url": ""},
                    }
                )
            )
            rec, pending = observations(p.parent)
            self.assertEqual(set(rec), {"001", "002"})

    def test_excel_zero_link_and_text_id(self):
        from openpyxl import load_workbook

        row = summarize(
            {"a": [obs("2026-01-02 08:00:00", "0", "今日上新")]}, date(2026, 1, 2)
        )[0][0]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.xlsx"
            excel(dict(detail=[row], watch=[], pending=[]), path)
            w = load_workbook(path)
            s = w["新品明细"]
            self.assertEqual(str(s["F2"].value), "0")
            self.assertEqual(s["I2"].data_type, "s")
            self.assertEqual(s["H2"].hyperlink.target, row["商品链接"])
            w.close()

    def test_watch_sync_requires_complete_latest_scan_in_preview_and_apply(self):
        detail = [{"商品名称": "示例壳"}]
        watch = [{"商品名称": "示例潜力款"}]
        tables = {
            "detail-id": {"sheet_id": "detail-id", "sheet_name": "明细"},
            "watch-id": {"sheet_id": "watch-id", "sheet_name": "潜力"},
        }
        cases = [
            ("missing", [], False),
            ("partial", [{"bottom": False}], False),
            ("latest partial", [{"bottom": True}, {"bottom": False}], False),
            ("complete", [{"bottom": True}], True),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            config.write_text(
                json.dumps({
                    "shop": SHOP,
                    "spreadsheet_token": "fixture-only",
                    "detail": {"id": "detail-id", "name": "明细"},
                    "watch": {"id": "watch-id", "name": "潜力"},
                }),
                encoding="utf-8",
            )
            for name, coverage, complete in cases:
                for apply in (False, True):
                    for only in ("both", "watch", "detail"):
                        with self.subTest(name=name, apply=apply, only=only):
                            args = [
                                "feishu.py", "--config", str(config),
                                "--date", "2026-01-04", "--only", only,
                            ]
                            if apply:
                                args.append("--apply")
                            output = io.StringIO()
                            data = dict(
                                detail=detail, watch=watch, pending=[], coverage=coverage
                            )
                            with (
                                patch("sys.argv", args),
                                patch("report.build", return_value=data),
                                patch("ledger.folder", return_value=Path(tmp)),
                                patch("feishu.Client") as client,
                                patch("feishu.run_details") as details,
                                patch("feishu.prioritize") as prioritize,
                                patch("feishu.run_watch") as refresh,
                                redirect_stdout(output),
                            ):
                                cli = client.return_value
                                cli.tables.return_value = tables
                                feishu_main()
                                if only in ("both", "detail"):
                                    details.assert_called_once_with(
                                        cli, tables["detail-id"], detail, apply
                                    )
                                    self.assertEqual(prioritize.call_count, int(apply))
                                else:
                                    details.assert_not_called()
                                    prioritize.assert_not_called()
                                if complete and only in ("both", "watch"):
                                    refresh.assert_called_once_with(
                                        cli, tables["watch-id"], watch, Path(tmp), apply
                                    )
                                else:
                                    refresh.assert_not_called()
                                if not complete and only in ("both", "watch"):
                                    action = "已保留" if apply else "将保留"
                                    self.assertIn(f"{action}现有潜力表", output.getvalue())
                                else:
                                    self.assertNotIn("保留现有潜力表", output.getvalue())

    def test_sync_replay_and_column_mapping(self):
        class Sheets:
            header = list(reversed(DETAIL))
            rows = {
                1: {letter(i): {"value": k} for i, k in enumerate(reversed(DETAIL), 1)}
            }

            def read(self, sid, area):
                import re

                start, end = map(int, re.findall(r"\d+", area))
                return {i: r.copy() for i, r in self.rows.items() if start <= i <= end}

            def writes(self, sid, ops, fresh=False):
                import re

                for op in ops:
                    col, pos = re.fullmatch(r"([A-Z])(\d+)", op["range"]).groups()
                    row = self.rows.setdefault(int(pos), {})
                    for j, c in enumerate(op["cells"][0]):
                        key = chr(ord(col) + j)
                        if fresh and key in row:
                            raise AssertionError("duplicate append")
                        if c:
                            row[key] = c

        cli = Sheets()
        meta = dict(sheet_id="test", row_count=20, column_count=9)
        hs = [obs("2026-01-02 00:00:00", "0", "今日上新")]

        def update():
            rows = summarize({"a": hs}, date(2026, 1, 4))[0]
            with redirect_stdout(io.StringIO()):
                run_details(cli, meta, rows, True)

        update()
        hs.append(obs("2026-01-04 00:00:00", "100+"))
        update()
        update()
        self.assertEqual(set(cli.rows), {1, 2})
        vals = {
            k: value(cli.rows[2].get(letter(i), {}), k)
            for i, k in enumerate(cli.header, 1)
        }
        self.assertEqual(vals["首次已售"], "0")
        self.assertEqual(vals["最新已售"], "100+")
        self.assertEqual(vals["商品 ID"], hs[0]["id"])
        self.assertEqual(vals["首次发现"], hs[0]["time"])


if __name__ == "__main__":
    unittest.main()
