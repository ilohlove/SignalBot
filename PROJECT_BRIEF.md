# PROJECT_BRIEF.md

## Project Name

SignalBot

## Project Slug

signalbot

## Purpose

Desktop signal bot for scanning BTC/USDT pin bar setups on Binance market data and sending Telegram alerts.

## Main Features

- CustomTkinter desktop shell.
- App name and current version display.
- Check Update action wired to remote raw `latest.json` metadata.
- Automatic update check shortly after the GUI opens.
- Update confirmation dialog with version and short changelog summary.
- Short on-screen log area.
- Telegram Bot Token and Chat ID inputs.
- Symbol input with BTC/USDT default.
- Timeframe selector as a fixed list: 15m, 30m, 1h, 4h, 1d.
- Start and Stop controls for the signal scanner.

## GUI Requirements

- Main screen.
- App name display.
- Version display.
- Check Update button.
- Update confirmation dialog.
- Timeframe dropdown list.
- Telegram setup fields.
- Symbol field.
- Start Bot and Stop Bot buttons.
- Short log area.

## Business Rules

- Keep app-specific logic in `app/services/business_logic.py`.
- Keep framework files stable unless a real project needs a framework change.
- Never release while required metadata is incomplete.
- Scan Binance OHLCV data with CCXT.
- Detect bullish and bearish pin bars using wick/body ratio.
- Create virtual pending orders with entry, stop loss, RR 2:1 target, 24-hour expiry, and weekend shutdown rules.
- Send order and lifecycle alerts through Telegram.

## Input Data

- Telegram Bot Token.
- Telegram Chat ID.
- Trading symbol.
- Timeframe selected from the configured list.

## Output Data

- On-screen scanner log.
- Telegram signal and order lifecycle messages.

## Project Notes

Use this file as the main project-specific brief. Keep it short and update it before changing business logic.
