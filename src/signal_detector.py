"""
signal_detector.py — Extreme Reversal Paper
Detect extreme decline events for PAMP and TXAR using the same
methodology as EXP-05 from Statistical Edge Lab.

Signal: 3-day return z-score < -2.0, market regime not BEAR.
Features computed in USD, entry next_open, hold 5 sessions.
"""

import logging
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional

import yfinance as yf
import pandas as pd
import numpy as np

logger = logging.getLogger("extreme_reversal.signal")

# Target tickers with ROFEX futures
TARGETS = ["PAMP.BA", "TXAR.BA"]
BENCHMARK = "^MERV"
CCL_PROXY_TICKERS = ["GGAL.BA", "GGAL"]  # for CCL estimation

# ADR ratio
ADR_RATIO = 10

LOOKBACK_DAYS = 90  # enough for SMA200, z-score 60d, etc.
ZSCORE_THRESHOLD = -2.0
COOLDOWN_SESSIONS = 20


def _load_data(
    tickers: list[str],
    start: str,
    end: str,
) -> dict[str, pd.DataFrame]:
    """Load OHLCV data from yfinance with timezone normalization."""
    result = {}
    for t in tickers:
        try:
            df = yf.download(t, start=start, end=end, auto_adjust=False, progress=False)
            if df.empty:
                continue
            df = df.rename(columns={
                "Open": "open", "High": "high", "Low": "low",
                "Close": "close", "Volume": "volume", "Adj Close": "adj_close",
            })
            df.index = pd.to_datetime(df.index)
            if df.index.tz is not None:
                df.index = df.index.tz_convert(None)
            df.index = df.index.normalize()
            df.index.name = "date"
            if "adj_close" not in df.columns:
                df["adj_close"] = df["close"]
            # Adjusted OHLC
            adj = df["adj_close"] / df["close"].replace(0, np.nan)
            df["open_adj"] = df["open"] * adj
            df["high_adj"] = df["high"] * adj
            df["low_adj"] = df["low"] * adj
            result[t] = df
        except Exception as e:
            logger.warning(f"Failed to load {t}: {e}")
    return result


def _build_ccl(start: str, end: str) -> Optional[pd.Series]:
    """Build CCL proxy from GGAL dual listing."""
    data = _load_data(CCL_PROXY_TICKERS, start, end)
    if "GGAL.BA" not in data or "GGAL" not in data:
        return None
    local = data["GGAL.BA"]
    adr = data["GGAL"]
    merged = local[["close"]].rename(columns={"close": "local_ars"})
    merged = merged.join(adr[["close"]].rename(columns={"close": "adr_usd"}), how="inner")
    merged["ccl"] = merged["local_ars"] * ADR_RATIO / merged["adr_usd"]
    merged = merged[(merged["ccl"] > 10) & (merged["ccl"] < 5000)]
    merged["ccl"] = merged["ccl"].ffill(limit=5)
    merged = merged.dropna(subset=["ccl"])
    return merged["ccl"]


def _compute_features(df: pd.DataFrame, price_col: str = "close",
                      high_col: str = "high", low_col: str = "low") -> pd.DataFrame:
    """Compute features in specified currency."""
    result = df.copy()
    close = result[price_col]
    
    # SMAs
    result["sma_20"] = close.rolling(20).mean()
    result["sma_60"] = close.rolling(60).mean()
    result["sma_200"] = close.rolling(200).mean()
    
    # Returns
    for d in [1, 3, 5, 10, 20, 60]:
        result[f"return_{d}d"] = close.pct_change(d)
    
    # Z-score of 3d returns (60d window)
    r3 = result["return_3d"]
    result["return_3d_zscore"] = (
        (r3 - r3.rolling(60).mean()) / r3.rolling(60).std(ddof=1).replace(0, np.nan)
    )
    
    # ATR percentile
    hl = result[[high_col, low_col]].rename(columns={high_col: "high", low_col: "low"})
    hl["close"] = close
    tr = pd.concat([
        hl["high"] - hl["low"],
        (hl["high"] - hl["close"].shift(1)).abs(),
        (hl["low"] - hl["close"].shift(1)).abs(),
    ], axis=1).max(axis=1)
    result["atr_14"] = tr.rolling(14).mean()
    
    def _pct_rank(x):
        return (x.iloc[:-1] < x.iloc[-1]).sum() / max(len(x) - 1, 1)
    result["atr_percentile_60d"] = result["atr_14"].rolling(61).apply(_pct_rank, raw=False)
    
    # Distance from 60d high
    high_60 = result[high_col].rolling(60).max()
    result["distance_to_high_60d"] = (close - high_60) / high_60.replace(0, np.nan)
    
    return result


