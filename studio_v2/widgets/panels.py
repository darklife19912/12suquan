#!/usr/bin/env python3
"""studio_v2/widgets/panels.py - Các bảng gắn vào Slot: nhập liệu, băng chuyền, xem trước, Gói Claude, nhật ký."""
from pathlib import Path
from tkinter import filedialog, ttk
import customtkinter as ctk
from studio_v2 import theme as T

_tk_color = T.resolve


def _box(parent, **kw):
    return ctk.CTkTextbox(parent, font=T.font(11, mono=True), wrap="word", fg_color=T.color("panel_alt"), **kw)


def _set(box, text):
    box.delete("1.0", "end"); box.insert("1.0", text)


def _btn(parent, text, cmd, **kw):
    return ctk.CTkButton(parent, text=text, command=cmd, height=28, font=T.font(11), **kw)


class InputPanel(ctk.CTkScrollableFrame):
    """Chọn kịch bản, số luồng và phạm vi chạy."""

    def __init__(self, parent, ctl):
        super().__init__(parent, fg_color="transparent")
        self.ctl = ctl
        self.info = ctk.CTkLabel(self, text="", font=T.font(12), justify="left", wraplength=290, anchor="w"); self.info.pack(fill="x", pady=4)
        _btn(self, "Chọn kịch bản…", self.choose).pack(fill="x", pady=2)
        for label, key, values in (("Luồng Qwen (LLM)", "max_llm_parallel", ["1", "2"]), ("Luồng CPU", "max_cpu_parallel", [str(i) for i in range(1, 9)])):
            ctk.CTkLabel(self, text=label, font=T.font(11), anchor="w").pack(fill="x", pady=(8, 0))
            m = ctk.CTkOptionMenu(self, values=values, command=lambda v, k=key: ctl.set_parallel(k, int(v))); m.set(str(ctl.cfg["pipeline"][key])); m.pack(fill="x")
        ctk.CTkLabel(self, text="Chạy lại từ trạm", font=T.font(11), anchor="w").pack(fill="x", pady=(10, 0))
        self.station = ctk.CTkOptionMenu(self, values=["s1", "s2", "s3", "s4", "s5", "s6", "s7"]); self.station.pack(fill="x")
        _btn(self, "Đặt lại trạm này (và phần phụ thuộc)", lambda: ctl.reset_station(self.station.get())).pack(fill="x", pady=4)
        self.refresh()

    def refresh(self):
        p = self.ctl.source_path()
        if p.exists():
            text = p.read_text(encoding="utf-8-sig", errors="replace")
            self.info.configure(text=f"Kịch bản: {p.name}\n{len(text):,} ký tự · {len(text.splitlines())} dòng")
        else:
            self.info.configure(text=f"Chưa có kịch bản: {p.name}\nDữ liệu sẵn có trong Data/ vẫn dùng được.")

    def choose(self):
        f = filedialog.askopenfilename(filetypes=[("Văn bản", "*.txt *.md")])
        if f: self.ctl.set_source(f); self.refresh()


