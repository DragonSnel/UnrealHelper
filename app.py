"""
UnrealHelper  ·  Desktop MCP Client  v3.0
==========================================
Unreal Engine 5 inspired dark UI — navy + electric cyan palette.

Features:
  • Fixed MCP server start/stop with real subprocess management
  • Smooth splash screen with animated progress bar
  • Pulsing status dot with colour animation
  • Tab underline slide animation
  • Streaming chat with spinner
  • Save / load / delete chat history
  • Project path persistence via config.json
  • Colour-coded log panel
  • Quick action sidebar buttons
  • Settings tab (API key + model)

Fixes in v3.0:
  • Server toggle: robust start/stop, process health monitoring via poll()
  • Status refresh is now event-driven from the log queue keyword scan
  • PulseDot background resolved lazily — no mutable-default-arg trap
  • All after() calls routed through main thread guards
  • Removed pack/grid conflicts in tab bar
  • Thinking animation stopped correctly on done
  • Flash animation fixed for Save confirmation
"""

from __future__ import annotations

import os
import sys
import json
import math
import queue
import time
import threading
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Optional

import tkinter as tk
from tkinter import filedialog
import customtkinter as ctk

# ─────────────────────────────────────────────────────────────────────────────
#  Metadata
# ─────────────────────────────────────────────────────────────────────────────

APP_NAME    = "UnrealHelper"
APP_VERSION = "3.0"

# ─────────────────────────────────────────────────────────────────────────────
#  Paths
# ─────────────────────────────────────────────────────────────────────────────

def _app_dir() -> Path:
    f = globals().get("__file__")
    return Path(f).resolve().parent if f else Path(sys.argv[0]).resolve().parent

APP_DIR     = _app_dir()
CONFIG_FILE = APP_DIR / "config.json"
CHATS_FILE  = APP_DIR / "chats.json"

# ─────────────────────────────────────────────────────────────────────────────
#  Palette  (Unreal Engine 5 — deep navy + electric cyan)
# ─────────────────────────────────────────────────────────────────────────────

P: dict[str, str] = {
    # Backgrounds
    "bg_void":    "#04080f",
    "bg_deep":    "#060c18",
    "bg_base":    "#09111e",
    "bg_panel":   "#0c1628",
    "bg_card":    "#101e30",
    "bg_hover":   "#162437",
    "bg_input":   "#0b1525",
    "bg_sel":     "#1a2d4a",

    # Accents
    "accent":     "#00c8ff",
    "accent2":    "#007faa",
    "accent_dim": "#082535",
    "accent_hot": "#66eeff",
    "accent_glow":"#004466",

    # Status
    "green":      "#00e5a0",
    "green_dim":  "#013d28",
    "green_glow": "#00502d",
    "red":        "#ff3c5a",
    "red_dim":    "#2d0810",
    "red_glow":   "#3d0a14",
    "yellow":     "#ffbe40",
    "purple":     "#a07aff",
    "purple_dim": "#1a0d3a",

    # Text
    "t0":  "#e2eeff",
    "t1":  "#7a9abb",
    "t2":  "#3e5a70",
    "t3":  "#1e3045",

    # Borders
    "b0":  "#142030",
    "b1":  "#1e3048",
}

# ─────────────────────────────────────────────────────────────────────────────
#  Fonts
# ─────────────────────────────────────────────────────────────────────────────

F_UI   = "Segoe UI"
F_MONO = "Cascadia Code" if sys.platform == "win32" else "JetBrains Mono"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("dark-blue")

# ─────────────────────────────────────────────────────────────────────────────
#  Config / persistence
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_CFG: dict = {
    "project_path": "",
    "api_key":      "",
    "model":        "claude-sonnet-4-20250514",
}


def load_config() -> dict:
    try:
        if CONFIG_FILE.exists():
            return {**DEFAULT_CFG, **json.loads(CONFIG_FILE.read_text("utf-8"))}
    except Exception:
        pass
    return DEFAULT_CFG.copy()


def save_config(cfg: dict) -> None:
    try:
        CONFIG_FILE.write_text(
            json.dumps(cfg, indent=2, ensure_ascii=False), "utf-8")
    except Exception as exc:
        print(f"[Config] Save error: {exc}")


def load_chats() -> list:
    try:
        if CHATS_FILE.exists():
            data = json.loads(CHATS_FILE.read_text("utf-8"))
            return data if isinstance(data, list) else []
    except Exception:
        pass
    return []


def save_chats(chats: list) -> None:
    try:
        CHATS_FILE.write_text(
            json.dumps(chats, indent=2, ensure_ascii=False), "utf-8")
    except Exception as exc:
        print(f"[Chats] Save error: {exc}")


# ─────────────────────────────────────────────────────────────────────────────
#  QUICK ACTIONS
# ─────────────────────────────────────────────────────────────────────────────

QUICK_ACTIONS = [
    ("⬡  Project Info",  "Give me a full summary of this UE5 project."),
    ("⬡  Folder Tree",   "Show the folder structure of my UE5 project."),
    ("⬡  Health Check",  "Run a health check and report any issues."),
    ("⬡  Search…",       "Search the project for: "),
    ("⬡  Blueprints",    "List all Blueprint assets and describe their purpose."),
    ("⬡  Optimize",      "What are the top performance optimizations I should apply?"),
    ("⬡  Notes",         "Show all saved notes for this project."),
]


# ══════════════════════════════════════════════════════════════════════════════
#  SPLASH SCREEN
# ══════════════════════════════════════════════════════════════════════════════

