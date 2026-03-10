"""
Options Flow Trade Bot — robin_stocks edition
==============================================
Scrapes unusual options activity from Barchart and auto-executes
trades directly through your Robinhood account via robin_stocks.

Setup:
    pip install robin_stocks requests beautifulsoup4 lxml schedule pyotp

Usage:
    python bot.py
"""

import time
import logging
import schedule
import requests
import robin_stocks.robinhood as rh
from datetime import datetime
from config import (
    RH_USERNAME, RH_PASSWORD, RH_MFA_SECRET,
    MAX_TRADE_VALUE, MAX_DAILY_LOSS, MAX_OPEN_POSITIONS,
    MIN_VOLUME_OI_RATIO, MIN_CONTRACT_VOLUME, SIGNAL_FILTERS
)

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("tradebot.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# ── State ──────────────────────────────────────────────────────────────────────
executed_today: set[str] = set()
daily_pnl: float = 0.0
logged_in: bool = False


# ══════════════════════════════════════════════════════════════════════════════
# 1. AUTH — Login to Robinhood
# ══════════════════════════════════════════════════════════════════════════════

def login():
    """Log into Robinhood. Supports TOTP MFA via pyotp."""
    global logged_in
    if logged_in:
        return True

    log.info("Logging into Robinhood...")
    try:
        if RH_MFA_SECRET:
            import pyotp
            totp = pyotp.TOTP(RH_MFA_SECRET).now()
            rh.login(RH_USERNAME, RH_PASSWORD, mfa_code=totp, store_session=True)
        else:
            rh.login(RH_USERNAME, RH_PASSWORD, store_session=True)

        logged_in = True
        log.info("✅ Logged in to Robinhood.")
        return True
    except Exception as e:
        log.error(f"Login failed: {e}")
        return False


def logout():
    rh.logout()
    log.info("Logged out.")


# ══════════════════════════════════════════════════════════════════════════════
# 2. SCRAPER — Barchart Unusual Options Activity
# ══════════════════════════════════════════════════════════════════════════════

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Referer": "https://www.barchart.com/options/unusual-activity/stocks",
    "X-Requested-With": "XMLHttpRequest",
}

# Barchart's internal JSON endpoint (no API key needed)
BARCHART_URL = (
    "https://www.barchart.com/proxies/core-api/v1/options/unusual-activity"
    "?page=1&limit=100&symbolType=stock&orderBy=volumeOpenInterestRatio"
    "&orderDir=desc&raw=1"
)


