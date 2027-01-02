"""Noru Trading System — live config (cent account).

Real cent account ONLY. No demo. Values mirror the archived demo config for
RISK/SCALP (pure numbers), but the account block points at the live HFMarkets
cent account. noru_risk.py imports RISK + SCALP from THIS file, not the
archive.
"""

# Live cent account
ACCOUNT = {
    "login": 153226515,
    "server": "HFMarketsGlobal-Live11",
    "symbol": "XAUUSDc",
    "note": "cent type account; MT5 MCP at http://127.0.0.1:22346/mcp",
}

# Risk Management — cent account, 2% per trade
RISK = {
    "risk_per_trade_pct": 2.0,
    "max_daily_risk_pct": 10.0,
    "max_drawdown_pct": 20.0,
    "max_daily_drawdown_pct": 10.0,
    "max_positions": 1,
    "max_open_positions": 1,
    "min_rr_ratio": 1.5,
    "sl_atr_multiplier": 1.5,   # normal entry SL
    "tp_atr_multiplier": 3.0,   # normal entry TP
    "trailing_activation_pct": 0.5,
    "trailing_distance_atr": 0.3,
    "trailing_atr_multiplier": 2.0,
    "lot_min": 0.01,
    "lot_max": 0.01,
}

# FRED API — https://fred.stlouisfed.org/docs/api/api_key.html
FRED_API_KEY = "67cbb845506751f4d5ae519909fc58f6"

# Agresif (scalp) entry — tighter ATR multipliers
SCALP = {
    "enabled": True,
    "lot": 0.01,
    "sl_atr_multiplier": 0.6,
    "tp_atr_multiplier": 1.2,
    "adx_period": 14,
    "adx_min": 20,
    "adx_max": 35,
    "consecutive_loss_limit": 1,
    "loss_cooldown_minutes": 120,
}
