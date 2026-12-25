#!/usr/bin/env python3
"""studio_v2/pipeline_bridge.py - Nối giao diện với pipeline_engine (không sửa engine). Chạy: python -m studio_v2.pipeline_bridge"""
import json, os, shutil, subprocess, sys, threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
import pipeline_engine as pe
import qwen_runner as qr
from agents.base_agent import Task
from studio_v2.main_window import MainWindow
from studio_v2.widgets.panels import ClaudePanel, InputPanel, LogPanel, MonitorPanel, PreviewPanel


class Controller:
    """Cài đặt đủ các phương thức MainWindow gọi; sự kiện engine được đưa về luồng giao diện bằng window.post()."""

    def __init__(self, window, cfg, client=None, runner=None):
        self.w, self.cfg = window, cfg
        self.runner = runner or qr.QwenRunner(cfg, log=lambda m: window.post(self.log, m))
        self.engine = pe.PipelineEngine(cfg, client=client, runner=self.runner, on_event=lambda ev: window.post(self.on_event, ev))
        self.opened = False
        s = window.slots
        self.inp = InputPanel(s["input"].body, self); s["input"].mount(self.inp)
        self.mon = MonitorPanel(s["monitor"].body, self, self.select); s["monitor"].mount(self.mon)
        self.pre = PreviewPanel(s["preview"].body, self); s["preview"].mount(self.pre)
        self.cla = ClaudePanel(s["claude"].body, self); s["claude"].mount(self.cla)
        self.logs = LogPanel(s["log"].body); s["log"].mount(self.logs)
        window.ctl = self
        window.set_unity_path(qr.resolve(cfg, "unity_project"))
        self.ensure_open(); self.refresh()

    # ----- tiện ích
    def log(self, msg): self.logs.add(msg)

    def bg(self, fn, done=None):
        def work():
            try: r = fn()
            except Exception as e:  # noqa
                self.w.post(self.w.toast, f"Lỗi: {e}", "bad", 8); self.w.post(self.log, f"LỖI: {e}"); return
            if done: self.w.post(done, r)
        threading.Thread(target=work, daemon=True).start()

    def ensure_open(self):
        if not self.opened:
            try: self.engine.open(); self.opened = True
            except Exception as e:  # noqa
                self.w.toast(f"Không mở được dự án: {e}", "bad", 10); self.log(f"LỖI mở dự án: {e}")
        return self.opened

    def source_path(self): return qr.resolve(self.cfg, "source_text")
    def set_source(self, path): self.cfg["paths"]["source_text"] = path; self.log(f"Kịch bản (phiên này): {path}")
    def set_parallel(self, key, n): self.cfg["pipeline"][key] = n

    def task_rows(self):
        if not self.opened: return []
        out = []
        for tid, t in self.engine.tasks.items():
            r = self.engine.store.rec(tid)
            out.append({"id": tid, "station": t.station, "status": r.get("status", "PENDING"), "attempts": r.get("attempts", 0), "note": (r.get("note") or "")[:120]})
        return sorted(out, key=lambda x: x["id"])

    def refresh(self):
        self.mon.refresh()
        rows = self.task_rows()
        ch = [r for r in rows if r["id"].startswith("s2:")]; mp = [r for r in rows if r["id"].startswith("s3:")]
        ok = lambda l: sum(r["status"] == "PASS" for r in l)
        self.w.set_counts(ok(ch), len(ch), ok(mp), len(mp)); self.w.set_progress(ok(rows) / len(rows) if rows else 0)
        self.w.set_badge("questions", len(list((qr.resolve(self.cfg, "workspace") / "questions").glob("Q-*.json"))) if (qr.resolve(self.cfg, "workspace") / "questions").exists() else 0)
        need = next((r["id"] for r in rows if r["status"] == "NEEDS_CLAUDE"), None)
        if need != self.cla.task_id:
            b = self.engine.store.rec(need).get("bundle") if need else None
            self.cla.show(need, Path(b).read_text(encoding="utf-8") if b and Path(b).exists() else "")

    def select(self, tid):
        r = self.engine.store.rec(tid)
        text = f"{tid} — {r.get('status')}\n{r.get('note', '')}\n"
        text += "".join(f"\n[{i['sev']}] {i['loc']}: {i['err']}" for i in r.get("issues", []))
        for p in r.get("outputs", [])[:1]:
            if Path(p).suffix in (".json", ".cs") and Path(p).exists(): text += f"\n\n--- {p} ---\n" + Path(p).read_text(encoding="utf-8")[:8000]
        self.pre.show(text)
        if r.get("status") == "NEEDS_CLAUDE" and r.get("bundle"): self.cla.show(tid, Path(r["bundle"]).read_text(encoding="utf-8"))

    def on_event(self, ev):
        k = ev["type"]
        if k == "log": self.log(f"{ev['t'][-8:]} {ev.get('task') or ''} {ev['msg']}")
        elif k == "token": self.w.set_qwen("busy", ev["tok_s"])
        elif k == "server": self.w.set_qwen("ready" if ev["state"] == "ready" else "loading")
        elif k == "task":
            self.log(f"{ev['t'][-8:]} {ev['id']} → {ev['status']}"); self.w.set_stage_text(f"{ev['id']}: {ev['status']}"); self.refresh()
        elif k == "bundle": self.w.toast(f"{ev['id']} cần Claude", "bad", 8)
        elif k == "finished":
            self.w.set_pipeline_state(False); self.w.set_stage_text(f"Đã dừng/hoàn tất: {ev['status']}"); self.refresh()

    # ----- thao tác từ cửa sổ
    def is_busy(self): return self.engine.is_running()

    def start_factory(self):
        if self.is_busy() or not self.ensure_open(): return
        self.engine.build_graph(); self.w.set_pipeline_state(True); self.engine.start()

    def pause(self): self.engine.pause(); self.w.set_pipeline_state(True, True)
    def resume(self): self.engine.resume(); self.w.set_pipeline_state(True, False)
    def stop(self): self.bg(self.engine.stop)
    def save_checkpoint(self): self.engine.store.save(); self.w.toast("Đã lưu checkpoint.", "ok")
    def start_qwen(self): self.w.set_qwen("loading"); self.bg(self.runner.start, lambda r: self.w.set_qwen("ready"))
    def stop_qwen(self): self.bg(lambda: self.runner.stop(), lambda r: self.w.set_qwen("down"))
    def set_claude_mode(self, on): self.log(f"Claude Escalation: {'bật' if on else 'tắt'}")
    def switch_project(self, name): self.w.toast("Mỗi thư mục là một dự án; mở phần mềm trong thư mục khác.", "info")

    def open_config(self):
        p = qr.CONFIG_PATH
        if not p.exists(): shutil.copy(qr.EXAMPLE_PATH, p); self.w.toast("Đã tạo config.json từ config.example.json — hãy sửa đường dẫn.", "warn", 8)
        self._open(p)

    def open_runtime(self): self._open(qr.resolve(self.cfg, self.cfg["qwen"]["runtime_dir"]))

    def _open(self, p):
        if os.name == "nt": os.startfile(str(p))  # noqa
        else: subprocess.Popen(["xdg-open", str(p)])

    def copy_claude_bundle(self):
        text = self.cla.bundle.get("1.0", "end").strip()
        if text: self.w.clipboard_clear(); self.w.clipboard_append(text); self.w.toast("Đã copy Gói Claude.", "ok")
        else: self.w.toast("Chưa có Gói Claude.", "warn")

    def apply_patch(self, tid, text):
        if self.is_busy(): self.w.toast("Hãy dừng nhà máy trước khi áp bản vá.", "warn"); return
        def done(r):
            if r["ok"]: self.w.toast("Bản vá hợp lệ — chạy tiếp.", "ok"); self.refresh(); self.start_factory()
            else: self.w.toast(r["error"], "bad", 10); self.refresh()
        self.bg(lambda: self.engine.apply_claude_patch(tid, text), done)

    def retry_task(self, tid):
        if not self.is_busy(): self.engine.retry_task(tid); self.refresh()

    def reset_station(self, st):
        if not self.is_busy() and self.ensure_open(): self.engine.reset_station(st); self.refresh()

    def run_validate(self):
        def run():
            r = subprocess.run([sys.executable, str(ROOT / "validate.py"), "--data", str(qr.resolve(self.cfg, "data"))], capture_output=True, text=True, encoding="utf-8")
            return r.stdout
        self.bg(run, self.pre.show)

    def _packager(self, kind):
        if self.is_busy() or not self.ensure_open(): return
        def run():
            return self.engine.agent("s7").execute(Task(f"s7:{kind}", "s7", kind, [], {}, "cpu", "off"))
        self.w.set_stage_text(f"Đang chạy {kind}…")
        self.bg(run, lambda r: (self.w.toast(f"{kind}: {r.status} {r.note}", "ok" if r.status == "PASS" else "bad", 10), self.log(json.dumps(r.issues[:5], ensure_ascii=False))))

    def make_manifest(self): self._packager("manifest")
    def sync_unity(self): self._packager("sync")
    def build_apk(self): self._packager("apk")

    def shutdown(self):
        if self.opened: self.engine.close()
        self.runner.stop()


def main():
    cfg = qr.load_config()
    w = MainWindow(None, cfg)
    Controller(w, cfg)
    w.mainloop()


if __name__ == "__main__":
    main()
