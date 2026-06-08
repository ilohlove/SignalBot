import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Optional

import ccxt
import pandas as pd
import requests


TIMEFRAMES = ["15m", "30m", "1h", "4h", "1d"]
DEFAULT_SYMBOL = "BTC/USDT"
DEFAULT_ACCOUNT_BALANCE = 1000.0
DEFAULT_RISK_PER_TRADE = 0.01
DEFAULT_PINBAR_RATIO = 1.75


@dataclass
class BotSettings:
    telegram_token: str
    chat_id: str
    timeframe: str
    symbol: str = DEFAULT_SYMBOL
    account_balance: float = DEFAULT_ACCOUNT_BALANCE
    risk_per_trade: float = DEFAULT_RISK_PER_TRADE
    pinbar_ratio: float = DEFAULT_PINBAR_RATIO
    scan_interval_seconds: int = 10


class SignalBotRunner:
    def __init__(self, settings: BotSettings, on_log: Optional[Callable[[str], None]] = None):
        self.settings = settings
        self.on_log = on_log or (lambda message: None)
        self.exchange = ccxt.binance()
        self.account_balance = float(settings.account_balance)
        self.current_order = self._empty_order()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.is_running:
            return "Signal bot is already running"

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        return f"Signal bot started: {self.settings.symbol} on {self.settings.timeframe}"

    def stop(self):
        self._stop_event.set()
        return "Signal bot stop requested"

    def _run_loop(self):
        self._log(f"Started {self.settings.symbol} on timeframe {self.settings.timeframe}")

        while not self._stop_event.is_set():
            try:
                ticker = self.exchange.fetch_ticker(self.settings.symbol)
                current_price = float(ticker["last"])
                current_day = datetime.now().weekday()

                if current_day in [5, 6]:
                    self._handle_weekend_shutdown(current_price)
                    self._wait(60)
                    continue

                self._check_and_update_order(current_price)

                if self.current_order["status"] == "NONE":
                    self._scan_for_pinbar()

                self._log_status(current_price)
            except Exception as exc:
                self._log(f"System error: {exc}")

            self._wait(self.settings.scan_interval_seconds)

        self._log("Signal bot stopped")

    def _wait(self, seconds):
        self._stop_event.wait(seconds)

    def _scan_for_pinbar(self):
        bars = self.exchange.fetch_ohlcv(self.settings.symbol, self.settings.timeframe, limit=50)
        df = pd.DataFrame(bars, columns=["timestamp", "open", "high", "low", "close", "volume"])
        candle = df.iloc[-2]

        body = abs(candle["close"] - candle["open"])
        upper_wick = candle["high"] - max(candle["open"], candle["close"])
        lower_wick = min(candle["open"], candle["close"]) - candle["low"]

        is_bullish_pinbar = lower_wick >= body * self.settings.pinbar_ratio and body > 0
        is_bearish_pinbar = upper_wick >= body * self.settings.pinbar_ratio and body > 0

        if is_bullish_pinbar:
            lowest_body_edge = min(candle["open"], candle["close"])
            entry_price = lowest_body_edge - (lower_wick / 2)
            sl_price = candle["low"] - (lower_wick / 3)
            tp_price = entry_price + (abs(entry_price - sl_price) * 2)
            position_size_usd = self._calculate_position_size(entry_price, sl_price)
            self.current_order = self._new_order("BUY", entry_price, sl_price, tp_price, position_size_usd)
            self._send_signal("New BUY pending order", "BUY")

        elif is_bearish_pinbar:
            highest_body_edge = max(candle["open"], candle["close"])
            entry_price = highest_body_edge + (upper_wick / 2)
            sl_price = candle["high"] + (upper_wick / 3)
            tp_price = entry_price - (abs(sl_price - entry_price) * 2)
            position_size_usd = self._calculate_position_size(entry_price, sl_price)
            self.current_order = self._new_order("SELL", entry_price, sl_price, tp_price, position_size_usd)
            self._send_signal("New SELL pending order", "SELL")

    def _calculate_position_size(self, entry_price, sl_price):
        risk_distance_pct = abs(entry_price - sl_price) / entry_price
        risk_amount = self.account_balance * self.settings.risk_per_trade
        if risk_distance_pct == 0:
            return 0.0
        return risk_amount / risk_distance_pct

    def _new_order(self, side, entry, sl, tp, size):
        return {
            "status": "PENDING",
            "side": side,
            "entry": round(entry, 2),
            "sl": round(sl, 2),
            "tp": round(tp, 2),
            "size": round(size, 2),
            "highest_price": 0.0,
            "is_moved_to_entry": False,
            "created_at": datetime.now(),
        }

    def _check_and_update_order(self, current_price):
        if self.current_order["status"] == "NONE":
            return

        if self.current_order["status"] == "PENDING":
            time_elapsed = datetime.now() - self.current_order["created_at"]
            if time_elapsed >= timedelta(days=1):
                self._send_telegram_message(
                    f"Pending {self.current_order['side']} order for {self.settings.symbol} expired after 24 hours."
                )
                self.current_order = self._empty_order()
                return

        if self.current_order["side"] == "BUY":
            self._handle_buy_order(current_price)
        elif self.current_order["side"] == "SELL":
            self._handle_sell_order(current_price)

    def _handle_buy_order(self, current_price):
        if self.current_order["status"] == "PENDING":
            if current_price <= self.current_order["entry"]:
                self.current_order["status"] = "ACTIVE"
                self.current_order["highest_price"] = current_price
                self._send_telegram_message(f"BUY {self.settings.symbol} activated at {current_price}.")
            return

        if current_price > self.current_order["highest_price"]:
            self.current_order["highest_price"] = current_price

        if current_price <= self.current_order["sl"]:
            self._close_stop_loss("BUY", current_price)
            return

        if current_price >= self.current_order["tp"] and not self.current_order["is_moved_to_entry"]:
            self.current_order["is_moved_to_entry"] = True
            self.current_order["sl"] = self.current_order["entry"]
            self._send_telegram_message(f"BUY reached RR 2:1 at {current_price}. SL moved to entry.")

        if self.current_order["is_moved_to_entry"]:
            trailing_trigger = self.current_order["highest_price"] * 0.95
            if current_price <= trailing_trigger:
                profit_pct = (trailing_trigger - self.current_order["entry"]) / self.current_order["entry"]
                self._close_trailing("BUY", current_price, profit_pct)

    def _handle_sell_order(self, current_price):
        if self.current_order["status"] == "PENDING":
            if current_price >= self.current_order["entry"]:
                self.current_order["status"] = "ACTIVE"
                self.current_order["highest_price"] = current_price
                self._send_telegram_message(f"SELL {self.settings.symbol} activated at {current_price}.")
            return

        if self.current_order["highest_price"] == 0.0 or current_price < self.current_order["highest_price"]:
            self.current_order["highest_price"] = current_price

        if current_price >= self.current_order["sl"]:
            self._close_stop_loss("SELL", current_price)
            return

        if current_price <= self.current_order["tp"] and not self.current_order["is_moved_to_entry"]:
            self.current_order["is_moved_to_entry"] = True
            self.current_order["sl"] = self.current_order["entry"]
            self._send_telegram_message(f"SELL reached RR 2:1 at {current_price}. SL moved to entry.")

        if self.current_order["is_moved_to_entry"]:
            trailing_trigger = self.current_order["highest_price"] * 1.05
            if current_price >= trailing_trigger:
                profit_pct = (self.current_order["entry"] - trailing_trigger) / self.current_order["entry"]
                self._close_trailing("SELL", current_price, profit_pct)

    def _close_stop_loss(self, side, current_price):
        loss = 10.0 if not self.current_order["is_moved_to_entry"] else 0.0
        self.account_balance -= loss
        self._send_telegram_message(
            f"{side} {self.settings.symbol} stopped at {current_price}. Balance: ${self.account_balance:.2f}"
        )
        self.current_order = self._empty_order()

    def _close_trailing(self, side, current_price, profit_pct):
        profit_usdt = self.current_order["size"] * profit_pct
        self.account_balance += profit_usdt
        self._send_telegram_message(
            f"{side} {self.settings.symbol} closed by trailing stop at {current_price}. "
            f"Profit: ${profit_usdt:.2f}. Balance: ${self.account_balance:.2f}"
        )
        self.current_order = self._empty_order()

    def _handle_weekend_shutdown(self, current_price):
        if self.current_order["status"] == "PENDING":
            self._send_telegram_message(
                f"Weekend rule: pending {self.current_order['side']} order for {self.settings.symbol} cancelled."
            )
            self.current_order = self._empty_order()
        elif self.current_order["status"] == "ACTIVE":
            if self.current_order["side"] == "BUY":
                profit_pct = (current_price - self.current_order["entry"]) / self.current_order["entry"]
            else:
                profit_pct = (self.current_order["entry"] - current_price) / self.current_order["entry"]

            profit_usdt = self.current_order["size"] * profit_pct
            self.account_balance += profit_usdt
            self._send_telegram_message(
                f"Weekend rule: {self.current_order['side']} order closed at {current_price}. "
                f"Result: ${profit_usdt:.2f}. Balance: ${self.account_balance:.2f}"
            )
            self.current_order = self._empty_order()

        self._log("Weekend rule active: bot is waiting before scanning again")

    def _send_signal(self, title, side):
        self._send_telegram_message(
            f"{title} on {self.settings.timeframe}\n"
            f"Symbol: {self.settings.symbol}\n"
            f"Side: {side}\n"
            f"Entry: {self.current_order['entry']}\n"
            f"SL: {self.current_order['sl']}\n"
            f"Target RR 2:1: {self.current_order['tp']}\n"
            "The pending order expires after 24 hours or before the weekend."
        )

    def _send_telegram_message(self, message):
        url = f"https://api.telegram.org/bot{self.settings.telegram_token}/sendMessage"
        payload = {"chat_id": self.settings.chat_id, "text": message}
        try:
            response = requests.post(url, json=payload, timeout=10)
            response.raise_for_status()
            self._log(f"Telegram sent: {message.splitlines()[0]}")
        except Exception as exc:
            self._log(f"Telegram error: {exc}")

    def _log_status(self, current_price):
        status = self.current_order["status"]
        if status == "PENDING":
            time_left = timedelta(days=1) - (datetime.now() - self.current_order["created_at"])
            self._log(
                f"{self.settings.timeframe} {self.settings.symbol}: {current_price} | "
                f"PENDING | expires in {str(time_left).split('.')[0]}"
            )
        else:
            self._log(
                f"{self.settings.timeframe} {self.settings.symbol}: {current_price} | "
                f"{status} | balance ${self.account_balance:.2f}"
            )

    def _empty_order(self):
        return {
            "status": "NONE",
            "side": "",
            "entry": 0.0,
            "sl": 0.0,
            "tp": 0.0,
            "size": 0.0,
            "highest_price": 0.0,
            "is_moved_to_entry": False,
            "created_at": None,
        }

    def _log(self, message):
        self.on_log(message)
