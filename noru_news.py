"""Noru News Tools — 6-source US macro fundamental context for XAUUSD/XAUUSDC.

Sources:
  1. Cleveland Fed Inflation Nowcasting (CPI/PCE MoM, YoY, QoQ)
  2. Atlanta Fed GDPNow (quarterly GDP growth estimate)
  3. FRED (Treasury yields DGS10/30/5 + CPIAUCSL)
  4. New York Fed Markets Data (SOFR/EFFR/TGCR/OBFR liquidity)
  5. Treasury TIC Data (foreign holdings of US Treasuries)
  6. St. Louis Fed Research (On The Economy articles)

Output: structured snapshot + XAUUSD bias (Bullish/Bearish/Neutral) + risk reminder.
"""
import re
import json
import urllib.request
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, TimeoutError as PoolTimeout

TIMEOUT = 25
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def _get(url: str, timeout: int = TIMEOUT) -> str | None:
    """HTTP GET with retries. Returns None on failure."""
    import time
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "*/*",
                "Accept-Language": "en-US,en;q=0.9",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception:
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    return None


# ─── 1. Cleveland Fed Inflation Nowcasting ─────────────────────────────────

def cleveland_nowcast() -> dict:
    """Daily CPI/PCE nowcast from clevelandfed.org. Returns latest table values."""
    html = _get("https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting")
    if not html:
        return {"source": "Cleveland Fed", "ok": False, "error": "fetch failed"}

    # Extract tables: monthly MoM, YoY, quarterly QoQ
    # Pattern: <td>Month</td><td>val</td>... per row
    def _grab_table(html_block: str, pattern: str) -> dict | None:
        m = re.search(pattern, html_block, re.DOTALL)
        if not m:
            return None
        cells = re.findall(r"<td[^>]*>([^<]+)</td>", m.group(0))
        cells = [c.strip() for c in cells if c.strip()]
        return cells

    def _parse_row(cells: list[str]) -> dict:
        # First cell is label (month/quarter), rest are values
        label = cells[0] if cells else "?"
        vals = {}
        keys = ["CPI", "Core CPI", "PCE", "Core PCE", "Updated"]
        for i, v in enumerate(cells[1:], 1):
            if i <= len(keys):
                vals[keys[i - 1]] = v
        return {"period": label, **vals}

    # MoM table
    mom_block = re.search(r"Inflation, month-over-month[^<]*?(.*?)(?=<h[2-4]|$)", html, re.DOTALL)
    yoy_block = re.search(r"Inflation, year-over-year[^<]*?(.*?)(?=<h[2-4]|$)", html, re.DOTALL)
    qoq_block = re.search(r"Quarterly annualized[^<]*?(.*?)(?=<h[2-4]|$)", html, re.DOTALL)

    mom = _parse_row(_grab_table(mom_block.group(1) if mom_block else "", r"<tr.*?</tr>")) if mom_block else {}
    yoy = _parse_row(_grab_table(yoy_block.group(1) if yoy_block else "", r"<tr.*?</tr>")) if yoy_block else {}
    qoq = _parse_row(_grab_table(qoq_block.group(1) if qoq_block else "", r"<tr.*?</tr>")) if qoq_block else {}

    # Bias logic: higher nowcast inflation → hawkish Fed → bearish for gold
    def _inflation_bias(vals: dict) -> str:
        try:
            core_pce = float(vals.get("Core PCE", "0"))
            cpi = float(vals.get("CPI", "0"))
            avg = (core_pce + cpi) / 2
            if avg > 3.5:
                return "BEARISH (inflation hot → hawkish Fed)"
            elif avg < 2.5:
                return "BULLISH (inflation low → dovish Fed)"
            else:
                return "NEUTRAL (inflation near target)"
        except (ValueError, AttributeError):
            return "UNKNOWN"

    return {
        "source": "Cleveland Fed Inflation Nowcasting",
        "ok": bool(mom or yoy),
        "MoM": mom,
        "YoY": yoy,
        "QoQ": qoq,
        "bias": _inflation_bias(yoy),
        "url": "https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting",
    }