def _classify_regime(benchmark_close: pd.Series) -> pd.Series:
    """BULL/BEAR/NEUTRAL classification."""
    sma200 = benchmark_close.rolling(200).mean()
    slope = sma200.diff(20) / 20
    regime = pd.Series("NEUTRAL", index=benchmark_close.index)
    bull = (benchmark_close > sma200) & (slope > 0)
    bear = (benchmark_close < sma200) & (slope < 0)
    regime.iloc[200:] = "NEUTRAL"
    regime[bull] = "BULL"
    regime[bear] = "BEAR"
    return regime


def check_signal(
    ticker: str,
    lookback: pd.DataFrame,
    regime: str,
) -> Optional[dict]:
    """
    Check if an extreme decline event is triggered for today (last row of lookback).

    Returns signal dict or None.
    """
    if regime == "BEAR":
        return None
    
    features = _compute_features(lookback)
    
    if features.empty:
        return None
    
    last = features.iloc[-1]
    
    if pd.isna(last.get("return_3d_zscore")) or last["return_3d_zscore"] > ZSCORE_THRESHOLD:
        return None
    
    signal_date = features.index[-1]
    entry_price_close = last.get("close_usd", last.get("close"))
    
    return {
        "ticker": ticker,
        "signal_date": signal_date,
        "signal_price": float(last["close"]),
        "signal_price_usd": float(entry_price_close),
        "return_3d_pct": float(last.get("return_3d", 0) * 100),
        "zscore": float(last["return_3d_zscore"]),
        "regime": regime,
    }


def scan_all(
    days_back: int = 90,
) -> list[dict]:
    """
    Scan all targets for extreme decline signals today.

    Returns list of signal dicts.
    """
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=days_back + 60)).strftime("%Y-%m-%d")
    
    # Load data
    all_tickers = list(set(TARGETS + CCL_PROXY_TICKERS + [BENCHMARK]))
    raw = _load_data(all_tickers, start, end)
    
    if not raw:
        logger.error("No data loaded")
        return []
    
    # Build CCL
    ccl = _build_ccl(start, end)
    if ccl is None:
        logger.error("CCL not available")
        return []
    
    # Dollarize targets
    usd_data = {}
    for t in TARGETS:
        if t not in raw:
            continue
        df = raw[t].copy()
        adj_factor = df["adj_close"] / df["close"].replace(0, np.nan)
        df["close_usd"] = (df["close"] * adj_factor) / ccl.reindex(df.index, method="ffill")
        df["high_usd"] = (df["high"] * adj_factor) / ccl.reindex(df.index, method="ffill")
        df["low_usd"] = (df["low"] * adj_factor) / ccl.reindex(df.index, method="ffill")
        df["open_usd"] = (df["open"] * adj_factor) / ccl.reindex(df.index, method="ffill")
        usd_data[t] = df
    
    # Dollarize benchmark too
    if BENCHMARK in raw:
        bench = raw[BENCHMARK].copy()
        bench["close_usd"] = (bench["close"] / ccl.reindex(bench.index, method="ffill")).fillna(0)
        bench_feat = _compute_features(bench, price_col="close_usd")
        regime = _classify_regime(bench_feat["close_usd"])
    else:
        logger.warning("Benchmark not available, assuming BULL regime")
        # Use first target as proxy
        first_ticker = next(iter(usd_data.values()))
        regime = pd.Series("BULL", index=first_ticker.index)
    
    signals = []
    for ticker, df in usd_data.items():
        features = _compute_features(df, price_col="close_usd", high_col="high_usd", low_col="low_usd")
        current_regime = regime.reindex(features.index, method="ffill").iloc[-1] if len(features) > 0 else "NEUTRAL"
        sig = check_signal(ticker, features, current_regime)
        if sig:
            signals.append(sig)
            logger.info(f"SIGNAL: {ticker} - z={sig['zscore']:.2f} - 3d ret={sig['return_3d_pct']:.1f}% - regime={sig['regime']}")
    
    return signals


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sigs = scan_all()
    if sigs:
        print(f"\n{len(sigs)} señal(es) detectada(s):")
        for s in sigs:
            print(f"  {s['ticker']:10s} | {s['signal_date'].date()} | z={s['zscore']:.2f} | ret={s['return_3d_pct']:.1f}% | {s['regime']}")
    else:
        print("Sin señales hoy.")
