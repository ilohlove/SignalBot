# SignalBot

SignalBot is a CustomTkinter desktop app that scans Binance market data for BTC/USDT pin bar setups and sends Telegram alerts when a virtual pending order is created, activated, closed, expired, or cancelled by weekend rules.

## Features

- Timeframe selector with fixed choices: `15m`, `30m`, `1h`, `4h`, `1d`.
- Telegram Bot Token and Chat ID inputs.
- Symbol input with `BTC/USDT` as the default.
- Start and Stop controls for the scanner loop.
- On-screen log for scanner, Telegram, and update-check status.
- Manual and automatic update checks using the remote raw `latest.json` URL from `version.json`.

## Trading Logic

- Fetches OHLCV candles from Binance through CCXT.
- Detects bullish and bearish pin bars using a wick-to-body ratio.
- Creates virtual pending orders with entry, stop loss, and RR 2:1 target.
- Cancels pending orders after 24 hours.
- Moves stop loss to entry after the RR 2:1 target is reached, then trails by 5%.
- Cancels pending orders and closes active orders on weekends.

## Run From Source

```bat
python -m app.main
```

## Metadata

- Project name: `SignalBot`
- Project slug: `signalbot`
- App name: `BV-signalbot`
- Version: `1.0.0`
- Release date: `2026-06-07`

## Build

Do not build unless explicitly preparing a release.

First release builds the app and updater:

```bat
build.bat first
```

Update releases build only the app:

```bat
build.bat release
```

## Release

Before any release, read `RELEASE_WORKFLOW.md`.

When ready, ask Codex:

```text
Hoan thanh phien ban moi
```

## Security

Do not commit `.env`, credentials, tokens, logs, backups, temporary files, `build/`, `dist/`, or PyInstaller specs. The required ignore rules are in `.gitignore`.
