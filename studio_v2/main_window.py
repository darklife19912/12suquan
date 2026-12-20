#!/usr/bin/env python3
"""studio_v2/main_window.py - Cửa sổ chính DCV Game Factory Studio (CustomTkinter, dark mode mặc định).

Bố cục: THANH TRÊN (2 hàng) → 6 tab → THANH TRẠNG THÁI.
  Tab 1 AUTO PIPELINE : 3 cột — trái "input" | giữa "monitor" + "preview" | phải "claude" + "log" (các Slot để Bước 9–10 gắn widget)
  Tab 2 THỦ CÔNG      : mở DCV Studio thủ công (dcv_studio.py) và thư mục dữ liệu
  Tab 3–6             : CÂU HỎI · LỰA CHỌN · PROMPT INJECTION · MANUAL OVERRIDE (khung giữ chỗ cho tính năng Human-in-the-loop)

Quy tắc luồng: mọi lệnh gọi giao diện từ luồng nền PHẢI đi qua window.post(fn, *args).
Cửa sổ không biết về engine: nó gọi các phương thức tuỳ chọn của `controller` (start_factory, pause, resume, stop, save_checkpoint,
start_qwen, stop_qwen, open_config, open_runtime, set_claude_mode, copy_claude_bundle, sync_unity, make_manifest, build_apk,
is_busy, shutdown, switch_project). Thiếu phương thức nào thì hiện thông báo "chưa nối engine" thay vì lỗi.
"""
import json, os, queue, subprocess, sys, time
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_runner as qr
from studio_v2 import theme as T
from studio_v2.theme import color, font

TABS = [("auto", "AUTO PIPELINE"), ("manual", "THỦ CÔNG"), ("questions", "CÂU HỎI"), ("choices", "LỰA CHỌN"),
        ("inject", "PROMPT INJECTION"), ("override", "MANUAL OVERRIDE")]
PLACEHOLDERS = {
    "questions": ("Chưa có câu hỏi nào", "Khi một Agent cần thông tin mà nó không tự quyết được (thiếu dữ liệu, luật mâu thuẫn, cần ảnh tham chiếu…), câu hỏi sẽ hiện ở đây để bạn trả lời.\nTính năng này thuộc giai đoạn Human-in-the-loop."),
    "choices": ("Chưa có lựa chọn nào cần bạn quyết", "Khi Agent có nhiều phương án hợp lệ, các phương án A/B/C kèm tác động sẽ hiện ở đây. Quá hạn mà bạn chưa chọn thì dùng phương án được đề xuất."),
    "inject": ("Chưa có chỉ dẫn bổ sung", "Tại đây bạn có thể gửi chỉ dẫn riêng cho một Agent/task (ưu tiên hơn prompt mặc định, nhưng không được vượt luật cứng)."),
    "override": ("Chưa có dữ liệu nhập tay", "Tại đây bạn có thể tự nhập hoặc sửa dữ liệu (nhân vật, kỹ năng, trang bị, âm thanh, hình ảnh); dữ liệu nhập tay luôn được ưu tiên hơn dữ liệu tự sinh."),
}


class Slot(ctk.CTkFrame):
    """Một ô có tiêu đề; Bước 9–10 tạo widget với parent=slot.body rồi gọi slot.mount(widget)."""

    def __init__(self, parent, title, hint=""):
        super().__init__(parent, fg_color=color("panel"), corner_radius=10, border_width=1, border_color=color("border"))
        self.grid_rowconfigure(1, weight=1); self.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(self, fg_color=color("panel_alt"), corner_radius=8, height=30)
        head.grid(row=0, column=0, sticky="ew", padx=6, pady=(6, 0))
        self.title_label = ctk.CTkLabel(head, text=title, font=font(12, True), text_color=color("muted"))
        self.title_label.pack(side="left", padx=10, pady=3)
        self.tools = ctk.CTkFrame(head, fg_color="transparent", width=1, height=1)   # chỗ gắn nút nhỏ ở góc phải tiêu đề (frame rỗng mặc định cao 200px nên phải ép nhỏ)
        self.tools.pack(side="right", padx=6)
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
        self.body.grid_rowconfigure(0, weight=1); self.body.grid_columnconfigure(0, weight=1)
        self._ph = ctk.CTkLabel(self.body, text=hint, font=font(12), text_color=color("muted"), justify="center", wraplength=300)
        self._ph.grid(row=0, column=0)

    def mount(self, widget):
        """Gắn widget vào ô và bỏ dòng giữ chỗ."""
        self._ph.grid_forget()
        widget.grid(row=0, column=0, sticky="nsew")

    def set_hint(self, text):
        """Đổi dòng giữ chỗ (khi chưa gắn widget)."""
        self._ph.configure(text=text)


