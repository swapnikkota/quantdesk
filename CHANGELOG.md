# Changelog

All notable changes are listed here. The section for each version becomes the release notes
shown in the app's update dialog. Add entries under **[Unreleased]** as you work;
`scripts/release.py` turns that section into the next version.

## [Unreleased]

## [0.1.0] - 2026-12-20

First release.

- Desktop app (PySide6) with auto-generated settings forms, charts, trade tables and run history
- Data sources: Yahoo Finance, Alpaca (stocks and option bars), CSV folder, synthetic demo data
- Equity strategies: buy & hold, moving-average crossover, RSI mean reversion, momentum rotation, Donchian breakout
- Options strategies: covered call, cash-secured puts / wheel, iron condor
- Plugin system for strategies, data sources and result panels
- In-app updates from GitHub Releases (Help > Check for updates)
