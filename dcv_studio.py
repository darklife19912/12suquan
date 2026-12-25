#!/usr/bin/env python3
"""DCV Studio - Giai doan 2 (che do Dan tay). Chay: python dcv_studio.py  (Python 3.9+, chi dung thu vien chuan).
Thu muc du an = thu muc chua file nay: Prompts/*.txt, Data/..., validate.py"""
import json, queue, re, subprocess, sys, threading, tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import qwen_client as qc

ROOT = Path(__file__).resolve().parent
PROMPTS, DATA = ROOT / "Prompts", ROOT / "Data"
STEPS = [("1 Nhân vật & Thoại", "char"), ("2 Bản đồ", "map"), ("3 Lựa chọn", "choice"),
         ("4 Chương", "chapter"), ("5 Code Unity", "code"), ("6 QA / Nghiệm thu", "qa"), ("7 Xuất Unity", "export")]
EFFORT = ["off", "low", "high", "xhigh"]
# loai file -> (thu muc, regex id)
KINDS = {"chapter": ("chapters", r"^ch_a[1-5]_[0-9]{2}$"), "map": ("maps", r"^map_a[1-5]_[0-9]{2}$")}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("DCV Studio — Đại Cồ Việt: Vạn Thắng Vương")
        self.geometry("1360x780"); self.minsize(1100, 640)
        self.vars = {}
        self.issues_text = ""
        self.q = queue.Queue()
        try: self.cfg = qc.load_cfg()
        except qc.QwenError as e: self.cfg = dict(qc.DEFAULTS); messagebox.showwarning("Cấu hình", str(e))
        PROMPTS.mkdir(exist_ok=True)
        self._menu(); self._ui()
        self.steps.selection_set(0)
        self.on_step(); self.after(150, self._poll); self._mode_label()

    # ---------- UI ----------
    def _ui(self):
        left = ttk.Frame(self, padding=6); left.pack(side="left", fill="y")
        ttk.Label(left, text="QUY TRÌNH", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.steps = tk.Listbox(left, width=22, height=8, font=("Segoe UI", 11), exportselection=False)
        for s, _ in STEPS: self.steps.insert("end", s)
        self.steps.pack(fill="y"); self.steps.bind("<<ListboxSelect>>", lambda e: self.on_step())
        ttk.Button(left, text="Kiểm tra toàn bộ", command=self.run_validate).pack(fill="x", pady=(14, 2))
        ttk.Button(left, text="Gói Claude (copy)", command=self.claude_pack).pack(fill="x", pady=2)
        ttk.Button(left, text="Đồng bộ vào Unity…", command=self.sync_unity).pack(fill="x", pady=2)

        mid = ttk.Frame(self, padding=6); mid.pack(side="left", fill="both", expand=True)
        bar = ttk.Frame(mid); bar.pack(fill="x")
        ttk.Label(bar, text="Prompt:").pack(side="left")
        self.pcombo = ttk.Combobox(bar, width=28, state="readonly"); self.pcombo.pack(side="left", padx=4)
        self.pcombo.bind("<<ComboboxSelected>>", lambda e: self.load_tpl())
        ttk.Label(bar, text="Effort:").pack(side="left", padx=(10, 0))
        self.effort = ttk.Combobox(bar, values=EFFORT, width=7, state="readonly"); self.effort.set("high"); self.effort.pack(side="left", padx=4)
        ttk.Button(bar, text="Lưu template", command=self.save_tpl).pack(side="right")
        self.tpl = tk.Text(mid, width=60, height=9, wrap="word", font=("Consolas", 10)); self.tpl.pack(fill="x", pady=4)
        self.form = ttk.LabelFrame(mid, text="Biến đầu vào ({{...}} tự nhận từ template)", padding=4); self.form.pack(fill="both", expand=True)
        self.tpl.bind("<KeyRelease>", lambda e: self.rebuild_form())
        b = ttk.Frame(mid); b.pack(fill="x", pady=4)
        ttk.Button(b, text="Tạo prompt + Copy", command=self.build_copy).pack(side="left")
        ttk.Button(b, text="Gửi Qwen4 ▶", command=self.send_qwen).pack(side="left", padx=6)
        self.info = ttk.Label(b, text=""); self.info.pack(side="left", padx=10)

        right = ttk.Frame(self, padding=6); right.pack(side="left", fill="both", expand=False)
        ttk.Label(right, text="DÁN KẾT QUẢ TỪ QWEN4", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.result = tk.Text(right, width=48, height=18, wrap="none", font=("Consolas", 10)); self.result.pack(fill="both", expand=True)
        rb = ttk.Frame(right); rb.pack(fill="x", pady=4)
        ttk.Button(rb, text="Kiểm tra JSON", command=self.check_json).pack(side="left")
        ttk.Button(rb, text="Lưu vào Data", command=self.save_result).pack(side="left", padx=6)
        ttk.Label(right, text="TRẠNG THÁI / LỖI", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.log = tk.Text(right, width=48, height=12, wrap="word", font=("Consolas", 10), bg="#f6f6f6"); self.log.pack(fill="both", expand=True)

    # ---------- Template ----------
    def on_step(self):
        i = self.steps.curselection()[0] if self.steps.curselection() else 0
        self.step = STEPS[i][1]
        files = sorted(p.stem for p in PROMPTS.glob("*.txt") if p.stem != "SYS_COMMON")
        self.pcombo["values"] = files
        pick = [f for f in files if f.lower().startswith(("prompt1" if self.step == "chapter" else "prompt3" if self.step == "map"
                else "prompt4" if self.step == "code" else "prompt5" if self.step == "qa" else "prompt2" if self.step == "char" else "x"))]
        if pick: self.pcombo.set(pick[0]); self.load_tpl()
        else: self.log_set("Chưa có template cho bước này. Dán prompt từ Doc vào ô template rồi bấm 'Lưu template' (đặt tên dạng prompt1_chapter).")

    def load_tpl(self):
        p = PROMPTS / f"{self.pcombo.get()}.txt"
        if p.exists(): self.tpl.delete("1.0", "end"); self.tpl.insert("1.0", p.read_text(encoding="utf-8")); self.rebuild_form()

    def save_tpl(self):
        name = self.pcombo.get() or "prompt_moi"
        (PROMPTS / f"{name}.txt").write_text(self.tpl.get("1.0", "end").rstrip(), encoding="utf-8")
        self.log_set(f"Đã lưu Prompts/{name}.txt"); self.on_step()

    def rebuild_form(self):
        names = list(dict.fromkeys(re.findall(r"\{\{(.+?)\}\}", self.tpl.get("1.0", "end"))))
        keep = {k: v.get() for k, v in self.vars.items()}
        for w in self.form.winfo_children(): w.destroy()
        self.vars = {}
        for n in names:
            r = ttk.Frame(self.form); r.pack(fill="x", pady=1)
            ttk.Label(r, text=n[:34], width=34).pack(side="left")
            v = tk.StringVar(value=keep.get(n, "")); ttk.Entry(r, textvariable=v).pack(side="left", fill="x", expand=True)
            self.vars[n] = v

    def fill(self):
        t = self.tpl.get("1.0", "end")
        for n, v in self.vars.items(): t = t.replace("{{" + n + "}}", v.get() or "{{" + n + "}}")
        sys_p = PROMPTS / "SYS_COMMON.txt"
        sys_t = sys_p.read_text(encoding="utf-8") if sys_p.exists() else ""
        return sys_t, t.strip(), len(re.findall(r"\{\{.+?\}\}", t))

    def build_copy(self):
        sys_t, t, left = self.fill()
        full = (sys_t + "\n\n" if sys_t else "") + t
        self.clipboard_clear(); self.clipboard_append(full)
        self.info.config(text=f"Đã copy · ~{len(full)//3} token ước tính · reasoning_effort: {self.effort.get()}" + (f" · còn {left} biến chưa điền" if left else ""))

    # ---------- Kết nối Qwen4 ----------
    def _menu(self):
        m = tk.Menu(self); self.config(menu=m)
        st = tk.Menu(m, tearoff=0)
        st.add_command(label="Cài đặt kết nối Qwen4…", command=self.open_settings)
        st.add_command(label="Kiểm tra kết nối", command=lambda: self.run_bg(lambda: qc.ping(self.cfg), "Đang kiểm tra kết nối…", "ping"))
        m.add_cascade(label="Cài đặt", menu=st)

    def _mode_label(self):
        self.title("DCV Studio — Đại Cồ Việt: Vạn Thắng Vương  ·  " + ("Chế độ API: " + self.cfg["model"] if self.cfg["mode"] == "api" else "Chế độ Dán tay"))

    def run_bg(self, fn, msg, tag):
        self.info.config(text=msg)
        def work():
            try: self.q.put((tag, True, fn()))
            except Exception as e: self.q.put((tag, False, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                tag, ok, val = self.q.get_nowait()
                if tag == "ping":
                    self.info.config(text="Kết nối OK" if ok else "Kết nối lỗi"); self.log_set(("✔ " if ok else "✖ ") + val)
                    if hasattr(self, "set_msg") and self.set_msg: self.set_msg.config(text=("✔ " if ok else "✖ ") + val)
                elif tag == "chat":
                    if not ok:
                        self.info.config(text="Gửi lỗi"); self.log_set("✖ " + val)
                    else:
                        self.result.delete("1.0", "end"); self.result.insert("1.0", val)
                        self.info.config(text=f"Đã nhận {len(val)} ký tự"); self.check_json()
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def send_qwen(self):
        if self.cfg["mode"] != "api":
            if messagebox.askyesno("Chế độ Dán tay", "Đang ở chế độ Dán tay. Mở Cài đặt kết nối Qwen4 để bật chế độ API?"): self.open_settings()
            return
        sys_t, t, left = self.fill()
        if left and not messagebox.askyesno("Còn biến chưa điền", f"Còn {left} biến {{{{...}}}} chưa điền. Vẫn gửi?"): return
        eff = self.effort.get()
        self.run_bg(lambda: qc.chat(self.cfg, sys_t, t, eff), f"Đang gửi Qwen4 (effort {eff})… có thể mất vài phút", "chat")

    def open_settings(self):
        w = tk.Toplevel(self); w.title("Cài đặt kết nối Qwen4"); w.transient(self); w.resizable(False, False)
        f = ttk.Frame(w, padding=12); f.pack(fill="both")
        c = self.cfg
        v = {"mode": tk.StringVar(value="Gọi API" if c["mode"] == "api" else "Dán tay"), "endpoint": tk.StringVar(value=c["endpoint"]),
             "model": tk.StringVar(value=c["model"]), "api_key": tk.StringVar(value=c["api_key"]),
             "temperature": tk.StringVar(value=str(c["temperature"])), "max_tokens": tk.StringVar(value=str(c["max_tokens"])),
             "timeout": tk.StringVar(value=str(c["timeout"])), "reasoning_param": tk.StringVar(value=c["reasoning_param"]),
             "send_reasoning": tk.BooleanVar(value=c["send_reasoning"]), "json_mode": tk.BooleanVar(value=c["json_mode"])}
        rows = [("Chế độ", "mode", ttk.Combobox(f, textvariable=v["mode"], values=["Dán tay", "Gọi API"], state="readonly", width=40)),
                ("Endpoint (…/v1)", "endpoint", ttk.Entry(f, textvariable=v["endpoint"], width=43)),
                ("Tên model", "model", ttk.Entry(f, textvariable=v["model"], width=43)),
                ("API key (có thể trống)", "api_key", ttk.Entry(f, textvariable=v["api_key"], width=43, show="•")),
                ("Temperature", "temperature", ttk.Entry(f, textvariable=v["temperature"], width=43)),
                ("Max tokens", "max_tokens", ttk.Entry(f, textvariable=v["max_tokens"], width=43)),
                ("Timeout (giây)", "timeout", ttk.Entry(f, textvariable=v["timeout"], width=43)),
                ("Tên tham số reasoning", "reasoning_param", ttk.Entry(f, textvariable=v["reasoning_param"], width=43))]
        for i, (lab, _, wd) in enumerate(rows):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 10)); wd.grid(row=i, column=1, sticky="w")
        ttk.Checkbutton(f, text="Gửi mức reasoning (low/high/xhigh) theo ô Effort", variable=v["send_reasoning"]).grid(row=8, column=1, sticky="w")
        ttk.Checkbutton(f, text="Ép đầu ra JSON (response_format)", variable=v["json_mode"]).grid(row=9, column=1, sticky="w")
        ttk.Label(f, text="Key cũng có thể đặt bằng biến môi trường DCV_QWEN_KEY.\nconfig.json lưu key dạng văn bản thường: đừng đưa lên Git.",
                  foreground="#666").grid(row=10, column=0, columnspan=2, sticky="w", pady=(8, 2))
        self.set_msg = ttk.Label(f, text="", wraplength=420); self.set_msg.grid(row=11, column=0, columnspan=2, sticky="w")

        def collect():
            try:
                n = dict(self.cfg, mode="api" if v["mode"].get() == "Gọi API" else "manual", endpoint=v["endpoint"].get().strip(),
                         model=v["model"].get().strip(), api_key=v["api_key"].get().strip(), temperature=float(v["temperature"].get()),
                         max_tokens=int(v["max_tokens"].get()), timeout=int(v["timeout"].get()), reasoning_param=v["reasoning_param"].get().strip(),
                         send_reasoning=v["send_reasoning"].get(), json_mode=v["json_mode"].get())
            except ValueError:
                messagebox.showerror("Giá trị sai", "Temperature là số thực; Max tokens và Timeout là số nguyên.", parent=w); return None
            if not n["endpoint"] or not n["model"]:
                messagebox.showerror("Thiếu thông tin", "Cần điền Endpoint và Tên model.", parent=w); return None
            return n

        def test():
            n = collect()
            if n: self.run_bg(lambda: qc.ping(n), "Đang kiểm tra kết nối…", "ping")

        def save():
            n = collect()
            if not n: return
            self.cfg = n; qc.save_cfg(n); self._mode_label(); self.set_msg = None; w.destroy()
            self.log_set("Đã lưu config.json · " + ("Chế độ API" if n["mode"] == "api" else "Chế độ Dán tay"))

        bt = ttk.Frame(f); bt.grid(row=12, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(bt, text="Kiểm tra kết nối", command=test).pack(side="left", padx=4)
        ttk.Button(bt, text="Lưu", command=save).pack(side="left", padx=4)
        ttk.Button(bt, text="Đóng", command=lambda: (setattr(self, "set_msg", None), w.destroy())).pack(side="left")
        w.grab_set()

    # ---------- Kết quả ----------
    def parse(self):
        raw = self.result.get("1.0", "end").strip()
        m = re.search(r"[\[{].*[\]}]", raw, re.S)
        if not m: raise ValueError("Không thấy JSON trong nội dung dán")
        return json.loads(m.group(0))

    def check_json(self):
        try:
            j = self.parse()
        except Exception as e:
            return self.log_set(f"✖ JSON lỗi: {e}\n→ Dán thông báo này cho Qwen4 để sinh lại.")
        if isinstance(j, dict) and j.get("error"): return self.log_set(f"Qwen4 báo thiếu dữ liệu: {j}")
        self.log_set(f"✔ JSON hợp lệ. id = {j.get('id') if isinstance(j, dict) else '(mảng)'}\nBấm 'Lưu vào Data' rồi 'Kiểm tra toàn bộ'.")

    def save_result(self):
        try: j = self.parse()
        except Exception as e: return messagebox.showerror("Lỗi", str(e))
        kind = self.step
        if kind not in KINDS: return messagebox.showinfo("Thông báo", "Bước này lưu tay: dùng 'Lưu như…'.") if self.save_as(j) else None
        folder, rx = KINDS[kind]
        if not re.match(rx, str(j.get("id", ""))): return messagebox.showerror("Sai id", f"id '{j.get('id')}' không khớp quy ước")
        out = DATA / folder; out.mkdir(parents=True, exist_ok=True)
        (out / f"{j['id']}.json").write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
        self.log_set(f"Đã lưu Data/{folder}/{j['id']}.json"); self.run_validate(append=True)

    def save_as(self, j):
        p = filedialog.asksaveasfilename(defaultextension=".json", initialdir=DATA)
        if p: Path(p).write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
        return bool(p)

    # ---------- Kiểm tra / Claude / Unity ----------
    def run_validate(self, append=False):
        v = ROOT / "validate.py"
        if not v.exists(): return self.log_set("Không thấy validate.py cạnh dcv_studio.py")
        r = subprocess.run([sys.executable, str(v), "--data", str(DATA)], capture_output=True, text=True, encoding="utf-8")
        self.issues_text = r.stdout.strip()
        self.log_set(("" if not append else self.log.get("1.0", "end") + "\n") + self.issues_text + ("\n" + r.stderr if r.stderr else ""))
        self.info.config(text={0: "0 Blocker", 2: "CHƯA CÓ DỮ LIỆU để kiểm đủ"}.get(r.returncode, "Có Blocker — chưa được đồng bộ"))

    def claude_pack(self):
        pack = ("[CONTEXT PACK v1]\nDự án: Đại Cồ Việt — Vạn Thắng Vương (Unity, Tactical RPG mobile).\n"
                "Khóa cố định: schema v1.0; mốc 944/965–967/968; clamp biến 0–50.\nMục tiêu lượt này: {{1 câu}}\n"
                "BẢNG LỖI:\n" + (self.issues_text or "(chưa chạy kiểm tra)") +
                "\nYÊU CẦU: quyết định sửa từng lỗi + patch tối thiểu (JSON-pointer/diff).")
        self.clipboard_clear(); self.clipboard_append(pack); self.info.config(text="Đã copy Gói Claude")

    def sync_unity(self):
        if "Blocker" in self.issues_text and not re.search(r"Tong: 0 Blocker", self.issues_text):
            return messagebox.showwarning("Chặn", "Còn Blocker hoặc chưa kiểm tra. Chạy 'Kiểm tra toàn bộ' và sửa trước.")
        dst = filedialog.askdirectory(title="Chọn Assets/StreamingAssets/Data của dự án Unity")
        if not dst: return
        import shutil
        shutil.copytree(DATA, dst, dirs_exist_ok=True); self.log_set(f"Đã chép Data → {dst}")

    def log_set(self, s): self.log.delete("1.0", "end"); self.log.insert("1.0", s)


if __name__ == "__main__":
    App().mainloop()
