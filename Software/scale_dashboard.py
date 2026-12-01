import serial
import serial.tools.list_ports
import threading
import queue
import collections
import time
import csv
import os
import sys
import ctypes
import re
from datetime import datetime
import numpy as np
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.widgets import SpanSelector

# --- CONSTANTS ---
BAUD = 115200
MAX_DATAPOINTS = 10000
LOG_DIR = os.path.join(os.path.expanduser("~"), "Documents", "N0aim_Scale_Logs")
os.makedirs(LOG_DIR, exist_ok=True)

WEIGHT_UNITS = ["Grams (g)", "Kilograms (kg)", "Pounds (lb)", "Ounces (oz)"]
FORCE_UNITS = ["Newtons (N)", "Kg-force (kgf)", "Pound-force (lbf)"]

ACCURACY_MAP = {
    "Grams (g)":      ["100 g", "50 g", "20 g", "10 g", "5 g", "2 g", "1 g"],
    "Kilograms (kg)": ["0.2 kg", "0.1 kg", "0.02 kg", "0.01 kg", "0.005 kg", "0.002 kg", "0.001 kg"],
    "Pounds (lb)":    ["0.2 lb", "0.1 lb", "0.02 lb", "0.01 lb", "0.005 lb"],
    "Ounces (oz)":    ["2.0 oz", "1.0 oz", "0.5 oz", "0.2 oz", "0.1 oz"],
}

DISPLAY_STEP_OPTIONS = ["Raw (0.0001)", "0.001", "0.01", "0.1", "0.5", "1", "2", "5"]

# --- THEME COLORS ---
BG_DARK = "#121212"
BG_PANEL = "#1e1e1e"
BG_CARD = "#262626"
FG_TEXT = "#e8e8e8"
FG_DIM = "#888888"
ACCENT_W = "#03dac6"
ACCENT_F = "#bb86fc"
ACCENT_OK = "#00e676"
ACCENT_WARN = "#ffb74d"
ACCENT_ERR = "#ff5252"