# ─── 2. Atlanta Fed GDPNow ────────────────────────────────────────────────

def atlanta_gdpnow() -> dict:
    """GDPNow quarterly GDP growth estimate."""
    html = _get("https://www.atlantafed.org/research-and-data/data/gdpnow")
    if not html:
        return {"source": "Atlanta Fed GDPNow", "ok": False, "error": "fetch failed"}

    # Find the current estimate value: pattern like "0.8%%" or "0.8%"
    m = re.search(r"([0-9]+\.[0-9]+)%\*?\s*</div>", html) or re.search(r"([0-9]+\.[0-9]+)%\s*<", html)
    if not m:
        m = re.search(r'>([0-9]+\.[0-9]+)%', html)
    val = float(m.group(1)) if m else None

    # Get quarter label
    qm = re.search(r"(\w+[\w-]*\s+(?:Quarter|\w+)?.*?\d{4}:Q\d)", html, re.I)
    quarter = qm.group(1) if qm else "?"

    # Updated date
    dm = re.search(r"Updated:</*[^>]*>?\s*(\w+ \d{1,2}, \d{4})", html)
    updated = dm.group(1) if dm else "?"

    # Bias: strong GDP → hawkish → bearish gold; weak GDP → dovish → bullish gold
    if val is not None:
        if val > 3.0:
            bias = "BEARISH (strong GDP → hawkish Fed pressure)"
        elif val < 0.5:
            bias = "BULLISH (weak GDP → dovish Fed)"
        else:
            bias = "NEUTRAL"
    else:
        bias = "UNKNOWN"

    return {
        "source": "Atlanta Fed GDPNow",
        "ok": val is not None,
        "estimate_pct_saar": val,
        "quarter": quarter,
        "updated": updated,
        "bias": bias,
        "url": "https://www.atlantafed.org/research-and-data/data/gdpnow",
    }


# ─── 3. FRED Treasury Yields + CPI ────────────────────────────────────────

def _fred_api_key() -> str | None:
    """FRED API key from config.py (FRED_API_KEY)."""
    try:
        from config import FRED_API_KEY
        return FRED_API_KEY
    except Exception:
        return None


def _scrape_fred_series(series_id: str) -> dict | None:
    """Fetch FRED series via API (preferred) or HTML scrape (fallback)."""
    # Preferred: FRED API v2 (structured, no HTML parsing)
    key = _fred_api_key()
    if key:
        url = (
            f"https://api.stlouisfed.org/fred/series/observations"
            f"?series_id={series_id}&api_key={key}"
            f"&sort_order=desc&limit=5&file_type=json"
        )
        data = _get(url)
        if data:
            try:
                obs = json.loads(data).get("observations", [])
                obs = [o for o in obs if o.get("value") != "."]
                if obs:
                    return {
                        "latest_date": obs[0]["date"],
                        "latest": float(obs[0]["value"]),
                        "recent": [(o["date"], float(o["value"])) for o in obs[:5]],
                    }
            except (json.JSONDecodeError, ValueError, KeyError):
                pass

    # Fallback: HTML scrape (no API key needed, but may be blocked)
    url = f"https://fred.stlouisfed.org/series/{series_id}"
    html = _get(url)
    if not html:
        return None
    rows = re.findall(r"(\d{4}-\d{2}-\d{2})[:\s]+\|?\s*([0-9.]+)\s*\|", html)
    if not rows:
        rows = re.findall(r"(\d{4}-\d{2}-\d{2})[:\s]+([0-9.]+)", html)
    seen, unique = set(), []
    for d, v in rows:
        if d not in seen:
            seen.add(d)
            unique.append((d, float(v)))
    if not unique:
        return None
    latest_date, latest_val = unique[0]
    return {"latest_date": latest_date, "latest": latest_val, "recent": unique[:5]}


