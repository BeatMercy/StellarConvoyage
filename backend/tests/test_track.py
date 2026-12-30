"""长期跟踪：指标复刻与跟踪服务的单元测试（不依赖网络）。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from valuemeasure.data import darkpool, klines  # noqa: E402
from valuemeasure.db import Database  # noqa: E402
from valuemeasure.engine import indicator  # noqa: E402
from valuemeasure.services import track  # noqa: E402
from valuemeasure.utils.errors import ValidationError  # noqa: E402


def _build_bars(points: list[tuple[float, float, float, float]], start_day: int = 1) -> list[dict]:
    """points: (open, high, low, close, volume) → 日线序列。"""
    bars = []
    for index, point in enumerate(points):
        open_, high, low, close, volume = point
        bars.append(
            {
                "date": f"2026-{1 + (start_day + index) // 28:02d}-{1 + (start_day + index) % 28:02d}",
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
            }
        )
    return bars


def _uptrend(count: int = 90, start: float = 10.0, step: float = 0.1) -> list[tuple[float, float, float, float, float]]:
    points = []
    close = start
    for _ in range(count):
        open_ = close
        close = close + step
        points.append((open_, round(close * 1.008, 2), round(open_ * 0.994, 2), round(close, 2), 100_000))
    return points


class KlineCodeTests(unittest.TestCase):
    def test_a_share_codes(self) -> None:
        info = klines.normalize("688126")
        self.assertEqual(info["market"], "SH")
        self.assertEqual(info["secid"], "1.688126")
        self.assertTrue(info["wide"])
        self.assertEqual(klines.normalize("sh600977")["secid"], "1.600977")

    def test_hk_codes(self) -> None:
        for raw in ("01164", "1164", "1164.HK", "hk01164"):
            info = klines.normalize(raw)
            self.assertEqual(info["market"], "HK")
            self.assertEqual(info["code"], "01164")
            self.assertEqual(info["secid"], "116.01164")

    def test_us_codes(self) -> None:
        for raw in ("ANT", "ant", "ANT.US", "US.ANT", "105.ANT", "NASDAQ:ANT"):
            info = klines.normalize(raw)
            self.assertEqual(info["market"], "US")
            self.assertEqual(info["code"], "ANT")
            self.assertEqual(info["currency"], "USD")
            self.assertEqual(info["board"], "美股")
            self.assertEqual(info["secid"], "105.ANT")
            self.assertIn("105.ANT", info["secids"])
            self.assertEqual(info["tencent_symbols"][0], "usANT.OQ")

        baba = klines.normalize("BABA.N")
        self.assertEqual(baba["code"], "BABA")
        self.assertEqual(baba["secids"][0], "106.BABA")
        self.assertEqual(baba["tencent_symbols"][0], "usBABA.N")
        self.assertEqual(klines.normalize("brk.b")["code"], "BRK.B")
        self.assertEqual(klines.normalize("bf-b")["code"], "BF-B")

    def test_invalid_code(self) -> None:
        with self.assertRaises(Exception):
            klines.normalize("AB$C")


class DarkpoolTests(unittest.TestCase):
    def test_aggregate_by_date_and_venue(self) -> None:
        rows = [
            {
                "tradeReportDate": "2026-12-14",
                "securitiesInformationProcessorSymbolIdentifier": "ANT",
                "shortParQuantity": 724029.654207,
                "shortExemptParQuantity": 244,
                "totalParQuantity": 1032378.481329,
                "marketCode": "B",
            },
            {
                "tradeReportDate": "2026-12-14",
                "securitiesInformationProcessorSymbolIdentifier": "ANT",
                "shortParQuantity": 37159345.966866,
                "shortExemptParQuantity": 334282,
                "totalParQuantity": 61831241.691221,
                "marketCode": "Q",
            },
            {
                "tradeReportDate": "2026-12-14",
                "securitiesInformationProcessorSymbolIdentifier": "ANT",
                "shortParQuantity": 1640349.62738,
                "shortExemptParQuantity": 1993,
                "totalParQuantity": 2465546.20889,
                "marketCode": "N",
            },
            {
                "tradeReportDate": "2026-12-14",
                "securitiesInformationProcessorSymbolIdentifier": "AAPL",
                "shortParQuantity": 1,
                "shortExemptParQuantity": 0,
                "totalParQuantity": 2,
                "marketCode": "Q",
            },
            {
                "tradeReportDate": "2026-12-15",
                "securitiesInformationProcessorSymbolIdentifier": "ANT",
                "shortParQuantity": 10,
                "shortExemptParQuantity": 0,
                "totalParQuantity": 20,
                "marketCode": "Q",
            },
        ]
        result = darkpool.aggregate_rows("ANT", rows)
        self.assertEqual([row["date"] for row in result], ["2026-12-14", "2026-12-15"])
        self.assertAlmostEqual(result[0]["total_volume"], 65329166.38144, places=3)
        self.assertAlmostEqual(result[0]["short_volume"], 39523725.248453, places=3)
        self.assertAlmostEqual(result[0]["short_exempt_volume"], 336519.0)
        self.assertAlmostEqual(result[0]["short_ratio"], 60.5, places=1)
        self.assertEqual(result[1]["short_ratio"], 50.0)
        self.assertEqual(darkpool.aggregate_rows("ANT", []), [])


class IndicatorTests(unittest.TestCase):
    def test_s1_fires_on_high_volume_breakdown(self) -> None:
        points = _uptrend(90)
        previous_close = points[-1][3]
        # 高位放量大阴线：-8.9%，量 3 倍，收在当日最低
        points.append(
            (
                round(previous_close * 1.01, 2),
                round(previous_close * 1.012, 2),
                round(previous_close * 0.905, 2),
                round(previous_close * 0.911, 2),
                300_000,
            )
        )
        result = indicator.analyze(_build_bars(points))
        s1 = [signal for signal in result["signals"] if signal["kind"] == "s1"]
        self.assertEqual(len(s1), 1)
        self.assertEqual(s1[0]["date"], result["bars"][-1]["date"])
        self.assertGreaterEqual(result["latest"]["scores"]["total"], 7)

    def test_no_s1_on_quiet_small_drop(self) -> None:
        points = _uptrend(90)
        previous_close = points[-1][3]
        points.append(
            (
                previous_close,
                round(previous_close * 1.004, 2),
                round(previous_close * 0.99, 2),
                round(previous_close * 0.992, 2),
                100_000,
            )
        )
        result = indicator.analyze(_build_bars(points))
        self.assertEqual([s for s in result["signals"] if s["kind"] == "s1"], [])

    def test_kdj_buy_point_after_crash(self) -> None:
        points: list[tuple[float, float, float, float, float]] = []
        close = 10.0
        for _ in range(30):
            points.append((close, close * 1.004, close * 0.996, close, 100_000))
        for _ in range(5):
            previous = close
            close = round(close * 0.985, 3)
            points.append((previous, previous * 1.002, close, close, 120_000))
        # 反弹一天，把 J 从负值拉回 0 以上
        points.append((close, close * 1.06, close * 0.995, round(close * 1.05, 3), 180_000))
        result = indicator.analyze(_build_bars(points))
        kinds = {signal["kind"] for signal in result["signals"]}
        self.assertIn("buy", kinds)

    @staticmethod
    def _dcbp_points() -> list[tuple[float, float, float, float, float]]:
        """先涨 → 回落 → 反弹 → 再回落（价格更低但跌势更缓）→ 反弹，构造底背离。"""
        points: list[tuple[float, float, float, float, float]] = []
        close = 20.0
        phases = ((12, 1.004, 1.005, 0.997), (6, 0.986, 1.003, 0.998), (4, 1.012, 1.003, 0.996), (6, 0.992, 1.003, 0.998), (2, 1.02, 1.003, 0.996))
        for count, step, high_k, low_k in phases:
            for _ in range(count):
                open_ = close
                close = round(close * step, 2)
                points.append((open_, round(close * high_k, 2), round(close * low_k, 2), close, 100_000))
        return points

    def test_dcbp_bottom_divergence_bar(self) -> None:
        result = indicator.analyze(_build_bars(self._dcbp_points()))
        bars = result["bars"]
        for key in ("dc", "dcbp", "dcbpDiv", "dcbpAll", "dcbar"):
            self.assertIn(key, bars[-1])
        self.assertEqual([i for i, bar in enumerate(bars) if bar["dcbp"]], [28])
        self.assertEqual([i for i, bar in enumerate(bars) if bar["dcbpDiv"]], [28])
        self.assertGreater(
            sum(1 for bar in bars if bar["dcbpAll"]),
            sum(1 for bar in bars if bar["dcbpDiv"]),
        )
        signal = bars[28]
        self.assertLess(signal["dc"], 0)
        self.assertIsNotNone(signal["dcbar"])
        self.assertLess(signal["dcbar"], 0)
        self.assertGreater(signal["dc"], signal["dcbar"])
        self.assertTrue(result["latest"]["dcbp"] is False)
        self.assertIsNone(bars[-1]["dcbar"])

    def test_dcbp_quiet_uptrend_has_no_signal(self) -> None:
        result = indicator.analyze(_build_bars(_uptrend(80)))
        self.assertFalse(any(bar["dcbp"] for bar in result["bars"]))
        self.assertTrue(all(bar["dc"] is not None for bar in result["bars"]))
        self.assertTrue(all(bar["dc"] > 0 for bar in result["bars"][1:]))

    def test_dcbp_without_divergence_filter_fires_more(self) -> None:
        points = self._dcbp_points()
        with_div = sum(1 for bar in indicator.analyze(_build_bars(points))["bars"] if bar["dcbp"])
        loose = indicator.IndicatorSettings(dcbp_div=False)
        without_div = sum(1 for bar in indicator.analyze(_build_bars(points), loose)["bars"] if bar["dcbp"])
        self.assertGreater(without_div, with_div)

    def test_series_length_and_shape(self) -> None:
        result = indicator.analyze(_build_bars(_uptrend(80)))
        self.assertEqual(len(result["bars"]), 80)
        for key in ("bbi", "base", "trend", "j", "scores", "flags"):
            self.assertIn(key, result["bars"][-1])
        self.assertEqual(set(result["bars"][-1]["flags"]), {"buy", "probe", "add", "reduce", "s1", "s2"})


class TrackServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "track-test.db")
        self.db.init()
        track.seed(self.db)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_seed_creates_three_items(self) -> None:
        items = self.db.track_items()
        self.assertEqual([item["code"] for item in items], ["688126", "600977", "01164"])
        payload = track.list_payload(self.db)
        self.assertEqual(payload["summary"]["total"], 3)
        self.assertEqual(payload["summary"]["pending"], 3)

    def test_seed_has_no_preset_groups(self) -> None:
        payload = track.list_payload(self.db)
        self.assertEqual(payload["groups"], [])
        self.assertEqual(payload["ungrouped"], 3)
        self.assertTrue(all(item["group"] is None for item in payload["items"]))

    def test_legacy_theme_groups_are_cleared(self) -> None:
        """旧版本自动写入的题材分组应被清理，改成用户自定义分组。"""
        for code, name in (("688126", "半导体"), ("600977", "影视传媒"), ("01164", "资源周期")):
            group = self.db.create_track_group(name)
            self.db.set_track_item_group(code, group["id"])
        self.assertEqual(len(self.db.track_groups()), 3)

        track.seed(self.db)

        self.assertEqual(self.db.track_groups(), [])
        self.assertTrue(all(item["group_id"] is None for item in self.db.track_items()))

    def test_group_crud_and_assign(self) -> None:
        created = track.save_group(self.db, {"name": "高股息"})
        group_id = created["group"]["id"]
        renamed = track.save_group(self.db, {"id": group_id, "name": "高股息红利"})
        self.assertEqual(renamed["group"]["name"], "高股息红利")

        assigned = track.assign_group(self.db, {"code": "600977", "groupId": group_id})
        item = next(entry for entry in assigned["list"]["items"] if entry["code"] == "600977")
        self.assertEqual(item["group"]["name"], "高股息红利")

        track.save_plan(self.db, {"code": "688126", "group_id": group_id})
        self.assertEqual(self.db.track_item("688126")["group_id"], group_id)

        removed = track.remove_group(self.db, {"id": group_id})
        self.assertEqual(removed["removed"], group_id)
        codes = {entry["code"]: entry.get("group") for entry in removed["list"]["items"]}
        self.assertIsNone(codes["688126"])
        self.assertIsNone(codes["600977"])

    def test_duplicate_group_name_rejected(self) -> None:
        track.save_group(self.db, {"name": "核心持仓"})
        with self.assertRaises(Exception):
            track.save_group(self.db, {"name": "核心持仓"})

    def test_plan_and_events(self) -> None:
        track.save_plan(
            self.db,
            {
                "code": "688126",
                "buy_low": 20.5,
                "buy_high": 22.0,
                "target1": 28.0,
                "stop_price": 19.0,
                "position_pct": 30,
                "status": "hold",
            },
        )
        item = self.db.track_item("688126")
        assert item is not None
        self.assertEqual(item["buy_low"], 20.5)
        self.assertEqual(item["status"], "hold")

        event = track.add_event(
            self.db, {"code": "688126", "action": "买入", "price": 21.3, "shares": 1000, "note": "首批"}
        )
        self.assertEqual(event["action"], "买入")
        events = self.db.track_events("688126")
        self.assertEqual(len(events), 1)
        track.remove_event(self.db, {"id": event["id"]})
        self.assertEqual(self.db.track_events("688126"), [])

    def test_snapshot_with_synthetic_candles(self) -> None:
        bars = _build_bars(_uptrend(120))
        self.db.replace_candles(
            track.series_id("688126"),
            [(bar["date"], bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"]) for bar in bars],
            "test",
        )
        stored = self.db.candles(track.series_id("688126"))
        self.assertEqual(stored[-1]["volume"], 100_000)
        payload = track.list_payload(self.db)
        item = next(entry for entry in payload["items"] if entry["code"] == "688126")
        self.assertFalse(item["pending"])
        self.assertIsNotNone(item["latest"])
        self.assertEqual(item["count"], 120)
        detail = track.detail(self.db, "688126")
        self.assertEqual(len(detail["bars"]), 120)
        self.assertIn("advice", detail)

    def test_volume_feeds_s1_score(self) -> None:
        """成交量必须落库并参与放量分，否则 S1 的“放量”维度会失效。"""
        points = _uptrend(90)
        previous_close = points[-1][3]
        points.append(
            (
                round(previous_close * 1.01, 2),
                round(previous_close * 1.012, 2),
                round(previous_close * 0.905, 2),
                round(previous_close * 0.911, 2),
                900_000,
            )
        )
        bars = _build_bars(points)
        self.db.replace_candles(
            track.series_id("600977"),
            [(bar["date"], bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"]) for bar in bars],
            "test",
        )
        detail = track.detail(self.db, "600977")
        self.assertGreaterEqual(detail["latest"]["scores"]["volume"], 2)

    def test_draft_plan(self) -> None:
        bars = _build_bars(_uptrend(120))
        self.db.replace_candles(
            track.series_id("600977"),
            [(bar["date"], bar["open"], bar["high"], bar["low"], bar["close"]) for bar in bars],
            "test",
        )
        draft = track.draft_plan(self.db, "600977")
        self.assertLess(draft["buyLow"], draft["buyHigh"])
        self.assertLess(draft["stop"], draft["buyLow"])
        self.assertGreater(draft["target1"], draft["buyHigh"])

    def test_us_item_with_candles(self) -> None:
        self.db.upsert_track_item(
            {
                "code": "ANT",
                "name": "Anthropic",
                "market": "US",
                "currency": "USD",
                "board": "美股",
                "status": "watch",
            }
        )
        bars = _build_bars(_uptrend(30))
        self.db.replace_candles(
            track.series_id("ANT"),
            [(bar["date"], bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"]) for bar in bars],
            "test",
        )
        payload = track.list_payload(self.db)
        item = next(entry for entry in payload["items"] if entry["code"] == "ANT")
        self.assertEqual(item["currency"], "USD")
        self.assertEqual(item["board"], "美股")
        self.assertFalse(item["pending"])
        detail = track.detail(self.db, "ANT")
        self.assertEqual(detail["item"]["market"], "US")
        self.assertEqual(detail["meta"]["count"], 30)
        self.assertTrue(track._wide(detail["item"]))

    def test_darkpool_payload_with_cache(self) -> None:
        self.db.upsert_track_item(
            {
                "code": "ANT",
                "name": "Anthropic",
                "market": "US",
                "currency": "USD",
                "board": "美股",
                "status": "watch",
            }
        )
        bars = _build_bars(_uptrend(12))
        self.db.replace_candles(
            track.series_id("ANT"),
            [(bar["date"], bar["open"], bar["high"], bar["low"], bar["close"], bar["volume"]) for bar in bars],
            "test",
        )
        dark_rows = [
            {
                "date": bars[-2]["date"],
                "total_volume": 40000.0,
                "short_volume": 20000.0,
                "short_exempt_volume": 0.0,
            },
            {
                "date": bars[-1]["date"],
                "total_volume": 50000.0,
                "short_volume": 30000.0,
                "short_exempt_volume": 0.0,
            },
        ]
        self.assertEqual(self.db.replace_darkpool("ANT", dark_rows, "test"), 2)
        payload = track.darkpool_payload(self.db, "ANT")
        self.assertEqual(payload["source"], "finra_regsho")
        self.assertEqual(payload["summary"]["count"], 2)
        self.assertAlmostEqual(payload["summary"]["offShare"], 50.0)
        self.assertAlmostEqual(payload["summary"]["shortRatio"], 60.0)
        self.assertAlmostEqual(payload["summary"]["avgOffShare5"], 45.0)
        self.assertAlmostEqual(payload["summary"]["avgShortRatio5"], 55.0)
        self.assertEqual([row["date"] for row in payload["rows"]], [bars[-2]["date"], bars[-1]["date"]])
        self.assertAlmostEqual(payload["rows"][0]["offShare"], 40.0)
        self.assertAlmostEqual(payload["rows"][0]["shortRatio"], 50.0)
        listing = track.list_payload(self.db)
        ant = next(entry for entry in listing["items"] if entry["code"] == "ANT")
        self.assertEqual(ant["darkpool"]["date"], bars[-1]["date"])
        self.assertAlmostEqual(ant["darkpool"]["offShare"], 50.0)
        self.assertAlmostEqual(ant["darkpool"]["shortRatio"], 60.0)

    def test_darkpool_rejects_non_us(self) -> None:
        with self.assertRaises(ValidationError):
            track.darkpool_payload(self.db, "688126")

    def test_refresh_updates_darkpool_for_us(self) -> None:
        self.db.upsert_track_item(
            {
                "code": "ANT",
                "name": "Anthropic",
                "market": "US",
                "currency": "USD",
                "board": "美股",
                "status": "watch",
            }
        )
        bars = _build_bars(_uptrend(20))
        dark_rows = [
            {
                "date": bars[-1]["date"],
                "total_volume": 50000.0,
                "short_volume": 30000.0,
                "short_exempt_volume": 0.0,
            }
        ]
        with patch.object(
            track.klines,
            "fetch_daily",
            return_value={"name": "Anthropic", "bars": bars, "source": "test"},
        ) as mock_fetch, patch.object(
            track.darkpool,
            "fetch_daily",
            return_value=dark_rows,
        ) as mock_darkpool:
            result = track.refresh(self.db, "ANT")
        self.assertTrue(result["results"][0]["ok"])
        self.assertEqual(result["results"][0]["darkpool"]["bars"], 1)
        self.assertIsNone(result["results"][0]["darkpoolError"])
        self.assertEqual(self.db.candles(track.series_id("ANT"))[-1]["date"], bars[-1]["date"])
        self.assertEqual(self.db.darkpool_rows("ANT")[0]["total_volume"], 50000.0)
        mock_fetch.assert_called_once()
        mock_darkpool.assert_called_once_with("ANT")


if __name__ == "__main__":
    unittest.main()