class MonitorPanel(ctk.CTkFrame):
    """Bảng task theo trạm và trạng thái."""

    def __init__(self, parent, ctl, on_select):
        super().__init__(parent, fg_color="transparent")
        self.ctl, self.on_select = ctl, on_select
        bar = ctk.CTkFrame(self, fg_color="transparent"); bar.pack(fill="x")
        self.flt = ctk.CTkOptionMenu(bar, width=150, values=["Tất cả"] + list(T.STATUS), command=lambda v: self.refresh()); self.flt.pack(side="left")
        _btn(bar, "Chạy lại task", self.retry, width=110).pack(side="left", padx=6)
        self.summary = ctk.CTkLabel(bar, text="", font=T.font(11)); self.summary.pack(side="left", padx=8)
        st = ttk.Style(); st.theme_use("clam")
        st.configure("DCV.Treeview", background=_tk_color("panel_alt"), fieldbackground=_tk_color("panel_alt"), foreground=_tk_color("text"), rowheight=22, borderwidth=0)
        st.configure("DCV.Treeview.Heading", background=_tk_color("neutral"), foreground=_tk_color("text"))
        self.tree = ttk.Treeview(self, columns=("station", "status", "try", "note"), style="DCV.Treeview", height=8)
        for c, t, w in (("#0", "Task", 210), ("station", "Trạm", 80), ("status", "Trạng thái", 110), ("try", "Lần", 40), ("note", "Ghi chú", 260)):
            self.tree.heading(c, text=t); self.tree.column(c, width=w, stretch=c == "note")
        for name in T.STATUS:
            self.tree.tag_configure(name, foreground=_tk_color(T.status_style(name)[1]))
        sb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview); self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); self.tree.pack(fill="both", expand=True, pady=(6, 0))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.selected() and self.on_select(self.selected()))

    def selected(self):
        s = self.tree.selection()
        return s[0] if s else None

    def refresh(self):
        keep, want = self.selected(), self.flt.get()
        rows = self.ctl.task_rows()
        self.tree.delete(*self.tree.get_children())
        for r in rows:
            if want != "Tất cả" and r["status"] != want: continue
            self.tree.insert("", "end", iid=r["id"], text=r["id"], tags=(r["status"],),
                             values=(T.STATION_NAMES.get(r["station"], r["station"]), T.status_style(r["status"])[0], r["attempts"], r["note"]))
        if keep and self.tree.exists(keep): self.tree.selection_set(keep)
        self.summary.configure(text=f"{sum(r['status'] == 'PASS' for r in rows)}/{len(rows)} đạt · {sum(r['status'] == 'RUNNING' for r in rows)} đang chạy")

    def retry(self):
        if self.selected(): self.ctl.retry_task(self.selected())


class PreviewPanel(ctk.CTkFrame):
    """Xem lỗi và file đầu ra của task đang chọn."""

    def __init__(self, parent, ctl):
        super().__init__(parent, fg_color="transparent")
        self.ctl = ctl
        _btn(self, "Chạy validate.py", ctl.run_validate, width=130).pack(anchor="w")
        self.box = _box(self); self.box.pack(fill="both", expand=True, pady=(6, 0))

    def show(self, text):
        _set(self.box, text)


class ClaudePanel(ctk.CTkFrame):
    """Gói Claude và ô dán bản vá."""

    def __init__(self, parent, ctl):
        super().__init__(parent, fg_color="transparent")
        self.ctl, self.task_id = ctl, None
        self.title = ctk.CTkLabel(self, text="Chưa có task cần Claude", font=T.font(11), anchor="w"); self.title.pack(fill="x")
        self.bundle = _box(self, height=70); self.bundle.pack(fill="both", expand=True)
        _btn(self, "Copy gửi Claude", ctl.copy_claude_bundle).pack(fill="x", pady=3)
        ctk.CTkLabel(self, text="Dán phản hồi của Claude:", font=T.font(11), anchor="w").pack(fill="x")
        self.patch = _box(self, height=60); self.patch.pack(fill="both", expand=True)
        _btn(self, "Áp dụng & chạy tiếp", self.apply).pack(fill="x", pady=3)

    def show(self, task_id, text):
        self.task_id = task_id
        self.title.configure(text=f"Task: {task_id}" if task_id else "Chưa có task cần Claude"); _set(self.bundle, text)

    def apply(self):
        text = self.patch.get("1.0", "end").strip()
        if self.task_id and text: self.ctl.apply_patch(self.task_id, text)


class LogPanel(ctk.CTkFrame):
    """Nhật ký thời gian thực (giữ 500 dòng cuối)."""

    def __init__(self, parent):
        super().__init__(parent, fg_color="transparent")
        self.box = _box(self); self.box.pack(fill="both", expand=True)

    def add(self, line):
        self.box.insert("end", line + "\n")
        n = int(self.box.index("end-1c").split(".")[0])
        if n > 500: self.box.delete("1.0", f"{n - 500}.0")
        self.box.see("end")