class ScaleDashboardApp:
    def __init__(self, root):
        self.root = root
        self.root.title("N0aim Precision Scale Lab — Instrumentation & Analyzer")
        # Set custom icon for both title bar and Windows taskbar
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("n0aim.precisionscalelab.1.0")
        except Exception:
            pass
        base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        icon_path = os.path.join(base_dir, "N0aim_scale.ico")
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except Exception:
                pass
        self.root.geometry("1380x860")
        self.root.configure(bg=BG_DARK)

        # Serial & Threading State
        self.ser = None
        self.serial_lock = threading.Lock()
        self.rx_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.is_streaming = False
        self.plot_paused = False
        self.closing = False

        # Live Telemetry Buffers (Full Unrounded Precision)
        self.time_data = collections.deque(maxlen=MAX_DATAPOINTS)
        self.adc_data = collections.deque(maxlen=MAX_DATAPOINTS)
        self.weight_data = collections.deque(maxlen=MAX_DATAPOINTS)
        self.force_data = collections.deque(maxlen=MAX_DATAPOINTS)
        self.event_markers = []  # list of (t_rel, label)

        self.stream_start_time = None
        self.sweep_start_time = None
        self.last_mode = "Continuous Scrolling"

        # Statistics
        self.stat_peak_w = None
        self.stat_min_w = None
        self.stat_peak_f = None
        self.stat_impulse = 0.0
        self.prev_sample_t = None
        self.prev_sample_f = None
        self.recent_adc = collections.deque(maxlen=30)
        self.recent_w = collections.deque(maxlen=30)
        self.last_raw_adc = 0

        # Units & Hardware State
        self.current_w_unit = "kg"
        self.current_f_unit = "N"
        self.last_streamed_w_unit = None
        self.last_streamed_f_unit = None
        self.cal_factor = 106.6200
        self.bat_volts = "--"
        self.bat_pct = "--"
        self.power_mode = "Unknown"

        # CSV Recorder State
        self.is_recording = False
        self.csv_file = None
        self.csv_writer = None
        self.rec_start_time = None
        self.rec_sample_count = 0
        self.pending_marker = ""
        self.current_log_path = None

        # Offline Analyzer State
        self.ana_t = np.array([])
        self.ana_adc = np.array([])
        self.ana_w = np.array([])
        self.ana_f = np.array([])
        self.ana_markers = []
        self.ana_meta = {}
        self.ana_w_unit = "kg"
        self.ana_f_unit = "N"

        self._configure_styles()
        self._build_ui()
        self.refresh_ports()

        # Start Periodic UI Loops (Tracked for Clean Shutdown)
        self.after_rx_id = self.root.after(40, self._process_rx_queue)
        self.after_plot_id = self.root.after(70, self._update_live_plot)
        self.after_port_id = self.root.after(1000, self._check_port_alive)

        # Keyboard shortcut: Spacebar drops event marker while streaming/recording
        self.root.bind("<space>", self._on_spacebar_marker)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ============================================================
    # STYLES & MAIN LAYOUT
    # ============================================================
    def _configure_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=BG_DARK, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_PANEL, foreground=FG_DIM,
                        padding=[16, 8], font=("Segoe UI", 10, "bold"))
        style.map("TNotebook.Tab",
                  background=[("selected", BG_CARD)],
                  foreground=[("selected", ACCENT_W)])

        style.configure(
            "TCombobox",
            fieldbackground=BG_CARD,
            background="#333333",
            foreground="white",
            arrowcolor="white",
            bordercolor="#444444",
            lightcolor="#333333",
            darkcolor="#333333",
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_CARD), ("disabled", BG_PANEL)],
            foreground=[("readonly", "white"), ("disabled", FG_DIM)],
            selectbackground=[("readonly", BG_CARD)],
            selectforeground=[("readonly", "white")],
            background=[("active", "#444444"), ("pressed", "#555555")],
        )

        # Dark-mode styling for the dropdown popup list
        self.root.option_add("*TCombobox*Listbox.background", BG_CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", "white")
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_W)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#121212")

    def _build_ui(self):
        # --- TOP CONNECTION & POWER BAR ---
        top_bar = tk.Frame(self.root, bg=BG_PANEL, height=48)
        top_bar.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(8, 4))

        tk.Label(top_bar, text="PORT:", fg=FG_DIM, bg=BG_PANEL, font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=(10, 4))
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(top_bar, textvariable=self.port_var, width=16, state="readonly")
        self.port_combo.pack(side=tk.LEFT, padx=4, pady=8)

        tk.Button(top_bar, text="↻", command=self.refresh_ports, bg="#333333", fg="white",
                  bd=0, width=3, font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=2)
        self.btn_connect = tk.Button(top_bar, text="CONNECT", command=self.toggle_connect,
                                     bg=ACCENT_OK, fg="#121212", bd=0, padx=12, pady=4,
                                     font=("Segoe UI", 9, "bold"))
        self.btn_connect.pack(side=tk.LEFT, padx=6)

        self.conn_status_lbl = tk.Label(top_bar, text="DISCONNECTED", fg=ACCENT_ERR, bg=BG_PANEL,
                                        font=("Segoe UI", 10, "bold"))
        self.conn_status_lbl.pack(side=tk.LEFT, padx=10)

        # Right side of top bar: Battery / Power + Terminal Toggle
        self.btn_term_toggle = tk.Button(top_bar, text="⌨ Terminal", command=self.toggle_terminal,
                                         bg="#333333", fg="white", bd=0, padx=10, pady=4,
                                         font=("Segoe UI", 9, "bold"))
        self.btn_term_toggle.pack(side=tk.RIGHT, padx=10)

        tk.Button(top_bar, text="⚡ Refresh Status", command=self.request_status,
                  bg="#333333", fg=FG_TEXT, bd=0, padx=8, pady=4,
                  font=("Segoe UI", 9)).pack(side=tk.RIGHT, padx=4)

        self.power_lbl = tk.Label(top_bar, text="PWR: -- | BAT: -- V (--%)", fg=ACCENT_WARN,
                                  bg=BG_PANEL, font=("Consolas", 10, "bold"))
        self.power_lbl.pack(side=tk.RIGHT, padx=10)

        # --- NOTEBOOK TABS ---
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=8, pady=4)

        self.tab_live = tk.Frame(self.notebook, bg=BG_DARK)
        self.tab_analyze = tk.Frame(self.notebook, bg=BG_DARK)
        self.notebook.add(self.tab_live, text="  📡 Live Telemetry & Control  ")
        self.notebook.add(self.tab_analyze, text="  📊 CSV Replay & Graph Analyzer  ")

        self._build_live_tab()
        self._build_analyzer_tab()

        # --- COLLAPSIBLE RAW SERIAL TERMINAL (HIDDEN BY DEFAULT) ---
        self.term_visible = False
        self.term_frame = tk.Frame(self.root, bg=BG_PANEL, height=160)
        self.term_text = tk.Text(self.term_frame, height=7, bg="#0d0d0d", fg="#00ff88",
                                 font=("Consolas", 9), insertbackground="white", bd=0)
        self.term_text.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=(6, 2))
        term_in = tk.Frame(self.term_frame, bg=BG_PANEL)
        term_in.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(2, 6))
        self.term_entry = tk.Entry(term_in, bg=BG_CARD, fg="white", insertbackground="white",
                                   font=("Consolas", 10), bd=0)
        self.term_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        self.term_entry.bind("<Return>", lambda e: self.send_manual_serial())
        tk.Button(term_in, text="SEND", command=self.send_manual_serial, bg=ACCENT_W, fg="#121212",
                  bd=0, padx=12, font=("Segoe UI", 9, "bold")).pack(side=tk.RIGHT)

    # ============================================================
    # TAB 1: LIVE TELEMETRY & CONTROL
    # ============================================================
    def _build_live_tab(self):
        # Scrollable Left Control Panel
        left_container = tk.Frame(self.tab_live, bg=BG_PANEL, width=355)
        left_container.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8), pady=4)
        left_container.pack_propagate(False)

        ctrl_canvas = tk.Canvas(left_container, bg=BG_PANEL, highlightthickness=0)
        ctrl_scroll = ttk.Scrollbar(left_container, orient="vertical", command=ctrl_canvas.yview)
        self.left_panel = tk.Frame(ctrl_canvas, bg=BG_PANEL)

        self.left_panel.bind("<Configure>", lambda e: ctrl_canvas.configure(scrollregion=ctrl_canvas.bbox("all")))
        ctrl_canvas.create_window((0, 0), window=self.left_panel, anchor="nw", width=338)
        ctrl_canvas.configure(yscrollcommand=ctrl_scroll.set)
        ctrl_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        ctrl_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Mousewheel scrolling on left sidebar
        ctrl_canvas.bind_all(
            "<MouseWheel>",
            lambda e: ctrl_canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
            if e.widget.winfo_containing(e.x_root, e.y_root) and
            str(e.widget.winfo_containing(e.x_root, e.y_root)).startswith(str(left_container)) else None
        )

        p = self.left_panel

        # 1. STREAM & TARE CONTROLS
        self._section_header(p, "STREAM & SENSOR CONTROL")
        row1 = tk.Frame(p, bg=BG_PANEL)
        row1.pack(fill=tk.X, padx=10, pady=3)
        tk.Button(row1, text="▶ START LAB", command=self.send_start, bg=ACCENT_W, fg="#121212",
                  font=("Segoe UI", 9, "bold"), bd=0, pady=6).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        tk.Button(row1, text="⏹ STOP", command=self.send_stop, bg=ACCENT_ERR, fg="white",
                  font=("Segoe UI", 9, "bold"), bd=0, pady=6).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(3, 0))

        row2 = tk.Frame(p, bg=BG_PANEL)
        row2.pack(fill=tk.X, padx=10, pady=3)
        tk.Button(row2, text="⏏ ZERO / TARE", command=self.send_tare, bg="#333333", fg="white",
                  font=("Segoe UI", 9, "bold"), bd=0, pady=6).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 3))
        self.btn_pause = tk.Button(row2, text="⏸ PAUSE PLOT", command=self.toggle_pause, bg="#333333", fg="white",
                                   font=("Segoe UI", 9, "bold"), bd=0, pady=6)
        self.btn_pause.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(3, 0))

        # 2. DATA LOGGER & EVENT MARKERS
        self._section_header(p, "CSV DATA LOGGER")
        f_note = tk.Frame(p, bg=BG_PANEL)
        f_note.pack(fill=tk.X, padx=10, pady=2)
        tk.Label(f_note, text="Test Name:", fg=FG_TEXT, bg=BG_PANEL, width=10, anchor="w", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.test_name_var = tk.StringVar(value="load_test")
        tk.Entry(f_note, textvariable=self.test_name_var, bg=BG_CARD, fg="white", insertbackground="white", bd=0).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

        self.btn_record = tk.Button(p, text="⏺ START CSV RECORDING", command=self.toggle_recording,
                                    bg="#b71c1c", fg="white", font=("Segoe UI", 9, "bold"), bd=0, pady=6)
        self.btn_record.pack(fill=tk.X, padx=10, pady=(4, 2))

        self.rec_status_lbl = tk.Label(p, text="Idle (0 samples)", fg=FG_DIM, bg=BG_PANEL, font=("Consolas", 8))
        self.rec_status_lbl.pack(anchor="w", padx=12)

        f_mark = tk.Frame(p, bg=BG_PANEL)
        f_mark.pack(fill=tk.X, padx=10, pady=(4, 2))
        self.marker_var = tk.StringVar(value="Event")
        tk.Entry(f_mark, textvariable=self.marker_var, bg=BG_CARD, fg="white", insertbackground="white",
                 bd=0, width=14).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3, padx=(0, 4))
        tk.Button(f_mark, text="🚩 DROP FLAG [Space]", command=self.drop_event_marker,
                  bg="#444444", fg=ACCENT_WARN, font=("Segoe UI", 8, "bold"), bd=0, padx=8, pady=4).pack(side=tk.RIGHT)

        # 3. PRECISION ADC & CALIBRATION FINE-TUNER
        self._section_header(p, "ADC CALIBRATION FINE-TUNER")
        f_cal = tk.Frame(p, bg=BG_PANEL)
        f_cal.pack(fill=tk.X, padx=10, pady=2)
        tk.Label(f_cal, text="Cal Factor:", fg=FG_TEXT, bg=BG_PANEL, width=10, anchor="w", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.cal_var = tk.StringVar(value=f"{self.cal_factor:.4f}")
        tk.Entry(f_cal, textvariable=self.cal_var, bg=BG_CARD, fg=ACCENT_W, insertbackground="white",
                 font=("Consolas", 10, "bold"), bd=0, width=12).pack(side=tk.LEFT, ipady=3, padx=4)
        tk.Button(f_cal, text="SAVE", command=self.apply_cal_factor, bg=ACCENT_OK, fg="#121212",
                  font=("Segoe UI", 8, "bold"), bd=0, padx=10, pady=4).pack(side=tk.RIGHT)

        # Micro-step nudge buttons
        nudge_row1 = tk.Frame(p, bg=BG_PANEL)
        nudge_row1.pack(fill=tk.X, padx=10, pady=2)
        for delta in (-1.0, -0.1, -0.01, -0.001):
            tk.Button(nudge_row1, text=f"{delta:g}", command=lambda d=delta: self.nudge_cal(d),
                      bg="#2d2d2d", fg="#ff8a80", font=("Consolas", 8, "bold"), bd=0, pady=3).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        nudge_row2 = tk.Frame(p, bg=BG_PANEL)
        nudge_row2.pack(fill=tk.X, padx=10, pady=2)
        for delta in (0.001, 0.01, 0.1, 1.0):
            tk.Button(nudge_row2, text=f"+{delta:g}", command=lambda d=delta: self.nudge_cal(d),
                      bg="#2d2d2d", fg="#b9f6ca", font=("Consolas", 8, "bold"), bd=0, pady=3).pack(side=tk.LEFT, expand=True, fill=tk.X, padx=1)

        tk.Button(p, text="⚖ OPEN 2-STEP CALIBRATION WIZARD", command=self.open_cal_wizard,
                  bg="#37474f", fg="white", font=("Segoe UI", 9, "bold"), bd=0, pady=5).pack(fill=tk.X, padx=10, pady=(4, 2))

        # 4. FIRMWARE SETTINGS (INCLUDING SLEEP TIMER)
        self._section_header(p, "FIRMWARE SETTINGS")
        self.w_var = tk.StringVar(value="Kilograms (kg)")
        self.f_var = tk.StringVar(value="Newtons (N)")
        self.acc_var = tk.StringVar(value="0.001 kg")
        self.sleep_var = tk.StringVar(value="120")

        self._labeled_combo(p, "Weight Unit:", self.w_var, WEIGHT_UNITS, self._on_weight_unit_changed)
        self._labeled_combo(p, "Force Unit:", self.f_var, FORCE_UNITS)
        self.acc_combo = self._labeled_combo(p, "LCD Step:", self.acc_var, ACCURACY_MAP["Kilograms (kg)"])
        self._labeled_combo(p, "Sleep (s):", self.sleep_var,
                            ["0 (OFF)", "30", "60", "120", "300", "600"], readonly=False)

        tk.Button(p, text="⟳ APPLY SETTINGS TO SCALE", command=self.apply_settings,
                  bg=ACCENT_F, fg="#121212", font=("Segoe UI", 9, "bold"), bd=0, pady=5).pack(fill=tk.X, padx=10, pady=(4, 2))

        # 5. GRAPH DISPLAY & FILTER SETTINGS
        self._section_header(p, "GRAPH & FILTER SETTINGS")
        self.mode_var = tk.StringVar(value="Continuous Scrolling")
        self._labeled_combo(p, "Plot Mode:", self.mode_var, ["Continuous Scrolling", "Oscilloscope Sweep"])

        self.time_var = tk.StringVar(value="10.0")
        self._labeled_combo(p, "Time (s):", self.time_var, ["2.0", "5.0", "10.0", "30.0", "60.0"], readonly=False)

        # Separate Y-Min / Y-Max for Weight
        self.w_ymin_var = tk.StringVar(value="Auto")
        self.w_ymax_var = tk.StringVar(value="Auto")
        self._build_ylim_row(p, "Weight Y:", self.w_ymin_var, self.w_ymax_var)

        # Separate Y-Min / Y-Max for Force
        self.f_ymin_var = tk.StringVar(value="Auto")
        self.f_ymax_var = tk.StringVar(value="Auto")
        self._build_ylim_row(p, "Force Y:", self.f_ymin_var, self.f_ymax_var)

        # Live Display & Graph Precision Step
        self.prec_var = tk.StringVar(value="0.1")
        self._labeled_combo(p, "Display Step:", self.prec_var, DISPLAY_STEP_OPTIONS,
                            callback=self._on_precision_changed)

        # Dual-Trace Smoothing Overlay
        f_flt = tk.Frame(p, bg=BG_PANEL)
        f_flt.pack(fill=tk.X, padx=10, pady=(4, 8))
        self.smooth_var = tk.BooleanVar(value=True)
        tk.Checkbutton(f_flt, text="Smooth Overlay (N):", variable=self.smooth_var,
                       bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_CARD, activebackground=BG_PANEL,
                       activeforeground="white", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.smooth_win_var = tk.StringVar(value="5")
        tk.Entry(f_flt, textvariable=self.smooth_win_var, bg=BG_CARD, fg="white",
                 insertbackground="white", bd=0, width=5).pack(side=tk.LEFT, padx=4, ipady=2)

        # --- RIGHT SIDE: DIGITAL READOUTS + STATS + LIVE GRAPH ---
        right_panel = tk.Frame(self.tab_live, bg=BG_DARK)
        right_panel.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, pady=4)

        # Live Digital Readout & Statistics Bar
        stats_bar = tk.Frame(right_panel, bg=BG_PANEL, height=82)
        stats_bar.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

        # Weight Card
        w_card = tk.Frame(stats_bar, bg=BG_CARD, padx=12, pady=6)
        w_card.pack(side=tk.LEFT, fill=tk.Y, padx=(6, 4), pady=6)
        tk.Label(w_card, text="LIVE WEIGHT", fg=FG_DIM, bg=BG_CARD, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.live_w_lbl = tk.Label(w_card, text="0.0 kg", fg=ACCENT_W, bg=BG_CARD, font=("Consolas", 18, "bold"))
        self.live_w_lbl.pack(anchor="w")

        # Force Card
        f_card = tk.Frame(stats_bar, bg=BG_CARD, padx=12, pady=6)
        f_card.pack(side=tk.LEFT, fill=tk.Y, padx=4, pady=6)
        tk.Label(f_card, text="LIVE FORCE", fg=FG_DIM, bg=BG_CARD, font=("Segoe UI", 8, "bold")).pack(anchor="w")
        self.live_f_lbl = tk.Label(f_card, text="0.00 N", fg=ACCENT_F, bg=BG_CARD, font=("Consolas", 18, "bold"))
        self.live_f_lbl.pack(anchor="w")

        # Stats & ADC Inspector Card
        s_card = tk.Frame(stats_bar, bg=BG_CARD, padx=10, pady=4)
        s_card.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=4, pady=6)
        self.stats_line1 = tk.Label(s_card, text="Peak W: -- | Min W: -- | Peak F: -- | Impulse: 0.000 N·s",
                                    fg=FG_TEXT, bg=BG_CARD, font=("Consolas", 9), anchor="w")
        self.stats_line1.pack(fill=tk.X, pady=(2, 2))
        self.stats_line2 = tk.Label(s_card, text="Raw ADC: -- | ADC Noise σ: -- cnts | P2P: -- cnts | W Noise σ: --",
                                    fg=ACCENT_WARN, bg=BG_CARD, font=("Consolas", 9), anchor="w")
        self.stats_line2.pack(fill=tk.X, pady=(2, 2))

        tk.Button(stats_bar, text="↺ Reset\nStats", command=self.reset_stats, bg="#333333", fg="white",
                  font=("Segoe UI", 8, "bold"), bd=0, padx=10).pack(side=tk.RIGHT, fill=tk.Y, padx=6, pady=6)

        # Matplotlib Figure (Fast set_data architecture)
        plt.style.use("dark_background")
        self.fig, (self.ax1, self.ax2) = plt.subplots(2, 1, figsize=(8, 6), sharex=True)
        self.fig.patch.set_facecolor(BG_DARK)

        for ax in (self.ax1, self.ax2):
            ax.set_facecolor("#1a1a1a")
            ax.grid(True, color="#303030", linestyle="--", linewidth=0.7)
            ax.tick_params(colors="white", labelsize=9)

        self.line_w_raw, = self.ax1.plot([], [], color=ACCENT_W, alpha=0.35, linewidth=1.0, label="Raw")
        self.line_w_smt, = self.ax1.plot([], [], color=ACCENT_W, alpha=1.0, linewidth=2.0, label="Smoothed")
        self.line_f_raw, = self.ax2.plot([], [], color=ACCENT_F, alpha=0.35, linewidth=1.0, label="Raw")
        self.line_f_smt, = self.ax2.plot([], [], color=ACCENT_F, alpha=1.0, linewidth=2.0, label="Smoothed")

        self.ax1.set_ylabel("Weight (kg)", color=ACCENT_W, fontweight="bold")
        self.ax2.set_ylabel("Force (N)", color=ACCENT_F, fontweight="bold")
        self.ax2.set_xlabel("Time (s)", color=FG_DIM)
        self.fig.tight_layout()

        self.marker_artists = []

        self.canvas = FigureCanvasTkAgg(self.fig, master=right_panel)
        self.canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Toolbar + Live Crosshair Coordinate Readout
        tb_frame = tk.Frame(right_panel, bg=BG_PANEL)
        tb_frame.pack(side=tk.BOTTOM, fill=tk.X)
        self.toolbar = NavigationToolbar2Tk(self.canvas, tb_frame, pack_toolbar=False)
        self.toolbar.update()
        self.toolbar.pack(side=tk.LEFT, padx=4)

        self.hover_lbl = tk.Label(tb_frame, text="Hover graph for coordinates", fg=FG_DIM,
                                  bg=BG_PANEL, font=("Consolas", 9))
        self.hover_lbl.pack(side=tk.RIGHT, padx=10)

        self.canvas.mpl_connect("motion_notify_event", self._on_live_hover)

    # ============================================================
    # TAB 2: CSV REPLAY & GRAPH ANALYZER
    # ============================================================
    def _build_analyzer_tab(self):
        top = tk.Frame(self.tab_analyze, bg=BG_PANEL)
        top.pack(side=tk.TOP, fill=tk.X, pady=(4, 6))

        tk.Button(top, text="📂 OPEN CSV FILE", command=self.load_csv_file, bg=ACCENT_W, fg="#121212",
                  font=("Segoe UI", 9, "bold"), bd=0, padx=12, pady=6).pack(side=tk.LEFT, padx=8, pady=6)
        tk.Button(top, text="💾 EXPORT PNG (300 DPI)", command=lambda: self.export_analyzer_plot("png"),
                  bg=ACCENT_F, fg="#121212", font=("Segoe UI", 9, "bold"), bd=0, padx=10, pady=6).pack(side=tk.LEFT, padx=4, pady=6)
        tk.Button(top, text="📄 EXPORT PDF", command=lambda: self.export_analyzer_plot("pdf"),
                  bg="#37474f", fg="white", font=("Segoe UI", 9, "bold"), bd=0, padx=10, pady=6).pack(side=tk.LEFT, padx=4, pady=6)

        self.export_light_var = tk.BooleanVar(value=True)
        tk.Checkbutton(top, text="White Report Background on Export", variable=self.export_light_var,
                       bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_CARD, activebackground=BG_PANEL,
                       activeforeground="white", font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=12)

        self.ana_meta_lbl = tk.Label(top, text="No CSV loaded. Drag across the Weight graph to analyze a time window.",
                                     fg=FG_DIM, bg=BG_PANEL, font=("Consolas", 9))
        self.ana_meta_lbl.pack(side=tk.RIGHT, padx=10)

        # Window Statistics Banner
        self.ana_stats_lbl = tk.Label(self.tab_analyze,
                                      text="Window Stats: Load a CSV and drag-select a region on the top plot.",
                                      fg=ACCENT_WARN, bg=BG_CARD, font=("Consolas", 10, "bold"), pady=6)
        self.ana_stats_lbl.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))

        self.ana_fig, (self.ana_ax1, self.ana_ax2) = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
        self.ana_fig.patch.set_facecolor(BG_DARK)
        for ax in (self.ana_ax1, self.ana_ax2):
            ax.set_facecolor("#1a1a1a")
            ax.grid(True, color="#303030", linestyle="--", linewidth=0.7)

        self.ana_canvas = FigureCanvasTkAgg(self.ana_fig, master=self.tab_analyze)
        self.ana_canvas.get_tk_widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        ana_tb = NavigationToolbar2Tk(self.ana_canvas, self.tab_analyze)
        ana_tb.update()

        self.span_selector = SpanSelector(
            self.ana_ax1, self._on_ana_span_select, "horizontal",
            useblit=True, props=dict(alpha=0.25, facecolor=ACCENT_WARN),
            interactive=True
        )

    # ============================================================
    # UI HELPER WIDGETS
    # ============================================================
    def _section_header(self, parent, title):
        tk.Label(parent, text=title, fg=FG_DIM, bg=BG_PANEL,
                 font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=10, pady=(10, 2))

    def _labeled_combo(self, parent, label, var, values, callback=None, readonly=True):
        f = tk.Frame(parent, bg=BG_PANEL)
        f.pack(fill=tk.X, padx=10, pady=2)
        tk.Label(f, text=label, fg=FG_TEXT, bg=BG_PANEL, width=11, anchor="w", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        cb = ttk.Combobox(f, textvariable=var, values=values,
                          state="readonly" if readonly else "normal", width=18)
        cb.pack(side=tk.LEFT, fill=tk.X, expand=True)
        if callback:
            cb.bind("<<ComboboxSelected>>", callback)
        return cb

    def _build_ylim_row(self, parent, label, min_var, max_var):
        f = tk.Frame(parent, bg=BG_PANEL)
        f.pack(fill=tk.X, padx=10, pady=2)
        tk.Label(f, text=label, fg=FG_TEXT, bg=BG_PANEL, width=9, anchor="w", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        tk.Entry(f, textvariable=min_var, bg=BG_CARD, fg="white", insertbackground="white", bd=0, width=6).pack(side=tk.LEFT, padx=2, ipady=2)
        tk.Label(f, text="to", fg=FG_DIM, bg=BG_PANEL, font=("Segoe UI", 8)).pack(side=tk.LEFT)
        tk.Entry(f, textvariable=max_var, bg=BG_CARD, fg="white", insertbackground="white", bd=0, width=6).pack(side=tk.LEFT, padx=2, ipady=2)
        tk.Button(f, text="0→Max", command=lambda: (min_var.set("0"), max_var.set("Auto")),
                  bg="#333333", fg=ACCENT_W, bd=0, font=("Segoe UI", 7, "bold"), padx=4).pack(side=tk.LEFT, padx=2)
        tk.Button(f, text="Auto", command=lambda: (min_var.set("Auto"), max_var.set("Auto")),
                  bg="#333333", fg="white", bd=0, font=("Segoe UI", 7, "bold"), padx=4).pack(side=tk.LEFT)

    def _on_weight_unit_changed(self, event=None):
        opts = ACCURACY_MAP.get(self.w_var.get(), [])
        self.acc_combo["values"] = opts
        if opts:
            self.acc_var.set(opts[-1])

    def _on_precision_changed(self, event=None):
        if self.weight_data and self.force_data:
            self._refresh_readout_cards(self.weight_data[-1], self.force_data[-1], self.last_raw_adc)

    # ============================================================
    # SERIAL CONNECTION, SLEEP/DISCONNECT WATCHDOG & READER
    # ============================================================
    def refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.port_combo["values"] = ports
        if ports:
            if self.port_var.get() not in ports:
                self.port_var.set(ports[0])
        else:
            self.port_var.set("")

    def toggle_connect(self):
        if self.ser and self.ser.is_open:
            self.disconnect_serial()
        else:
            self.connect_serial()

    def connect_serial(self):
        port = self.port_var.get()
        if not port:
            messagebox.showwarning("No Port", "Select a COM port first.")
            return
        try:
            self.ser = serial.Serial()
            self.ser.port = port
            self.ser.baudrate = BAUD
            self.ser.dtr = False
            self.ser.rts = False
            self.ser.timeout = 0.1
            self.ser.write_timeout = 0.5  # Prevent GUI freeze on stale/sleeping USB handle
            self.ser.open()

            self.stop_event.clear()
            threading.Thread(target=self._serial_reader_loop, daemon=True).start()

            self.conn_status_lbl.config(text=f"CONNECTED ({port})", fg=ACCENT_OK)
            self.btn_connect.config(text="DISCONNECT", bg=ACCENT_ERR, fg="white")

            # Sync initial settings, sleep timer & battery status
            threading.Thread(target=self._initial_sync, daemon=True).start()
        except Exception as e:
            self.conn_status_lbl.config(text="CONN ERROR", fg=ACCENT_ERR)
            messagebox.showerror("Serial Error", f"Cannot open {port}:\n{e}")

    def _initial_sync(self):
        time.sleep(0.35)
        self._write_serial("X\n")
        time.sleep(0.15)
        self._write_serial("M\n")
        time.sleep(0.20)
        self._write_serial("S\n")

    def disconnect_serial(self, unexpected=False, reason=None):
        self.stop_event.set()
        self.is_streaming = False
        if self.is_recording:
            self.toggle_recording()
        with self.serial_lock:
            if self.ser and self.ser.is_open:
                try:
                    if not unexpected and reason != "sleep":
                        self.ser.write(b"X\n")
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None
        if not self.closing:
            if reason == "sleep":
                self.conn_status_lbl.config(text="SCALE SLEEPING (PORT RELEASED)", fg=ACCENT_WARN)
            elif unexpected:
                self.conn_status_lbl.config(text="USB LOST / DISCONNECTED", fg=ACCENT_ERR)
            else:
                self.conn_status_lbl.config(text="DISCONNECTED", fg=ACCENT_ERR)
            self.btn_connect.config(text="CONNECT", bg=ACCENT_OK, fg="#121212")
            self.power_lbl.config(text="PWR: -- | BAT: -- V (--%)", fg=FG_DIM)

    def _check_port_alive(self):
        if self.closing:
            return
        if self.ser and self.ser.is_open:
            active_ports = [p.device for p in serial.tools.list_ports.comports()]
            if self.ser.port not in active_ports:
                self._append_terminal(f"[WARN] {self.ser.port} removed — device disconnected.")
                self.disconnect_serial(unexpected=True)
                self.refresh_ports()
        if not self.closing:
            self.after_port_id = self.root.after(1000, self._check_port_alive)

    def _write_serial(self, text):
        with self.serial_lock:
            if self.ser and self.ser.is_open:
                try:
                    self.ser.write(text.encode("utf-8"))
                    self.rx_queue.put(("TX", text.strip()))
                except Exception as e:
                    if not self.stop_event.is_set():
                        self.rx_queue.put(("DISCONNECTED", f"Write failed (stale port): {e}"))

    def _serial_reader_loop(self):
        buf = ""
        while not self.stop_event.is_set():
            try:
                if not self.ser or not self.ser.is_open:
                    break
                chunk = self.ser.read(self.ser.in_waiting or 1).decode("utf-8", errors="ignore")
                if chunk:
                    buf += chunk
                    while "\n" in buf:
                        line, buf = buf.split("\n", 1)
                        line = line.strip()
                        if line:
                            self.rx_queue.put(("LINE", line))
            except Exception as e:
                if not self.stop_event.is_set():
                    self.rx_queue.put(("DISCONNECTED", f"Serial disconnected: {e}"))
                break

    def _process_rx_queue(self):
        if self.closing:
            return
        processed = 0
        while processed < 120:
            try:
                kind, payload = self.rx_queue.get_nowait()
            except queue.Empty:
                break
            processed += 1

            if kind == "TX":
                self._append_terminal(f">>> {payload}")
            elif kind == "ERR":
                self._append_terminal(f"[ERR] {payload}")
            elif kind == "DISCONNECTED":
                self._append_terminal(f"[WARN] {payload}")
                self.disconnect_serial(unexpected=True)
                self.refresh_ports()
            elif kind == "LINE":
                self._parse_serial_line(payload)

        if not self.closing:
            self.after_rx_id = self.root.after(40, self._process_rx_queue)

    def _parse_serial_line(self, line):
        # 0. CLEAN LIGHT-SLEEP NOTIFICATION FROM ESP32-C3
        if line == "SYS_SLEEP":
            self._append_terminal("[INFO] Scale entered Light Sleep — releasing COM port cleanly.")
            self.disconnect_serial(unexpected=True, reason="sleep")
            return

        # 1. LAB PRECISION STREAM: LAB,<ms>,<raw_adc>,<weight>,<wUnit>,<force>,<fUnit>
        if line.startswith("LAB,"):
            parts = line.split(",")
            if len(parts) >= 7:
                try:
                    t_ms = int(parts[1])
                    raw_adc = int(parts[2])
                    w_val = float(parts[3])
                    w_unit = parts[4].strip()
                    f_val = float(parts[5])
                    f_unit = parts[6].strip()
                    self._ingest_sample(t_ms, raw_adc, w_val, w_unit, f_val, f_unit)
                    return
                except ValueError:
                    pass

        # 2. LEGACY TELEMETRY FALLBACK: <ms> mS, <weight> <wUnit>, <force> <fUnit>
        if "mS," in line:
            try:
                parts = line.split(",")
                t_ms = int(parts[0].replace("mS", "").strip())
                w_p = parts[1].strip().split()
                f_p = parts[2].strip().split()
                self._ingest_sample(t_ms, 0, float(w_p[0]), w_p[1] if len(w_p) > 1 else "kg",
                                    float(f_p[0]), f_p[1] if len(f_p) > 1 else "N")
                return
            except (ValueError, IndexError):
                pass

        # Log non-stream lines to terminal
        self._append_terminal(line)

        # 3. PARSE MENU & STATUS RESPONSES
        if "[2] WEIGHT UNITS" in line:
            for u in WEIGHT_UNITS:
                if u.split()[0] in line:
                    self.w_var.set(u)
                    self._on_weight_unit_changed()
        elif "[3] FORCE UNITS" in line:
            for u in FORCE_UNITS:
                if u.split()[0] in line:
                    self.f_var.set(u)
        elif "[4] ACCURACY / STEP" in line:
            m = re.search(r"Current:\s*([^)]+)\)", line)
            if m:
                self.acc_var.set(m.group(1).strip())
        elif "[9] SLEEP TIMER" in line:
            if "OFF" in line:
                self.sleep_var.set("0 (OFF)")
            else:
                m = re.search(r"Current:\s*(\d+)\s*s", line)
                if m:
                    self.sleep_var.set(m.group(1))
        elif "Auto-Sleep:" in line or "Auto-Sleep Saved:" in line:
            if "OFF" in line:
                self.sleep_var.set("0 (OFF)")
            else:
                m = re.search(r"(\d+)\s*s", line)
                if m:
                    self.sleep_var.set(m.group(1))
        elif "Cal Factor:" in line or "New Factor:" in line or "Cal Factor Saved:" in line:
            m = re.search(r"([-+]?\d+\.\d+)", line)
            if m:
                self.cal_factor = float(m.group(1))
                self.cal_var.set(f"{self.cal_factor:.4f}")
        elif "Power Mode:" in line:
            self.power_mode = line.split("Power Mode:")[1].strip()
            self._update_power_label()
        elif "Battery Voltage:" in line:
            m = re.search(r"([\d.]+)\s*V\s*\((\d+)%\)", line)
            if m:
                self.bat_volts, self.bat_pct = m.group(1), m.group(2)
                self._update_power_label()

    def _update_power_label(self):
        if "Direct" in self.power_mode:
            self.power_lbl.config(text="PWR: USB DIRECT", fg=ACCENT_W)
        else:
            self.power_lbl.config(text=f"PWR: {self.power_mode} | BAT: {self.bat_volts}V ({self.bat_pct}%)",
                                  fg=ACCENT_OK if "Full" in self.power_mode else ACCENT_WARN)

    def _refresh_readout_cards(self, w_val, f_val, raw_adc):
        w_step, w_dec, f_step, f_dec = self._get_display_precision()
        disp_w = self._quantize_val(w_val, w_step)
        disp_f = self._quantize_val(f_val, f_step)

        self.live_w_lbl.config(text=f"{disp_w:8.{w_dec}f} {self.current_w_unit}")
        self.live_f_lbl.config(text=f"{disp_f:8.{f_dec}f} {self.current_f_unit}")

        if self.stat_peak_w is not None:
            disp_pk_w = self._quantize_val(self.stat_peak_w, w_step)
            disp_mn_w = self._quantize_val(self.stat_min_w, w_step)
            disp_pk_f = self._quantize_val(self.stat_peak_f, f_step)
            self.stats_line1.config(
                text=f"Peak W: {disp_pk_w:.{w_dec}f} | Min W: {disp_mn_w:.{w_dec}f} | "
                     f"Peak F: {disp_pk_f:.{f_dec}f} | Impulse: {self.stat_impulse:.3f} {self.current_f_unit}·s"
            )

        if len(self.recent_adc) >= 3:
            arr_a = np.array(self.recent_adc)
            arr_w = np.array(self.recent_w)
            self.stats_line2.config(
                text=f"Raw ADC: {raw_adc} | ADC σ: {np.std(arr_a):.1f} cnts | "
                     f"P2P: {int(np.ptp(arr_a))} cnts | W σ: {np.std(arr_w):.{max(2, w_dec)}f} {self.current_w_unit}"
            )

    def _ingest_sample(self, t_ms, raw_adc, w_val, w_unit, f_val, f_unit):
        self.is_streaming = True
        self.current_w_unit = w_unit
        self.current_f_unit = f_unit
        self.last_raw_adc = raw_adc

        # Sync dropdowns only when unit actually changes
        if w_unit != self.last_streamed_w_unit:
            self.last_streamed_w_unit = w_unit
            u_map = {"grams": "Grams (g)", "g": "Grams (g)", "kg": "Kilograms (kg)",
                     "lb": "Pounds (lb)", "oz": "Ounces (oz)"}
            if w_unit in u_map:
                self.w_var.set(u_map[w_unit])
                self._on_weight_unit_changed()

        if f_unit != self.last_streamed_f_unit:
            self.last_streamed_f_unit = f_unit
            f_map = {"N": "Newtons (N)", "kgf": "Kg-force (kgf)", "lbf": "Pound-force (lbf)"}
            if f_unit in f_map:
                self.f_var.set(f_map[f_unit])

        t_sec = t_ms / 1000.0
        if self.stream_start_time is None:
            self.stream_start_time = t_sec
            self.sweep_start_time = t_sec

        try:
            t_win = float(self.time_var.get())
        except ValueError:
            t_win = 10.0

        mode = self.mode_var.get()
        if mode != self.last_mode:
            self._clear_buffers()
            self.stream_start_time = t_sec
            self.sweep_start_time = t_sec
            self.last_mode = mode

        if mode == "Oscilloscope Sweep":
            t_rel = t_sec - self.sweep_start_time
            if t_rel > t_win or t_rel < 0:
                self.sweep_start_time = t_sec
                t_rel = 0.0
                self._clear_buffers()
        else:
            t_rel = t_sec - self.stream_start_time

        self.time_data.append(t_rel)
        self.adc_data.append(raw_adc)
        self.weight_data.append(w_val)
        self.force_data.append(f_val)

        # Update Live Stats & Impulse
        self.recent_adc.append(raw_adc)
        self.recent_w.append(w_val)
        self.stat_peak_w = w_val if self.stat_peak_w is None else max(self.stat_peak_w, w_val)
        self.stat_min_w = w_val if self.stat_min_w is None else min(self.stat_min_w, w_val)
        self.stat_peak_f = f_val if self.stat_peak_f is None else max(self.stat_peak_f, f_val)

        if self.prev_sample_t is not None and t_sec > self.prev_sample_t:
            dt = t_sec - self.prev_sample_t
            if dt < 2.0:
                self.stat_impulse += 0.5 * (self.prev_sample_f + f_val) * dt
        self.prev_sample_t = t_sec
        self.prev_sample_f = f_val

        # Update Readout Cards
        self._refresh_readout_cards(w_val, f_val, raw_adc)

        # CSV Recording (Always logs full 4-decimal precision for analysis)
        if self.is_recording and self.csv_writer:
            if self.rec_start_time is None:
                self.rec_start_time = t_sec
            rec_elapsed = t_sec - self.rec_start_time
            marker = self.pending_marker
            self.pending_marker = ""
            self.csv_writer.writerow([f"{rec_elapsed:.4f}", raw_adc, f"{w_val:.4f}", f"{f_val:.4f}", marker])
            self.rec_sample_count += 1
            if self.rec_sample_count % 5 == 0:
                self.csv_file.flush()
                self.rec_status_lbl.config(text=f"REC: {self.rec_sample_count} samples ({rec_elapsed:.1f}s)", fg=ACCENT_ERR)

    # ============================================================
    # HARDWARE COMMANDS & CALIBRATION WIZARD (NON-BLOCKING)
    # ============================================================
    def _clear_buffers(self):
        self.time_data.clear()
        self.adc_data.clear()
        self.weight_data.clear()
        self.force_data.clear()
        self.event_markers.clear()

    def reset_stats(self):
        self.stat_peak_w = None
        self.stat_min_w = None
        self.stat_peak_f = None
        self.stat_impulse = 0.0
        self.prev_sample_t = None
        self.prev_sample_f = None
        self.recent_adc.clear()
        self.recent_w.clear()
        self.stats_line1.config(text="Peak W: -- | Min W: -- | Peak F: -- | Impulse: 0.000 N·s")

    def send_start(self):
        if not self.ser or not self.ser.is_open:
            return
        self._clear_buffers()
        self.stream_start_time = None
        self.sweep_start_time = None
        self.plot_paused = False
        self.btn_pause.config(text="⏸ PAUSE PLOT")
        self.is_streaming = True
        threading.Thread(target=self._write_serial, args=("LAB\n",), daemon=True).start()

    def send_stop(self):
        self.is_streaming = False
        threading.Thread(target=self._write_serial, args=("X\n",), daemon=True).start()

    def toggle_pause(self):
        self.plot_paused = not self.plot_paused
        self.btn_pause.config(text="▶ RESUME PLOT" if self.plot_paused else "⏸ PAUSE PLOT")

    def send_tare(self):
        threading.Thread(target=self._tare_runner, daemon=True).start()

    def _tare_runner(self):
        was_str = self.is_streaming
        if was_str:
            self._write_serial("X\n")
            time.sleep(0.25)
        self._write_serial("1\n")
        time.sleep(1.5)
        if was_str:
            self._clear_buffers()
            self.stream_start_time = None
            self.sweep_start_time = None
            self._write_serial("LAB\n")

    def request_status(self):
        threading.Thread(target=self._status_runner, daemon=True).start()

    def _status_runner(self):
        was_str = self.is_streaming
        if was_str:
            self._write_serial("X\n")
            time.sleep(0.2)
        self._write_serial("S\n")
        time.sleep(0.35)
        if was_str:
            self._write_serial("LAB\n")

    def nudge_cal(self, delta):
        try:
            val = float(self.cal_var.get()) + delta
            self.cal_var.set(f"{val:.4f}")
            self.apply_cal_factor()
        except ValueError:
            pass

    def apply_cal_factor(self):
        try:
            val = float(self.cal_var.get())
        except ValueError:
            messagebox.showerror("Invalid Value", "Enter a valid decimal calibration factor.")
            return
        threading.Thread(target=self._set_cal_runner, args=(val,), daemon=True).start()

    def _set_cal_runner(self, val):
        was_str = self.is_streaming
        if was_str:
            self._write_serial("X\n")
            time.sleep(0.2)
        self._write_serial(f"SET_CAL {val:.4f}\n")
        time.sleep(0.25)
        if was_str:
            self._write_serial("LAB\n")

    def apply_settings(self):
        w_idx = WEIGHT_UNITS.index(self.w_var.get()) + 1 if self.w_var.get() in WEIGHT_UNITS else 2
        f_idx = FORCE_UNITS.index(self.f_var.get()) + 1 if self.f_var.get() in FORCE_UNITS else 1
        acc_list = ACCURACY_MAP.get(self.w_var.get(), [])
        a_idx = acc_list.index(self.acc_var.get()) + 1 if self.acc_var.get() in acc_list else len(acc_list)

        sleep_str = self.sleep_var.get().strip().upper()
        if sleep_str.startswith("0") or "OFF" in sleep_str:
            sleep_sec = 0
        else:
            try:
                sleep_sec = max(10, min(3600, int(re.sub(r"[^\d]", "", sleep_str))))
            except ValueError:
                sleep_sec = 120

        threading.Thread(
            target=self._settings_runner,
            args=(w_idx, f_idx, a_idx, sleep_sec),
            daemon=True
        ).start()

    def _settings_runner(self, w_idx, f_idx, a_idx, sleep_sec):
        was_str = self.is_streaming
        if was_str:
            self._write_serial("X\n")
            time.sleep(0.25)
        for menu_cmd, choice in (("2\n", f"{w_idx}\n"), ("3\n", f"{f_idx}\n"), ("4\n", f"{a_idx}\n")):
            self._write_serial(menu_cmd)
            time.sleep(0.15)
            self._write_serial(choice)
            time.sleep(0.15)
        self._write_serial(f"SET_SLEEP {sleep_sec}\n")
        time.sleep(0.15)
        if was_str:
            self._clear_buffers()
            self.stream_start_time = None
            self.sweep_start_time = None
            self._write_serial("LAB\n")

    def open_cal_wizard(self):
        if not self.ser or not self.ser.is_open:
            messagebox.showwarning("Disconnected", "Connect to the scale first.")
            return
        wiz = tk.Toplevel(self.root)
        wiz.title("2-Step Precision Calibration Wizard")
        wiz.geometry("400x260")
        wiz.configure(bg=BG_PANEL)
        wiz.grab_set()

        tk.Label(wiz, text="Step 1: Remove all weight from the pan.", fg=FG_TEXT, bg=BG_PANEL,
                 font=("Segoe UI", 10, "bold")).pack(pady=(16, 6))
        tk.Button(wiz, text="1. CAPTURE ZERO REFERENCE", bg=ACCENT_W, fg="#121212",
                  font=("Segoe UI", 9, "bold"), bd=0, padx=14, pady=6,
                  command=lambda: threading.Thread(target=self._wiz_zero, daemon=True).start()).pack(pady=4)

        tk.Label(wiz, text="Step 2: Place known weight (e.g. 500.00 g) and enter exact mass:",
                 fg=FG_TEXT, bg=BG_PANEL, font=("Segoe UI", 9)).pack(pady=(16, 4))
        mass_var = tk.StringVar(value="500.00")
        tk.Entry(wiz, textvariable=mass_var, bg=BG_CARD, fg=ACCENT_W, insertbackground="white",
                 font=("Consolas", 12, "bold"), justify="center", bd=0, width=14).pack(ipady=4, pady=4)

        def do_span():
            try:
                g = float(mass_var.get())
                if g <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Invalid Mass", "Enter a positive weight in grams.", parent=wiz)
                return
            threading.Thread(target=self._wiz_span, args=(g,), daemon=True).start()
            wiz.destroy()

        tk.Button(wiz, text="2. CAPTURE SPAN & SAVE TO FLASH", bg=ACCENT_OK, fg="#121212",
                  font=("Segoe UI", 9, "bold"), bd=0, padx=14, pady=6, command=do_span).pack(pady=8)

    def _wiz_zero(self):
        if self.is_streaming:
            self._write_serial("X\n")
            self.is_streaming = False
            time.sleep(0.25)
        self._write_serial("6\n")

    def _wiz_span(self, grams):
        self._write_serial(f"CAL {grams:.2f}\n")
        time.sleep(2.2)
        self._write_serial("S\n")

    # ============================================================
    # CSV DATA RECORDER & EVENT MARKERS
    # ============================================================
    def toggle_recording(self):
        if not self.is_recording:
            safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", self.test_name_var.get().strip() or "load_test")
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self.current_log_path = os.path.join(LOG_DIR, f"{ts}_{safe_name}.csv")
            try:
                self.csv_file = open(self.current_log_path, "w", newline="", encoding="utf-8")
                self.csv_writer = csv.writer(self.csv_file)
                self.csv_writer.writerow([f"# Date: {datetime.now().isoformat()}"])
                self.csv_writer.writerow([f"# TestName: {safe_name}"])
                self.csv_writer.writerow([f"# CalFactor: {self.cal_factor:.4f}"])
                self.csv_writer.writerow([f"# WeightUnit: {self.current_w_unit}"])
                self.csv_writer.writerow([f"# ForceUnit: {self.current_f_unit}"])
                self.csv_writer.writerow([f"# Battery: {self.bat_volts}V ({self.bat_pct}%)"])
                self.csv_writer.writerow(["Elapsed_s", "Raw_ADC", f"Weight_{self.current_w_unit}",
                                          f"Force_{self.current_f_unit}", "Event_Marker"])
                self.rec_start_time = None
                self.rec_sample_count = 0
                self.is_recording = True
                self.btn_record.config(text="⏹ STOP RECORDING", bg=ACCENT_ERR)
                self.rec_status_lbl.config(text="REC: Waiting for stream...", fg=ACCENT_ERR)
                if not self.is_streaming and self.ser and self.ser.is_open:
                    self.send_start()
            except Exception as e:
                messagebox.showerror("File Error", str(e))
        else:
            self.is_recording = False
            if self.csv_file:
                self.csv_file.flush()
                self.csv_file.close()
                self.csv_file = None
                self.csv_writer = None
            if not self.closing:
                self.btn_record.config(text="⏺ START CSV RECORDING", bg="#b71c1c")
                self.rec_status_lbl.config(text=f"Saved: {os.path.basename(self.current_log_path)}", fg=ACCENT_OK)

    def _on_spacebar_marker(self, event):
        if isinstance(self.root.focus_get(), tk.Entry):
            return
        if self.notebook.index(self.notebook.select()) == 0 and self.is_streaming:
            self.drop_event_marker()

    def drop_event_marker(self):
        if not self.time_data:
            return
        label = self.marker_var.get().strip() or "Event"
        self.event_markers.append((self.time_data[-1], label))
        self.pending_marker = label

    # ============================================================
    # PRECISION QUANTIZATION & FAST LIVE PLOTTING
    # ============================================================
    def _get_display_precision(self):
        sel = self.prec_var.get()
        mapping = {
            "Raw (0.0001)": (0.0, 4),
            "0.001":        (0.001, 3),
            "0.01":         (0.01, 2),
            "0.1":          (0.1, 1),
            "0.5":          (0.5, 1),
            "1":            (1.0, 0),
            "2":            (2.0, 0),
            "5":            (5.0, 0),
        }
        w_step, w_dec = mapping.get(sel, (0.0, 4))
        if w_step <= 0.0:
            return 0.0, 4, 0.0, 4

        # Scale Force step proportionally so Force stays readable across Weight units
        wu = self.current_w_unit.lower()
        fu = self.current_f_unit.lower()
        if wu in ("g", "grams"):
            scale = 0.01 if fu == "n" else 0.001
            f_dec = min(4, w_dec + (2 if fu == "n" else 3))
        elif wu == "kg" and fu == "n":
            scale = 10.0
            f_dec = max(0, w_dec - 1)
        elif wu == "oz":
            scale = 0.1
            f_dec = min(4, w_dec + 1)
        else:
            scale = 1.0
            f_dec = w_dec

        return w_step, w_dec, w_step * scale, f_dec

    def _quantize_val(self, val, step):
        if step <= 0.0:
            return val
        q = round(val / step) * step
        return 0.0 if abs(q) < (step * 0.5) else q

    def _quantize_arr(self, arr, step):
        if step <= 0.0 or len(arr) == 0:
            return arr
        q = np.round(arr / step) * step
        q[np.abs(q) < (step * 0.5)] = 0.0
        return q

    def _moving_avg(self, arr, win):
        if win <= 1 or len(arr) < win:
            return arr
        kernel = np.ones(win) / win
        return np.convolve(arr, kernel, mode="same")

    def _apply_ylim(self, ax, data, ymin_str, ymax_str, min_span=0.05):
        lo_s = ymin_str.strip().lower()
        hi_s = ymax_str.strip().lower()
        if len(data) == 0:
            return
        d_min, d_max = float(np.min(data)), float(np.max(data))
        span = max(d_max - d_min, min_span)

        try:
            lo = (d_min - 0.12 * span) if lo_s == "auto" else float(lo_s)
        except ValueError:
            lo = d_min - 0.12 * span
        try:
            hi = (d_max + 0.12 * span) if hi_s == "auto" else float(hi_s)
        except ValueError:
            hi = d_max + 0.12 * span

        if hi <= lo:
            hi = lo + 0.1
        ax.set_ylim(lo, hi)

    def _update_live_plot(self):
        if self.closing:
            return
        if not self.plot_paused and self.time_data:
            t_arr = np.array(self.time_data)
            w_arr = np.array(self.weight_data)
            f_arr = np.array(self.force_data)

            w_step, _, f_step, _ = self._get_display_precision()
            q_w = self._quantize_arr(w_arr, w_step)
            q_f = self._quantize_arr(f_arr, f_step)

            try:
                t_win = max(0.5, float(self.time_var.get()))
            except ValueError:
                t_win = 10.0

            if self.mode_var.get() == "Oscilloscope Sweep":
                x_lo, x_hi = 0.0, t_win
            else:
                cur_t = t_arr[-1]
                x_lo, x_hi = max(0.0, cur_t - t_win), max(t_win, cur_t)

            self.ax1.set_xlim(x_lo, x_hi)
            self.ax2.set_xlim(x_lo, x_hi)

            # Slice visible points for accurate auto-scaling
            mask = (t_arr >= x_lo) & (t_arr <= x_hi)
            vis_w = q_w[mask] if np.any(mask) else q_w
            vis_f = q_f[mask] if np.any(mask) else q_f

            if self.smooth_var.get():
                try:
                    win = max(1, int(self.smooth_win_var.get()))
                except ValueError:
                    win = 5
                self.line_w_raw.set_data(t_arr, q_w)
                self.line_w_smt.set_data(t_arr, self._quantize_arr(self._moving_avg(w_arr, win), w_step))
                self.line_f_raw.set_data(t_arr, q_f)
                self.line_f_smt.set_data(t_arr, self._quantize_arr(self._moving_avg(f_arr, win), f_step))
            else:
                self.line_w_raw.set_data([], [])
                self.line_w_smt.set_data(t_arr, q_w)
                self.line_f_raw.set_data([], [])
                self.line_f_smt.set_data(t_arr, q_f)

            self._apply_ylim(self.ax1, vis_w, self.w_ymin_var.get(), self.w_ymax_var.get(),
                             min_span=max(0.05, w_step * 4.0))
            self._apply_ylim(self.ax2, vis_f, self.f_ymin_var.get(), self.f_ymax_var.get(),
                             min_span=max(0.02, f_step * 4.0))

            self.ax1.set_ylabel(f"Weight ({self.current_w_unit})", color=ACCENT_W, fontweight="bold")
            self.ax2.set_ylabel(f"Force ({self.current_f_unit})", color=ACCENT_F, fontweight="bold")

            # Refresh Event Marker lines
            for art in self.marker_artists:
                art.remove()
            self.marker_artists.clear()
            for mt, mlabel in self.event_markers:
                if x_lo <= mt <= x_hi:
                    self.marker_artists.append(self.ax1.axvline(mt, color=ACCENT_WARN, linestyle=":", alpha=0.8))
                    self.marker_artists.append(self.ax2.axvline(mt, color=ACCENT_WARN, linestyle=":", alpha=0.8))
                    y_top = self.ax1.get_ylim()[1]
                    self.marker_artists.append(
                        self.ax1.text(mt, y_top, f" {mlabel}", color=ACCENT_WARN, fontsize=8, va="top")
                    )

            self.canvas.draw_idle()

        if not self.closing:
            self.after_plot_id = self.root.after(70, self._update_live_plot)

    def _on_live_hover(self, event):
        if event.inaxes in (self.ax1, self.ax2) and event.xdata is not None and event.ydata is not None:
            _, w_dec, _, f_dec = self._get_display_precision()
            if event.inaxes == self.ax1:
                self.hover_lbl.config(text=f"t = {event.xdata:.3f} s  |  y = {event.ydata:.{w_dec}f} {self.current_w_unit}")
            else:
                self.hover_lbl.config(text=f"t = {event.xdata:.3f} s  |  y = {event.ydata:.{f_dec}f} {self.current_f_unit}")

    # ============================================================
    # OFFLINE CSV REPLAY & GRAPH EXPORTER
    # ============================================================
    def load_csv_file(self):
        path = filedialog.askopenfilename(initialdir=LOG_DIR, filetypes=[("CSV Files", "*.csv")])
        if not path:
            return
        t_list, adc_list, w_list, f_list, markers = [], [], [], [], []
        meta = {}
        try:
            with open(path, "r", encoding="utf-8") as fp:
                reader = csv.reader(fp)
                for row in reader:
                    if not row:
                        continue
                    if row[0].startswith("#"):
                        if ":" in row[0]:
                            k, v = row[0][1:].split(":", 1)
                            meta[k.strip()] = v.strip()
                        continue
                    if row[0] == "Elapsed_s":
                        continue
                    t_v = float(row[0])
                    t_list.append(t_v)
                    adc_list.append(int(row[1]))
                    w_list.append(float(row[2]))
                    f_list.append(float(row[3]))
                    if len(row) > 4 and row[4].strip():
                        markers.append((t_v, row[4].strip()))
        except Exception as e:
            messagebox.showerror("CSV Read Error", str(e))
            return

        if not t_list:
            messagebox.showwarning("Empty File", "No telemetry rows found in this CSV.")
            return

        self.ana_t = np.array(t_list)
        self.ana_adc = np.array(adc_list)
        self.ana_w = np.array(w_list)
        self.ana_f = np.array(f_list)
        self.ana_markers = markers
        self.ana_meta = meta
        self.ana_w_unit = meta.get("WeightUnit", "kg")
        self.ana_f_unit = meta.get("ForceUnit", "N")

        self.ana_meta_lbl.config(
            text=f"{os.path.basename(path)} | Cal: {meta.get('CalFactor', '--')} | "
                 f"Samples: {len(self.ana_t)} | Bat: {meta.get('Battery', '--')}"
        )
        self._render_analyzer_plot(self.ana_ax1, self.ana_ax2, dark=True)
        self.ana_canvas.draw()
        self._on_ana_span_select(self.ana_t[0], self.ana_t[-1])

    def _render_analyzer_plot(self, ax1, ax2, dark=True):
        ax1.clear()
        ax2.clear()
        bg = "#1a1a1a" if dark else "white"
        fg = "white" if dark else "black"
        grid_c = "#303030" if dark else "#cccccc"
        w_col = ACCENT_W if dark else "#00796b"
        f_col = ACCENT_F if dark else "#512da8"

        for ax in (ax1, ax2):
            ax.set_facecolor(bg)
            ax.grid(True, color=grid_c, linestyle="--", linewidth=0.7)
            ax.tick_params(colors=fg)
            for spine in ax.spines.values():
                spine.set_color(fg)

        ax1.plot(self.ana_t, self.ana_w, color=w_col, linewidth=1.6)
        ax2.plot(self.ana_t, self.ana_f, color=f_col, linewidth=1.6)

        ax1.set_title(f"Test: {self.ana_meta.get('TestName', 'Recorded Session')}  "
                      f"(Cal: {self.ana_meta.get('CalFactor', '--')})", color=fg, fontsize=11, fontweight="bold")
        ax1.set_ylabel(f"Weight ({self.ana_w_unit})", color=w_col, fontweight="bold")
        ax2.set_ylabel(f"Force ({self.ana_f_unit})", color=f_col, fontweight="bold")
        ax2.set_xlabel("Elapsed Time (s)", color=fg)

        for mt, mlabel in self.ana_markers:
            ax1.axvline(mt, color="#ff9800", linestyle=":", alpha=0.9)
            ax2.axvline(mt, color="#ff9800", linestyle=":", alpha=0.9)
            ax1.text(mt, ax1.get_ylim()[1], f" {mlabel}", color="#ff9800", fontsize=8, va="top")

    def _on_ana_span_select(self, xmin, xmax):
        if len(self.ana_t) == 0:
            return
        mask = (self.ana_t >= xmin) & (self.ana_t <= xmax)
        if not np.any(mask):
            return
        tw = self.ana_t[mask]
        ww = self.ana_w[mask]
        fw = self.ana_f[mask]
        trapz_fn = getattr(np, "trapezoid", np.trapz)
        impulse = float(trapz_fn(fw, tw)) if len(tw) > 1 else 0.0
        self.ana_stats_lbl.config(
            text=f"Window [{xmin:.2f}s → {xmax:.2f}s]  |  "
                 f"Mean W: {np.mean(ww):.4f} {self.ana_w_unit}  |  Peak W: {np.max(ww):.4f}  |  "
                 f"Std W: {np.std(ww):.4f}  |  Peak F: {np.max(fw):.4f} {self.ana_f_unit}  |  "
                 f"Impulse: {impulse:.4f} {self.ana_f_unit}·s"
        )

    def export_analyzer_plot(self, fmt):
        if len(self.ana_t) == 0:
            messagebox.showwarning("No Data", "Load a CSV file first.")
            return
        out_path = filedialog.asksaveasfilename(
            initialdir=LOG_DIR, defaultextension=f".{fmt}",
            filetypes=[(f"{fmt.upper()} File", f"*.{fmt}")]
        )
        if not out_path:
            return
        dark = not self.export_light_var.get()
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
        fig.patch.set_facecolor(BG_DARK if dark else "white")
        self._render_analyzer_plot(ax1, ax2, dark=dark)
        fig.tight_layout()
        fig.savefig(out_path, dpi=300, facecolor=fig.get_facecolor())
        plt.close(fig)
        messagebox.showinfo("Export Complete", f"Saved high-DPI graph to:\n{out_path}")

    # ============================================================
    # COLLAPSIBLE TERMINAL & CLEAN SHUTDOWN
    # ============================================================
    def toggle_terminal(self):
        if self.term_visible:
            self.term_frame.pack_forget()
            self.term_visible = False
        else:
            self.term_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8))
            self.term_visible = True

    def _append_terminal(self, text):
        if self.closing:
            return
        self.term_text.insert(tk.END, text + "\n")
        self.term_text.see(tk.END)

    def send_manual_serial(self):
        cmd = self.term_entry.get().strip()
        self.term_entry.delete(0, tk.END)
        threading.Thread(target=self._write_serial, args=(cmd + "\n",), daemon=True).start()

    def _on_close(self):
        self.closing = True
        for job_id in (self.after_rx_id, self.after_plot_id, self.after_port_id):
            if job_id is not None:
                try:
                    self.root.after_cancel(job_id)
                except Exception:
                    pass
        self.disconnect_serial()
        plt.close("all")
        self.root.quit()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = ScaleDashboardApp(root)
    root.mainloop()