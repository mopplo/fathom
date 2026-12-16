from datetime import UTC, datetime, timedelta

from fathom.adapters.cex_spot import CexSpotAdapter
from fathom.core.config import Settings
from fathom.history.collect import (
    book_quote_row,
    floor_minute,
    kline_rows,
    run_history,
    yes_token_id,
)

NOW = datetime(2026, 12, 16, 12, 30, 45, tzinfo=UTC)


def _ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


def _kline(open_time: datetime, close: float) -> list:
    close_time = open_time + timedelta(hours=1) - timedelta(milliseconds=1)
    return [_ms(open_time), "0", "0", "0", str(close), "0", _ms(close_time)]


def test_kline_rows_drop_the_forming_candle():
    closed = _kline(NOW.replace(minute=0, second=0) - timedelta(hours=1), 100.0)
    forming = _kline(NOW.replace(minute=0, second=0), 101.0)
    rows = kline_rows("BTCUSDT", "1h", [closed, forming], NOW)
    assert [row["close"] for row in rows] == [100.0]
    assert rows[0]["instrument"] == "BTCUSDT"
    assert rows[0]["interval"] == "1h"
    assert rows[0]["close_time"] <= NOW


def test_book_quote_row_sorts_best_first_and_floors_ts():
    raw = {
        "bids": [{"price": "0.40", "size": "10"}, {"price": "0.42", "size": "5"}],
        "asks": [{"price": "0.47", "size": "8"}, {"price": "0.45", "size": "3"}],
    }
    row = book_quote_row("polymarket:m1", raw, NOW, depth=10)
    assert row is not None
    assert row["bid"] == 0.42
    assert row["ask"] == 0.45
    assert row["mid"] == 0.435
    assert row["ts"] == datetime(2026, 12, 16, 12, 30, tzinfo=UTC)
    assert row["book"]["bids"] == [[0.42, 5.0], [0.40, 10.0]]
    assert row["book"]["asks"] == [[0.45, 3.0], [0.47, 8.0]]


def test_book_quote_row_skips_empty_books():
    assert book_quote_row("polymarket:m1", {"bids": [], "asks": []}, NOW) is None


def test_floor_minute_and_token_parsing():
    assert floor_minute(NOW).second == 0
    assert yes_token_id({"clobTokenIds": '["yes","no"]'}) == "yes"
    assert yes_token_id({"clobTokenIds": ["a", "b"]}) == "a"
    assert yes_token_id({}) is None


class _HistoryRepo:
    def __init__(self) -> None:
        self.klines: list[dict] = []
        self.quotes: list[dict] = []

    def insert_kline_history(self, conn, rows):
        self.klines.extend(rows)
        return len(rows)

    def insert_quote_history(self, conn, rows):
        self.quotes.extend(rows)
        return len(rows)

    def list_recent_pred_markets(self, conn, *, hours, limit):
        return [
            {"market_id": "m1", "raw": {"clobTokenIds": '["tok1","tok2"]'}},
            {"market_id": "m2", "raw": {}},
        ]


class _Conn:
    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def test_backfill_pages_from_start_time_without_repeating():
    from fathom.history.collect import collect_klines

    start = NOW.replace(minute=0, second=0) - timedelta(hours=5)
    klines = [_kline(start + timedelta(hours=i), 100.0 + i) for i in range(6)]
    cex = CexSpotAdapter(klines_by_symbol={"BTCUSDT": klines}, symbols=["BTCUSDT"])
    store = _HistoryRepo()
    written = collect_klines(
        _Conn(), store, cex, ["BTCUSDT"], ["1h"], now=NOW, backfill_days=1
    )
    assert written == 5
    assert len({row["open_time"] for row in store.klines}) == 5


def test_run_history_writes_klines_and_quotes():
    start = NOW.replace(minute=0, second=0) - timedelta(hours=3)
    klines = [_kline(start + timedelta(hours=i), 100.0 + i) for i in range(4)]
    cex = CexSpotAdapter(
        Settings(DATABASE_URL="postgresql://x", PAPER_SYMBOLS="BTCUSDT"),
        klines_by_symbol={"BTCUSDT": klines},
    )
    store = _HistoryRepo()
    books = {"tok1": {"bids": [{"price": "0.5", "size": "1"}], "asks": []}}
    detail = run_history(
        _Conn(),
        Settings(DATABASE_URL="postgresql://x", PAPER_SYMBOLS="BTCUSDT"),
        cex=cex,
        fetch_book=books.get,
        store=store,
        intervals=("1h",),
        now=NOW,
    )
    assert detail["klines"] == 3
    assert detail["quotes"] == 1
    assert detail["skipped_markets"] == 1
    assert store.quotes[0]["instrument"] == "polymarket:m1"
    assert store.quotes[0]["book"]["token_id"] == "tok1"