def fred_yields_cpi() -> dict:
    """10Y/30Y/5Y Treasury yields + CPIAUCSL from FRED (HTML scrape).

    ponytail: fred.stlouisfed.org blocks direct urllib from this network.
    Falls back to web_search data if direct scrape fails.
    """
    results = {}
    for sid, key in [("DGS10", "dgs10_pct"), ("DGS30", "dgs30_pct"),
                     ("DGS5", "dgs5_pct"), ("CPIAUCSL", "cpi")]:
        try:
            results[key] = _scrape_fred_series(sid)
        except Exception:
            results[key] = None

    def _val(k):
        r = results.get(k)
        return r["latest"] if r else None

    d10, d30, d5 = _val("dgs10_pct"), _val("dgs30_pct"), _val("dgs5_pct")
    cpi = _val("cpi")

    # If all failed (blocked network), provide manual reference data
    if d10 is None and d30 is None and d5 is None:
        return {
            "source": "FRED Yields & CPI",
            "ok": False,
            "error": "FRED blocked — check manually at https://fred.stlouisfed.org/series/DGS10",
            "manual_url": "https://fred.stlouisfed.org/series/DGS10",
            "dgs10_pct": None,
            "dgs30_pct": None,
            "dgs5_pct": None,
            "cpi_latest_index": None,
            "bias": "UNKNOWN (FRED unreachable, check manually)",
            "url": "https://fred.stlouisfed.org/series/DGS10",
        }

    # Bias: high yields → USD up → gold bearish
    if d10 is not None:
        if d10 > 5.0:
            bias = f"BEARISH (10Y yield {d10}% > 5% → strong USD, pressure on gold)"
        elif d10 < 3.5:
            bias = f"BULLISH (10Y yield {d10}% < 3.5% → weak USD, supportive)"
        else:
            bias = f"NEUTRAL (10Y yield {d10}% in normal range)"
    else:
        bias = "UNKNOWN"

    return {
        "source": "FRED Yields & CPI",
        "ok": True,
        "dgs10_pct": d10,
        "dgs30_pct": d30,
        "dgs5_pct": d5,
        "cpi_latest_index": cpi,
        "bias": bias,
        "url": "https://fred.stlouisfed.org/series/DGS10",
    }


# ─── 4. New York Fed Markets Data ─────────────────────────────────────────

def nyfed_liquidity() -> dict:
    """SOFR/EFFR/TGCR/OBFR money market rates from New York Fed API."""
    end = datetime.now().strftime("%Y-%m-%d")
    start = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    url = f"https://markets.newyorkfed.org/api/rates/all/search.json?endDate={end}&startDate={start}&type=rate"
    data = _get(url)
    if not data:
        return {"source": "NY Fed Markets Data", "ok": False, "error": "fetch failed"}

    try:
        j = json.loads(data)
    except json.JSONDecodeError:
        return {"source": "NY Fed Markets Data", "ok": False, "error": "JSON parse failed"}

    rates = j.get("refRates", [])
    # Get the most recent entry per type
    latest = {}
    for r in rates:
        t = r.get("type", "")
        if t not in latest:
            latest[t] = r

    sofr = latest.get("SOFR", {}).get("percentRate")
    effr = latest.get("EFFR", {}).get("percentRate")
    tgr = latest.get("TGCR", {}).get("percentRate")
    oobr = latest.get("OBFR", {}).get("percentRate")
    date = rates[0].get("effectiveDate", "?") if rates else "?"

    # SOFRAI (index)
    sofrai = [r for r in rates if r.get("type") == "SOFRAI"]
    sofrai_30d = sofrai[0].get("average30day") if sofrai else None

    # Bias: high SOFR > EFFR spread → stress in repo market → can signal Fed intervention
    # High effective rate → tighter USD liquidity → can pressure gold
    if effr is not None:
        if effr > 5.0:
            bias = "BEARISH (high EFFR > 5% → strong USD liquidity squeeze)"
        elif effr < 4.0:
            bias = "BULLISH (low EFFR < 4% → looser USD liquidity, supportive)"
        else:
            spread = (sofr or 0) - effr if (sofr is not None and effr is not None) else 0
            if spread > 0.5:
                bias = "NEUTRAL-WATCH (SOFR/EFFR spread wide → repo stress)"
            else:
                bias = "NEUTRAL"
    else:
        bias = "UNKNOWN"

    return {
        "source": "NY Fed Money Market Rates",
        "ok": effr is not None,
        "date": date,
        "EFFR_pct": effr,
        "SOFR_pct": sofr,
        "TGCR_pct": tgr,
        "OBFR_pct": oobr,
        "SOFRAI_30d": sofrai_30d,
        "bias": bias,
        "url": "https://markets.newyorkfed.org/api/rates/all/search.json",
    }


