from datetime import date

import pytest

import pipeline as p

DAYS = p.trading_days(60)


def clean(day):
    return p.fake_feed(day, breaks=False)


def test_running_twice_changes_nothing(tmp_path):
    for d in DAYS[:10]:
        p.run_day(d, tmp_path, clean)
    before = {f.name: f.read_bytes() for f in tmp_path.rglob("*.*") if f.is_file()}
    assert p.run_day(DAYS[3], tmp_path, clean) == "already stored"
    assert before == {f.name: f.read_bytes() for f in tmp_path.rglob("*.*") if f.is_file()}


def test_a_bad_day_stores_nothing(tmp_path):
    p.run_day(DAYS[0], tmp_path, clean)
    rows = len(p.history(tmp_path))
    broken = [{**r, "close": r["close"] * 10} for r in clean(DAYS[1])]
    assert p.run_day(DAYS[1], tmp_path, lambda d: broken).startswith("stopped")
    assert len(p.history(tmp_path)) == rows


def test_a_stopped_day_can_be_filled_later(tmp_path):
    p.run_day(DAYS[0], tmp_path, clean)
    assert p.run_day(DAYS[1], tmp_path, lambda d: clean(d)[:-1]).startswith("stopped: missing")
    assert p.run_day(DAYS[1], tmp_path, clean) == "stored"


def test_a_day_filled_late_gives_the_same_files(tmp_path):
    for d in DAYS[:30]:
        p.run_day(d, tmp_path / "in_order", clean)
    for d in DAYS[:5] + DAYS[6:30] + [DAYS[5]]:
        p.run_day(d, tmp_path / "late", clean)
    for name in ["trades/2026-01.csv", "trades/2026-02.csv", "indicators.csv", "manifest.json"]:
        assert (tmp_path / "in_order" / name).read_text() == (tmp_path / "late" / name).read_text()


def test_yesterdays_file_is_refused():
    with pytest.raises(p.BadFeed, match="stale"):
        p.check(clean(DAYS[0]), DAYS[1], {})


def test_turnover_must_add_up():
    rows = clean(DAYS[0])
    rows[0]["turnover"] += 500
    with pytest.raises(p.BadFeed, match="add up"):
        p.check(rows, DAYS[0], {})


def test_each_month_gets_its_own_file(tmp_path):
    for d in DAYS[:30]:
        p.run_day(d, tmp_path, clean)
    assert [f.name for f in sorted((tmp_path / "trades").iterdir())] == ["2026-01.csv", "2026-02.csv"]


def test_a_changed_file_is_noticed(tmp_path):
    p.run_day(DAYS[0], tmp_path, clean)
    assert p.verify(tmp_path) == []
    f = tmp_path / "trades" / "2026-01.csv"
    f.write_text(f.read_text().replace("TEAK", "OAK"))
    assert p.verify(tmp_path) == ["2026-01.csv"]


def test_indicators_stay_blank_without_enough_history():
    assert p.sma([1, 2, 3], 5) == ""
    assert p.rsi(list(range(14))) == ""
    assert p.sma([1, 2, 3, 4, 5], 5) == 3
    assert p.rsi(list(range(1, 20))) == 100.0
    assert p.rsi([1, 2] * 10) == pytest.approx(50, abs=5)


def test_no_weekends():
    assert all(d.weekday() < 5 for d in DAYS) and DAYS[0] == date(2026, 1, 5)
