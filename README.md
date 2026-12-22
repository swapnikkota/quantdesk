# QuantDesk

A desktop (thick-client) backtesting app for equity and options strategies, built with
Python and Qt (PySide6). It connects to Yahoo Finance and Alpaca, ships with technical
equity strategies and options-income strategies, and is built around a plugin system so
new data sources, strategies and result views can be added without touching the core.

## Install

**Mac (Apple Silicon):** download `QuantDesk-macOS-arm64.zip` from the
[latest release](https://github.com/swapnikkota/quantdesk/releases/latest), unzip it and drag
`QuantDesk.app` into Applications. The app isn't notarized by Apple yet, so the first time,
run this once in Terminal (or use System Settings → Privacy & Security → *Open Anyway*):

```bash
xattr -dr com.apple.quarantine /Applications/QuantDesk.app
```

**Windows:** download `QuantDesk-Windows-x64.zip`, unzip it somewhere you can write to
(e.g. `Documents\QuantDesk`) and run `QuantDesk.exe`.

### Updates
The app checks GitHub for a new release on launch, shows what changed and installs it
when you click **Update and restart**. You can also use *Help → Check for updates*.
Your settings, API keys and plugins (in `~/.quantdesk/`) are kept.

### Run from source (for development)

```bash
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m quantdesk              # desktop app
python -m pytest                 # tests
```

`run_mac_linux.sh` / `run_windows.bat` do the same in one step. See
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for the branch → test → release workflow.

To try it with no internet or keys, choose **Synthetic (offline demo)** as the data source.

## What's included

| Area | Built-in |
|---|---|
| Data sources | Yahoo Finance (free, no key), Alpaca (stocks + real option bars from Feb 2024), CSV folder, Synthetic demo data |
| Equity strategies | Buy & hold, Moving-average crossover, RSI mean reversion, Momentum rotation, Donchian breakout |
| Options strategies | Covered call, Cash-secured puts / wheel, Iron condor |
| Results | Metric cards, equity + drawdown chart, candlestick price chart with trade markers, all fills, closed trades, risk report (VaR/CVaR, rolling Sharpe, drawdowns), monthly-returns heatmap, options summary, log, CSV/PNG export, run history |
| Research | Parameter sweeps over one or two settings with heatmaps and an out-of-sample check |
| Headless | `python -m quantdesk run ...` command line runner |

### Alpaca keys
Create a free account at alpaca.markets, generate paper-trading API keys, then select
**Alpaca** as the data source and paste the key and secret into the form. They are saved
to `~/.quantdesk/config.json` (readable only by your user). You can use the
`APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` environment variables instead.

## How the backtest works

- **Bar-by-bar, no look-ahead.** A strategy sees bars up to the current close. Orders fill at
  the **next bar's open** by default (switchable to same-bar close).
- **Costs.** Stock slippage in basis points, per-share and per-contract commissions, and an
  option half-spread paid on every option trade.
- **Option prices.** If the data source has real option bars for that contract and day
  (Alpaca, 2024 onwards), those are used. Otherwise Black-Scholes is used, with implied
  vol = recent realized vol × a multiplier, plus a put skew. All of these are adjustable under
  *Options pricing model*. Results show what share of option prices came from market data.
- **Listed-style contracts.** 100-share multiplier, weekly or third-Friday monthly expiries,
  standard strike increments, strike selection by delta, moneyness or explicit strike.
- **Expiry.** In-the-money options are assigned or exercised into shares at the strike
  (physical settlement), or cash-settled if you choose that. OTM options expire worthless.
- **Buying power.** Cash must cover each position's worst expiry loss: a cash-secured
  put reserves its strike, a covered call reserves nothing, a defined-risk spread reserves
  its width, and short stock needs 150%. Orders that exceed buying power are rejected and
  logged.

**Limitations to keep in mind:** modeled option prices are an approximation (no real
volatility surface or historical IV unless market bars exist), there is no early assignment,
dividends are only reflected through adjusted prices, and the strategy runs on bar closes
(no intraday stops within a bar). Treat results as research, not a forecast.

## Extending QuantDesk

Plugins are plain Python files. Put them in `~/.quantdesk/plugins/`
(**Plugins → Open plugins folder**) and choose **Plugins → Reload plugins** (Ctrl+Shift+R).
**Plugins → New strategy from template…** writes a ready-to-edit strategy file for you.
Failed plugins are listed with their error under **Plugins → Loaded plugins**; they never
crash the app.

For a distributable extension, publish a package with an entry point:

```toml
[project.entry-points."quantdesk.plugins"]
my_ext = "my_package.quantdesk_plugin"
```

### A strategy

```python
from quantdesk.core import FloatParam, IntParam, Strategy, register_strategy

@register_strategy
class PutWriter(Strategy):
    key = "put_writer"
    name = "Weekly put writer"
    category = "Options"
    params = [FloatParam("delta", 0.2, "Put delta", min=0.05, max=0.5, step=0.05),
              IntParam("dte", 7, "Days to expiry", min=1, max=60)]

    def on_bar(self, ctx):
        for sym in ctx.symbols:
            if ctx.option_positions(sym) or ctx.has_pending(sym):
                continue
            put = ctx.find_option(sym, "P", dte=self.p.dte, delta=self.p.delta, expiry_style="weekly")
            n = int(ctx.buying_power // (put.strike * 100))
            if n:
                ctx.trade_option(put, -n, "sell put")
```

`params` turn into form fields in the UI and `-p key=value` options on the command line,
so plugins need no UI code.

**Context API:** `ctx.symbols`, `ctx.today`, `ctx.close/open/high/low(sym)`,
`ctx.history(sym, "close", n)`, `ctx.equity`, `ctx.cash`, `ctx.buying_power`,
`ctx.position(sym)`, `ctx.buy/sell`, `ctx.order_target_percent/value/shares`,
`ctx.close_position`, `ctx.find_option(sym, "C"|"P", dte, delta=|moneyness=|strike=)`,
`ctx.option_price`, `ctx.option_delta`, `ctx.implied_vol`, `ctx.option_positions(sym)`
(each with `qty`, `avg_price`, `mid`, `dte`, `pnl_pct`), `ctx.trade_option`,
`ctx.trade_combo([(leg, qty), ...])`, `ctx.close_option`, `ctx.margin_for(legs)`,
`ctx.state` (persistent dict) and `ctx.log`.

### A data source

```python
from quantdesk.core import DataSource, SecretParam, register_datasource

@register_datasource
class MyVendor(DataSource):
    key = "my_vendor"
    name = "My vendor"
    supports_options = False          # True + fetch_option_bars() for real option prices
    params = [SecretParam("api_key", "", "API key")]

    def fetch_bars(self, symbol, start, end, interval):
        ...  # return a DataFrame indexed by datetime with open/high/low/close/volume
```

### A results panel

See `examples/plugins/pnl_histogram_panel.py`. Subclass `quantdesk.ui.panel.ResultPanel`,
build a widget in `create()` and refresh it in `update(result)`. It appears as a new tab.

## Command line

```bash
python -m quantdesk list
python -m quantdesk run -s wheel -d yahoo --symbols SPY --start 2020-01-01 \
    -p put_delta=0.25 -p dte=30 --set initial_cash=50000 --out results/
```

### Stock universes (top N per sector)

```
quantdesk universe build sp500_top7 --top 7 --metric market_cap     # filters + de-duplication on by default
quantdesk universe build wide --top 10 --min-price 0 --max-corr 1   # same, with the filters switched off
quantdesk universe import mine watchlist.csv                        # CSV (Symbol[,Sector]) or plain text
quantdesk universe check sp500_top7 --max-corr 0.9                  # list near-duplicate pairs
quantdesk universe export sp500_top7 out.csv
quantdesk run -s momentum_rotation -d yahoo --symbols @sp500_top7 --start 2019-01-01
```

The same things are in the app under **Universe…** next to the symbols box. Build does this, in order:
download the S&P 500 list, drop stocks that fail the price, dollar-volume and history rules, rank
inside each sector, then walk down the ranking and skip any stock that moves almost identically
(daily-return correlation 0.90 or more over 2 years) to a larger one already kept.

Market caps and prices come from Yahoo when you press Build, so the list reflects *today's* leaders.
Backtesting today's winners over past years flatters long-only strategies (survivorship bias);
compare against sector ETFs and treat part of any gap as bias. Typed symbols such as `SHOP.TO` are
never rewritten; only the index list's `BRK.B` style names are converted to Yahoo's `BRK-B`.

## Project layout

```
quantdesk/
  core/          engine, portfolio & margin, option pricing, metrics, params, plugin registry
  datasources/   yahoo.py, alpaca.py, local.py (CSV + synthetic)
  strategies/    equity/technical.py, options/income.py, indicators.py
  panels/        built-in result tabs (monthly returns, options summary)
  ui/            PySide6 main window, auto-generated forms, charts, theme, update dialog
  updater.py     checks GitHub Releases and installs updates
examples/plugins/  example strategy and panel plugins
tests/             engine, pricing, margin, assignment, plugin, CLI and updater tests
packaging/         PyInstaller spec for the Mac/Windows apps
scripts/           release.py (cut a release), changelog_section.py
.github/workflows/ ci.yml (tests on every push), release.yml (build + publish on tag)
```

## Parameter sweeps and overfitting

The **Parameter sweep** tab runs the selected strategy over a grid of one or two settings. Picking
the best result from a sweep flatters it, because the settings were chosen on the same data used
to score them. So by default the last 30% of the date range is **held out**: each setting is ranked
on the earlier data and then re-tested on the held-out data it never saw. A setting that shines
in-sample and falls apart out-of-sample was probably fitted to noise. Prefer settings that
work well in both, and in a broad region of the heatmap, not a single lucky cell.

## Natural next steps

Walk-forward testing (repeating the sweep-then-test cycle through time), a strategy comparison view, broker
connectors for paper and live trading (Alpaca's trading API is a natural first one), and a
real implied-volatility source for option pricing before 2024.