# ─── 5. Treasury TIC Data ──────────────────────────────────────────────────

def treasury_tic() -> dict:
    """Foreign holdings of US Treasuries from ticdata.treasury.gov."""
    # mfhhis01.csv = Major Foreign Holdings of Treasury Securities
    url = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/mfhhis01.csv"
    data = _get(url)
    if not data:
        # Try alternative URL
        url2 = "https://home.treasury.gov/resource-center/data-chart-center/tic/Documents/mfhhis01.csv"
        data = _get(url2)
        if not data:
            return {"source": "Treasury TIC", "ok": False, "error": "fetch failed"}

    # Parse CSV: columns are country + Dec 2025, Nov 2025, ...
    # Format: blank,blank,Dec,Nov,... country,val1,val2,...
    lines = data.split("\n")
    # Find header row with country names
    countries = {}
    months = []
    header_found = False
    for line in lines:
        parts = line.split(",")
        if not header_found:
            # Look for month headers (Dec, Nov, etc.)
            if "Dec" in parts or "Nov" in parts:
                # This is the month row
                months = parts
                header_found = True
                continue
        if header_found and len(parts) >= 2:
            country = parts[0].strip()
            if country and country not in ("", "Country"):
                vals = [p.strip() for p in parts[1:]]
                try:
                    countries[country] = vals
                except Exception:
                    pass

    # Top 5 foreign holders
    top5 = []
    if countries:
        sorted_countries = sorted(
            countries.items(),
            key=lambda x: float(x[1][0]) if x[1] and x[1][0].replace(",", "").replace(".", "", 1).isdigit() else 0,
            reverse=True,
        )
        for country_name, vals in sorted_countries[:5]:
            top5.append({"country": country_name, "latest_bil": vals[0] if vals else "?"})

    total = 0.0
    for vals in countries.values():
        try:
            total += float(vals[0]) if vals and vals[0] else 0
        except ValueError:
            pass

    # Bias: large inflows of foreign capital into US Treasuries → strong USD → bearish gold
    # Note: this is a snapshot, not a flow. Track month-over-month changes.
    bias = "NEUTRAL (TIC data is monthly, interpret alongside FRED yields)"
    if total > 0:
        bias += f" | Total foreign holdings: ${total:,.0f}B"

    return {
        "source": "Treasury International Capital (TIC)",
        "ok": bool(countries),
        "top_holders": top5,
        "total_bil": round(total, 1),
        "bias": bias,
        "url": "https://home.treasury.gov/data/treasury-international-capital-tic-system",
    }


# ─── 6. St. Louis Fed Research ─────────────────────────────────────────────

