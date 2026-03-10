# Options Flow Trade Bot — Robinhood Edition

Auto-trades unusual options flow from Barchart directly through your Robinhood account.

---

## ⚠️ Important Warning
`robin_stocks` is an **unofficial, reverse-engineered** library. It is not supported
by Robinhood and may break without notice. Use at your own risk. Never risk money
you can't afford to lose.

---

## Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure `config.py`
```python
RH_USERNAME   = "your@email.com"
RH_PASSWORD   = "your_password"
RH_MFA_SECRET = ""   # See MFA setup below if you use 2FA
```

### 3. Run the bot
```bash
python bot.py
```

---

## MFA / Two-Factor Auth Setup

If Robinhood prompts you for a 2FA code:

1. Go to Robinhood → **Account → Security → Two-Factor Authentication**
2. Select **Authenticator App**
3. When it shows the QR code, click **"Can't scan? Use key instead"**
4. Copy the **secret key** and paste it into `config.py` as `RH_MFA_SECRET`

The bot will generate the TOTP code automatically using `pyotp`.

---

## How It Works

```
Every 5 minutes (9:35 AM – 3:45 PM ET):
  1. Scrape Barchart unusual options flow
  2. Filter: vol/OI ratio ≥ 2x, volume ≥ 500 contracts
  3. Score + rank top signals
  4. Check: daily loss limit, open positions, buying power
  5. Place limit buy orders at ask + 2% (for fill certainty)
```

---

## Configuration Reference

| Setting | Default | Description |
|---------|---------|-------------|
| `MAX_TRADE_VALUE` | $500 | Max $ per trade |
| `MAX_DAILY_LOSS` | $300 | Kill switch — stops all trading |
| `MAX_OPEN_POSITIONS` | 5 | Won't open more than this at once |
| `MIN_VOLUME_OI_RATIO` | 2.0x | Filters weak flow signals |
| `MIN_CONTRACT_VOLUME` | 500 | Ignores thinly traded contracts |
| `max_signals_per_run` | 2 | Max new trades per 5-min cycle |

---

## Adding Exit Logic

Add this function to `bot.py` and schedule it:

```python
def manage_exits():
    positions = rh.get_open_option_positions()
    for pos in positions:
        # Get current market value vs cost
        qty = float(pos.get("quantity", 0))
        avg_price = float(pos.get("average_buy_price", 0))
        if qty == 0 or avg_price == 0:
            continue

        option_id = pos["option"]
        market_data = rh.get_option_market_data_by_id(option_id)
        mark = float(market_data[0].get("adjusted_mark_price", 0))
        pnl_pct = (mark - avg_price) / avg_price if avg_price else 0

        if pnl_pct >= 0.50:   # Take profit at +50%
            log.info(f"Taking profit on {option_id} (+{pnl_pct:.0%})")
            # Close logic here
        elif pnl_pct <= -0.30:  # Stop loss at -30%
            log.info(f"Stopping loss on {option_id} ({pnl_pct:.0%})")
            # Close logic here

# Schedule it:
schedule.every(5).minutes.do(manage_exits)
```
