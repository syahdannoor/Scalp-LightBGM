#!/usr/bin/env python3
"""Noru Trading System — unified CLI entry point.

Usage:
    python noru_trade.py --train   # retrain LightGBM M15 + MTF LSTM via MT5 MCP
    python noru_trade.py --normal  # MTF SMC confluence entry (H4/H1/M15 + ST + EMA200 regime)
    python noru_trade.py --scalp   # LightGBM M15 directional scalp (London/NY + ATR gates)

All modes share ONE risk engine (noru_risk.RiskEngine), ONE MT5 MCP connector
(noru_common.Mt5MCP), and write trade logs to trades_log.jsonl.
"""
import sys
import argparse
import os

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)


def main():
    p = argparse.ArgumentParser(description="Noru Trading System — unified entry point")
    p.add_argument("--train", action="store_true", help="retrain LightGBM M15 + MTF LSTM models")
    p.add_argument("--normal", action="store_true", help="Normal entry: MTF SMC confluence + supertrend + EMA200 regime gate")
    p.add_argument("--scalp", action="store_true", help="Agresif entry: LightGBM M15 directional scalp + session + ATR regime gate")
    p.add_argument("--news-tools", action="store_true", help="US macro fundamental context: 6-source XAUUSD bias snapshot")
    args = p.parse_args()

    if not (args.train or args.normal or args.scalp or args.news_tools):
        p.print_help()
        sys.exit(1)

    if args.train:
        import noru_train
        noru_train.main()

    if args.normal:
        from noru_common import Mt5MCP
        from noru_normal import run_normal
        conn = Mt5MCP()
        run_normal(conn)

    if args.scalp:
        from noru_common import Mt5MCP
        from noru_scalp import run_scalp
        conn = Mt5MCP()
        run_scalp(conn)

    if args.news_tools:
        from noru_news import run_news_tools
        run_news_tools()


if __name__ == "__main__":
    main()
