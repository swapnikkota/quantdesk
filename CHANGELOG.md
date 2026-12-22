# Changelog

All notable changes are listed here. The section for each version becomes the release notes
shown in the app's update dialog. Add entries under **[Unreleased]** as you work;
`scripts/release.py` turns that section into the next version.

## [Unreleased]

### Added
- **Stock universes: top N per sector.** The new **Universe…** button next to the symbols box
  downloads the S&P 500 list, ranks the stocks inside each of the 11 sectors (by market cap or by
  average daily dollar volume) and keeps the leaders. The default is the top 7 per sector, about 77
  stocks. Save the result by name, then type `@name` in the symbols box (or `--symbols @name` on the
  command line) to reuse it.
  - **Filters** applied before ranking: minimum price ($10), minimum average daily dollar volume
    ($20 million) and minimum history (5 years). Set any of them to 0 to switch it off.
  - **Near-duplicate removal:** a stock whose daily returns are 0.90 or more correlated with a larger
    stock already kept (for example GOOG and GOOGL) is dropped, and the next-best stock in its sector
    takes the slot. **Check correlation…** lists such pairs in any universe.
  - **Import and export:** load your own symbols from a CSV or text file (**Import list…**) and
    export any universe to CSV.
  - Command line: `quantdesk universe build|list|show|import|export|check`.

## [0.2.1] - 2026-12-20

### Fixed
- **Check for updates failed on the packaged app** with "CERTIFICATE_VERIFY_FAILED ... unable to get
  local issuer certificate". The app now ships its own list of trusted certificate authorities.
  Versions 0.1.0 and 0.2.0 have this bug, so they must be updated by hand once (see the release
  notes); after that, updates work from inside the app. Release builds now fail if the list is missing.

## [0.2.0] - 2026-12-20

### Added
- **Parameter sweep tab.** Try a range of one or two strategy settings and compare them on a
  heatmap. By default the last 30% of the date range is held out: every setting is scored on
  the earlier data and again on the held-back data, with a plain-language verdict on whether the
  best setting holds up or looks overfitted. "Use selected settings" copies a row back into the
  strategy panel.
- **Risk report tab.** Return distribution with VaR and CVaR, rolling Sharpe, rolling volatility,
  the five deepest drawdowns (peak, trough, recovery, length), and statistics such as skew,
  kurtosis, ulcer index, losing streaks and time invested.
- **Candlestick chart** with a volume panel on the Price & trades tab (switch back to the line
  view with the Chart menu). Buy and sell arrows sit just outside the candles.

### Fixed
- The Synthetic demo data gave different prices for the same dates when only the end date changed.
  The same dates now always give the same prices. (Results from demo data differ from 0.1.0.)

## [0.1.0] - 2026-12-20

First release.

- Desktop app (PySide6) with auto-generated settings forms, charts, trade tables and run history
- Data sources: Yahoo Finance, Alpaca (stocks and option bars), CSV folder, synthetic demo data
- Equity strategies: buy & hold, moving-average crossover, RSI mean reversion, momentum rotation, Donchian breakout
- Options strategies: covered call, cash-secured puts / wheel, iron condor
- Plugin system for strategies, data sources and result panels
- In-app updates from GitHub Releases (Help > Check for updates)
