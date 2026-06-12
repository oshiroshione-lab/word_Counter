"""
keycounter.py - PC全体の打鍵カウンター＋Claude Code 起動時間（トレイ常駐＋常時表示ウィジェット版）

このPCで打ったキー入力の「回数」だけを数えます。
どのキーを押したか（入力内容）は一切記録・保存しません。数だけです。
コピー/カット/貼り付け（Ctrl+C/X/V・Shift+Insert）や Ctrl/Alt/Win 併用のショートカット、
修飾キー（Ctrl/Alt/Win/Shift/CapsLock）自体は数えません。貼り付けで数が増えることはありません。

加えて、Claude Code（CLI）が起動している間の時間を「Claude時間」として日別に積算します。
前面ウィンドウかどうかや、操作中かどうかは問いません（裏で作業させている間も数えます）。
判定に使うのは「対象プロセスが起動しているか」だけで、入力内容や画面は一切見ません。

  対象プロセスの既定: 実行ファイル名 claude.exe で、かつフルパスに "claude-code" を含むもの
  （npm の @anthropic-ai/claude-code の CLI）。同名の Claude デスクトップアプリは除外する。
  keycounter_config.json の running_targets で対象を変更できます
  （例: [{"name": "claude.exe", "path_contains": "claude-code"}]）。

- 画面に窓を出さず、システムトレイ（通知領域）に常駐
- デスクトップ最前面に小さなウィジェットを常時表示（左=キー打鍵 今日/累計、右=Claude起動時間 今日/累計の横並び）
  - ドラッグで移動でき、位置と表示ON/OFFを keycounter_config.json に記憶
  - ウィジェットを右クリックすると非表示。トレイの右クリックメニューで再表示
- アイコンにマウスを乗せると「今日／累計」を表示
- 右クリックメニューから件数確認・ウィジェット表示切替・今日のリセット・終了
- 日別の回数を keycount_data.json に、Claude起動時間(秒)を claude_time_data.json に自動保存

必要: Python 3.8+ と pynput, pystray, pillow（tkinter・ctypes は標準ライブラリ）
  インストール:  pip install pynput pystray pillow
  起動(窓なし):  pythonw keycounter.py
  起動(確認用):  python  keycounter.py
"""

import ctypes
import json
import os
import threading
import tkinter as tk
from datetime import date

from pynput import keyboard
import pystray
from PIL import Image, ImageDraw

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "keycount_data.json")
CONFIG_FILE = os.path.join(BASE_DIR, "keycounter_config.json")
TIME_FILE = os.path.join(BASE_DIR, "claude_time_data.json")  # 日別のClaude Code起動秒数（打鍵数とは別ファイル）
SAVE_INTERVAL = 5.0   # 秒。自動保存の間隔
TRACK_INTERVAL = 2.0  # 秒。対象プロセスの起動有無を見る間隔（この値ずつ加算）

# 既定で「起動していたら時間を数える」対象プロセス。
# name = 実行ファイル名（小文字 basename で一致）。
# path_contains = 指定時はフルパスにこの文字列を含むものだけ対象（同名の別アプリを除外するため）。
# Claude Code CLI は claude.exe だが、Claude デスクトップアプリも同じ claude.exe なので
# パスに "claude-code"(npm の @anthropic-ai/claude-code) を含むかで区別する。
DEFAULT_RUNNING_TARGETS = [
    {"name": "claude.exe", "path_contains": "claude-code"},
]


def _keys(*names):
    """pynput に存在する Key だけを集合に（環境差で無いメンバーは無視）。"""
    s = set()
    for n in names:
        k = getattr(keyboard.Key, n, None)
        if k is not None:
            s.add(k)
    return s


# Ctrl/Alt/Win を押している間のキーは「ショートカット」（コピー/カット/貼り付け等）とみなし数えない。
CMD_MODIFIERS = _keys("ctrl", "ctrl_l", "ctrl_r",
                      "alt", "alt_l", "alt_r", "alt_gr",
                      "cmd", "cmd_l", "cmd_r")