class Toasts:
    """Thông báo nổi góc phải dưới, tự tắt sau vài giây, bấm để đóng."""

    def __init__(self, root):
        self.root, self.items = root, []

    def show(self, text, kind="info", seconds=5):
        """Hiện một thông báo; kind: info|ok|warn|bad."""
        accent = {"info": "info", "ok": "ok", "warn": "warn", "bad": "bad"}.get(kind, "info")
        f = ctk.CTkFrame(self.root, fg_color=color("panel_alt"), corner_radius=10, border_width=2, border_color=color(accent))
        lab = ctk.CTkLabel(f, text=text, font=font(12), text_color=color("text"), justify="left", wraplength=340)
        lab.pack(padx=14, pady=10)
        for w in (f, lab): w.bind("<Button-1>", lambda e, fr=f: self.dismiss(fr))
        self.items.append(f); self._layout()
        self.root.after(int(seconds * 1000), lambda fr=f: self.dismiss(fr))

    def dismiss(self, f):
        """Đóng một thông báo nếu còn."""
        if f in self.items:
            self.items.remove(f); f.destroy(); self._layout()

    def _layout(self):
        y = 52
        for f in reversed(self.items):
            f.place(relx=1.0, rely=1.0, x=-18, y=-y, anchor="se"); f.lift()
            y += f.winfo_reqheight() + 10


