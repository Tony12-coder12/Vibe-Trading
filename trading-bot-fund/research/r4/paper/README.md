# F3 paper-trading logs

- `<session>.json`: one log per NYSE session the trader acted on (targets, positions, orders, fills sent, warnings). A second run for the same session is saved as `<session>-rerun-<UTC time>.json`; the first is never overwritten.
- `equity.csv`: one row per session.
  - `equity`: the account at that session's close (Alpaca's `last_equity` when the run happens before the next open).
  - `equity_at_run`: the value at run time, which moves with pre-market and overnight trading.
  - `stale_data` = 1: the trader refused to trade because the close it needed wasn't available.
- `KILL_SWITCH_ON` (only if it ever trips): while it exists, the trader places no orders. Delete it after reviewing to resume.
- `review_<date>.md`: the monthly forward reviews.

**Correction on Dec 21, 2026.** Before then, runs logged Alpaca's pre-market `equity` as the close, off by up to about 0.7% on weekdays. The `equity` column was replaced with Alpaca's own daily closes (portfolio history); the old numbers are kept as `equity_at_run`. The Dec 15 row was added: that day's run had stale data and its log was saved as `2026-12-14-rerun-2026-12-16T1009Z.json`. Drawdowns were recomputed from the corrected closes.