def stlouis_research() -> dict:
    """Latest 'On The Economy' articles from stlouisfed.org.

    ponytail: stlouisfed.org blocks direct urllib (RemoteDisconnected).
    Returns link + key points if endpoint unreachable — user can open manually.
    """
    # Try RSS first
    r_urls = [
        "https://www.stlouisfed.org/on-the-economy/rss.xml",
        "https://research.stlouisfed.org/rss.xml",
        "https://www.stlouisfed.org/rss.xml",
    ]
    entries = []
    for u in r_urls:
        data = _get(u)
        if not data:
            continue
        items = re.findall(r"<item[^>]*>.*?</item>", data, re.DOTALL)
        if items:
            for item in items[:6]:
                t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", item, re.DOTALL)
                l = re.search(r"<link>(.*?)</link>", item, re.DOTALL)
                d = re.search(r"<pubDate>(.*?)</pubDate>", item, re.DOTALL)
                entries.append({
                    "title": (t.group(1).strip() if t else "?"),
                    "url": (l.group(1).strip() if l else u),
                    "date": (d.group(1).strip() if d else ""),
                })
            break

    if not entries:
        # Fallback: return known URL so user can open manually
        return {
            "source": "St. Louis Fed — On The Economy",
            "ok": False,
            "error": "RSS unavailable — open manually: https://www.stlouisfed.org/on-the-economy",
            "manual_url": "https://www.stlouisfed.org/on-the-economy",
            "latest_article": None,
            "articles": [],
            "bias": "CONTEXT (manual check needed)",
            "url": "https://www.stlouisfed.org/on-the-economy",
        }

    most_recent = entries[0] if entries else None
    return {
        "source": "St. Louis Fed — On The Economy",
        "ok": True,
        "latest_article": most_recent,
        "articles": entries,
        "bias": "CONTEXT (qualitative narrative, not directional)",
        "url": "https://www.stlouisfed.org/on-the-economy",
    }


# ─── Bias Aggregation ──────────────────────────────────────────────────────

def aggregate_bias(results: list[dict]) -> tuple[str, str]:
    """Combine all source biases into a single XAUUSD/XAUUSDC fundamental bias.

    Returns: (bias_label, combined_reasoning)
    """
    bullish = []
    bearish = []
    neutral = []
    context = []

    for r in results:
        if not r.get("ok"):
            continue
        bias = r.get("bias", "").upper()
        src = r.get("source", "Unknown")
        if "BULLISH" in bias:
            bullish.append(src)
        elif "BEARISH" in bias:
            bearish.append(src)
        elif "CONTEXT" in bias or "NEUTRAL" in bias:
            neutral.append(src)
        elif "WATCH" in bias:
            context.append(src)

    reasons = []
    if bullish:
        reasons.append(f"BULL: {', '.join(bullish)}")
    if bearish:
        reasons.append(f"BEAR: {', '.join(bearish)}")
    if neutral:
        reasons.append(f"NEUTRAL: {', '.join(neutral)}")
    if context:
        reasons.append(f"WATCH: {', '.join(context)}")

    n_bull = len(bullish)
    n_bear = len(bearish)

    if n_bull > n_bear + 1:
        label = "BULLISH"
    elif n_bear > n_bull + 1:
        label = "BEARISH"
    elif n_bull == n_bear and n_bull > 0:
        label = "MIXED"
    elif n_bull == n_bear:
        label = "NEUTRAL"
    else:
        # Ties go to the dominant side by 1
        if n_bull > n_bear:
            label = "MILD BULLISH"
        elif n_bear > n_bull:
            label = "MILD BEARISH"
        else:
            label = "NEUTRAL"

    reasoning = " | ".join(reasons) if reasons else "No active signals"
    return label, reasoning


# ─── Main Entry Point ─────────────────────────────────────────────────────

def run_news_tools() -> None:
    print("\n" + "═" * 70)
    print("  NORU NEWS TOOLS — US Macro Fundamental Context for XAUUSD/XAUUSDC")
    print("  " + datetime.now().strftime("%Y-%m-%d %H:%M %Z"))
    print("═" * 70)

    fetchers = [
        ("1. Inflation Nowcast (Cleveland Fed)", cleveland_nowcast),
        ("2. GDPNow (Atlanta Fed)", atlanta_gdpnow),
        ("3. FRED Yields & CPI", fred_yields_cpi),
        ("4. NY Fed Liquidity (SOFR/EFFR)", nyfed_liquidity),
        ("5. Treasury TIC (Foreign Holdings)", treasury_tic),
        ("6. St. Louis Fed Research", stlouis_research),
    ]

    results = []
    for label, func in fetchers:
        print(f"\n{'─' * 50}")
        print(f"  {label}")
        print(f"{'─' * 50}")
        try:
            r = func()
            r["display_label"] = label
            results.append(r)
            _print_source(r)
        except Exception as e:
            err = {"source": label, "ok": False, "error": str(e), "display_label": label}
            results.append(err)
            print(f"  [ERROR] {e}")

    # ── Aggregated Bias ──
    print(f"\n{'═' * 70}")
    print("  XAUUSD / XAUUSDC FUNDAMENTAL BIAS")
    print("═" * 70)

    bias_label, reasoning = aggregate_bias(results)
    print(f"\n  Overall Bias: {bias_label}")
    print(f"  {reasoning}")

    print(f"\n  {'─' * 48}")
    print("  RISK REMINDER")
    print("  ────────────────────────────────────────────────────────────")
    print("  • This is a fundamental context compass, NOT a forecast.")
    print("  • Macro data moves sentiment; price action decides entries.")
    print("  • Always trade with defined risk: 2% equity per trade, SL required.")
    print("  • Use these signals as filter, not trigger.")
    print("  • If bias = BULLISH → favour BUY setups; BEARISH → favour SELL.")
    print("  • If bias = MIXED/NEUTRAL → reduce size or stand aside.")
    print(f"\n{'═' * 70}\n")


