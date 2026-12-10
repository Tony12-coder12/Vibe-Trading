"""Command line: python -m quantfund {exam,today,demo} [options]

  exam   run every pre-registered Round 3 version on real data and write the report
  today  print and save today's target book for one version (no orders are sent)
  demo   run the exam on a synthetic market (offline smoke test; not evidence)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config, data as qdata
from .exam import run_exam


def _load(args) -> qdata.PriceData:
    if args.source == "csv":
        if not args.csv_dir:
            sys.exit("--csv-dir is required with --source csv")
        d = qdata.load_csv_dir(args.csv_dir, end=args.end)
    else:
        d = qdata.load_yahoo(cache_dir=args.cache, end=args.end, offline=args.offline)
    if getattr(args, "stock_panel", None):
        panel = qdata.load_stock_panel(args.stock_panel)
        d = qdata.add_stock_panel(d, panel)
    for n in d.notes:
        print("  note:", n)
    return d


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m quantfund", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def data_args(sp):
        sp.add_argument("--source", choices=("yahoo", "csv"), default="yahoo")
        sp.add_argument("--csv-dir", help="folder of TICKER.csv daily bars (with --source csv)")
        sp.add_argument("--cache", default="data/quantfund_cache", help="Yahoo download cache")
        sp.add_argument("--offline", action="store_true", help="use only cached Yahoo files")
        sp.add_argument("--end", help="last date to use (YYYY-MM-DD); default: latest")
        sp.add_argument("--stock-panel", help="stock bars for sleeve S5 (CSV/Parquet, or a folder of CSVs)")

    ex = sub.add_parser("exam", help="run the Round 3 exam")
    data_args(ex)
    ex.add_argument("--out", default="research/r3/out")

    td = sub.add_parser("today", help="today's target book")
    data_args(td)
    td.add_argument("--version", default="V1", choices=list(config.VERSIONS))
    td.add_argument("--equity", type=float, default=100_000.0)
    td.add_argument("--positions", help="CSV with symbol,qty of current holdings")
    td.add_argument("--out", default="research/r3/out")

    dm = sub.add_parser("demo", help="synthetic-market smoke test")
    dm.add_argument("--out", default="research/r3/demo_out")

    args = p.parse_args(argv)
    root = Path(__file__).resolve().parent.parent

    if args.cmd == "demo":
        from .synthetic import make_market, make_stock_panel

        d = make_market()
        d = qdata.add_stock_panel(d, make_stock_panel(d))
        s = run_exam(d, args.out, has_panel=True, root=root)
        print(f"demo written to {args.out} (synthetic data: checks the plumbing, says nothing about markets)")
        print("V1 passes all tests" if s["passes_all"] else "V1 fails at least one test", "(synthetic)")
        return 0

    d = _load(args)
    if args.cmd == "exam":
        s = run_exam(d, args.out, has_panel=bool(args.stock_panel), root=root)
        print()
        for r in s["verdict_V1"]:
            print(f"  {r['id']} {'PASS' if r['pass'] else 'fail'}  {r['test']}: {r['result']}")
        print(f"\nReport: {Path(args.out) / 'report.html'}")
        return 0

    from .live import todays_book

    desc, cfg, needs_panel = config.VERSIONS[args.version]
    if needs_panel and not args.stock_panel:
        sys.exit(f"{args.version} needs --stock-panel")
    book, info = todays_book(d, cfg, args.equity, args.positions)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"targets_{args.version}_{info['as_of_close']}.csv"
    book.to_csv(path)
    print(f"{args.version}: {desc}")
    print(json.dumps(info, indent=2))
    print(book.to_string())
    print(f"\nSaved {path}. No orders were sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
