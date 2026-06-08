import json
import threading
from datetime import datetime
from tkinter import messagebox

import customtkinter as ctk
import requests

from app.config import ROOT_DIR, get_latest_json_url, load_version
from app.logger import logger
from app.services.business_logic import (
    BotSettings,
    DEFAULT_ACCOUNT_BALANCE,
    DEFAULT_PINBAR_RATIO,
    DEFAULT_RISK_PER_TRADE,
    DEFAULT_SYMBOL,
    TIMEFRAMES,
    SignalBotRunner,
)
from app.update_manager import download_update, get_update_status
from app.updater_launcher import launch_updater


SETTINGS_FILE = ROOT_DIR / "temp" / "signalbot_settings.json"


class AppGUI:
    def __init__(self):
        metadata = load_version()

        ctk.set_appearance_mode("System")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title(metadata.get("app_name", "BV Application"))
        self.root.geometry("1000x700")
        self.root.minsize(800, 520)

        self.status_var = ctk.StringVar(value="Ready")
        self.bot_state_var = ctk.StringVar(value="Stopped")
        self.market_var = ctk.StringVar(value=f"{DEFAULT_SYMBOL} | {TIMEFRAMES[0]}")
        self.order_var = ctk.StringVar(value="No active order")
        self.balance_var = ctk.StringVar(value=f"${DEFAULT_ACCOUNT_BALANCE:,.2f}")
        self.theme_var = ctk.StringVar(value="System")
        self.remember_token_var = ctk.BooleanVar(value=False)
        self.show_token_var = ctk.BooleanVar(value=False)
        self.metadata = metadata
        self.update_check_running = False
        self.telegram_test_running = False
        self.bot_runner = None
        self.saved_settings = self._load_saved_settings()

        self._build_layout(metadata)
        self._apply_saved_settings()
        self._append_log("GUI opened")
        self.root.after(800, self._check_update_on_startup)
        self.root.after(1000, self._refresh_runtime_status)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self, metadata):
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self.root, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        header.grid_columnconfigure(1, weight=0)

        title = ctk.CTkLabel(
            header,
            text=metadata.get("app_name", "BV Application"),
            font=ctk.CTkFont(size=22, weight="bold"),
        )
        title.grid(row=0, column=0, sticky="w", padx=20, pady=(16, 4))

        version = ctk.CTkLabel(
            header,
            text=f"Version {metadata.get('version', '0.0.0')}",
        )
        version.grid(row=1, column=0, sticky="w", padx=20, pady=(0, 16))

        header_actions = ctk.CTkFrame(header, fg_color="transparent")
        header_actions.grid(row=0, column=1, rowspan=2, sticky="e", padx=20, pady=16)

        self.theme_menu = ctk.CTkOptionMenu(
            header_actions,
            values=["System", "Light", "Dark"],
            variable=self.theme_var,
            width=110,
            command=self._change_theme,
        )
        self.theme_menu.pack(side="left", padx=(0, 8))

        self.update_button = ctk.CTkButton(header_actions, text="Check Update", width=120, command=self._check_update)
        self.update_button.pack(side="left")

        body = ctk.CTkFrame(self.root, corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew", padx=20, pady=20)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=0, minsize=330)
        body.grid_rowconfigure(0, weight=1)

        main_panel = ctk.CTkFrame(body)
        main_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        main_panel.grid_columnconfigure(0, weight=1)
        main_panel.grid_rowconfigure(1, weight=1)

        stats = ctk.CTkFrame(main_panel)
        stats.grid(row=0, column=0, sticky="ew", padx=12, pady=12)
        stats.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self._add_stat(stats, 0, "Bot", self.bot_state_var)
        self._add_stat(stats, 1, "Market", self.market_var)
        self._add_stat(stats, 2, "Order", self.order_var)
        self._add_stat(stats, 3, "Balance", self.balance_var)

        log_panel = ctk.CTkFrame(main_panel)
        log_panel.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        log_panel.grid_columnconfigure(0, weight=1)
        log_panel.grid_rowconfigure(1, weight=1)

        log_header = ctk.CTkFrame(log_panel, fg_color="transparent")
        log_header.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        log_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(log_header, text="Activity Log", font=ctk.CTkFont(size=15, weight="bold")).grid(
            row=0, column=0, sticky="w"
        )
        self.clear_log_button = ctk.CTkButton(log_header, text="Clear", width=70, command=self._clear_log)
        self.clear_log_button.grid(row=0, column=1, sticky="e")

        self.output_box = ctk.CTkTextbox(log_panel, wrap="word")
        self.output_box.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.output_box.insert("end", "SignalBot log\n")
        self.output_box.configure(state="disabled")

        footer = ctk.CTkFrame(main_panel)
        footer.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 12))
        footer.grid_columnconfigure(2, weight=1)

        self.start_button = ctk.CTkButton(footer, text="Start Bot", width=120, command=self._start_bot)
        self.start_button.grid(row=0, column=0, padx=12, pady=12)

        self.stop_button = ctk.CTkButton(footer, text="Stop Bot", width=120, command=self._stop_bot, state="disabled")
        self.stop_button.grid(row=0, column=1, padx=(0, 12), pady=12)

        status = ctk.CTkLabel(footer, textvariable=self.status_var, anchor="w")
        status.grid(row=0, column=2, sticky="ew", padx=(0, 12))

        settings = ctk.CTkScrollableFrame(body, label_text="Bot Settings")
        settings.grid(row=0, column=1, sticky="nsew")
        settings.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(settings, text="Telegram Bot Token").grid(row=0, column=0, sticky="w", padx=12, pady=(8, 4))
        self.telegram_token_entry = ctk.CTkEntry(settings, width=280, show="*")
        self.telegram_token_entry.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))

        token_options = ctk.CTkFrame(settings, fg_color="transparent")
        token_options.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        token_options.grid_columnconfigure(1, weight=1)
        self.show_token_check = ctk.CTkCheckBox(
            token_options,
            text="Show",
            variable=self.show_token_var,
            command=self._toggle_token_visibility,
            width=80,
        )
        self.show_token_check.grid(row=0, column=0, sticky="w")
        self.remember_token_check = ctk.CTkCheckBox(
            token_options,
            text="Remember token",
            variable=self.remember_token_var,
        )
        self.remember_token_check.grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(settings, text="Telegram Chat ID").grid(row=3, column=0, sticky="w", padx=12, pady=(0, 4))
        self.chat_id_entry = ctk.CTkEntry(settings, width=280)
        self.chat_id_entry.grid(row=4, column=0, sticky="ew", padx=12, pady=(0, 10))

        self.test_telegram_button = ctk.CTkButton(settings, text="Test Telegram", command=self._test_telegram)
        self.test_telegram_button.grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 14))

        ctk.CTkLabel(settings, text="Symbol").grid(row=6, column=0, sticky="w", padx=12, pady=(0, 4))
        self.symbol_entry = ctk.CTkEntry(settings, width=280)
        self.symbol_entry.insert(0, DEFAULT_SYMBOL)
        self.symbol_entry.grid(row=7, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(settings, text="Timeframe").grid(row=8, column=0, sticky="w", padx=12, pady=(0, 4))
        self.timeframe_var = ctk.StringVar(value=TIMEFRAMES[0])
        self.timeframe_menu = ctk.CTkOptionMenu(settings, values=TIMEFRAMES, variable=self.timeframe_var)
        self.timeframe_menu.grid(row=9, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(settings, text="Account Balance (USDT)").grid(
            row=10, column=0, sticky="w", padx=12, pady=(0, 4)
        )
        self.balance_entry = ctk.CTkEntry(settings, width=280)
        self.balance_entry.insert(0, str(DEFAULT_ACCOUNT_BALANCE))
        self.balance_entry.grid(row=11, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(settings, text="Risk Per Trade (%)").grid(row=12, column=0, sticky="w", padx=12, pady=(0, 4))
        self.risk_entry = ctk.CTkEntry(settings, width=280)
        self.risk_entry.insert(0, str(DEFAULT_RISK_PER_TRADE * 100))
        self.risk_entry.grid(row=13, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(settings, text="Pin Bar Wick/Body Ratio").grid(
            row=14, column=0, sticky="w", padx=12, pady=(0, 4)
        )
        self.pinbar_entry = ctk.CTkEntry(settings, width=280)
        self.pinbar_entry.insert(0, str(DEFAULT_PINBAR_RATIO))
        self.pinbar_entry.grid(row=15, column=0, sticky="ew", padx=12, pady=(0, 10))

        ctk.CTkLabel(settings, text="Scan Interval (seconds)").grid(
            row=16, column=0, sticky="w", padx=12, pady=(0, 4)
        )
        self.interval_entry = ctk.CTkEntry(settings, width=280)
        self.interval_entry.insert(0, "10")
        self.interval_entry.grid(row=17, column=0, sticky="ew", padx=12, pady=(0, 14))

        self.save_settings_button = ctk.CTkButton(settings, text="Save Settings", command=self._save_settings)
        self.save_settings_button.grid(row=18, column=0, sticky="ew", padx=12, pady=(0, 8))

        self.reset_settings_button = ctk.CTkButton(settings, text="Reset Defaults", command=self._reset_defaults)
        self.reset_settings_button.grid(row=19, column=0, sticky="ew", padx=12, pady=(0, 12))

        self.settings_controls = [
            self.telegram_token_entry,
            self.show_token_check,
            self.remember_token_check,
            self.chat_id_entry,
            self.test_telegram_button,
            self.symbol_entry,
            self.timeframe_menu,
            self.balance_entry,
            self.risk_entry,
            self.pinbar_entry,
            self.interval_entry,
            self.save_settings_button,
            self.reset_settings_button,
        ]

    def _add_stat(self, parent, column, label, variable):
        frame = ctk.CTkFrame(parent)
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 8, 0), pady=8)
        ctk.CTkLabel(frame, text=label, font=ctk.CTkFont(size=12, weight="bold")).pack(anchor="w", padx=10, pady=(8, 0))
        ctk.CTkLabel(frame, textvariable=variable, anchor="w").pack(anchor="w", fill="x", padx=10, pady=(0, 8))

    def _start_bot(self):
        settings = self._collect_settings(require_telegram=True)
        if settings is None:
            return

        self.bot_runner = SignalBotRunner(settings, on_log=self._append_log_threadsafe)
        result = self.bot_runner.start()
        self.status_var.set(result)
        self.bot_state_var.set("Running")
        self.market_var.set(f"{settings.symbol} | {settings.timeframe}")
        self.balance_var.set(f"${settings.account_balance:,.2f}")
        logger.info(result)
        self._append_log(result)
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self._set_settings_state("disabled")

    def _stop_bot(self):
        if not self.bot_runner:
            return

        result = self.bot_runner.stop()
        self.status_var.set(result)
        self.bot_state_var.set("Stopping...")
        logger.info(result)
        self._append_log(result)
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self._set_settings_state("normal")

    def _check_update_on_startup(self):
        self._start_update_check(is_manual=False)

    def _check_update(self):
        self._start_update_check(is_manual=True)

    def _start_update_check(self, is_manual):
        if self.update_check_running:
            return

        self.update_check_running = True
        self.update_button.configure(state="disabled")
        if is_manual:
            self.status_var.set("Checking for updates...")
            self._append_log("Checking for updates...")

        thread = threading.Thread(target=self._run_update_check, args=(is_manual,), daemon=True)
        thread.start()

    def _run_update_check(self, is_manual):
        current_version = self.metadata.get("version", "0.0.0")
        latest_json_url = get_latest_json_url(self.metadata)

        if not latest_json_url:
            message = "Update check skipped: latest.json URL is not configured"
            logger.warning(message)
        else:
            result = get_update_status(current_version, latest_json_url)
            message = result.get("message", "Update check finished")

        self.root.after(0, self._finish_update_check, result if latest_json_url else {"status": "missing_config", "message": message}, is_manual)

    def _finish_update_check(self, result, is_manual):
        self.update_check_running = False
        self.update_button.configure(state="normal")
        message = result.get("message", "Update check finished")
        self.status_var.set(message)
        logger.info("Update check: %s", message)

        if is_manual or result.get("status") == "available":
            self._append_log(message)

        if result.get("status") == "available":
            self._prompt_update(result.get("latest", {}))

    def _prompt_update(self, latest_data):
        latest_version = latest_data.get("version", "unknown")
        changelog = self._format_changelog(latest_data.get("changelog", []))
        prompt = (
            f"A new version is available: {latest_version}\n\n"
            f"What's new:\n{changelog}\n\n"
            "Do you want to update now?"
        )

        if messagebox.askyesno("Update Available", prompt, parent=self.root):
            self._download_and_launch_update(latest_data)

    def _download_and_launch_update(self, latest_data):
        download_url = latest_data.get("download_url")
        if not download_url:
            message = "Update skipped: download URL is missing"
            logger.warning(message)
            self.status_var.set(message)
            self._append_log(message)
            return

        self.status_var.set("Downloading update...")
        self._append_log("Downloading update...")
        thread = threading.Thread(target=self._run_update_download, args=(download_url,), daemon=True)
        thread.start()

    def _run_update_download(self, download_url):
        try:
            new_exe_path = download_update(
                download_url,
                ROOT_DIR / "temp",
                self.metadata.get("exe_name", "BV-App.exe"),
            )
            self.root.after(0, self._launch_downloaded_update, new_exe_path)
        except Exception as exc:
            self.root.after(0, self._show_update_download_error, str(exc))

    def _launch_downloaded_update(self, new_exe_path):
        try:
            launch_updater(new_exe_path)
            message = "Update downloaded. Closing app to apply update..."
            self.status_var.set(message)
            self._append_log(message)
            self.root.after(500, self.root.destroy)
        except Exception as exc:
            self._show_update_download_error(str(exc))

    def _show_update_download_error(self, error):
        message = f"Update failed: {error}"
        logger.warning(message)
        self.status_var.set(message)
        self._append_log(message)
        messagebox.showerror("Update Failed", message, parent=self.root)

    def _format_changelog(self, changelog):
        if isinstance(changelog, list):
            items = [str(item).strip() for item in changelog if str(item).strip()]
        elif changelog:
            items = [str(changelog).strip()]
        else:
            items = ["No changelog provided."]

        return "\n".join(f"- {item}" for item in items[:3])

    def _append_log(self, message):
        self.output_box.configure(state="normal")
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.output_box.insert("end", f"[{timestamp}] {message}\n")
        self.output_box.see("end")
        self.output_box.configure(state="disabled")

    def _append_log_threadsafe(self, message):
        logger.info(message)
        self.root.after(0, self._append_log, message)

    def _collect_settings(self, require_telegram=True):
        telegram_token = self.telegram_token_entry.get().strip()
        chat_id = self.chat_id_entry.get().strip()
        symbol = self.symbol_entry.get().strip().upper()
        timeframe = self.timeframe_var.get()

        if require_telegram and (not telegram_token or not chat_id):
            messagebox.showwarning("Missing Telegram Setup", "Enter Telegram Bot Token and Chat ID.", parent=self.root)
            return None

        if timeframe not in TIMEFRAMES:
            messagebox.showwarning("Invalid Timeframe", "Choose a timeframe from the list.", parent=self.root)
            return None

        try:
            account_balance = float(self.balance_entry.get().strip())
            risk_percent = float(self.risk_entry.get().strip())
            pinbar_ratio = float(self.pinbar_entry.get().strip())
            scan_interval = int(float(self.interval_entry.get().strip()))
        except ValueError:
            messagebox.showwarning("Invalid Settings", "Balance, risk, ratio, and interval must be numbers.", parent=self.root)
            return None

        if account_balance <= 0:
            messagebox.showwarning("Invalid Balance", "Account balance must be greater than 0.", parent=self.root)
            return None
        if risk_percent <= 0 or risk_percent > 100:
            messagebox.showwarning("Invalid Risk", "Risk per trade must be between 0 and 100 percent.", parent=self.root)
            return None
        if pinbar_ratio <= 0:
            messagebox.showwarning("Invalid Pin Bar Ratio", "Pin bar ratio must be greater than 0.", parent=self.root)
            return None
        if scan_interval < 5:
            messagebox.showwarning("Invalid Interval", "Scan interval must be at least 5 seconds.", parent=self.root)
            return None

        return BotSettings(
            telegram_token=telegram_token,
            chat_id=chat_id,
            timeframe=timeframe,
            symbol=symbol or DEFAULT_SYMBOL,
            account_balance=account_balance,
            risk_per_trade=risk_percent / 100,
            pinbar_ratio=pinbar_ratio,
            scan_interval_seconds=scan_interval,
        )

    def _load_saved_settings(self):
        if not SETTINGS_FILE.exists():
            return {}
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as file:
                data = json.load(file)
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            logger.warning("Could not load GUI settings: %s", exc)
            return {}

    def _apply_saved_settings(self):
        data = self.saved_settings
        if not data:
            return

        self._replace_entry_text(self.telegram_token_entry, data.get("telegram_token", ""))
        self._replace_entry_text(self.chat_id_entry, data.get("chat_id", ""))
        self._replace_entry_text(self.symbol_entry, data.get("symbol", DEFAULT_SYMBOL))
        if data.get("timeframe") in TIMEFRAMES:
            self.timeframe_var.set(data["timeframe"])
        self._replace_entry_text(self.balance_entry, str(data.get("account_balance", DEFAULT_ACCOUNT_BALANCE)))
        self._replace_entry_text(self.risk_entry, str(data.get("risk_percent", DEFAULT_RISK_PER_TRADE * 100)))
        self._replace_entry_text(self.pinbar_entry, str(data.get("pinbar_ratio", DEFAULT_PINBAR_RATIO)))
        self._replace_entry_text(self.interval_entry, str(data.get("scan_interval_seconds", 10)))
        self.remember_token_var.set(bool(data.get("remember_token", False)))
        self.market_var.set(f"{self.symbol_entry.get().strip().upper() or DEFAULT_SYMBOL} | {self.timeframe_var.get()}")

    def _save_settings(self):
        settings = self._collect_settings(require_telegram=False)
        if settings is None:
            return

        SETTINGS_FILE.parent.mkdir(exist_ok=True)
        data = {
            "chat_id": settings.chat_id,
            "symbol": settings.symbol,
            "timeframe": settings.timeframe,
            "account_balance": settings.account_balance,
            "risk_percent": settings.risk_per_trade * 100,
            "pinbar_ratio": settings.pinbar_ratio,
            "scan_interval_seconds": settings.scan_interval_seconds,
            "remember_token": self.remember_token_var.get(),
            "telegram_token": settings.telegram_token if self.remember_token_var.get() else "",
        }

        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
            self.status_var.set("Settings saved")
            self._append_log("Settings saved")
        except Exception as exc:
            message = f"Could not save settings: {exc}"
            logger.warning(message)
            self.status_var.set(message)
            messagebox.showerror("Save Failed", message, parent=self.root)

    def _reset_defaults(self):
        self._replace_entry_text(self.telegram_token_entry, "")
        self._replace_entry_text(self.chat_id_entry, "")
        self._replace_entry_text(self.symbol_entry, DEFAULT_SYMBOL)
        self.timeframe_var.set(TIMEFRAMES[0])
        self._replace_entry_text(self.balance_entry, str(DEFAULT_ACCOUNT_BALANCE))
        self._replace_entry_text(self.risk_entry, str(DEFAULT_RISK_PER_TRADE * 100))
        self._replace_entry_text(self.pinbar_entry, str(DEFAULT_PINBAR_RATIO))
        self._replace_entry_text(self.interval_entry, "10")
        self.remember_token_var.set(False)
        self.market_var.set(f"{DEFAULT_SYMBOL} | {TIMEFRAMES[0]}")
        self.balance_var.set(f"${DEFAULT_ACCOUNT_BALANCE:,.2f}")
        self.status_var.set("Defaults restored")
        if SETTINGS_FILE.exists():
            try:
                SETTINGS_FILE.unlink()
            except Exception as exc:
                logger.warning("Could not remove saved GUI settings: %s", exc)

    def _replace_entry_text(self, entry, value):
        entry.delete(0, "end")
        entry.insert(0, str(value))

    def _toggle_token_visibility(self):
        self.telegram_token_entry.configure(show="" if self.show_token_var.get() else "*")

    def _change_theme(self, value):
        ctk.set_appearance_mode(value)

    def _test_telegram(self):
        if self.telegram_test_running:
            return

        token = self.telegram_token_entry.get().strip()
        chat_id = self.chat_id_entry.get().strip()
        if not token or not chat_id:
            messagebox.showwarning("Missing Telegram Setup", "Enter Telegram Bot Token and Chat ID.", parent=self.root)
            return

        self.telegram_test_running = True
        self.test_telegram_button.configure(state="disabled")
        self.status_var.set("Testing Telegram...")
        self._append_log("Testing Telegram...")
        thread = threading.Thread(target=self._run_telegram_test, args=(token, chat_id), daemon=True)
        thread.start()

    def _run_telegram_test(self, token, chat_id):
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            payload = {"chat_id": chat_id, "text": "SignalBot Telegram test message."}
            response = requests.post(url, json=payload, timeout=10)
            response.raise_for_status()
            self.root.after(0, self._finish_telegram_test, "Telegram test sent")
        except Exception as exc:
            self.root.after(0, self._finish_telegram_test, f"Telegram test failed: {exc}")

    def _finish_telegram_test(self, message):
        self.telegram_test_running = False
        self.test_telegram_button.configure(state="normal")
        self.status_var.set(message)
        self._append_log(message)

    def _clear_log(self):
        self.output_box.configure(state="normal")
        self.output_box.delete("1.0", "end")
        self.output_box.insert("end", "SignalBot log\n")
        self.output_box.configure(state="disabled")

    def _set_settings_state(self, state):
        for control in self.settings_controls:
            control.configure(state=state)

    def _refresh_runtime_status(self):
        if self.bot_runner and self.bot_runner.is_running:
            order = self.bot_runner.current_order
            status = order.get("status", "NONE")
            self.bot_state_var.set("Running")
            self.balance_var.set(f"${self.bot_runner.account_balance:,.2f}")
            if status == "NONE":
                self.order_var.set("No active order")
            else:
                side = order.get("side", "")
                entry = order.get("entry", 0.0)
                self.order_var.set(f"{status} {side} @ {entry}")
        elif self.bot_runner:
            self.bot_state_var.set("Stopped")
            self.start_button.configure(state="normal")
            self.stop_button.configure(state="disabled")
            self._set_settings_state("normal")

        self.root.after(1000, self._refresh_runtime_status)

    def _on_close(self):
        if self.bot_runner and self.bot_runner.is_running:
            should_close = messagebox.askyesno(
                "Exit SignalBot",
                "The bot is still running. Stop it and close the app?",
                parent=self.root,
            )
            if not should_close:
                return
            self.bot_runner.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
