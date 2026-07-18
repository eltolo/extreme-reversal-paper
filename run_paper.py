#!/usr/bin/env python3
"""
run_paper.py — Extreme Reversal Paper Trading
Daily loop: scan signals → enter positions → update → report.

Usage:
    python3 run_paper.py              # single scan
    python3 run_paper.py --loop       # continuous loop (every 60min)
    python3 run_paper.py --status     # show current positions
    python3 run_paper.py --summary    # performance summary
"""

import argparse
import logging
import sys
import time
from pathlib import Path

SRC_DIR = Path(__file__).parent / "src"
sys.path.insert(0, str(SRC_DIR))

from signal_detector import scan_all
from position_manager import PositionManager, HOLD_SESSIONS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_paper")


def run_scan():
    """Single scan: check signals, enter positions, update, report."""
    pm = PositionManager()

    # 1. Update open positions with latest prices (from signal scan data)
    signals = scan_all()
    if signals:
        for sig in signals:
            pm.enter_signal(sig)

    # 2. Update open positions
    # Use signal prices as approximate current market prices
    current_prices = {s["ticker"]: s["signal_price"] for s in signals}
    closed = pm.update_positions(current_prices)

    # 3. Report
    summary = pm.summary()
    open_pos = pm.open_positions

    print("\n" + "=" * 60)
    print(f"  EXTREME REVERSAL PAPER — {time.strftime('%Y-%m-%d %H:%M')}")
    print(f"  Open positions: {len(open_pos)}")
    print(f"  Closed trades:  {summary['n_trades']}")
    print(f"  Win rate:       {summary['win_rate']}%")
    print(f"  Avg net:        {summary['avg_net']:+.2f}%")
    print(f"  Total net:      {summary['total_net']:+.2f}%")
    print("=" * 60)

    if open_pos:
        print("\nOpen positions:")
        for p in open_pos:
            print(f"  #{p['id']} {p['ticker']:10s} entered={p['entry_date']} "
                  f"holding={p['holding_sessions']}/{HOLD_SESSIONS}")
    if closed:
        print("\nJust closed:")
        for p in closed:
            print(f"  #{p['id']} {p['ticker']:10s} net={p['net_return_pct']:+.2f}%")


def main():
    parser = argparse.ArgumentParser(description="Extreme Reversal Paper Trading")
    parser.add_argument("--loop", action="store_true", help="Continuous loop (60min)")
    parser.add_argument("--status", action="store_true", help="Show current positions")
    parser.add_argument("--summary", action="store_true", help="Performance summary")

    args = parser.parse_args()

    if args.status:
        pm = PositionManager()
        print(f"Open: {len(pm.open_positions)}")
        for p in pm.open_positions:
            print(f"  #{p['id']} {p['ticker']:10s} entered={p['entry_date']} "
                  f"holding={p['holding_sessions']}/{HOLD_SESSIONS}")
        print(f"Closed: {len(pm.closed_positions)}")
        print(f"Summary: {pm.summary()}")
        return

    if args.summary:
        pm = PositionManager()
        s = pm.summary()
        print(f"Trades: {s['n_trades']}")
        print(f"Win rate: {s['win_rate']}%")
        print(f"Avg net: {s['avg_net']:+.2f}%")
        print(f"Total net: {s['total_net']:+.2f}%")
        print(f"Best: {s['best_trade']:+.2f}%")
        print(f"Worst: {s['worst_trade']:+.2f}%")
        if pm.closed_positions:
            print("\nRecent trades:")
            for p in pm.closed_positions[-5:]:
                print(f"  #{p['id']} {p['ticker']:10s} {p['entry_date']}→{p['exit_date']} "
                      f"net={p.get('net_return_pct',0):+.2f}%")
        return

    if args.loop:
        logger.info("Starting continuous loop (every 60min)")
        while True:
            try:
                run_scan()
            except Exception as e:
                logger.error(f"Scan failed: {e}")
            time.sleep(3600)  # 60 min
    else:
        run_scan()


if __name__ == "__main__":
    main()
