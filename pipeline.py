"""A daily market data pipeline that would rather stop than store bad data.

Each run: fetch one day -> check it -> add it once -> recompute indicators -> write a manifest.
The exchange here is invented, and the feed breaks on purpose on some days.

Run: python pipeline.py --days 60
"""
import argparse
import csv
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

SYMBOLS = {"TEAK": "Materials", "LOTUS": "Food", "KITE": "Transport", "MONSOON": "Energy", "CORAL": "Hotels"}
FIELDS = ["date", "symbol", "sector", "close", "regular_volume", "block_volume", "turnover"]
MAX_MOVE = 0.35                      # a bigger one-day move is treated as a data error
START = date(2026, 1, 5)


class BadFeed(Exception):
    """The day's data failed a check, so nothing is stored."""


# ---------- the invented exchange ----------
def trading_days(n, start=START):
    d, out = start, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def fake_feed(day, breaks=True):
    """One day's trades. The same day always gives the same answer."""
    n = (day - START).days
    rows = []
    for i, (symbol, sector) in enumerate(SYMBOLS.items()):
        walk = random.Random(f"walk-{symbol}")
        price = 40.0 + 25 * i
        for _ in range(n + 1):
            price *= 1 + walk.gauss(0.0005, 0.015)
        price = round(price, 2)
        rng = random.Random(f"{day}-{symbol}")
        regular = rng.randint(5_000, 90_000)
        block = rng.randint(50_000, 400_000) if rng.random() < 0.12 else 0
        rows.append({"date": day.isoformat(), "symbol": symbol, "sector": sector, "close": price,
                     "regular_volume": regular, "block_volume": block,
                     "turnover": round(price * (regular + block), 2)})
    if breaks:
        if n % 31 == 9:
            rows[2]["close"] = round(rows[2]["close"] * 10, 2)                      # a slipped decimal point
        elif n % 31 == 17:
            rows = [{**r, "date": (day - timedelta(days=1)).isoformat()} for r in rows]   # yesterday's file again
        elif n % 31 == 23:
            rows = rows[:-1]                                                        # a company is missing
    return rows


# ---------- the checks ----------
def check(rows, day, last_close):
    """Raise BadFeed with a plain reason, or return the rows unchanged."""
    if {r["date"] for r in rows} != {day.isoformat()}:
        raise BadFeed(f"stale: file is dated {rows[0]['date'] if rows else 'nothing'}")
    names = [r["symbol"] for r in rows]
    if len(names) != len(set(names)):
        raise BadFeed("a company appears twice")
    missing = set(last_close) - set(names)
    if missing:
        raise BadFeed(f"missing: {', '.join(sorted(missing))}")
    for r in rows:
        if r["close"] <= 0 or r["regular_volume"] < 0 or r["block_volume"] < 0:
            raise BadFeed(f"{r['symbol']}: impossible number")
        old = last_close.get(r["symbol"])
        if old and abs(r["close"] / old - 1) > MAX_MOVE:
            raise BadFeed(f"{r['symbol']}: moved {r['close'] / old - 1:+.0%} in a day")
        expected = r["close"] * (r["regular_volume"] + r["block_volume"])
        if abs(r["turnover"] - expected) > 1:
            raise BadFeed(f"{r['symbol']}: turnover does not add up")
    return rows


# ---------- the store: one CSV a month ----------
def read_csv(path):
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_if_changed(path, rows, fields):
    """Write a CSV only when its content changes. Returns True if it did."""
    lines = [",".join(fields)] + [",".join(str(r[k]) for k in fields) for r in rows]
    text = "\n".join(lines) + "\n"
    if path.exists() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(text)
    temp.replace(path)                      # swap in one step, so a crash never leaves half a file
    return True


def history(root):
    rows = []
    for p in sorted((root / "trades").glob("*.csv")):
        rows += read_csv(p)
    return rows


def last_closes(rows, day):
    """Each company's last price before the day, so a late day is never judged by the future."""
    return {r["symbol"]: float(r["close"]) for r in rows if r["date"] < day.isoformat()}


# ---------- indicators ----------
def sma(values, n):
    return round(sum(values[-n:]) / n, 2) if len(values) >= n else ""


def rsi(values, n=14):
    """Wilder's relative strength index. Blank until there is enough history."""
    if len(values) <= n:
        return ""
    moves = [b - a for a, b in zip(values, values[1:])]
    gain = sum(max(m, 0) for m in moves[:n]) / n
    loss = sum(max(-m, 0) for m in moves[:n]) / n
    for m in moves[n:]:
        gain = (gain * (n - 1) + max(m, 0)) / n
        loss = (loss * (n - 1) + max(-m, 0)) / n
    return 100.0 if loss == 0 else round(100 - 100 / (1 + gain / loss), 1)


def latest_indicators(rows):
    closes = {}
    for r in rows:
        closes.setdefault(r["symbol"], []).append(float(r["close"]))
    return [{"symbol": s, "close": v[-1], "sma_5": sma(v, 5), "sma_20": sma(v, 20), "rsi_14": rsi(v)}
            for s, v in sorted(closes.items())]


# ---------- one run ----------
def run_day(day, root, feed=fake_feed):
    """Returns 'stored', 'already stored' or 'stopped: <reason>'."""
    root = Path(root)
    month = root / "trades" / f"{day:%Y-%m}.csv"
    stored = read_csv(month)
    if any(r["date"] == day.isoformat() for r in stored):
        return "already stored"
    try:
        rows = check(feed(day), day, last_closes(history(root), day))
    except BadFeed as problem:
        with_log = read_csv(root / "problems.csv")
        entry = {"date": day.isoformat(), "reason": str(problem).replace(",", ";")}
        if entry not in with_log:
            write_if_changed(root / "problems.csv", with_log + [entry], ["date", "reason"])
        return f"stopped: {problem}"
    write_if_changed(month, sorted(stored + rows, key=lambda r: (r["date"], r["symbol"])), FIELDS)
    everything = history(root)
    write_if_changed(root / "indicators.csv", latest_indicators(everything),
                     ["symbol", "close", "sma_5", "sma_20", "rsi_14"])
    write_manifest(root, everything)
    return "stored"


def write_manifest(root, rows):
    files = sorted((root / "trades").glob("*.csv"))
    manifest = {"last_date": rows[-1]["date"], "rows": len(rows),
                "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def verify(root):
    """Names of files whose fingerprint no longer matches the manifest."""
    root = Path(root)
    if not (root / "manifest.json").exists():
        return []
    manifest = json.loads((root / "manifest.json").read_text())
    return [n for n, h in manifest["files"].items()
            if not (root / "trades" / n).exists()
            or hashlib.sha256((root / "trades" / n).read_bytes()).hexdigest() != h]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--out", default="data")
    a = ap.parse_args()
    count = {"stored": 0, "already stored": 0, "stopped": 0}
    for d in trading_days(a.days):
        result = run_day(d, a.out)
        count[result.split(":")[0]] += 1
        if result.startswith("stopped"):
            print(f"{d}  {result}")
    print(f"\nStored {count['stored']}, skipped {count['already stored']} already stored, stopped {count['stopped']}")
    print(f"Changed files: {verify(a.out) or 'none'}\n")
    print(f"{'':10}{'close':>9}{'5-day':>9}{'20-day':>9}{'RSI':>7}")
    for r in read_csv(Path(a.out) / "indicators.csv"):
        print(f"{r['symbol']:10}{r['close']:>9}{r['sma_5']:>9}{r['sma_20']:>9}{r['rsi_14']:>7}")
