# ══════════════════════════════════════════════════════════════════════════════
# config.py — Trade Bot Configuration (robin_stocks edition)
# ══════════════════════════════════════════════════════════════════════════════

# ── Robinhood Credentials ──────────────────────────────────────────────────────
RH_USERNAME   = "your@email.com"
RH_PASSWORD   = "your_password"

# MFA / 2FA — If you use an authenticator app with Robinhood:
# 1. Go to Robinhood → Security → Two-Factor Authentication
# 2. Choose "Authenticator App" and copy the SECRET KEY shown
# 3. Paste it below. Leave blank ("") if you don't use MFA.
RH_MFA_SECRET = ""   # e.g. "JBSWY3DPEHPK3PXP"

# ── Risk Management ────────────────────────────────────────────────────────────
MAX_TRADE_VALUE    = 500    # Max $ per trade (sizes qty automatically)
MAX_DAILY_LOSS     = 300    # Bot stops trading if losses exceed this
MAX_OPEN_POSITIONS = 5      # Max concurrent open option positions

# ── Signal Quality Filters ─────────────────────────────────────────────────────
MIN_CONTRACT_VOLUME = 500   # Skip flow with fewer contracts than this
MIN_VOLUME_OI_RATIO = 2.0   # Volume must be at least 2x open interest

SIGNAL_FILTERS = {
    # Which types to trade — remove one to trade only calls or only puts
    "option_types": ["CALL", "PUT"],

    # Max trades to attempt per 5-min scan cycle
    "max_signals_per_run": 2,
}
