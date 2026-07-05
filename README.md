# Robo Advisor

A lightweight system that scores every stock after the market close and ranks them for short-term opportunity. 

## How It Works

The system is designed for post-close short-term screening:

1. Collect end-of-day market data after the close.
2. Score each stock using market context, sector strength, rotation, catalysts, setup quality, liquidity, and risk.
3. Keep only high-confidence, actively traded candidates with controlled risk.
4. Suppress recommendations in weak markets unless the top candidate is exceptionally strong.
5. Backtest and calibrate against short-term follow-through: whether the stock shows meaningful cumulative upside within the next five trading days.

## Quick Start

### 1. Install

```bash
# Editable install of the package and CLI
pip install -e .
```

### 2. Backtest

Backtest replays the scoring logic over the historical snapshots accumulated by previous `live-recommend` runs (stored under `data/cache/`):

```bash
# Replay scorer on cached history, best pick daily
robo-advisor backtest
```

### 3. Calibrate weights

Calibrate searches for weights that maximise backtest performance using the same cached `live-recommend` history:

```bash
# Random-search 300 weight sets, save the best
robo-advisor calibrate --iterations 300 > weights.json

# Reuse calibrated weights in live recommendations
robo-advisor live-recommend --weights-json weights.json
```

### 4. Live recommend

```bash
# Optional dependency for live data
pip install tushare

# Tushare Pro token, required for API access
export TUSHARE_TOKEN=your_token

# Fetch post-close A-share data, print best pick
robo-advisor live-recommend
```

You can also pass the token directly (`--tushare-token your_token`) or pin a specific date (`--as-of-date current_trading_day --target-date next_trading_day`).

### 5. Run tests

```bash
# Discover and run the unittest suite verbosely
python3 -m unittest discover -s tests -v
```

## Project Layout

```text
robo-advisor/
├── scripts/
│   ├── backend/           # Core recommendation engine
│   │   ├── cache.py           Local JSON cache (stock_basic, trade_cal, daily history)
│   │   ├── trading_calendar.py Trading-day calendar
│   │   ├── cli.py             CLI entry point
│   │   ├── database.py        SQLite database for recommendation results
│   │   ├── io.py              CSV read/write for StockSnapshot
│   │   ├── models.py          Core dataclasses
│   │   ├── notices.py         Rule-based announcement matching
│   │   ├── precompute.py      Precomputation script
│   │   ├── providers.py       Tushare live-data provider
│   │   ├── rotation.py        Sector rotation detection
│   │   ├── scoring.py         Six-factor scorer
│   │   └── utils.py           Shared helpers
│   ├── frontend/          # Web frontend and API
│   │   ├── css/               Stylesheets
│   │   ├── js/                JavaScript
│   │   ├── index.html         Main HTML page
│   │   └── main.py            FastAPI application
│   ├── robo-advisor.service   # systemd HTTP service
│   ├── robo-advisor.timer     # systemd timer (daily 18:00)
│   └── deploy.sh              # Deployment script
├── tests/                 # Unit tests
├── data/
│   ├── cache/             # Auto-generated API response cache (git-ignored)
│   └── recommendations.db # SQLite database (git-ignored)
├── start.sh               # Service startup script
└── requirements.txt       # Dependencies
```

## Tips

- Run `live-recommend` after market close for best results.
- Let `live-recommend` accumulate enough history before trusting backtest or calibration results.
- Use `backtest` regularly to check whether recent recommendations still have follow-through.
- Use `calibrate` after enough cached history has accumulated, then feed the generated weights back into future live runs.