class MainWindow(ctk.CTk):
    """Cửa sổ chính. Dùng: w = MainWindow(controller, cfg); w.mainloop()."""

    def __init__(self, controller=None, cfg=None, theme=None):
        cfg = cfg or qr.load_config()
        theme = theme or self._read_prefs(cfg).get("theme", "dark")   # không chỉ định thì dùng lựa chọn đã lưu lần trước
        T.apply_theme(theme)
        super().__init__(fg_color=color("bg"))
        self.ctl, self.cfg = controller, cfg
        self.title("DCV Game Factory Studio — Đại Cồ Việt: Vạn Thắng Vương")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(T.MIN_W, sw), min(T.MIN_H, sh - 70)      # màn hình nhỏ hơn 1440×900 vẫn mở được; panel cuộn
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}"); self.minsize(min(1280, w), min(760, h))
        self._q = queue.Queue()
        self.prefs = self._load_prefs()
        self.slots, self.tab_frames, self._badges = {}, {}, {k: 0 for k, _ in TABS}
        self.running = self.paused = False
        self.toasts = Toasts(self)
        self.grid_rowconfigure(1, weight=1); self.grid_columnconfigure(0, weight=1)
        self._build_topbar(); self._build_tabs(); self._build_statusbar(); self._bind_keys()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._drain)

    # ------------------------------------------------------------ Tiện ích luồng & gọi controller
    def post(self, fn, *args, **kw):
        """Đưa một lệnh giao diện vào hàng đợi (an toàn từ luồng nền)."""
        self._q.put((fn, args, kw))

    def _drain(self):
        try:
            while True:
                fn, a, k = self._q.get_nowait()
                try: fn(*a, **k)
                except Exception as e:  # noqa
                    print("Lỗi giao diện:", e, file=sys.stderr)
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def call(self, name, *args):
        """Gọi controller.<name>; chưa nối thì báo cho người dùng."""
        fn = getattr(self.ctl, name, None)
        if fn is None:
            self.toast(f"Chưa nối engine cho thao tác '{name}' (chế độ xem thử).", "warn")
            return None
        try:
            return fn(*args)
        except Exception as e:  # noqa
            self.toast(f"Lỗi khi {name}: {e}", "bad", 8)

    def toast(self, text, kind="info", seconds=5):
        """Hiện thông báo; kèm tiếng bíp (Windows) nếu bật âm thanh."""
        self.toasts.show(text, kind, seconds)
        if self.prefs.get("sound") and os.name == "nt":
            try:
                import winsound; winsound.MessageBeep()
            except Exception:  # noqa
                pass

    # ------------------------------------------------------------ Cài đặt giao diện lưu lại
    @staticmethod
    def _read_prefs(cfg):
        try:
            return json.loads((qr.resolve(cfg, "workspace") / "state" / "ui_prefs.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"theme": "dark", "sound": False}

    def _prefs_path(self):
        return qr.resolve(self.cfg, "workspace") / "state" / "ui_prefs.json"

    def _load_prefs(self):
        return self._read_prefs(self.cfg)

    def save_prefs(self):
        """Ghi lựa chọn giao diện (sáng/tối, âm thanh)."""
        try:
            p = self._prefs_path(); p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self.prefs, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------ THANH TRÊN
    def _btn(self, parent, text, cmd, kind="neutral", width=96, **kw):
        base = {"neutral": ("neutral", "neutral_h", "text"), "primary": ("primary", "primary_h", None), "danger": ("danger", "danger_h", None)}[kind]
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=32, font=font(12, kind != "neutral"), fg_color=color(base[0]),
                             hover_color=color(base[1]), text_color=color(base[2]) if base[2] else "#FFFFFF", corner_radius=8, **kw)

    def _build_topbar(self):
        bar = ctk.CTkFrame(self, fg_color=color("panel"), corner_radius=0, border_width=0)
        bar.grid(row=0, column=0, sticky="ew")
        r1 = ctk.CTkFrame(bar, fg_color="transparent"); r1.pack(fill="x", padx=12, pady=(8, 2))
        ctk.CTkLabel(r1, text="◆ DCV Factory", font=font(18, True), text_color=color("accent")).pack(side="left", padx=(0, 14))
        self.project_var = ctk.StringVar(value=self.cfg["project"]["name"])
        ctk.CTkLabel(r1, text="Dự án:", font=font(12), text_color=color("muted")).pack(side="left")
        self.project_menu = ctk.CTkOptionMenu(r1, variable=self.project_var, values=[self.cfg["project"]["name"]], width=150, height=30, font=font(12),
                                              command=lambda v: self.call("switch_project", v), fg_color=color("neutral"), button_color=color("neutral_h"), text_color=color("text"))
        self.project_menu.pack(side="left", padx=(4, 16))
        self.qwen_dot = ctk.CTkLabel(r1, text="●", font=font(20), text_color=color("bad")); self.qwen_dot.pack(side="left")
        self.qwen_label = ctk.CTkLabel(r1, text="Qwen4: chưa chạy", font=font(12, True), text_color=color("text")); self.qwen_label.pack(side="left", padx=(4, 14))
        self.btn_qstart = self._btn(r1, "Khởi động Qwen", lambda: self.call("start_qwen"), width=120); self.btn_qstart.pack(side="left", padx=3)
        self.btn_qstop = self._btn(r1, "Dừng Qwen", lambda: self.call("stop_qwen"), width=90); self.btn_qstop.pack(side="left", padx=3)
        self._btn(r1, "Cấu hình", lambda: self.call("open_config"), width=80).pack(side="left", padx=3)
        self._btn(r1, "Thư mục Runtime", lambda: self.call("open_runtime"), width=120).pack(side="left", padx=3)
        self.claude_var = ctk.BooleanVar(value=False)
        ctk.CTkSwitch(r1, text="Chế độ Claude Escalation", variable=self.claude_var, font=font(12), command=lambda: self.call("set_claude_mode", self.claude_var.get())).pack(side="left", padx=(14, 0))
        self.theme_var = ctk.BooleanVar(value=ctk.get_appearance_mode() == "Dark")
        ctk.CTkSwitch(r1, text="Tối", variable=self.theme_var, font=font(12), width=70, command=self._toggle_theme).pack(side="right")
        r2 = ctk.CTkFrame(bar, fg_color="transparent"); r2.pack(fill="x", padx=12, pady=(2, 8))
        self.btn_run = self._btn(r2, "▶  CHẠY TOÀN BỘ NHÀ MÁY", lambda: self.call("start_factory"), "primary", 230, ); self.btn_run.configure(height=38, font=font(13, True)); self.btn_run.pack(side="left")
        self.btn_pause = self._btn(r2, "⏸ Tạm dừng", self._toggle_pause, width=120, state="disabled"); self.btn_pause.configure(height=38); self.btn_pause.pack(side="left", padx=8)
        self.btn_stop = self._btn(r2, "⏹ Dừng khẩn cấp", lambda: self.call("stop"), "danger", 140, state="disabled"); self.btn_stop.configure(height=38); self.btn_stop.pack(side="left")
        self.stage_label = ctk.CTkLabel(r2, text="Sẵn sàng. Chọn Kịch bản ở tab AUTO PIPELINE rồi bấm CHẠY.", font=font(12), text_color=color("muted"), anchor="w")
        self.stage_label.pack(side="left", padx=18, fill="x", expand=True)
        self.res_label = ctk.CTkLabel(r2, text="RAM trống: —   VRAM trống: —   Luồng: 0", font=font(11), text_color=color("muted")); self.res_label.pack(side="right", padx=6)

    def _toggle_theme(self):
        mode = "dark" if self.theme_var.get() else "light"
        self.prefs["theme"] = mode; self.save_prefs(); T.apply_theme(mode)

    def _toggle_pause(self):
        self.call("resume" if self.paused else "pause")

    # ------------------------------------------------------------ TAB
    def _build_tabs(self):
        wrap = ctk.CTkFrame(self, fg_color="transparent"); wrap.grid(row=1, column=0, sticky="nsew", padx=10, pady=(8, 4))
        wrap.grid_rowconfigure(1, weight=1); wrap.grid_columnconfigure(0, weight=1)
        self.tab_bar = ctk.CTkFrame(wrap, fg_color="transparent", height=36)
        self.tab_bar.grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.tab_btns = {}
        for key, title in TABS:
            b = ctk.CTkButton(self.tab_bar, text=title, height=34, width=130, corner_radius=8, font=font(12, True), command=lambda k=key: self.show_tab(k))
            b.pack(side="left", padx=(0, 6)); self.tab_btns[key] = b
        host = ctk.CTkFrame(wrap, fg_color="transparent"); host.grid(row=1, column=0, sticky="nsew")
        host.grid_rowconfigure(0, weight=1); host.grid_columnconfigure(0, weight=1)
        for key, _ in TABS:
            f = ctk.CTkFrame(host, fg_color="transparent"); f.grid(row=0, column=0, sticky="nsew"); self.tab_frames[key] = f
        self._build_tab_auto(self.tab_frames["auto"]); self._build_tab_manual(self.tab_frames["manual"])
        for key in ("questions", "choices", "inject", "override"): self._build_placeholder(self.tab_frames[key], *PLACEHOLDERS[key])
        self.show_tab("auto")

    def _label_of(self, key):
        title = dict(TABS)[key]; n = self._badges.get(key, 0)
        return f"{title} ({n})" if n else title

    def show_tab(self, key):
        """Chuyển sang tab theo khoá (auto, manual, questions, choices, inject, override)."""
        self._cur = key; self.tab_frames[key].tkraise()
        for k, b in self.tab_btns.items():
            on = k == key
            b.configure(text=self._label_of(k), fg_color=color("accent") if on else color("panel_alt"), hover_color=color("accent") if on else color("neutral_h"),
                        text_color=("#FFFFFF", "#1B1E24") if on else color("text"))

    def set_badge(self, key, n):
        """Hiện số lượng chờ xử lý trên tiêu đề tab (ví dụ CÂU HỎI (2))."""
        self._badges[key] = n
        self.show_tab(getattr(self, "_cur", "auto"))

    def _build_tab_auto(self, tab):
        tab.grid_rowconfigure(0, weight=3, uniform="r"); tab.grid_rowconfigure(1, weight=4, uniform="r")
        tab.grid_columnconfigure(0, weight=0, minsize=350); tab.grid_columnconfigure(1, weight=1); tab.grid_columnconfigure(2, weight=0, minsize=430)
        def slot(name, title, hint, r, c, rs=1):
            s = Slot(tab, title, hint); s.grid(row=r, column=c, rowspan=rs, sticky="nsew", padx=4, pady=4); self.slots[name] = s
        slot("input", "KHU NHẬP LIỆU (INPUT WORKSHOP)", "Kéo thả Kịch bản.txt vào đây\nhoặc bấm Chọn tệp…", 0, 0, 2)
        slot("monitor", "BĂNG CHUYỀN 7 TRẠM", "Chưa chạy. Bấm ▶ CHẠY TOÀN BỘ NHÀ MÁY\nđể xem tiến độ từng trạm và từng task.", 0, 1)
        slot("preview", "XEM TRƯỚC TÀI NGUYÊN", "Chương & thoại · Bản đồ 12×10 · Nhân vật · Mã Unity · Dự báo kết thúc\nsẽ hiện ở đây khi có dữ liệu.", 1, 1)
        slot("claude", "GÓI CLAUDE", "Khi một task thất bại sau 3 vòng,\nGói Claude gọn sẽ hiện ở đây để bạn copy.", 0, 2)
        slot("log", "NHẬT KÝ", "Nhật ký thời gian thực sẽ hiện ở đây.", 1, 2)

    def _build_tab_manual(self, tab):
        panel = ctk.CTkScrollableFrame(tab, fg_color=color("panel"), corner_radius=10, border_width=1, border_color=color("border"))
        panel.pack(fill="both", expand=True, padx=4, pady=4)
        ctk.CTkLabel(panel, text="Chế độ thủ công", font=font(18, True), text_color=color("text")).pack(anchor="w", padx=20, pady=(20, 4))
        ctk.CTkLabel(panel, justify="left", font=font(13), text_color=color("muted"), wraplength=900,
                     text=("Dùng khi bạn muốn tự điều khiển từng bước: chọn prompt, điền biến, copy sang Qwen4/Claude rồi dán kết quả về.\n"
                           "DCV Studio thủ công chạy trong cửa sổ riêng (dcv_studio.py) và dùng chung thư mục Data/, Prompts/ với nhà máy tự động.")).pack(anchor="w", padx=20, pady=(0, 16))
        row = ctk.CTkFrame(panel, fg_color="transparent"); row.pack(anchor="w", padx=20, pady=4)
        self._btn(row, "Mở DCV Studio thủ công", self.open_manual_studio, "primary", 210).pack(side="left", padx=(0, 8))
        for label, key in (("Mở thư mục Prompts", "prompts"), ("Mở thư mục Data", "data"), ("Mở thư mục Workspace", "workspace")):
            self._btn(row, label, lambda k=key: self.open_folder(k), width=170).pack(side="left", padx=4)
        self.manual_status = ctk.CTkLabel(panel, text="", font=font(12), text_color=color("muted")); self.manual_status.pack(anchor="w", padx=20, pady=12)

    def _build_placeholder(self, tab, title, text):
        card = ctk.CTkFrame(tab, fg_color=color("panel"), corner_radius=10, border_width=1, border_color=color("border")); card.pack(fill="both", expand=True, padx=4, pady=4)
        inner = ctk.CTkFrame(card, fg_color="transparent"); inner.place(relx=0.5, rely=0.42, anchor="center")
        ctk.CTkLabel(inner, text="◇", font=font(44), text_color=color("muted")).pack()
        ctk.CTkLabel(inner, text=title, font=font(18, True), text_color=color("text")).pack(pady=(6, 4))
        ctk.CTkLabel(inner, text=text, font=font(13), text_color=color("muted"), justify="center", wraplength=620).pack()

    # ------------------------------------------------------------ Mở thư mục / cửa sổ thủ công
    def open_folder(self, key):
        """Mở thư mục dự án trong trình quản lý file của hệ điều hành."""
        p = qr.resolve(self.cfg, key if key in self.cfg["paths"] else key)
        p.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt": os.startfile(str(p))     # noqa
            elif sys.platform == "darwin": subprocess.Popen(["open", str(p)])
            else: subprocess.Popen(["xdg-open", str(p)])
        except Exception as e:  # noqa
            self.toast(f"Không mở được {p}: {e}", "bad")

    def open_manual_studio(self):
        """Chạy dcv_studio.py (giao diện thủ công cũ) ở tiến trình riêng, không làm đơ cửa sổ này."""
        script = qr.project_root(self.cfg) / "dcv_studio.py"
        if not script.exists(): script = ROOT / "dcv_studio.py"
        if not script.exists():
            self.manual_status.configure(text="Không thấy dcv_studio.py cạnh dự án.", text_color=color("bad")); return
        subprocess.Popen([sys.executable, str(script)], cwd=str(script.parent))
        self.manual_status.configure(text="Đã mở DCV Studio thủ công trong cửa sổ riêng.", text_color=color("ok"))

    # ------------------------------------------------------------ THANH TRẠNG THÁI
    def _build_statusbar(self):
        bar = ctk.CTkFrame(self, fg_color=color("panel"), corner_radius=0); bar.grid(row=2, column=0, sticky="ew")
        row = ctk.CTkFrame(bar, fg_color="transparent"); row.pack(fill="x", padx=12, pady=8)
        self.unity_label = ctk.CTkLabel(row, text="UnityProject: —", font=font(11), text_color=color("muted")); self.unity_label.pack(side="left")
        self.count_label = ctk.CTkLabel(row, text="Chương đạt 0/0 · Map đạt 0/0", font=font(12, True), text_color=color("text")); self.count_label.pack(side="left", padx=18)
        self._btn(row, "Build APK Android", lambda: self.call("build_apk"), "primary", 150).pack(side="right")
        self._btn(row, "Sinh chapters_manifest", lambda: self.call("make_manifest"), width=160).pack(side="right", padx=6)
        self._btn(row, "Đồng bộ vào Unity", lambda: self.call("sync_unity"), width=140).pack(side="right")
        self.total_pct = ctk.CTkLabel(row, text="0%", font=font(12, True), text_color=color("text"), width=44); self.total_pct.pack(side="right", padx=(8, 14))
        self.total_bar = ctk.CTkProgressBar(row, width=230, height=12, progress_color=color("accent"), fg_color=color("panel_alt")); self.total_bar.set(0); self.total_bar.pack(side="right")

    # ------------------------------------------------------------ API cho bridge (Bước 11)
    def set_qwen(self, state, tok_s=None):
        """Đèn trạng thái Qwen4: ready|busy|loading|down kèm tok/s thực tế."""
        label, key = T.QWEN_STATES.get(state, ("Không rõ", "muted"))
        self.qwen_dot.configure(text_color=color(key))
        self.qwen_label.configure(text=f"Qwen4: {label}" + (f" · {tok_s:.1f} tok/s" if tok_s else ""))
        self.btn_qstart.configure(state="disabled" if state in ("ready", "busy", "loading") else "normal")
        self.btn_qstop.configure(state="normal" if state in ("ready", "busy", "loading") else "disabled")

    def set_pipeline_state(self, running, paused=False):
        """Bật/tắt nút điều khiển theo trạng thái nhà máy."""
        self.running, self.paused = running, paused
        self.btn_run.configure(state="disabled" if running else "normal")
        self.btn_pause.configure(state="normal" if running else "disabled", text="▶ Tiếp tục" if paused else "⏸ Tạm dừng")
        self.btn_stop.configure(state="normal" if running else "disabled")

    def set_stage_text(self, text):
        """Dòng trạng thái ngắn ở thanh trên (ví dụ: Trạm 2/7 · Qwen4 đang viết ch_a1_01…)."""
        self.stage_label.configure(text=text)

    def set_progress(self, fraction):
        """Thanh tiến trình tổng (0–1)."""
        f = max(0.0, min(1.0, fraction)); self.total_bar.set(f); self.total_pct.configure(text=f"{int(f * 100)}%")

    def set_counts(self, ch_pass, ch_total, map_pass, map_total):
        """Số chương/map đã đạt."""
        self.count_label.configure(text=f"Chương đạt {ch_pass}/{ch_total} · Map đạt {map_pass}/{map_total}")

    def set_resources(self, ram_free_gb=None, vram_free_gb=None, parallel=None):
        """RAM/VRAM còn trống và số task chạy song song."""
        f = lambda v: "—" if v is None else f"{v:.1f} GB"
        self.res_label.configure(text=f"RAM trống: {f(ram_free_gb)}   VRAM trống: {f(vram_free_gb)}   Luồng: {parallel if parallel is not None else 0}")

    def set_unity_path(self, path):
        """Hiện đường dẫn UnityProject."""
        s = str(path); self.unity_label.configure(text="UnityProject: " + (s if len(s) < 60 else "…" + s[-58:]))

    def set_projects(self, names):
        """Danh sách dự án trong ô chọn."""
        self.project_menu.configure(values=list(names))

    # ------------------------------------------------------------ Phím tắt & đóng
    def _bind_keys(self):
        keys = {"r": lambda: self.call("start_factory"), "s": lambda: self.call("save_checkpoint"), "q": lambda: self.show_tab("questions"),
                "l": lambda: self.show_tab("choices"), "p": lambda: self.show_tab("inject"), "m": lambda: self.show_tab("override")}
        for k, fn in keys.items():
            for kk in (k, k.upper()):
                self.bind_all(f"<Control-{kk}>", lambda e, f=fn: self._shortcut(f))
        for kk in ("C", "c"):
            self.bind_all(f"<Control-Shift-{kk}>", lambda e: self._shortcut(lambda: self.call("copy_claude_bundle")))

    @staticmethod
    def _shortcut(fn):
        fn()
        return "break"

    def _on_close(self):
        busy = False
        try: busy = bool(self.call("is_busy"))
        except Exception: pass  # noqa
        if busy and not messagebox.askyesno("Nhà máy đang chạy", "Nhà máy vẫn đang chạy.\nDừng ngay, lưu tiến độ rồi thoát?\n(Lần sau bạn có thể chạy tiếp, không phải làm lại từ đầu.)"):
            return
        self.call("shutdown")
        self.destroy()


def demo():
    """Chạy cửa sổ ở chế độ xem thử (không engine). Tuỳ chọn: --light, --shot đường_dẫn.png (chụp rồi thoát)."""
    argv = sys.argv[1:]
    w = MainWindow(None, qr.load_config(), "light" if "--light" in argv else "dark")
    w.set_qwen("ready", 11.4); w.set_resources(21.3, 8.4, 3); w.set_counts(3, 15, 3, 15); w.set_progress(0.2)
    w.set_unity_path(r"E:\AI\Games\12suquan\UnityProject"); w.set_stage_text("Trạm 2/7 · Qwen4 đang viết ch_a1_02…")
    w.set_badge("questions", 2); w.set_badge("choices", 1)
    w.toast("Có 2 câu hỏi mới từ Agent bản đồ.", "warn", 60); w.toast("Trạm 1 đạt: 11 nhân vật.", "ok", 60)
    if "--shot" in argv:
        out = argv[argv.index("--shot") + 1]
        def shot():
            from PIL import ImageGrab
            w.update_idletasks(); w.update()
            x, y, ww, hh = w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()
            ImageGrab.grab(bbox=(x, y, x + ww, y + hh)).save(out); w.destroy()
        w.after(1800, shot)
    w.mainloop()


if __name__ == "__main__":
    demo()
