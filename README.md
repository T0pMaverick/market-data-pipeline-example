# A market data pipeline that stops instead of storing bad data

A small, tested example of a daily data pipeline. The exchange, its five companies and every price are invented, and the feed breaks on purpose on some days.

```
python pipeline.py --days 60
python pipeline.py --days 60     # run it again: nothing changes
python -m pytest
```

Python 3.8 or newer. Nothing to install, apart from `pytest` for the tests.

## What one run does

| Step | What happens |
|---|---|
| Fetch | Get one day's trades |
| Check | Refuse the day if anything looks wrong |
| Store | Add the day once, to that month's file |
| Compute | Update the 5-day and 20-day averages and the RSI |
| Fingerprint | Record a hash of each file, so a later change is noticed |

## What it caught in 60 days

```
2026-01-14  stopped: KITE: moved +923% in a day
2026-01-22  stopped: stale: file is dated 2026-01-21
2026-01-28  stopped: missing: CORAL
2026-03-17  stopped: KITE: moved +891% in a day
2026-03-25  stopped: stale: file is dated 2026-03-24

Stored 55, skipped 0 already stored, stopped 5
```

A slipped decimal point, yesterday's file sent again, and a missing company. None of them reached the data.

## The rules behind it

- **All or nothing.** If one row fails, the whole day is refused. A gap is easy to see. A wrong number is not.
- **Safe to repeat.** Running a day twice changes nothing, so a failed job can simply be run again.
- **No judging by the future.** A day that is filled in late is compared only with earlier days. A test covers this.
- **Block trades are kept apart.** Large negotiated trades sit in their own column, so they don't look like ordinary buying.
- **Blank beats a guess.** An indicator stays empty until there is enough history to work it out.

## Where it comes from

I run a private pipeline on the same principles for the Colombo Stock Exchange. No code or data from it is used here. MIT licence.
