#!/usr/bin/env python3
"""
Pomodoro Timer — A clean, feature-rich desktop Pomodoro timer.
Zero dependencies beyond Python's standard library (tkinter).

The Pomodoro Technique:
  • 25 minutes of focused work
  • 5 minutes short break
  • After every 4 work sessions, a 15-minute long break
  • Repeat

Keyboard shortcuts:
  Space  — Start / Pause
  R      — Reset current session
  S      — Skip to next phase
  Escape — Quit
"""

import tkinter as tk
from tkinter import ttk
import json
import sys
import datetime
from pathlib import Path

# ── Platform-specific sound ──────────────────────────────────
if sys.platform == "win32":
    try:
        import winsound

        def play_sound():
            """Play a notification sound on Windows."""
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except ImportError:
        def play_sound():
            pass
else:
    def play_sound():
        """Fallback: terminal bell (may not work in all terminals)."""
        print("\a", end="")


# ── Paths & defaults ─────────────────────────────────────────
APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "pomodoro_config.json"
STATS_PATH = APP_DIR / "pomodoro_stats.json"

DEFAULT_CONFIG: dict = {
    "work_minutes": 25,
    "short_break_minutes": 5,
    "long_break_minutes": 15,
    "long_break_interval": 4,
    "always_on_top": True,
    "auto_start_next": False,
}

# Per-mode colour theme
THEMES = {
    "work": {
        "name": "工作中",
        "icon": "\U0001f534",       # 🔴
        "primary": "#E74C3C",
        "primary_light": "#FADBD8",
        "primary_dark": "#C0392B",
        "bg": "#FFF5F5",
    },
    "short_break": {
        "name": "短休息",
        "icon": "\U0001f7e2",       # 🟢
        "primary": "#2E86C1",
        "primary_light": "#D6EAF8",
        "primary_dark": "#1A5276",
        "bg": "#F0F8FF",
    },
    "long_break": {
        "name": "长休息",
        "icon": "\U0001f535",       # 🔵
        "primary": "#8E44AD",
        "primary_light": "#E8DAEF",
        "primary_dark": "#6C3483",
        "bg": "#F9F0FF",
    },
}


# ═══════════════════════════════════════════════════════════════
#  PomodoroTimer  —  main application class
# ═══════════════════════════════════════════════════════════════