SHIFT_KEYS = _keys("shift", "shift_l", "shift_r")
# 修飾キー自体（Ctrl/Alt/Win/Shift/CapsLock）は「文字」ではないので数えない。
MODIFIER_KEYS = CMD_MODIFIERS | SHIFT_KEYS | _keys("caps_lock")
INSERT_KEY = getattr(keyboard.Key, "insert", None)  # Shift+Insert（貼り付け）/ Ctrl+Insert（コピー）判定用


def _load_counts(path):
    """日付→数値の dict を読む。無ければ/壊れていれば {}。"""
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_counts(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


def load_data():
    return _load_counts(DATA_FILE)


def save_data(data):
    _save_counts(DATA_FILE, data)


def load_config():
    """ウィジェットの位置・表示状態＋計測対象。data ファイルとは分離（合計計算を汚さないため）。"""
    cfg = {"x": None, "y": None, "visible": True, "running_targets": None}
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k in cfg:
                    if k in loaded:
                        cfg[k] = loaded[k]
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save_config(cfg):
    try:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_FILE)
    except OSError:
        pass


# ---- Windows: プロセス一覧と実行ファイルパス（ctypes・追加依存なし） ----
# 見るのは「対象プロセスが起動しているか」だけ。キー内容や画面は一切読まない。
TH32CS_SNAPPROCESS = 0x00000002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_ulong),
        ("cntUsage", ctypes.c_ulong),
        ("th32ProcessID", ctypes.c_ulong),
        ("th32DefaultHeapID", ctypes.c_size_t),   # ULONG_PTR（ポインタ幅）
        ("th32ModuleID", ctypes.c_ulong),
        ("cntThreads", ctypes.c_ulong),
        ("th32ParentProcessID", ctypes.c_ulong),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_ulong),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def _snapshot_processes():
    """起動中プロセスの [(pid, 実行ファイル名小文字), ...]。失敗時は []。"""
    procs = []
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
        kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
        kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        invalid = ctypes.c_void_p(-1).value  # INVALID_HANDLE_VALUE（プラットフォーム幅）
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == invalid:
            return procs
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                procs.append((entry.th32ProcessID, (entry.szExeFile or "").lower()))
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return procs
    return procs


def _image_path_for_pid(pid):
    """pid の実行ファイルのフルパス（小文字）。取得不可なら None。"""
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return None
        try:
            size = ctypes.c_ulong(32768)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value.lower()
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        return None
    return None


def is_target_running(targets):
    """targets のいずれかに該当するプロセスが起動していれば True。
    target = {"name": "claude.exe", "path_contains": "claude-code"(任意)}。
    name は実行ファイル名の小文字一致。path_contains があれば、その文字列をフルパスに含むものだけ該当。"""
    if not targets:
        return False
    procs = _snapshot_processes()
    if not procs:
        return False
    for t in targets:
        if not isinstance(t, dict):
            continue
        name = (t.get("name") or "").lower()
        sub = (t.get("path_contains") or "").lower()
        for pid, pname in procs:
            if name and pname != name:
                continue
            if not sub:
                return True  # 名前一致だけでよい対象
            path = _image_path_for_pid(pid)
            if path and sub in path:
                return True
    return False


def format_duration(seconds):
    """秒 → '1h05m' / '23m' のコンパクト表記。"""
    seconds = int(seconds)
    h, m = seconds // 3600, (seconds % 3600) // 60
    return "{}h{:02d}m".format(h, m) if h else "{}m".format(m)


def make_icon_image():
    """トレイ用の簡単なアイコンを生成"""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 6, 58, 58], radius=10, fill=(40, 90, 200, 255))
    d.text((22, 20), "A", fill="white")
    return img