class SplashScreen(tk.Toplevel):
    """Animated splash — progress bar + fade in/out."""

    W, H = 500, 300

    STEPS = [
        (0.18, "Loading configuration…"),
        (0.40, "Checking dependencies…"),
        (0.62, "Preparing workspace…"),
        (0.84, "Starting UI engine…"),
        (1.00, "Ready!"),
    ]

    def __init__(self, master: tk.Tk, on_done):
        super().__init__(master)
        self._on_done  = on_done
        self._progress = 0.0
        self._alpha    = 0.0

        self.overrideredirect(True)
        self.attributes("-alpha", 0.0)
        self.configure(bg=P["bg_void"])
        self.update_idletasks()
        self._center()
        self._build()
        self._fade_in()

    def _center(self):
        sw = self.winfo_screenwidth()  or 1920
        sh = self.winfo_screenheight() or 1080
        self.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{(sh - self.H) // 2}")

    def _build(self):
        c = tk.Canvas(self, width=self.W, height=self.H,
                      bg=P["bg_void"], highlightthickness=0)
        c.pack(fill="both", expand=True)
        self._canvas = c

        # Outer glow border
        c.create_rectangle(0, 0, self.W, self.H,
                           outline=P["accent_glow"], width=3)
        c.create_rectangle(3, 3, self.W - 3, self.H - 3,
                           outline=P["accent_dim"], width=1)

        # Decorative corner lines (top-left)
        for i in range(3):
            offset = i * 5
            c.create_line(offset, offset, 36 + offset, offset,
                          fill=P["accent"], width=1)
            c.create_line(offset, offset, offset, 36 + offset,
                          fill=P["accent"], width=1)
        # top-right
        for i in range(3):
            offset = i * 5
            c.create_line(self.W - offset, offset, self.W - 36 - offset, offset,
                          fill=P["accent"], width=1)
            c.create_line(self.W - offset, offset, self.W - offset, 36 + offset,
                          fill=P["accent"], width=1)

        # Logo
        c.create_text(self.W // 2, 100,
                      text="UNREAL", fill=P["accent"],
                      font=(F_UI, 44, "bold"), anchor="center")
        c.create_text(self.W // 2, 152,
                      text="HELPER", fill=P["t0"],
                      font=(F_UI, 44, "bold"), anchor="center")
        c.create_text(self.W // 2, 185,
                      text=f"MCP Client  ·  v{APP_VERSION}",
                      fill=P["t2"], font=(F_UI, 12), anchor="center")

        # Progress track
        bx1, by1 = 60, 218
        bx2, by2 = self.W - 60, 232
        c.create_rectangle(bx1 - 1, by1 - 1, bx2 + 1, by2 + 1,
                           fill=P["b0"], outline="")
        c.create_rectangle(bx1, by1, bx2, by2,
                           fill=P["bg_card"], outline="")
        self._bar_bounds = (bx1, by1, bx2, by2)
        self._bar_id = c.create_rectangle(bx1, by1, bx1, by2,
                                          fill=P["accent"], outline="")

        # Status label
        self._status_id = c.create_text(
            self.W // 2, 255, text="Initializing…",
            fill=P["t2"], font=(F_UI, 11), anchor="center")

    # ── Animation chain ───────────────────────────────────────────────────────

    def _fade_in(self):
        self._alpha = min(self._alpha + 0.08, 1.0)
        self.attributes("-alpha", self._alpha)
        if self._alpha < 1.0:
            self.after(16, self._fade_in)
        else:
            self._run_step(0)

    def _run_step(self, idx: int):
        if idx >= len(self.STEPS):
            self.after(380, self._fade_out)
            return
        target, label = self.STEPS[idx]
        self._canvas.itemconfig(self._status_id, text=label)
        self._advance_bar(self._progress, target, idx)

    def _advance_bar(self, current: float, target: float, idx: int):
        if current >= target:
            self._progress = target
            delay = 80 if idx < len(self.STEPS) - 1 else 400
            self.after(delay, self._run_step, idx + 1)
            return
        current = min(current + 0.018, target)
        self._progress = current
        bx1, by1, bx2, by2 = self._bar_bounds
        fill_x = bx1 + (bx2 - bx1) * current
        self._canvas.coords(self._bar_id, bx1, by1, fill_x, by2)
        # Colour pulse near completion
        if current > 0.80:
            t  = (math.sin(time.monotonic() * 8) + 1) / 2
            r  = int(t * 30)
            g  = min(int(190 + t * 65), 255)
            self._canvas.itemconfig(self._bar_id, fill=f"#{r:02x}{g:02x}ff")
        self.after(14, self._advance_bar, current, target, idx)

    def _fade_out(self):
        self._alpha = max(self._alpha - 0.07, 0.0)
        self.attributes("-alpha", self._alpha)
        if self._alpha > 0:
            self.after(14, self._fade_out)
        else:
            self.destroy()
            self._on_done()


# ══════════════════════════════════════════════════════════════════════════════
#  HELPER WIDGETS
# ══════════════════════════════════════════════════════════════════════════════

class PulseDot(tk.Canvas):
    """Animated status indicator dot."""

    def __init__(self, parent, size: int = 10, bg: Optional[str] = None):
        _bg = bg or P["bg_panel"]
        super().__init__(parent, width=size + 4, height=size + 4,
                         bg=_bg, highlightthickness=0)
        self._size   = size
        self._active = False
        self._step   = 0
        self._oid    = self.create_oval(2, 2, size + 2, size + 2,
                                        fill=P["red"], outline="")
        self._tick()

    def set_active(self, active: bool):
        self._active = active
        if not active:
            self._step = 0
            try:
                self.itemconfig(self._oid, fill=P["red"])
            except tk.TclError:
                pass

    def _tick(self):
        try:
            if self._active:
                t  = (math.sin(self._step * 0.12) + 1) / 2
                r  = int(t * 20)
                g  = min(int(170 + t * 59), 229)
                b  = min(int(130 + t * 30), 160)
                self.itemconfig(self._oid, fill=f"#{r:02x}{g:02x}{b:02x}")
                self._step += 1
            self.after(55, self._tick)
        except tk.TclError:
            pass  # widget destroyed — stop silently


class Divider(ctk.CTkFrame):
    def __init__(self, parent, color: Optional[str] = None, **kw):
        super().__init__(parent, height=1,
                         fg_color=color or P["b0"], **kw)


class LogPanel(ctk.CTkTextbox):
    """Colour-coded read-only log output."""

    _COLORS = {
        "INFO":  P["t1"],
        "OK":    P["green"],
        "WARN":  P["yellow"],
        "ERROR": P["red"],
        "DEBUG": P["t2"],
        "SRV":   P["accent"],
    }

    def __init__(self, parent, **kw):
        kw.setdefault("font",       ctk.CTkFont(F_MONO, 11))
        kw.setdefault("fg_color",   P["bg_void"])
        kw.setdefault("text_color", P["t1"])
        kw.setdefault("wrap",       "word")
        kw.setdefault("state",      "disabled")
        super().__init__(parent, **kw)
        tb = self._textbox
        for lvl, col in self._COLORS.items():
            tb.tag_config(lvl, foreground=col)
        tb.tag_config("TS", foreground=P["t3"])

    def append(self, msg: str, level: str = "INFO"):
        ts  = datetime.now().strftime("%H:%M:%S")
        tag = level.upper() if level.upper() in self._COLORS else "INFO"
        self.configure(state="normal")
        tb = self._textbox
        tb.insert("end", f"[{ts}] ", "TS")
        tb.insert("end", f"{msg}\n", tag)
        tb.see("end")
        self.configure(state="disabled")

    def clear(self):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


# ══════════════════════════════════════════════════════════════════════════════
#  MCP SERVER MANAGER  (fixed)
# ══════════════════════════════════════════════════════════════════════════════

MCP_SERVER_PORT = 8765  # HTTP transport port


class MCPServer:
    """
    Manages a subprocess running mcp_server.py in HTTP transport mode.

    The server is launched with --transport http so it binds to a local port
    and stays alive — unlike stdio mode which exits immediately when stdin closes.

    start() waits up to 5 s for the port to open before marking running=True.
    health_check() polls both the process AND the port every 2 s.
    """

    def __init__(self, cfg: dict, log_q: queue.Queue):
        self.cfg     = cfg
        self._q      = log_q
        self._proc:   Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self.running  = False

    # ── Port probe ────────────────────────────────────────────────────────────

    @staticmethod
    def _port_open(host: str = "127.0.0.1", port: int = MCP_SERVER_PORT) -> bool:
        import socket
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            return False

    # ── Public API ────────────────────────────────────────────────────────────

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def start(self) -> bool:
        """Returns True if start was initiated successfully."""
        if self.running:
            self._log("Server is already running.", "WARN")
            return False

        project = self.cfg.get("project_path", "").strip()
        if not project:
            self._log("Project path not set — cannot start server.", "WARN")
            return False

        script = APP_DIR / "mcp_server.py"
        if not script.exists():
            self._log(
                f"mcp_server.py not found at: {script}\n"
                "  Create it or place it next to app.py.", "ERROR")
            return False

        try:
            env = {**os.environ, "UE_PROJECT_PATH": project}
            self._proc = subprocess.Popen(
                [sys.executable, str(script),
                 "--transport", "http",
                 "--port", str(MCP_SERVER_PORT)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                cwd=str(APP_DIR),
            )
            self._log(f"MCP Server process spawned  [PID {self._proc.pid}]", "INFO")

            # Start log reader immediately so startup output is visible
            self._thread = threading.Thread(target=self._reader, daemon=True)
            self._thread.start()

            # Wait up to 5 s for the HTTP port to open
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    self._log("Server process exited during startup — check logs above.", "ERROR")
                    self.running = False
                    return False
                if self._port_open():
                    self.running = True
                    self._log(
                        f"MCP Server online  [PID {self._proc.pid}]  "
                        f"port={MCP_SERVER_PORT}  project={project}", "OK")
                    return True
                time.sleep(0.2)

            # Timeout — kill the process
            self._log(f"Server did not open port {MCP_SERVER_PORT} within 5 s — killing.", "ERROR")
            try:
                self._proc.terminate()
            except Exception:
                pass
            self.running = False
            return False

        except FileNotFoundError:
            self._log(f"Python interpreter not found: {sys.executable}", "ERROR")
        except PermissionError as exc:
            self._log(f"Permission denied when starting server: {exc}", "ERROR")
        except Exception as exc:
            self._log(f"Server start failed: {exc}", "ERROR")
        return False

    def stop(self):
        if not self._proc:
            self.running = False
            self._log("Server stop requested but no process found.", "WARN")
            return

        pid = self._proc.pid
        self._log(f"Stopping MCP Server [PID {pid}]…", "INFO")

        # Graceful shutdown
        try:
            self._proc.terminate()
            self._proc.wait(timeout=5)
            self._log(f"MCP Server stopped [PID {pid}].", "INFO")
        except subprocess.TimeoutExpired:
            self._log("Server did not stop in 5 s — killing…", "WARN")
            try:
                self._proc.kill()
                self._proc.wait(timeout=2)
                self._log("Server killed.", "WARN")
            except Exception as exc:
                self._log(f"Kill failed: {exc}", "ERROR")
        except Exception as exc:
            self._log(f"Terminate error: {exc}", "ERROR")
        finally:
            self._proc   = None
            self.running = False

    def health_check(self):
        """Call periodically from UI thread to detect unexpected exit or port drop."""
        if not self.running or not self._proc:
            return
        ret = self._proc.poll()
        if ret is not None:
            self.running = False
            self._proc   = None
            self._log(f"Server process exited unexpectedly (rc={ret}).", "WARN")
            return
        # Also check that the port is still responsive
        if not self._port_open():
            self._log(f"Port {MCP_SERVER_PORT} no longer responding — server may have crashed.", "WARN")

    # ── Internal ──────────────────────────────────────────────────────────────

    def _reader(self):
        """Background thread: pipe stdout → log queue."""
        if not self._proc or not self._proc.stdout:
            return
        try:
            for raw in self._proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                ll  = line.lower()
                lvl = "SRV"
                if "error"   in ll:
                    lvl = "ERROR"
                elif "warn"  in ll:
                    lvl = "WARN"
                elif any(k in ll for k in ("start", "listen", "ready", "ok", "bound")):
                    lvl = "OK"
                self._log(line, lvl)
        except Exception:
            pass
        # Signal the UI
        self.running = False
        self._log("Server process exited.", "WARN")

    def _log(self, msg: str, level: str = "INFO"):
        self._q.put((level, msg))


# ══════════════════════════════════════════════════════════════════════════════
#  CHAT ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class ChatEngine:
    SYSTEM = (
        "You are UnrealHelper, an expert Unreal Engine 5 AI assistant embedded "
        "in a developer's IDE. Be concise, precise, and technical. Prefer "
        "actionable advice. Use C++ or Blueprint examples where relevant. "
        "When referencing project files, use the paths provided by the MCP tools."
    )

    def __init__(self, cfg: dict):
        self.cfg     = cfg
        self.history: list[dict] = []

    def send(self, user_msg: str, on_chunk):
        """on_chunk(text: str, done: bool) — called from background thread."""
        self.history.append({"role": "user", "content": user_msg})
        threading.Thread(target=self._call, args=(on_chunk,), daemon=True).start()

    def clear(self):
        self.history.clear()

    def _call(self, on_chunk):
        try:
            import anthropic  # type: ignore
            client = anthropic.Anthropic(api_key=self.cfg.get("api_key", ""))
            with client.messages.stream(
                model=self.cfg.get("model", "claude-sonnet-4-20250514"),
                max_tokens=2048,
                system=self.SYSTEM,
                messages=self.history,
            ) as stream:
                full = ""
                for text in stream.text_stream:
                    full += text
                    on_chunk(text, False)
                self.history.append({"role": "assistant", "content": full})
                on_chunk("", True)
        except ImportError:
            on_chunk(
                "❌  anthropic package not installed.\n"
                "    Run:  pip install anthropic\n", True)
        except Exception as exc:
            on_chunk(f"\n⚠  Error: {exc}\n", True)


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN APPLICATION
# ══════════════════════════════════════════════════════════════════════════════

class App(ctk.CTk):

    SIDEBAR_W = 240

    def __init__(self):
        super().__init__()
        self.cfg                              = load_config()
        self._log_q: queue.Queue              = queue.Queue()
        self.server                           = MCPServer(self.cfg, self._log_q)
        self.engine                           = ChatEngine(self.cfg)
        self._busy                            = False
        self._saved_chats: list               = load_chats()
        self._active_chat_idx: Optional[int]  = None
        self._thinking_step                   = 0
        self._srv_starting                    = False  # debounce flag

        self._setup_window()
        self._build_sidebar()
        self._build_main()
        self._poll_logs()
        self._health_poll()
        self._tick_clock()

    # ── Window ────────────────────────────────────────────────────────────────

    def _setup_window(self):
        self.title(f"{APP_NAME}  ·  MCP Client")
        self.geometry("1280x760")
        self.minsize(960, 620)
        self.configure(fg_color=P["bg_base"])
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ══════════════════════════════════════════════════════════════════════════
    #  SIDEBAR
    # ══════════════════════════════════════════════════════════════════════════

    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=self.SIDEBAR_W,
                          fg_color=P["bg_panel"], corner_radius=0)
        sb.grid(row=0, column=0, sticky="nsew")
        sb.grid_propagate(False)
        sb.grid_columnconfigure(0, weight=1)

        # Row layout
        for r in range(12):
            sb.grid_rowconfigure(r, weight=0)
        sb.grid_rowconfigure(7, weight=1)   # flexible spacer

        # ── Branding ──────────────────────────────────────────────────────────
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="ew", padx=16, pady=(22, 0))

        ctk.CTkLabel(brand, text="UNREAL",
                     font=ctk.CTkFont(F_UI, 21, "bold"),
                     text_color=P["accent"]).pack(side="left")
        ctk.CTkLabel(brand, text=" HELPER",
                     font=ctk.CTkFont(F_UI, 21, "bold"),
                     text_color=P["t0"]).pack(side="left")

        ctk.CTkLabel(sb, text=f"v{APP_VERSION}  ·  MCP Client",
                     font=ctk.CTkFont(F_UI, 10),
                     text_color=P["t2"]).grid(
            row=1, column=0, sticky="w", padx=18, pady=(2, 14))

        Divider(sb).grid(row=2, column=0, sticky="ew", padx=0)

        # ── Server control block ──────────────────────────────────────────────
        srv_block = ctk.CTkFrame(sb, fg_color="transparent")
        srv_block.grid(row=3, column=0, sticky="ew", padx=14, pady=(16, 8))
        srv_block.grid_columnconfigure(0, weight=1)

        # Status row: dot · label · clock
        status_row = ctk.CTkFrame(srv_block, fg_color="transparent")
        status_row.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        self._dot = PulseDot(status_row, size=10, bg=P["bg_panel"])
        self._dot.pack(side="left", padx=(0, 8))

        self._srv_status = ctk.CTkLabel(
            status_row, text="Offline",
            font=ctk.CTkFont(F_UI, 12), text_color=P["t2"])
        self._srv_status.pack(side="left")

        self._clock_lbl = ctk.CTkLabel(
            status_row, text="",
            font=ctk.CTkFont(F_MONO, 10), text_color=P["t3"])
        self._clock_lbl.pack(side="right", padx=2)

        # The big server toggle button
        self._srv_btn = ctk.CTkButton(
            srv_block,
            text="▶   Start Server",
            font=ctk.CTkFont(F_UI, 13, "bold"),
            height=46,
            corner_radius=10,
            fg_color=P["accent_dim"],
            hover_color=P["accent_glow"],
            text_color=P["accent"],
            border_width=1,
            border_color=P["accent2"],
            command=self._toggle_server,
        )
        self._srv_btn.grid(row=1, column=0, sticky="ew")

        Divider(sb).grid(row=4, column=0, sticky="ew", padx=0)

        # ── Quick actions ─────────────────────────────────────────────────────
        ctk.CTkLabel(sb, text="QUICK ACTIONS",
                     font=ctk.CTkFont(F_UI, 9, "bold"),
                     text_color=P["t3"]).grid(
            row=5, column=0, sticky="w", padx=18, pady=(14, 4))

        qa_frame = ctk.CTkFrame(sb, fg_color="transparent")
        qa_frame.grid(row=6, column=0, sticky="ew", padx=8)

        for label, prompt in QUICK_ACTIONS:
            btn = ctk.CTkButton(
                qa_frame, text=label,
                font=ctk.CTkFont(F_UI, 12),
                fg_color="transparent",
                hover_color=P["bg_hover"],
                text_color=P["t1"],
                anchor="w",
                height=34,
                corner_radius=7,
                command=lambda p=prompt: self._quick_action(p),
            )
            btn.pack(fill="x", pady=1)

        # row 7 = flex spacer

        # ── Project path ──────────────────────────────────────────────────────
        Divider(sb).grid(row=8, column=0, sticky="ew", padx=0)

        proj = ctk.CTkFrame(sb, fg_color="transparent")
        proj.grid(row=9, column=0, sticky="ew", padx=14, pady=(12, 18))
        proj.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(proj, text="PROJECT PATH",
                     font=ctk.CTkFont(F_UI, 9, "bold"),
                     text_color=P["t3"]).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

        self._path_entry = ctk.CTkEntry(
            proj,
            placeholder_text="Select UE5 project folder…",
            font=ctk.CTkFont(F_MONO, 10),
            fg_color=P["bg_input"],
            border_color=P["b0"],
            text_color=P["t0"],
            placeholder_text_color=P["t3"],
            corner_radius=7,
            height=32,
        )
        self._path_entry.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            proj, text="…",
            width=32, height=32,
            fg_color=P["bg_card"],
            hover_color=P["bg_hover"],
            text_color=P["t1"],
            corner_radius=7,
            command=self._browse_project,
        ).grid(row=1, column=1)

        if self.cfg.get("project_path"):
            self._path_entry.insert(0, self.cfg["project_path"])

        ctk.CTkButton(
            proj, text="Save Path",
            font=ctk.CTkFont(F_UI, 11),
            fg_color=P["bg_card"],
            hover_color=P["bg_hover"],
            text_color=P["t1"],
            border_width=1,
            border_color=P["b0"],
            height=30,
            corner_radius=7,
            command=self._save_path,
        ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  MAIN AREA
    # ══════════════════════════════════════════════════════════════════════════

    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color=P["bg_base"], corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)

        # ── Tab bar ───────────────────────────────────────────────────────────
        tabbar = tk.Frame(main, bg=P["bg_panel"], height=52)
        tabbar.grid(row=0, column=0, sticky="ew")
        tabbar.grid_propagate(False)

        # Underline canvas at the bottom of the tab bar
        self._uline_canvas = tk.Canvas(
            tabbar, height=2, bg=P["bg_panel"], highlightthickness=0)
        self._uline_canvas.place(x=0, y=50, relwidth=1.0, height=2)
        self._uline_rect = self._uline_canvas.create_rectangle(
            0, 0, 120, 2, fill=P["accent"], outline="")

        # Tab buttons
        self._tabs: dict[str, tk.Button] = {}
        tab_names = ["Chat", "History", "Logs", "Settings"]
        for name in tab_names:
            btn = tk.Button(
                tabbar, text=name,
                font=(F_UI, 12),
                bg=P["bg_panel"],
                fg=P["t2"],
                activebackground=P["bg_hover"],
                activeforeground=P["accent"],
                relief="flat", bd=0,
                padx=18, pady=0,
                cursor="hand2",
                command=lambda n=name: self._switch_tab(n),
            )
            btn.pack(side="left", ipady=6)
            self._tabs[name] = btn

        # ── Content frames ────────────────────────────────────────────────────
        content = ctk.CTkFrame(main, fg_color="transparent")
        content.grid(row=1, column=0, sticky="nsew")
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)

        self._panel_chat     = self._make_chat_panel(content)
        self._panel_history  = self._make_history_panel(content)
        self._panel_logs     = self._make_logs_panel(content)
        self._panel_settings = self._make_settings_panel(content)

        for p in (self._panel_chat, self._panel_history,
                  self._panel_logs, self._panel_settings):
            p.grid(row=0, column=0, sticky="nsew")

        self._switch_tab("Chat")

    # ── Tab switching ─────────────────────────────────────────────────────────

    def _switch_tab(self, name: str):
        panels = {
            "Chat":     self._panel_chat,
            "History":  self._panel_history,
            "Logs":     self._panel_logs,
            "Settings": self._panel_settings,
        }
        panels[name].tkraise()

        for n, btn in self._tabs.items():
            if n == name:
                btn.configure(fg=P["accent"], bg=P["bg_base"])
            else:
                btn.configure(fg=P["t2"], bg=P["bg_panel"])

        tab_order = list(self._tabs.keys())
        if name in tab_order:
            self._slide_underline(tab_order.index(name))

        if name == "History":
            self._refresh_history()

    def _slide_underline(self, tab_idx: int):
        self.update_idletasks()
        names = list(self._tabs.keys())
        btn   = self._tabs[names[tab_idx]]
        try:
            x = btn.winfo_x()
            w = btn.winfo_width()
        except Exception:
            x, w = tab_idx * 120, 100
        self._uline_target = x
        self._uline_width  = w
        self._uline_step()

    def _uline_step(self):
        try:
            coords = self._uline_canvas.coords(self._uline_rect)
        except tk.TclError:
            return
        if not coords:
            return
        cx  = coords[0]
        tx  = getattr(self, "_uline_target", 0)
        w   = getattr(self, "_uline_width", 100)
        diff = tx - cx
        if abs(diff) < 0.8:
            self._uline_canvas.coords(self._uline_rect, tx, 0, tx + w, 2)
            return
        nx = cx + diff * 0.30
        self._uline_canvas.coords(self._uline_rect, nx, 0, nx + w, 2)
        self.after(12, self._uline_step)

    # ══════════════════════════════════════════════════════════════════════════
    #  CHAT PANEL
    # ══════════════════════════════════════════════════════════════════════════

    def _make_chat_panel(self, parent) -> ctk.CTkFrame:
        f = ctk.CTkFrame(parent, fg_color="transparent")
        f.grid_rowconfigure(0, weight=1)
        f.grid_rowconfigure(1, weight=0)
        f.grid_columnconfigure(0, weight=1)

        # ── Message area ──────────────────────────────────────────────────────
        self._chat_box = ctk.CTkTextbox(
            f,
            font=ctk.CTkFont(F_UI, 13),
            fg_color=P["bg_base"],
            text_color=P["t0"],
            wrap="word",
            state="disabled",
            corner_radius=0,
            border_width=0,
        )
        self._chat_box.grid(row=0, column=0, sticky="nsew")

        tb = self._chat_box._textbox
        tb.tag_config("user_pfx", foreground=P["accent"],
                      font=(F_UI, 13, "bold"))
        tb.tag_config("user_txt", foreground=P["t0"])
        tb.tag_config("ai_pfx",   foreground=P["purple"],
                      font=(F_UI, 13, "bold"))
        tb.tag_config("ai_txt",   foreground=P["t0"])
        tb.tag_config("system",   foreground=P["t2"],
                      font=(F_UI, 11, "italic"))

        # ── Input bar ─────────────────────────────────────────────────────────
        bar = ctk.CTkFrame(f, fg_color=P["bg_panel"],
                           height=66, corner_radius=0)
        bar.grid(row=1, column=0, sticky="ew")
        bar.grid_propagate(False)
        bar.grid_columnconfigure(0, weight=1)

        self._chat_input = ctk.CTkEntry(
            bar,
            placeholder_text="Ask anything about your UE5 project…",
            font=ctk.CTkFont(F_UI, 13),
            fg_color=P["bg_input"],
            border_color=P["b1"],
            text_color=P["t0"],
            placeholder_text_color=P["t2"],
            corner_radius=8,
            height=40,
        )
        self._chat_input.grid(row=0, column=0, sticky="ew",
                              padx=(14, 8), pady=13)
        self._chat_input.bind("<Return>", self._on_send)

        btn_row = ctk.CTkFrame(bar, fg_color="transparent")
        btn_row.grid(row=0, column=1, padx=(0, 14), pady=13)

        self._send_btn = ctk.CTkButton(
            btn_row, text="Send ›",
            font=ctk.CTkFont(F_UI, 13, "bold"),
            fg_color=P["accent_dim"],
            hover_color=P["accent_glow"],
            text_color=P["accent"],
            border_width=1,
            border_color=P["accent2"],
            corner_radius=8,
            width=82, height=40,
            command=self._on_send,
        )
        self._send_btn.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btn_row, text="Save",
            font=ctk.CTkFont(F_UI, 12),
            fg_color=P["bg_card"],
            hover_color=P["bg_hover"],
            text_color=P["t1"],
            corner_radius=8,
            width=60, height=40,
            command=self._save_chat,
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            btn_row, text="Clear",
            font=ctk.CTkFont(F_UI, 12),
            fg_color="transparent",
            hover_color=P["bg_hover"],
            text_color=P["t2"],
            corner_radius=8,
            width=60, height=40,
            command=self._clear_chat,
        ).pack(side="left")

        self._chat_write("system",
            f"Welcome to {APP_NAME} v{APP_VERSION}!\n"
            "Set your UE5 project path in the sidebar, start the MCP server,\n"
            "then ask anything about your project.\n\n")
        return f

    # ── Chat helpers ──────────────────────────────────────────────────────────

    def _chat_write(self, role: str, text: str):
        """Always called on main thread."""
        self._chat_box.configure(state="normal")
        tb = self._chat_box._textbox
        if role == "user":
            tb.insert("end", "You  ", "user_pfx")
            tb.insert("end", text + "\n", "user_txt")
        elif role == "ai":
            tb.insert("end", "AI  ", "ai_pfx")
            tb.insert("end", text, "ai_txt")
        else:
            tb.insert("end", text, "system")
        tb.see("end")
        self._chat_box.configure(state="disabled")

    def _on_send(self, event=None):
        if self._busy:
            return
        text = self._chat_input.get().strip()
        if not text:
            return
        self._chat_input.delete(0, "end")
        self._do_send(text)

    def _do_send(self, text: str):
        self._busy = True
        self._send_btn.configure(state="disabled")
        self._chat_write("user", text)

        # Open AI response slot with prefix
        self._chat_box.configure(state="normal")
        self._chat_box._textbox.insert("end", "AI  ", "ai_pfx")
        self._chat_box.configure(state="disabled")

        # Start thinking animation
        self._thinking_step = 0
        self._thinking_anim()

        def on_chunk(chunk: str, done: bool):
            self.after(0, self._apply_chunk, chunk, done)

        self.engine.send(text, on_chunk)

    def _apply_chunk(self, chunk: str, done: bool):
        """Append streamed text — runs on main thread."""
        self._chat_box.configure(state="normal")
        tb = self._chat_box._textbox
        tb.insert("end", chunk, "ai_txt")
        tb.see("end")
        self._chat_box.configure(state="disabled")

        if done:
            self._chat_box.configure(state="normal")
            self._chat_box._textbox.insert("end", "\n\n")
            self._chat_box._textbox.see("end")
            self._chat_box.configure(state="disabled")
            self._busy = False
            self._send_btn.configure(state="normal", text="Send ›")

    def _thinking_anim(self):
        """Braille spinner in Send button."""
        if not self._busy:
            return
        frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
        char = frames[self._thinking_step % len(frames)]
        try:
            self._send_btn.configure(text=char)
        except Exception:
            return
        self._thinking_step += 1
        self.after(80, self._thinking_anim)

    def _quick_action(self, prompt: str):
        self._switch_tab("Chat")
        if prompt.endswith(": "):
            self._chat_input.delete(0, "end")
            self._chat_input.insert(0, prompt)
            self._chat_input.focus()
        else:
            self._do_send(prompt)

    def _clear_chat(self):
        self.engine.clear()
        self._chat_box.configure(state="normal")
        self._chat_box.delete("1.0", "end")
        self._chat_box.configure(state="disabled")
        self._chat_write("system", "Conversation cleared.\n\n")

    def _save_chat(self):
        history = self.engine.history
        if not history:
            return
        first  = next((m["content"] for m in history if m["role"] == "user"), "Chat")
        title  = first[:55] + ("…" if len(first) > 55 else "")
        entry  = {
            "id":      datetime.now().strftime("%Y%m%d_%H%M%S"),
            "title":   title,
            "saved":   datetime.now().isoformat(timespec="seconds"),
            "history": list(history),
        }
        self._saved_chats.insert(0, entry)
        save_chats(self._saved_chats)
        self._log_panel.append(f"Chat saved: {title}", "OK")
        self._flash_save()

    def _flash_save(self, step: int = 0):
        """Brief green flash on Save confirmation."""
        if step >= 6:
            self._send_btn.configure(
                fg_color=P["accent_dim"],
                text_color=P["accent"],
                border_color=P["accent2"],
                text="Send ›",
            )
            return
        if step % 2 == 0:
            self._send_btn.configure(
                fg_color=P["green_dim"],
                text_color=P["green"],
                border_color=P["green"],
                text="✓ Saved",
            )
        else:
            self._send_btn.configure(
                fg_color=P["accent_dim"],
                text_color=P["accent"],
                border_color=P["accent2"],
                text="✓ Saved",
            )
        self.after(120, self._flash_save, step + 1)

    # ══════════════════════════════════════════════════════════════════════════
    #  HISTORY PANEL
    # ══════════════════════════════════════════════════════════════════════════

    def _make_history_panel(self, parent) -> ctk.CTkFrame:
        f = ctk.CTkFrame(parent, fg_color=P["bg_base"])
        f.grid_rowconfigure(0, weight=1)
        f.grid_columnconfigure(0, weight=0, minsize=268)
        f.grid_columnconfigure(1, weight=1)

        # ── Left list ─────────────────────────────────────────────────────────
        left = ctk.CTkFrame(f, fg_color=P["bg_panel"],
                            corner_radius=0, width=268)
        left.grid(row=0, column=0, sticky="nsew")
        left.grid_propagate(False)
        left.grid_rowconfigure(1, weight=1)
        left.grid_columnconfigure(0, weight=1)

        lhdr = ctk.CTkFrame(left, fg_color=P["bg_card"], height=50,
                            corner_radius=0)
        lhdr.grid(row=0, column=0, sticky="ew")
        lhdr.grid_propagate(False)

        ctk.CTkLabel(lhdr, text="Saved Chats",
                     font=ctk.CTkFont(F_UI, 13, "bold"),
                     text_color=P["t0"]).pack(side="left", padx=14, pady=14)

        ctk.CTkButton(lhdr, text="Delete All",
                      font=ctk.CTkFont(F_UI, 10),
                      fg_color="transparent",
                      hover_color=P["red_dim"],
                      text_color=P["t2"],
                      width=74, height=26,
                      corner_radius=6,
                      command=self._delete_all_chats).pack(
            side="right", padx=10)

        self._history_scroll = ctk.CTkScrollableFrame(
            left, fg_color="transparent", corner_radius=0)
        self._history_scroll.grid(row=1, column=0, sticky="nsew")

        # ── Right preview ─────────────────────────────────────────────────────
        right = ctk.CTkFrame(f, fg_color=P["bg_base"], corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(1, weight=1)
        right.grid_columnconfigure(0, weight=1)

        rhdr = ctk.CTkFrame(right, fg_color=P["bg_panel"],
                            height=50, corner_radius=0)
        rhdr.grid(row=0, column=0, sticky="ew")
        rhdr.grid_propagate(False)

        self._preview_title = ctk.CTkLabel(
            rhdr, text="Select a chat to preview",
            font=ctk.CTkFont(F_UI, 12), text_color=P["t1"])
        self._preview_title.pack(side="left", padx=14)

        ctk.CTkButton(
            rhdr, text="Load into Chat",
            font=ctk.CTkFont(F_UI, 12, "bold"),
            fg_color=P["accent_dim"],
            hover_color=P["accent_glow"],
            text_color=P["accent"],
            border_width=1, border_color=P["accent2"],
            height=32, width=136, corner_radius=7,
            command=self._load_selected_chat,
        ).pack(side="right", padx=10, pady=9)

        self._preview_box = ctk.CTkTextbox(
            right,
            font=ctk.CTkFont(F_UI, 12),
            fg_color=P["bg_base"],
            text_color=P["t0"],
            wrap="word",
            state="disabled",
            corner_radius=0,
            border_width=0,
        )
        self._preview_box.grid(row=1, column=0, sticky="nsew")
        self._preview_box._textbox.tag_config(
            "u", foreground=P["accent"], font=(F_UI, 12, "bold"))
        self._preview_box._textbox.tag_config("a", foreground=P["t1"])

        return f

    def _refresh_history(self):
        for w in self._history_scroll.winfo_children():
            w.destroy()
        if not self._saved_chats:
            ctk.CTkLabel(
                self._history_scroll,
                text="No saved chats yet.\nUse 'Save' in the Chat tab.",
                font=ctk.CTkFont(F_UI, 11),
                text_color=P["t2"],
                justify="center",
            ).pack(pady=32)
            return
        for i, chat in enumerate(self._saved_chats):
            self._history_row(i, chat)

    def _history_row(self, idx: int, chat: dict):
        row = ctk.CTkFrame(self._history_scroll,
                           fg_color=P["bg_card"], corner_radius=8)
        row.pack(fill="x", padx=8, pady=3)

        def _click(e, i=idx):  self._select_chat(i)
        def _enter(e, r=row):  r.configure(fg_color=P["bg_hover"])
        def _leave(e, r=row):  r.configure(fg_color=P["bg_card"])

        for w in (row,):
            w.bind("<Button-1>", _click)
            w.bind("<Enter>",    _enter)
            w.bind("<Leave>",    _leave)

        title_lbl = ctk.CTkLabel(
            row, text=chat.get("title", "—"),
            font=ctk.CTkFont(F_UI, 12),
            text_color=P["t0"],
            anchor="w", wraplength=220)
        title_lbl.pack(fill="x", padx=10, pady=(8, 2))
        title_lbl.bind("<Button-1>", _click)

        n_msgs = len(chat.get("history", []))
        meta_lbl = ctk.CTkLabel(
            row,
            text=f"{chat.get('saved', '?')}  ·  {n_msgs} messages",
            font=ctk.CTkFont(F_UI, 10),
            text_color=P["t2"], anchor="w")
        meta_lbl.pack(fill="x", padx=10, pady=(0, 8))
        meta_lbl.bind("<Button-1>", _click)

    def _select_chat(self, idx: int):
        self._active_chat_idx = idx
        chat = self._saved_chats[idx]
        self._preview_title.configure(text=chat.get("title", "—"))
        self._preview_box.configure(state="normal")
        self._preview_box.delete("1.0", "end")
        tb = self._preview_box._textbox
        for msg in chat.get("history", []):
            tag = "u" if msg.get("role") == "user" else "u"
            prefix = "You  " if msg.get("role") == "user" else "AI   "
            tb.insert("end", prefix, "u")
            tb.insert("end", msg.get("content", "") + "\n\n", "a")
        self._preview_box.configure(state="disabled")

    def _load_selected_chat(self):
        if self._active_chat_idx is None:
            return
        chat = self._saved_chats[self._active_chat_idx]
        self.engine.history = list(chat.get("history", []))
        self._chat_box.configure(state="normal")
        self._chat_box.delete("1.0", "end")
        self._chat_box.configure(state="disabled")
        for msg in self.engine.history:
            if msg.get("role") == "user":
                self._chat_write("user", msg.get("content", ""))
            else:
                self._chat_box.configure(state="normal")
                tb = self._chat_box._textbox
                tb.insert("end", "AI  ", "ai_pfx")
                tb.insert("end", msg.get("content", "") + "\n\n", "ai_txt")
                tb.see("end")
                self._chat_box.configure(state="disabled")
        self._switch_tab("Chat")

    def _delete_all_chats(self):
        self._saved_chats.clear()
        save_chats([])
        self._active_chat_idx = None
        self._refresh_history()
        self._preview_title.configure(text="Select a chat to preview")
        self._preview_box.configure(state="normal")
        self._preview_box.delete("1.0", "end")
        self._preview_box.configure(state="disabled")

    # ══════════════════════════════════════════════════════════════════════════
    #  LOGS PANEL
    # ══════════════════════════════════════════════════════════════════════════

    def _make_logs_panel(self, parent) -> ctk.CTkFrame:
        f = ctk.CTkFrame(parent, fg_color="transparent")
        f.grid_rowconfigure(1, weight=1)
        f.grid_columnconfigure(0, weight=1)

        hdr = ctk.CTkFrame(f, fg_color=P["bg_panel"],
                           height=50, corner_radius=0)
        hdr.grid(row=0, column=0, sticky="ew")
        hdr.grid_propagate(False)

        ctk.CTkLabel(hdr, text="Server & Application Logs",
                     font=ctk.CTkFont(F_UI, 13, "bold"),
                     text_color=P["t0"]).pack(side="left", padx=14)

        ctk.CTkButton(
            hdr, text="Clear",
            font=ctk.CTkFont(F_UI, 11),
            fg_color="transparent",
            hover_color=P["bg_hover"],
            text_color=P["t2"],
            width=62, height=30, corner_radius=7,
            command=lambda: self._log_panel.clear(),
        ).pack(side="right", padx=12)

        self._log_panel = LogPanel(f)
        self._log_panel.grid(row=1, column=0, sticky="nsew")
        self._log_panel.append(f"{APP_NAME} v{APP_VERSION} started.", "OK")

        return f

    # ══════════════════════════════════════════════════════════════════════════
    #  SETTINGS PANEL
    # ══════════════════════════════════════════════════════════════════════════

    def _make_settings_panel(self, parent) -> ctk.CTkFrame:
        f = ctk.CTkFrame(parent, fg_color=P["bg_base"])
        f.grid_columnconfigure(0, weight=1)

        # Header
        hdr = ctk.CTkFrame(f, fg_color=P["bg_panel"],
                           height=50, corner_radius=0)
        hdr.pack(fill="x")
        ctk.CTkLabel(hdr, text="Settings",
                     font=ctk.CTkFont(F_UI, 13, "bold"),
                     text_color=P["t0"]).pack(side="left", padx=14, pady=14)

        # Content area with max-width card
        card_wrap = ctk.CTkFrame(f, fg_color="transparent")
        card_wrap.pack(fill="both", expand=True, padx=40, pady=30)
        card_wrap.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(card_wrap, fg_color=P["bg_panel"],
                            corner_radius=12)
        card.pack(fill="x", pady=(0, 20))
        card.grid_columnconfigure(1, weight=1)

        def row_label(parent, text, row):
            ctk.CTkLabel(parent, text=text,
                         font=ctk.CTkFont(F_UI, 12, "bold"),
                         text_color=P["t1"],
                         anchor="e", width=130).grid(
                row=row, column=0, sticky="e", padx=(20, 12), pady=12)

        # API Key
        row_label(card, "Anthropic API Key", 0)
        self._api_entry = ctk.CTkEntry(
            card,
            placeholder_text="sk-ant-…",
            font=ctk.CTkFont(F_MONO, 12),
            fg_color=P["bg_input"],
            border_color=P["b1"],
            text_color=P["t0"],
            placeholder_text_color=P["t3"],
            corner_radius=8, height=36, show="•",
        )
        self._api_entry.grid(row=0, column=1, sticky="ew",
                             padx=(0, 20), pady=12)
        if self.cfg.get("api_key"):
            self._api_entry.insert(0, self.cfg["api_key"])

        # Model
        row_label(card, "Model", 1)
        self._model_entry = ctk.CTkEntry(
            card,
            placeholder_text="claude-sonnet-4-20250514",
            font=ctk.CTkFont(F_MONO, 12),
            fg_color=P["bg_input"],
            border_color=P["b1"],
            text_color=P["t0"],
            placeholder_text_color=P["t3"],
            corner_radius=8, height=36,
        )
        self._model_entry.grid(row=1, column=1, sticky="ew",
                               padx=(0, 20), pady=12)
        if self.cfg.get("model"):
            self._model_entry.insert(0, self.cfg["model"])

        # Save button
        ctk.CTkButton(
            card_wrap, text="Save Settings",
            font=ctk.CTkFont(F_UI, 13, "bold"),
            fg_color=P["accent_dim"],
            hover_color=P["accent_glow"],
            text_color=P["accent"],
            border_width=1, border_color=P["accent2"],
            height=42, corner_radius=10,
            command=self._save_settings,
        ).pack(anchor="w", pady=(0, 12))

        # Info text
        ctk.CTkLabel(
            card_wrap,
            text=(
                "API key is saved locally in config.json next to app.py.\n"
                "It is never transmitted except to api.anthropic.com."
            ),
            font=ctk.CTkFont(F_UI, 11),
            text_color=P["t2"],
            justify="left",
        ).pack(anchor="w")

        return f

    def _save_settings(self):
        self.cfg["api_key"] = self._api_entry.get().strip()
        model = self._model_entry.get().strip()
        if model:
            self.cfg["model"] = model
        self.engine.cfg = self.cfg
        save_config(self.cfg)
        self._log_panel.append("Settings saved.", "OK")

    # ══════════════════════════════════════════════════════════════════════════
    #  SERVER UI  (fixed)
    # ══════════════════════════════════════════════════════════════════════════

    def _toggle_server(self):
        """Toggle MCP server on/off with visual feedback."""
        if self._srv_starting:
            return  # debounce double-click

        if self.server.running:
            self._srv_btn.configure(state="disabled", text="Stopping…")
            self.after(0, self._do_stop_server)
        else:
            self._srv_starting = True
            self._srv_btn.configure(state="disabled", text="Starting…")
            self.after(50, self._do_start_server)

    def _do_start_server(self):
        success = self.server.start()
        self._srv_starting = False
        self._srv_btn.configure(state="normal")
        self._refresh_server_ui()
        if not success:
            # Show error state briefly
            self._srv_btn.configure(
                text="⚠  Failed — check logs",
                fg_color=P["red_dim"],
                text_color=P["red"],
                border_color=P["red"],
            )
            self.after(2500, self._refresh_server_ui)

    def _do_stop_server(self):
        self.server.stop()
        self._srv_btn.configure(state="normal")
        self._refresh_server_ui()

    def _refresh_server_ui(self):
        if self.server.running:
            self._dot.set_active(True)
            self._srv_status.configure(text="Online", text_color=P["green"])
            self._srv_btn.configure(
                text="■   Stop Server",
                fg_color=P["red_dim"],
                hover_color=P["red_glow"],
                text_color=P["red"],
                border_color=P["red"],
            )
        else:
            self._dot.set_active(False)
            self._srv_status.configure(text="Offline", text_color=P["t2"])
            self._srv_btn.configure(
                text="▶   Start Server",
                fg_color=P["accent_dim"],
                hover_color=P["accent_glow"],
                text_color=P["accent"],
                border_color=P["accent2"],
            )

    # ══════════════════════════════════════════════════════════════════════════
    #  PROJECT PATH
    # ══════════════════════════════════════════════════════════════════════════

    def _browse_project(self):
        path = filedialog.askdirectory(
            title="Select Unreal Engine Project Folder")
        if path:
            self._path_entry.delete(0, "end")
            self._path_entry.insert(0, path)

    def _save_path(self):
        path = self._path_entry.get().strip()
        if path and not Path(path).exists():
            self._log_panel.append(f"Path not found: {path}", "WARN")
            return
        self.cfg["project_path"] = path
        self.server.cfg          = self.cfg
        save_config(self.cfg)
        self._log_panel.append(
            f"Project path saved: {path or '(cleared)'}", "OK")

    # ══════════════════════════════════════════════════════════════════════════
    #  BACKGROUND POLLING
    # ══════════════════════════════════════════════════════════════════════════

    def _poll_logs(self):
        """Drain the log queue and refresh server UI on state keywords."""
        try:
            while True:
                level, msg = self._log_q.get_nowait()
                self._log_panel.append(msg, level)
                lm = msg.lower()
                if any(k in lm for k in ("started", "stopped",
                                         "exited", "killed", "failed")):
                    self._refresh_server_ui()
        except queue.Empty:
            pass
        self.after(100, self._poll_logs)

    def _health_poll(self):
        """Detect unexpected server exits and sync the UI."""
        self.server.health_check()
        # If the server died, UI may be stale — refresh
        if not self.server.running:
            try:
                lbl_text = self._srv_status.cget("text")
                if lbl_text == "Online":
                    self._refresh_server_ui()
            except Exception:
                pass
        self.after(2000, self._health_poll)

    def _tick_clock(self):
        try:
            self._clock_lbl.configure(
                text=datetime.now().strftime("%H:%M"))
        except Exception:
            pass
        self.after(10_000, self._tick_clock)

    # ══════════════════════════════════════════════════════════════════════════
    #  CLEANUP
    # ══════════════════════════════════════════════════════════════════════════

    def _on_close(self):
        try:
            self.server.stop()
        except Exception:
            pass
        self.destroy()


# ══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def main():
    root = tk.Tk()
    root.withdraw()

    def _launch():
        try:
            root.destroy()
        except Exception:
            pass
        app = App()
        app.mainloop()

    SplashScreen(root, _launch)
    root.mainloop()


if __name__ == "__main__":
    main()



#Created by DragonSnel