def scrape_unusual_flow() -> list[dict]:
    """Fetch Barchart unusual options flow via their internal JSON API."""
    log.info("Fetching Barchart unusual options flow (JSON)...")
    try:
        # First hit the main page to get a valid session cookie
        session = requests.Session()
        session.get("https://www.barchart.com/options/unusual-activity/stocks",
                    headers={"User-Agent": HEADERS["User-Agent"]}, timeout=15)

        resp = session.get(BARCHART_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        log.error(f"Fetch failed: {e}")
        return []
    except ValueError:
        log.error("Response was not valid JSON — Barchart may have changed their API.")
        return []

    results = data.get("data", {}).get("rows", []) or data.get("data", []) or []
    if not results:
        log.warning(f"Empty results. Raw keys: {list(data.keys())}")
        return []

    rows = []
    for item in results:
        try:
            row = {
                "symbol":        str(item.get("baseSymbol", item.get("symbol", ""))).upper(),
                "expiry":        item.get("expirationDate", item.get("expiry", "")),
                "strike":        str(item.get("strikePrice", item.get("strike", "0"))),
                "type":          str(item.get("optionType", item.get("type", ""))).upper(),
                "volume":        _parse_int(str(item.get("volume", 0))),
                "open_interest": _parse_int(str(item.get("openInterest", 0))),
                "vol_oi_ratio":  _parse_float(str(item.get("volumeOpenInterestRatio", 0))),
                "iv":            _parse_float(str(item.get("volatility", 0))),
            }
            if row["symbol"] and row["type"] in ("CALL", "PUT"):
                rows.append(row)
        except Exception as e:
            log.debug(f"Row parse error: {e} — {item}")

    log.info(f"Fetched {len(rows)} flow rows.")
    return rows


def _parse_int(s: str) -> int:
    s = s.replace(",", "").replace("K", "000").split(".")[0]
    return int(s) if s else 0


def _parse_float(s: str) -> float:
    try:
        return float(s.replace(",", "") or 0)
    except ValueError:
        return 0.0


# ══════════════════════════════════════════════════════════════════════════════
# 3. SIGNAL FILTER
# ══════════════════════════════════════════════════════════════════════════════

def filter_signals(rows: list[dict]) -> list[dict]:
    """Filter and score rows into actionable signals."""
    signals = []
    allowed_types = [t.upper() for t in SIGNAL_FILTERS.get("option_types", ["CALL", "PUT"])]

    for row in rows:
        key = f"{row['symbol']}-{row['strike']}-{row['expiry']}-{row['type']}"
        if key in executed_today:
            continue
        if row["volume"] < MIN_CONTRACT_VOLUME:
            continue
        if row["vol_oi_ratio"] < MIN_VOLUME_OI_RATIO:
            continue
        if row["type"] not in allowed_types:
            continue

        row["dedup_key"] = key
        row["signal_strength"] = (row["vol_oi_ratio"] * 0.6) + (min(row["volume"] / 10000, 1.0) * 0.4)
        signals.append(row)

    signals.sort(key=lambda x: x["signal_strength"], reverse=True)
    return signals[:SIGNAL_FILTERS.get("max_signals_per_run", 2)]


# ══════════════════════════════════════════════════════════════════════════════
# 4. RISK CHECKS
# ══════════════════════════════════════════════════════════════════════════════

def passes_risk_checks() -> bool:
    """Check account-level risk before placing any trade."""
    global daily_pnl

    if daily_pnl <= -abs(MAX_DAILY_LOSS):
        log.warning(f"Daily loss limit hit (${daily_pnl:.2f}). No more trades today.")
        return False

    # Check open options positions
    try:
        positions = rh.get_open_option_positions()
        if len(positions) >= MAX_OPEN_POSITIONS:
            log.warning(f"Max open positions ({MAX_OPEN_POSITIONS}) reached.")
            return False
    except Exception as e:
        log.error(f"Could not fetch positions: {e}")
        return False

    # Check buying power
    try:
        profile = rh.load_account_profile()
        buying_power = float(profile.get("buying_power", 0))
        if buying_power < MAX_TRADE_VALUE:
            log.warning(f"Insufficient buying power: ${buying_power:.2f}")
            return False
    except Exception as e:
        log.error(f"Could not fetch account profile: {e}")
        return False

    return True


# ══════════════════════════════════════════════════════════════════════════════
# 5. ORDER EXECUTION
# ══════════════════════════════════════════════════════════════════════════════

def execute_signal(signal: dict):
    """Place an options order via robin_stocks."""
    global executed_today

    symbol   = signal["symbol"]
    strike   = float(signal["strike"])
    expiry   = _format_expiry(signal["expiry"])  # → "YYYY-MM-DD"
    opt_type = signal["type"].lower()            # "call" or "put"

    log.info(
        f"Signal → {symbol} ${strike} {opt_type.upper()} exp {expiry} | "
        f"Vol/OI={signal['vol_oi_ratio']:.1f}x | Score={signal['signal_strength']:.2f}"
    )

    if not passes_risk_checks():
        return

    try:
        # Fetch the option instrument to get the current ask price
        option_data = rh.find_options_by_expiration_and_strike(
            symbol, expiry, str(strike), opt_type
        )
        if not option_data:
            log.warning(f"No option found: {symbol} {strike} {opt_type} {expiry}")
            return

        ask_price = float(option_data[0].get("ask_price") or option_data[0].get("adjusted_mark_price") or 1.0)
        if ask_price <= 0:
            log.warning(f"Invalid ask price: {ask_price}")
            return

        # Size: how many contracts can we buy within MAX_TRADE_VALUE?
        # 1 contract = 100 shares worth of premium
        qty = max(1, int(MAX_TRADE_VALUE / (ask_price * 100)))
        qty = min(qty, 10)  # hard cap at 10 contracts per trade

        log.info(f"Placing order: {qty} contract(s) @ ~${ask_price:.2f} ask")

        order = rh.order_buy_option_limit(
            positionEffect="open",
            creditOrDebit="debit",
            price=round(ask_price * 1.02, 2),  # 2% above ask for fill certainty
            symbol=symbol,
            quantity=qty,
            expirationDate=expiry,
            strike=str(strike),
            optionType=opt_type,
            timeInForce="gfd"  # good for day
        )

        if order and order.get("id"):
            executed_today.add(signal["dedup_key"])
            log.info(f"✅ Order submitted | ID: {order['id']} | {symbol} {opt_type.upper()} ${strike} x{qty}")
        else:
            log.error(f"Order rejected or no ID returned: {order}")

    except Exception as e:
        log.error(f"Execution error for {symbol}: {e}")


def _format_expiry(expiry: str) -> str:
    """Convert 'MM/DD/YY' or 'MM/DD/YYYY' → 'YYYY-MM-DD'."""
    parts = expiry.replace("-", "/").split("/")
    mm, dd, yy = parts[0], parts[1], parts[2]
    if len(yy) == 2:
        yy = "20" + yy
    return f"{yy}-{mm.zfill(2)}-{dd.zfill(2)}"


# ══════════════════════════════════════════════════════════════════════════════
# 6. MAIN LOOP
# ══════════════════════════════════════════════════════════════════════════════

def run_cycle():
    """One full scrape → filter → execute cycle."""
    log.info("=" * 60)
    log.info(f"Cycle at {datetime.now().strftime('%H:%M:%S')}")

    # Market hours gate: 9:35 AM – 3:45 PM ET
    now = datetime.now()
    minute_of_day = now.hour * 60 + now.minute
    if not (9 * 60 + 35 <= minute_of_day <= 15 * 60 + 45):
        log.info("Outside market hours — skipping.")
        return

    if not login():
        return

    rows = scrape_unusual_flow()
    if not rows:
        return

    signals = filter_signals(rows)
    if not signals:
        log.info("No qualifying signals this cycle.")
        return

    log.info(f"{len(signals)} signal(s) to execute.")
    for signal in signals:
        execute_signal(signal)
        time.sleep(2)


def reset_daily_state():
    global executed_today, daily_pnl, logged_in
    executed_today = set()
    daily_pnl = 0.0
    logged_in = False  # re-auth each day
    log.info("Daily state reset.")


if __name__ == "__main__":
    log.info("🤖 Options Flow Bot (robin_stocks) starting...")

    schedule.every(5).minutes.do(run_cycle)
    schedule.every().day.at("09:28").do(reset_daily_state)

    run_cycle()  # immediate first run

    while True:
        schedule.run_pending()
        time.sleep(30)