def _print_source(r: dict) -> None:
    ok = r.get("ok", False)
    status = "✓" if ok else "✗"
    print(f"  {status} {r.get('source', '?')}")
    if not ok:
        print(f"    Error: {r.get('error', 'unknown')}")
        return

    if r.get("display_label") and "Cleveland" in r.get("display_label", ""):
        print(f"    MoM: CPI={r.get('MoM', {}).get('CPI', '?')} Core={r.get('MoM', {}).get('Core CPI', '?')} "
              f"PCE={r.get('MoM', {}).get('PCE', '?')} Core={r.get('MoM', {}).get('Core PCE', '?')}")
        print(f"    YoY: CPI={r.get('YoY', {}).get('CPI', '?')} Core={r.get('YoY', {}).get('Core CPI', '?')} "
              f"PCE={r.get('YoY', {}).get('PCE', '?')} Core={r.get('YoY', {}).get('Core PCE', '?')}")
        print(f"    QoQ: CPI={r.get('QoQ', {}).get('CPI', '?')} Core={r.get('QoQ', {}).get('Core CPI', '?')} "
              f"PCE={r.get('QoQ', {}).get('PCE', '?')} Core={r.get('QoQ', {}).get('Core PCE', '?')}")

    elif "GDPNow" in r.get("display_label", ""):
        print(f"    Estimate: {r.get('estimate_pct_saar', '?')}% SAAR ({r.get('quarter', '?')})")
        print(f"    Updated: {r.get('updated', '?')}")

    elif "FRED" in r.get("display_label", ""):
        d10, d30, d5 = r.get("dgs10_pct"), r.get("dgs30_pct"), r.get("dgs5_pct")
        print(f"    10Y: {d10}%  30Y: {d30}%  5Y: {d5}%")
        cpi = r.get("cpi_latest_index")
        print(f"    CPI Index: {cpi}")

    elif "NY Fed" in r.get("display_label", ""):
        print(f"    EFFR={r.get('EFFR_pct', '?')}%  SOFR={r.get('SOFR_pct', '?')}%  "
              f"TGCR={r.get('TGCR_pct', '?')}%  OBFR={r.get('OBFR_pct', '?')}%")
        print(f"    SOFRAI 30d: {r.get('SOFRAI_30d', '?')}  Date: {r.get('date', '?')}")

    elif "TIC" in r.get("display_label", ""):
        print(f"    Total foreign holdings: ${r.get('total_bil', 0):,.0f}B")
        for h in r.get("top_holders", []):
            print(f"      {h['country']}: ${h['latest_bil']}B")

    elif "St. Louis" in r.get("display_label", ""):
        latest = r.get("latest_article")
        if latest:
            print(f"    Latest: {latest.get('title', '?')}  ({latest.get('date', '')})")
            print(f"    URL: {latest.get('url', '?')}")
        else:
            print("    No articles found")

    print(f"    Bias: {r.get('bias', '?')}")


if __name__ == "__main__":
    run_news_tools()