class KeyCounter:
    # ウィジェットの配色
    BG = "#202124"
    FG_CAPTION = "#9aa0a6"
    FG_TODAY = "#8ab4f8"
    FG_TOTAL = "#e8eaed"
    FG_RUN = "#81c995"

    def __init__(self):
        self.lock = threading.Lock()
        self.data = load_data()
        self.today = date.today().isoformat()
        self.data.setdefault(self.today, 0)
        self.dirty = False
        self.running = True

        # Claude Code が起動していた秒数。打鍵数(self.data)とは別ファイルで管理する。
        self.run_secs = _load_counts(TIME_FILE)
        self.run_secs.setdefault(self.today, 0)
        self.time_dirty = False

        self.cfg = load_config()
        self.widget_visible = bool(self.cfg.get("visible", True))
        rt = self.cfg.get("running_targets")
        if isinstance(rt, list):
            rt = [t for t in rt if isinstance(t, dict) and t.get("name")]
        self.run_targets = rt if rt else [dict(t) for t in DEFAULT_RUNNING_TARGETS]

        self._held = set()          # 現在押されている修飾キー（リスナースレッドのみが触る）
        self._stop = False          # tray スレッドから終了を伝えるフラグ（tk は触らない）
        self.tk_root = None
        self.lbl_today = None
        self.lbl_total = None
        self.lbl_run_today = None
        self.lbl_run_total = None
        self._drag = (0, 0)

        self.icon = pystray.Icon(
            "keycounter",
            make_icon_image(),
            "打鍵カウンター",
            menu=pystray.Menu(
                pystray.MenuItem(self._today_text, None, enabled=False),
                pystray.MenuItem(self._total_text, None, enabled=False),
                pystray.MenuItem(self._run_time_text, None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "ウィジェットを表示",
                    self.toggle_widget,
                    checked=lambda item: self.widget_visible,
                    default=True,   # トレイアイコンのクリックで表示/非表示をトグル
                ),
                pystray.MenuItem("今日のカウントをリセット", self.reset_today),
                pystray.MenuItem("終了", self.quit),
            ),
        )
        self.icon.title = self._title_text()  # 起動直後から打鍵数＋Claude時間を表示

    # ----- トレイメニュー用テキスト -----
    def _today_text(self, item):
        with self.lock:
            return "今日: {:,}".format(self.data.get(self.today, 0))

    def _total_text(self, item):
        with self.lock:
            return "累計: {:,}".format(sum(self.data.values()))

    def _counts(self):
        with self.lock:
            return self.data.get(self.today, 0), sum(self.data.values())

    def _run_seconds(self):
        with self.lock:
            return self.run_secs.get(self.today, 0), sum(self.run_secs.values())

    def _run_time_text(self, item):
        d, t = self._run_seconds()
        return "Claude起動 今日:{} / 累計:{}".format(format_duration(d), format_duration(t))

    def _title_text(self):
        """トレイアイコンのツールチップ（ホバー時表示）。打鍵数とClaude起動時間の両方を出す。"""
        with self.lock:
            d = self.data.get(self.today, 0)
            t = sum(self.data.values())
            rd = self.run_secs.get(self.today, 0)
            rt = sum(self.run_secs.values())
        return ("打鍵 今日:{:,} / 累計:{:,}\n"
                "Claude 今日:{} / 累計:{}").format(d, t, format_duration(rd), format_duration(rt))

    # ----- キー入力（文字入力だけを数える。ショートカット/コピペ/修飾キーは除外） -----
    def on_press(self, key):
        # 修飾キー自体（Ctrl/Alt/Win/Shift/Caps）は文字ではないので数えない。状態だけ覚える。
        if key in MODIFIER_KEYS:
            self._held.add(key)
            return
        # Ctrl/Alt/Win を押しながら = ショートカット（コピー Ctrl+C / カット Ctrl+X / 貼り付け Ctrl+V など）→ 数えない
        if self._held & CMD_MODIFIERS:
            return
        # Shift+Insert（貼り付け）も数えない（Ctrl+Insert は上の Ctrl 判定で除外済み）
        if INSERT_KEY is not None and key == INSERT_KEY and (self._held & SHIFT_KEYS):
            return

        today = date.today().isoformat()
        with self.lock:
            if today != self.today:
                self.today = today
                self.data.setdefault(today, 0)
            self.data[today] += 1
            self.dirty = True
        self.icon.title = self._title_text()

    def on_release(self, key):
        # 修飾キーが離されたら状態から外す（リスナースレッドのみが触るのでロック不要）
        self._held.discard(key)

    # ----- メニュー動作 -----
    def reset_today(self, icon, item):
        with self.lock:
            self.data[self.today] = 0
            self.run_secs[self.today] = 0
            self.dirty = True
            self.time_dirty = True
        self.icon.update_menu()

    def toggle_widget(self, icon, item):
        # tray スレッドで呼ばれる。フラグだけ更新し、表示反映は tk 側の _tick が行う。
        self.widget_visible = not self.widget_visible
        self.cfg["visible"] = self.widget_visible
        save_config(self.cfg)
        self.icon.update_menu()

    def quit(self, icon, item):
        self.running = False
        self._stop = True
        with self.lock:
            save_data(self.data)
            _save_counts(TIME_FILE, self.run_secs)
        save_config(self.cfg)
        try:
            self.listener.stop()
        except Exception:
            pass
        try:
            self.icon.stop()
        except Exception:
            pass

    def saver_loop(self):
        while self.running:
            threading.Event().wait(SAVE_INTERVAL)
            with self.lock:
                if self.dirty:
                    save_data(self.data)
                    self.dirty = False
                if self.time_dirty:
                    _save_counts(TIME_FILE, self.run_secs)
                    self.time_dirty = False
            try:
                self.icon.title = self._title_text()  # 打鍵が無くてもClaude時間を更新
                self.icon.update_menu()
            except Exception:
                pass

    def tracker_loop(self):
        """対象プロセス（既定=Claude Code CLI）が起動している間、前面/操作の有無を問わず
        今日の時間に TRACK_INTERVAL を加算する。"""
        while self.running:
            threading.Event().wait(TRACK_INTERVAL)
            if not self.running:
                break
            try:
                if not is_target_running(self.run_targets):
                    continue  # 対象が起動していなければ数えない
            except Exception:
                continue
            today = date.today().isoformat()
            with self.lock:
                if today != self.today:
                    self.today = today
                    self.data.setdefault(today, 0)
                self.run_secs.setdefault(today, 0)
                self.run_secs[today] += TRACK_INTERVAL
                self.time_dirty = True

    # ----- tkinter ウィジェット（必ずメインスレッドで） -----
    def _build_widget(self):
        root = tk.Tk()
        self.tk_root = root
        root.title("打鍵カウンター")
        root.overrideredirect(True)        # タイトルバーなし・タスクバーに出さない
        root.attributes("-topmost", True)  # 最前面
        try:
            root.attributes("-alpha", 0.80)   # 半透明を強めて邪魔になりにくく
        except tk.TclError:
            pass
        root.configure(bg=self.BG)

        # コンパクト表示：行0=今日 / 行1=累計（行ラベルは出さない）。「打鍵数 / Claude時間」。色=青打鍵/緑時間。
        frame = tk.Frame(root, bg=self.BG, padx=7, pady=2)
        frame.pack(fill="both", expand=True)
        frame.grid_columnconfigure(0, minsize=48)   # 打鍵数の列（右寄せで桁をそろえ "/" 位置を合わせる）

        num_font = ("Consolas", 10, "bold")
        sep_font = ("Consolas", 9)

        # 行0=今日
        self.lbl_today = tk.Label(frame, text="0", font=num_font, fg=self.FG_TODAY, bg=self.BG)
        self.lbl_today.grid(row=0, column=0, sticky="e")
        tk.Label(frame, text="/", font=sep_font, fg=self.FG_CAPTION, bg=self.BG)\
            .grid(row=0, column=1, padx=(3, 1))
        self.lbl_run_today = tk.Label(frame, text="0m", font=num_font, fg=self.FG_RUN, bg=self.BG)
        self.lbl_run_today.grid(row=0, column=2, sticky="w")

        # 行1=累計
        self.lbl_total = tk.Label(frame, text="0", font=num_font, fg=self.FG_TOTAL, bg=self.BG)
        self.lbl_total.grid(row=1, column=0, sticky="e")
        tk.Label(frame, text="/", font=sep_font, fg=self.FG_CAPTION, bg=self.BG)\
            .grid(row=1, column=1, padx=(3, 1))
        self.lbl_run_total = tk.Label(frame, text="0m", font=num_font, fg=self.FG_RUN, bg=self.BG)
        self.lbl_run_total.grid(row=1, column=2, sticky="w")

        # ドラッグ移動／右クリックで非表示（全要素にバインド）
        widgets = [root, frame] + list(frame.winfo_children())
        for w in widgets:
            w.bind("<Button-1>", self._start_move)
            w.bind("<B1-Motion>", self._on_move)
            w.bind("<ButtonRelease-1>", self._end_move)
            w.bind("<Button-3>", self._hide_via_widget)

        root.update_idletasks()
        self._place_initial()

        if not self.widget_visible:
            root.withdraw()

        self._tick()

    def _place_initial(self):
        root = self.tk_root
        w = root.winfo_width()
        h = root.winfo_height()
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x, y = self.cfg.get("x"), self.cfg.get("y")
        if x is None or y is None:
            x, y = sw - w - 24, 48           # 既定は右上
        x = max(0, min(int(x), sw - 40))     # 画面外に出ないようクランプ
        y = max(0, min(int(y), sh - 30))
        root.geometry("+{}+{}".format(x, y))

    def _start_move(self, e):
        self._drag = (e.x_root - self.tk_root.winfo_x(), e.y_root - self.tk_root.winfo_y())

    def _on_move(self, e):
        self.tk_root.geometry("+{}+{}".format(e.x_root - self._drag[0], e.y_root - self._drag[1]))

    def _end_move(self, e):
        self.cfg["x"] = self.tk_root.winfo_x()
        self.cfg["y"] = self.tk_root.winfo_y()
        save_config(self.cfg)

    def _hide_via_widget(self, e):
        self.widget_visible = False
        self.cfg["visible"] = False
        save_config(self.cfg)
        try:
            self.tk_root.withdraw()
        except tk.TclError:
            pass
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def _tick(self):
        """メインスレッドで定期実行。フラグに応じて表示/数値を反映する。"""
        if self._stop:
            try:
                self.tk_root.destroy()
            except tk.TclError:
                pass
            return
        try:
            mapped = bool(self.tk_root.winfo_viewable())
        except tk.TclError:
            mapped = False
        if self.widget_visible and not mapped:
            self.tk_root.deiconify()
            self.tk_root.attributes("-topmost", True)
        elif not self.widget_visible and mapped:
            self.tk_root.withdraw()
        if self.widget_visible:
            d, t = self._counts()
            self.lbl_today.config(text="{:,}".format(d))
            self.lbl_total.config(text="{:,}".format(t))
            rd, rt = self._run_seconds()
            self.lbl_run_today.config(text=format_duration(rd))
            self.lbl_run_total.config(text=format_duration(rt))
        self.tk_root.after(250, self._tick)

    def run(self):
        self.listener = keyboard.Listener(on_press=self.on_press, on_release=self.on_release)
        self.listener.start()
        threading.Thread(target=self.saver_loop, daemon=True).start()
        threading.Thread(target=self.tracker_loop, daemon=True).start()  # Claude起動時間の計測
        threading.Thread(target=self.icon.run, daemon=True).start()      # トレイは別スレッド
        self._build_widget()                                         # tk はメインスレッド
        try:
            self.tk_root.mainloop()
        except KeyboardInterrupt:
            self.quit(self.icon, None)


if __name__ == "__main__":
    KeyCounter().run()
