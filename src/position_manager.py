"""
position_manager.py — Extreme Reversal Paper
Track open/closed positions for paper trading.

Uses the canonical TradeRegistry from shared/lib.
"""

import json
import logging
from pathlib import Path
from datetime import datetime, date
from typing import Optional

import pandas as pd

logger = logging.getLogger("extreme_reversal.positions")

DATA_DIR = Path(__file__).parent.parent / "data"
STATE_FILE = DATA_DIR / "positions_state.json"

# Trade parameters
HOLD_SESSIONS = 5
COST_RT_PCT = 0.73  # comisiones + contango estimado 5d


class PositionManager:
    """Track paper positions and register with canonical trade registry."""

    def __init__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.state = self._load_state()
        self._registry = None

    @property
    def registry(self):
        if self._registry is None:
            try:
                from shared.lib.trade_registry import TradeRegistry
                self._registry = TradeRegistry()
            except ImportError:
                logger.warning("TradeRegistry not available, using local state only")
                self._registry = None
        return self._registry

    def _load_state(self) -> dict:
        if STATE_FILE.exists():
            with open(STATE_FILE) as f:
                return json.load(f)
        return {"positions": [], "next_id": 1}

    def _save_state(self):
        STATE_FILE.write_text(json.dumps(self.state, indent=2, default=str))

    @property
    def open_positions(self) -> list[dict]:
        return [p for p in self.state["positions"] if p.get("status") == "OPEN"]

    @property
    def closed_positions(self) -> list[dict]:
        return [p for p in self.state["positions"] if p.get("status") == "CLOSED"]

    def enter_signal(self, signal: dict) -> Optional[int]:
        """
        Register a new position from a signal dict.

        Returns position_id or None if rejected (cooldown).
        """
        ticker = signal["ticker"]
        signal_date = signal["signal_date"]

        # Check cooldown: no new position for same ticker within 20 sessions
        for pos in self.open_positions:
            if pos["ticker"] == ticker:
                logger.info(f"Cooldown: {ticker} already open (id={pos['id']})")
                return None

        last_close = None
        for pos in reversed(self.state["positions"]):
            if pos["ticker"] == ticker and pos["status"] == "CLOSED":
                last_close = pd.Timestamp(pos["exit_date"])
                break
        if last_close:
            sessions_diff = (pd.Timestamp(signal_date) - last_close).days
            if sessions_diff < 20:
                logger.info(f"Cooldown: {ticker} last closed {sessions_diff}d ago (<20)")
                return None

        # Entry price: signal close (next open will be estimated at runtime)
        entry_price = signal["signal_price"]
        entry_price_usd = signal["signal_price_usd"]

        pos_id = self.state["next_id"]
        self.state["next_id"] += 1

        position = {
            "id": pos_id,
            "ticker": ticker,
            "status": "OPEN",
            "signal_date": str(signal_date.date()),
            "entry_date": None,  # set at first check after signal
            "entry_price": entry_price,
            "entry_price_usd": entry_price_usd,
            "zscore": signal["zscore"],
            "return_3d_pct": signal["return_3d_pct"],
            "regime": signal["regime"],
            "holding_sessions": 0,
            "cost_pct": COST_RT_PCT,
        }

        self.state["positions"].append(position)
        self._save_state()

        logger.info(f"ENTER: {ticker} id={pos_id} at ${entry_price:.2f} (${entry_price_usd:.4f} USD)")

        # Register in canonical trade registry
        if self.registry:
            try:
                self.registry.entry(
                    strategy="extreme_reversal",
                    ticker=ticker,
                    side="BUY",
                    quantity=1,
                    price=entry_price,
                    broker="PAPER_ROFEX",
                    instrument_type="FUTURO",
                    currency="ARS",
                    notes=f"zscore={signal['zscore']:.2f}_regime={signal['regime']}",
                )
            except Exception as e:
                logger.warning(f"TradeRegistry entry failed: {e}")

        return pos_id

    def update_positions(self, market_prices: dict[str, float]):
        """
        Update all open positions with current market prices.

        Args:
            market_prices: dict[ticker -> current_price_ARS]
        """
        to_close = []
        for pos in self.state["positions"]:
            if pos["status"] != "OPEN":
                continue

            ticker = pos["ticker"]
            pos["holding_sessions"] += 1

            # Set entry_date on first update (next open)
            if pos["entry_date"] is None:
                pos["entry_date"] = str(datetime.now().date())

            # Check exit (hold = HOLD_SESSIONS sessions, entry counts as 1)
            if pos["holding_sessions"] >= HOLD_SESSIONS:
                exit_price = market_prices.get(ticker, pos["entry_price"])
                exit_price_usd = exit_price  # approximate
                gross_return = ((exit_price / pos["entry_price"]) - 1) * 100
                net_return = gross_return - COST_RT_PCT

                pos["status"] = "CLOSED"
                pos["exit_date"] = str(datetime.now().date())
                pos["exit_price"] = exit_price
                pos["gross_return_pct"] = round(gross_return, 2)
                pos["net_return_pct"] = round(net_return, 2)
                to_close.append(pos)

                logger.info(
                    f"EXIT: {ticker} id={pos['id']} "
                    f"gross={gross_return:+.2f}% net={net_return:+.2f}%"
                )

                # Register close in canonical trade registry
                if self.registry:
                    try:
                        self.registry.close_trade(
                            trade_id=pos["id"],
                            exit_price=exit_price,
                            pnl=net_return,
                            pnl_pct=net_return,
                            notes=f"hold_{HOLD_SESSIONS}sessions",
                        )
                    except Exception as e:
                        logger.warning(f"TradeRegistry close failed: {e}")

        if to_close:
            self._save_state()

        return to_close

    def summary(self) -> dict:
        """Return performance summary of all closed positions."""
        closed = self.closed_positions
        if not closed:
            return {"n_trades": 0, "win_rate": 0, "avg_net": 0}

        net_returns = [p.get("net_return_pct", 0) for p in closed]
        wins = [r for r in net_returns if r > 0]

        return {
            "n_trades": len(closed),
            "win_rate": round(len(wins) / len(closed) * 100, 1),
            "avg_net": round(sum(net_returns) / len(net_returns), 2),
            "total_net": round(sum(net_returns), 2),
            "best_trade": round(max(net_returns), 2),
            "worst_trade": round(min(net_returns), 2),
        }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    pm = PositionManager()
    print(f"Open positions: {len(pm.open_positions)}")
    print(f"Closed positions: {len(pm.closed_positions)}")
    print(f"Summary: {pm.summary()}")