class PomodoroTimer:
    """The full Pomodoro timer GUI."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root

        # ── load persisted data ──────────────────────────
        self.config = self._load_json(CONFIG_PATH, DEFAULT_CONFIG)
        self.stats  = self._load_json(STATS_PATH, {"daily": {}, "total": 0})

        # ── timer state ──────────────────────────────────
        self.mode: str = "work"          # work | short_break | long_break
        self.remaining: int = self._mode_seconds("work")
        self.total: int = self.remaining
        self.running: bool = False
        self._after_id: str | None = None
        self._session_active: bool = False   # has timer been started in this mode?
        self._cycle_pomodoros: int = 0       # completed work sessions in this cycle

        # ── build window ────────────────────────────────
        self.root.title("Pomodoro Timer")
        self.root.geometry("400x600")
        self.root.minsize(360, 540)
        self.root.configure(bg="#FAFAFA")
        self.root.attributes("-topmost", self.config["always_on_top"])
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._apply_theme()
        self._update_display()
        self._center_window()

        # ── keyboard bindings ────────────────────────────
        self.root.bind("<space>",    lambda _e: self._toggle())
        self.root.bind("<r>",        lambda _e: self._reset())
        self.root.bind("<s>",        lambda _e: self._skip())
        self.root.bind("<Escape>",   lambda _e: self._on_close())

    # ──────────────────────────────────────────────────────
    #  Persistence helpers
    # ──────────────────────────────────────────────────────

    @staticmethod
    def _load_json(path: Path, default: dict) -> dict:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return {**default, **data}
        except (FileNotFoundError, json.JSONDecodeError):
            return {**default}

    @staticmethod
    def _save_json(path: Path, data: dict) -> None:
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2, ensure_ascii=False)
        except OSError:
            pass   # non-critical

    def _save_all(self) -> None:
        self._save_json(CONFIG_PATH, self.config)
        self._save_json(STATS_PATH, self.stats)

    # ──────────────────────────────────────────────────────
    #  Timer helpers
    # ──────────────────────────────────────────────────────

    def _mode_seconds(self, mode: str) -> int:
        key = {"work": "work_minutes",
               "short_break": "short_break_minutes",
               "long_break": "long_break_minutes"}[mode]
        return self.config[key] * 60

    def _next_mode(self) -> str:
        """Return the mode that should follow the current one."""
        if self.mode == "work":
            if self._cycle_pomodoros % self.config["long_break_interval"] == 0:
                return "long_break"
            return "short_break"
        return "work"

    def _switch_to(self, new_mode: str) -> None:
        """Switch to *new_mode*, resetting the timer for it."""
        self.mode = new_mode
        self.remaining = self._mode_seconds(new_mode)
        self.total = self.remaining
        self.running = False
        self._session_active = False
        self._cancel_tick()
        self._apply_theme()
        self._update_display()
        self._update_button()

        if self.config["auto_start_next"]:
            self.root.after(800, self._start)   # brief pause so user can see the switch

    # ──────────────────────────────────────────────────────
    #  Timer control
    # ──────────────────────────────────────────────────────

    def _toggle(self) -> None:
        """Start / pause the timer."""
        if self.running:
            self._pause()
        else:
            self._start()

    def _start(self) -> None:
        """Begin or resume countdown."""
        if self.remaining <= 0:
            return
        self.running = True
        self._session_active = True
        self._update_button()
        self._tick()

    def _pause(self) -> None:
        """Pause without resetting."""
        self.running = False
        self._cancel_tick()
        self._update_button()

    def _reset(self) -> None:
        """Reset the current mode's timer to its full duration."""
        self._pause()
        self.remaining = self._mode_seconds(self.mode)
        self.total = self.remaining
        self._session_active = False
        self._update_display()

    def _skip(self) -> None:
        """Skip the current phase and move to the next."""
        self._pause()
        self._switch_to(self._next_mode())

    def _cancel_tick(self) -> None:
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None

    def _tick(self) -> None:
        """One-second countdown step."""
        if not self.running:
            return

        if self.remaining > 0:
            self.remaining -= 1
            self._update_display()
            self._after_id = self.root.after(1000, self._tick)
        else:
            self._finished()

    def _finished(self) -> None:
        """Called when the countdown reaches 0."""
        self.running = False
        self._after_id = None
        self._update_display()
        self._update_button()

        # Record a completed Pomodoro
        if self.mode == "work":
            self._cycle_pomodoros += 1
            self.stats["total"] += 1
            today = datetime.date.today().isoformat()
            self.stats["daily"][today] = self.stats["daily"].get(today, 0) + 1
            self._save_all()

        # Notify
        play_sound()
        self.root.bell()
        self._flash_window(3)

        # Popup
        next_name = THEMES[self._next_mode()]["name"]
        msg = f"{THEMES[self.mode]['icon']}  {THEMES[self.mode]['name']} 时间到！\n下一阶段：{next_name}"
        self.root.after(200, lambda: self._show_popup(msg))

        # Switch
        self.root.after(600, lambda: self._switch_to(self._next_mode()))

    # ──────────────────────────────────────────────────────
    #  UI construction
    # ──────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        """Build every widget."""
        self._setup_styles()

        # ---- title ----
        self.lbl_title = ttk.Label(self.root, text="\U0001f345  Pomodoro Timer",
                                   style="Title.TLabel")
        self.lbl_title.pack(pady=(22, 4))

        # ---- mode badge ----
        self.lbl_mode = tk.Label(self.root, text="", font=("Segoe UI", 14, "bold"),
                                 bg="#FAFAFA", fg="#555")
        self.lbl_mode.pack(pady=(0, 6))

        # ---- cycle counter ----
        self.lbl_cycle = ttk.Label(self.root, text="", style="Cycle.TLabel")
        self.lbl_cycle.pack(pady=(0, 8))

        # ---- timer card ----
        card = tk.Frame(self.root, bg="white", highlightbackground="#E0E0E0",
                        highlightthickness=1, bd=0)
        card.pack(pady=6, padx=44, fill="x")
        card.pack_propagate(False)
        card.configure(height=130)

        self.lbl_timer = tk.Label(card, text="25:00",
                                  font=("Segoe UI", 58, "bold"),
                                  bg="white", fg="#2C3E50")
        self.lbl_timer.place(relx=0.5, rely=0.5, anchor="center")

        # ---- progress bar ----
        prog_frame = tk.Frame(self.root, bg="#FAFAFA")
        prog_frame.pack(fill="x", padx=44, pady=(10, 2))

        self.prog_var = tk.DoubleVar(value=0)
        self.prog_bar = ttk.Progressbar(prog_frame, variable=self.prog_var,
                                        mode="determinate")
        self.prog_bar.pack(fill="x")

        self.lbl_progress = tk.Label(prog_frame, text="0%",
                                     font=("Segoe UI", 8), fg="#999999",
                                     bg="#FAFAFA")
        self.lbl_progress.pack(anchor="e", pady=(1, 0))

        # ---- buttons ----
        btn_frame = tk.Frame(self.root, bg="#FAFAFA")
        btn_frame.pack(pady=(12, 6))

        self.btn_start = ttk.Button(btn_frame, text="▶  开始",
                                     command=self._toggle, style="Big.TButton")
        self.btn_start.pack(side="left", padx=5, ipadx=14, ipady=6)

        self.btn_reset = ttk.Button(btn_frame, text="↺  重置",
                                     command=self._reset)
        self.btn_reset.pack(side="left", padx=5, ipadx=8, ipady=6)

        self.btn_skip = ttk.Button(btn_frame, text="⏭  跳过",
                                    command=self._skip)
        self.btn_skip.pack(side="left", padx=5, ipadx=8, ipady=6)

        # ---- stats ----
        self.lbl_stats = ttk.Label(self.root, text="", style="Stats.TLabel")
        self.lbl_stats.pack(pady=(6, 12))

        # ---- separator ----
        ttk.Separator(self.root, orient="horizontal").pack(fill="x", padx=36)

        # ---- settings toggle ----
        self._settings_open = tk.BooleanVar(value=False)
        self.btn_settings_toggle = ttk.Button(
            self.root, text="⚙  设置  ▾",
            command=self._toggle_settings
        )
        self.btn_settings_toggle.pack(pady=(10, 4))

        # ---- settings panel (hidden initially) ----
        self.frm_settings = tk.LabelFrame(
            self.root, text="设置", bg="#FAFAFA",
            fg="#555555", font=("Segoe UI", 10, "bold"),
            padx=8, pady=6
        )
        self._build_settings_panel(self.frm_settings)

        # ---- keybindings hint ----
        self.lbl_hint = ttk.Label(
            self.root,
            text="Space 开始/暂停   |   R 重置   |   S 跳过   |   Esc 退出",
            style="Hint.TLabel"
        )
        self.lbl_hint.pack(side="bottom", pady=(6, 12))

    def _setup_styles(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")

        style.configure("Title.TLabel", font=("Segoe UI", 20, "bold"),
                        background="#FAFAFA", foreground="#2C3E50")
        style.configure("Cycle.TLabel", font=("Segoe UI", 11),
                        background="#FAFAFA", foreground="#888888")
        style.configure("Stats.TLabel", font=("Segoe UI", 11),
                        background="#FAFAFA", foreground="#444444")
        style.configure("Hint.TLabel", font=("Segoe UI", 8),
                        background="#FAFAFA", foreground="#BBBBBB")

        style.configure("Big.TButton", font=("Segoe UI", 13, "bold"))
        style.configure("TButton", font=("Segoe UI", 11))

    def _build_settings_panel(self, parent: tk.LabelFrame) -> None:
        """Populate the settings LabelFrame."""
        sf = parent
        cfg = self.config

        # --- row 0: work ---
        tk.Label(sf, text="工作时间（分钟）:", bg="#FAFAFA",
                 font=("Segoe UI", 10)).grid(row=0, column=0, sticky="w",
                                              padx=(6, 10), pady=(8, 4))
        self.var_work = tk.IntVar(value=cfg["work_minutes"])
        ttk.Spinbox(sf, from_=1, to=120, textvariable=self.var_work, width=7,
                    command=lambda: self._on_cfg_change("work_minutes", self.var_work)
                    ).grid(row=0, column=1, sticky="e", padx=(0, 6), pady=(8, 4))

        # --- row 1: short break ---
        tk.Label(sf, text="短休息（分钟）:", bg="#FAFAFA",
                 font=("Segoe UI", 10)).grid(row=1, column=0, sticky="w",
                                              padx=(6, 10), pady=4)
        self.var_short = tk.IntVar(value=cfg["short_break_minutes"])
        ttk.Spinbox(sf, from_=1, to=60, textvariable=self.var_short, width=7,
                    command=lambda: self._on_cfg_change("short_break_minutes", self.var_short)
                    ).grid(row=1, column=1, sticky="e", padx=(0, 6), pady=4)

        # --- row 2: long break ---
        tk.Label(sf, text="长休息（分钟）:", bg="#FAFAFA",
                 font=("Segoe UI", 10)).grid(row=2, column=0, sticky="w",
                                              padx=(6, 10), pady=4)
        self.var_long = tk.IntVar(value=cfg["long_break_minutes"])
        ttk.Spinbox(sf, from_=1, to=120, textvariable=self.var_long, width=7,
                    command=lambda: self._on_cfg_change("long_break_minutes", self.var_long)
                    ).grid(row=2, column=1, sticky="e", padx=(0, 6), pady=4)

        # --- row 3: interval ---
        tk.Label(sf, text="长休息间隔（番茄数）:", bg="#FAFAFA",
                 font=("Segoe UI", 10)).grid(row=3, column=0, sticky="w",
                                              padx=(6, 10), pady=4)
        self.var_interval = tk.IntVar(value=cfg["long_break_interval"])
        ttk.Spinbox(sf, from_=1, to=10, textvariable=self.var_interval, width=7,
                    command=lambda: self._on_cfg_change("long_break_interval", self.var_interval)
                    ).grid(row=3, column=1, sticky="e", padx=(0, 6), pady=4)

        # --- row 4: always on top ---
        self.var_top = tk.BooleanVar(value=cfg["always_on_top"])
        ttk.Checkbutton(sf, text="窗口始终置顶", variable=self.var_top,
                        command=self._toggle_always_on_top
                        ).grid(row=4, column=0, columnspan=2, sticky="w",
                               padx=(6, 0), pady=(10, 2))

        # --- row 5: auto-start ---
        self.var_auto = tk.BooleanVar(value=cfg["auto_start_next"])
        ttk.Checkbutton(sf, text="自动开始下一阶段", variable=self.var_auto,
                        command=lambda: self._on_cfg_change("auto_start_next", self.var_auto)
                        ).grid(row=5, column=0, columnspan=2, sticky="w",
                               padx=(6, 0), pady=2)

        # --- row 6: hint ---
        tk.Label(sf, text="修改后自动保存，未开始时生效",
                 bg="#FAFAFA", fg="#AAAAAA", font=("Segoe UI", 8)
                 ).grid(row=6, column=0, columnspan=2, pady=(8, 6))

        sf.columnconfigure(1, weight=1)

    # ──────────────────────────────────────────────────────
    #  Display updates
    # ──────────────────────────────────────────────────────

    def _update_display(self) -> None:
        """Refresh timer label, progress bar, and stats."""
        mins, secs = divmod(self.remaining, 60)
        self.lbl_timer.configure(text=f"{mins:02d}:{secs:02d}")

        # Colour the timer red when < 60 s and running (work only)
        if self.mode == "work" and self.running and self.remaining <= 60:
            self.lbl_timer.configure(fg="#E74C3C")
        else:
            self.lbl_timer.configure(fg="#2C3E50")

        # Progress
        elapsed = self.total - self.remaining
        pct = (elapsed / self.total * 100) if self.total > 0 else 0
        self.prog_var.set(pct)
        self.lbl_progress.configure(text=f"{pct:.0f}%")

        # Stats
        today = datetime.date.today().isoformat()
        today_n = self.stats["daily"].get(today, 0)
        total_n = self.stats.get("total", 0)
        self.lbl_stats.configure(
            text=f"\U0001f345  本轮已完成 {self._cycle_pomodoros} 个"
                 f"    |    今日 {today_n}    |    总计 {total_n}"
        )

        # Cycle info
        interval = self.config["long_break_interval"]
        pos = self._cycle_pomodoros % interval
        if pos == 0:
            pos = interval
        self.lbl_cycle.configure(
            text=f"第 {pos} / {interval} 个番茄钟"
        )

    def _apply_theme(self) -> None:
        """Apply the colour theme for the current mode."""
        t = THEMES[self.mode]
        self.lbl_mode.configure(
            text=f"{t['icon']}  {t['name']}",
            fg=t["primary"]
        )
        # Update the window background tint
        # (We keep #FAFAFA as main bg; only the timer card hints at the theme.)
        # Update progress bar trough colour via style
        style = ttk.Style()
        style.configure("TProgressbar",
                        troughcolor="#E8E8E8",
                        background=t["primary"])

    def _update_button(self) -> None:
        if self.running:
            self.btn_start.configure(text="⏸  暂停")
        else:
            self.btn_start.configure(text="▶  开始")

    # ──────────────────────────────────────────────────────
    #  Settings handlers
    # ──────────────────────────────────────────────────────

    def _on_cfg_change(self, key: str, var: tk.Variable) -> None:
        """Persist a config change and, if idle, update the display."""
        self.config[key] = var.get()
        self._save_all()

        # If timer hasn't been started in this mode, reset display to new duration
        if not self._session_active and not self.running:
            self.remaining = self._mode_seconds(self.mode)
            self.total = self.remaining
            self._update_display()

    def _toggle_always_on_top(self) -> None:
        val = self.var_top.get()
        self.root.attributes("-topmost", val)
        self.config["always_on_top"] = val
        self._save_all()

    def _toggle_settings(self) -> None:
        if self._settings_open.get():
            self.frm_settings.pack_forget()
            self.btn_settings_toggle.configure(text="⚙  设置  ▾")
            self._settings_open.set(False)
        else:
            self.frm_settings.pack(fill="x", padx=36, pady=(0, 8),
                                   after=self.btn_settings_toggle)
            self.btn_settings_toggle.configure(text="⚙  设置  ▴")
            self._settings_open.set(True)

    # ──────────────────────────────────────────────────────
    #  Notifications
    # ──────────────────────────────────────────────────────

    def _show_popup(self, msg: str) -> None:
        popup = tk.Toplevel(self.root)
        popup.title("时间到！")
        popup.geometry("320x130")
        popup.resizable(False, False)
        popup.configure(bg="#FAFAFA")
        popup.attributes("-topmost", True)
        popup.transient(self.root)

        # Position centred on main window
        popup.update_idletasks()
        px = self.root.winfo_x() + (self.root.winfo_width() - 320) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - 130) // 2
        popup.geometry(f"+{px}+{py}")

        tk.Label(popup, text=msg, font=("Segoe UI", 13),
                 bg="#FAFAFA", justify="center", fg="#2C3E50"
                 ).pack(expand=True, pady=(20, 5))

        ttk.Button(popup, text="确定", command=popup.destroy).pack(pady=(0, 15))
        popup.bind("<Escape>", lambda _e: popup.destroy())
        popup.after(12_000, popup.destroy)  # auto-close

    def _flash_window(self, count: int) -> None:
        """Briefly toggle always-on-top to draw attention."""
        if count <= 0:
            return
        original = self.root.attributes("-topmost")
        self.root.attributes("-topmost", True)

        def _off(c: int) -> None:
            self.root.attributes("-topmost", original)
            if c > 1:
                self.root.after(180, lambda: self._flash_window(c - 1))

        self.root.after(180, lambda: _off(count))

    # ──────────────────────────────────────────────────────
    #  Window helpers
    # ──────────────────────────────────────────────────────

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"+{x}+{y}")

    def _on_close(self) -> None:
        self._pause()
        self._save_all()
        self.root.destroy()


# ═══════════════════════════════════════════════════════════════
#  Entry point
# ═══════════════════════════════════════════════════════════════

def main() -> None:
    root = tk.Tk()
    app = PomodoroTimer(root)
    root.mainloop()


if __name__ == "__main__":
    main()
