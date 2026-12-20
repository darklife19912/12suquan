#!/usr/bin/env python3
"""pipeline_engine.py - Động cơ nhà máy DCV: đồ thị công việc 7 trạm, chạy song song, lưu tiến độ, chạy tiếp.

Thành phần:
- StateStore    : ảnh chụp pipeline_state.json + nhật ký journal.jsonl (chỉ nối thêm) + khoá .factory.lock.
- PipelineEngine: lập đồ thị task từ plan_tasks() của 7 agent (+ task sinh động), đối chiếu hash khi mở lại
                  (PASS / STALE / USER_EDITED), điều phối hai hồ (llm, cpu), tạm dừng/dừng khẩn,
                  xuất Gói Claude khi NEEDS_CLAUDE và áp bản vá của Claude rồi chạy tiếp.
Mọi việc chạy ở luồng nền; giao diện chỉ nhận sự kiện qua on_event/engine.events.
"""
import hashlib, json, os, queue, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_client as qc
import qwen_runner as qr
from agents.base_agent import AgentContext, ModelOutputError, MissingInputError, Task, TaskResult, apply_patch, issue
from agents.art_agent import ArtAgent
from agents.code_agent import CodeAgent
from agents.lore_agent import LoreAgent
from agents.map_agent import MapAgent
from agents.narrative_agent import NarrativeAgent
from agents.packager_agent import PackagerAgent
from agents.qa_agent import QAAgent, export_claude_bundle

AGENTS = {"s1": LoreAgent, "s2": NarrativeAgent, "s3": MapAgent, "s4": ArtAgent, "s5": CodeAgent, "s6": QAAgent, "s7": PackagerAgent}
STATION_NAMES = {"s1": "Lore & Nhân vật", "s2": "Cốt truyện & Thoại", "s3": "Bản đồ", "s4": "Mỹ thuật 2D", "s5": "Mã Unity", "s6": "QA", "s7": "Đóng gói & APK"}
PRIORITY = {"s1": 0, "s3": 1, "s2": 2, "s5": 3, "s4": 3, "s6": 4, "s7": 5}   # map trước chương; QA sau cùng
DONE = ("PASS", "USER_EDITED")


class LockError(Exception):
    """Dự án đang được một phiên khác mở."""


def pid_alive(pid):
    """True nếu tiến trình còn sống (Windows dùng OpenProcess; không dùng os.kill vì sẽ giết tiến trình)."""
    if pid <= 0: return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, 0, pid)
        if h: ctypes.windll.kernel32.CloseHandle(h)
        return bool(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def now():
    """Thời điểm hiện tại dạng ISO."""
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def file_digest(paths):
    """Băm nối nội dung các file (cùng công thức với BaseAgent.execute)."""
    return hashlib.sha256(b"".join(Path(p).read_bytes() for p in paths if Path(p).exists())).hexdigest()[:16]


# ---------------------------------------------------------------- Lưu trạng thái
class StateStore:
    """Ảnh chụp + nhật ký; ghi nguyên tử; khôi phục từ nhật ký nếu ảnh chụp hỏng."""

    def __init__(self, workspace):
        self.dir = Path(workspace) / "state"
        self.snap, self.jrn, self.lockf = self.dir / "pipeline_state.json", self.dir / "journal.jsonl", self.dir / ".factory.lock"
        self.lock = threading.RLock()
        self.data = {"schema_version": "1.0", "run_id": time.strftime("%Y%m%d_%H%M"), "tasks": {}, "updated": ""}
        self.recovered = False

    def acquire(self):
        """Giữ khoá dự án (PID); ném LockError nếu phiên khác còn sống."""
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.lockf.exists():
            try: pid = int(self.lockf.read_text().strip())
            except ValueError: pid = 0
            if pid and pid != os.getpid() and pid_alive(pid):
                raise LockError(f"Dự án đang được mở bởi tiến trình PID {pid}. Đóng phiên đó trước.")
        self.lockf.write_text(str(os.getpid()))

    def release(self):
        """Nhả khoá nếu là của mình."""
        try:
            if self.lockf.exists() and int(self.lockf.read_text().strip()) == os.getpid(): self.lockf.unlink()
        except (OSError, ValueError): pass

    def load(self):
        """Nạp ảnh chụp; hỏng/thiếu thì dựng lại từ nhật ký."""
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            self.data = json.loads(self.snap.read_text(encoding="utf-8")); return
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.recovered = True
        if self.jrn.exists():
            tasks = {}
            for ln in self.jrn.read_text(encoding="utf-8", errors="replace").splitlines():
                try: ev = json.loads(ln)
                except ValueError: continue
                tasks.setdefault(ev["id"], {}).update(ev["kw"])
            self.data["tasks"] = tasks
            self.recovered = self.recovered or bool(tasks)

    def save(self):
        """Ghi ảnh chụp nguyên tử."""
        with self.lock:
            self.data["updated"] = now()
            tmp = self.snap.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.snap)

    def rec(self, tid):
        """Bản ghi của task (tạo nếu chưa có)."""
        with self.lock:
            return self.data["tasks"].setdefault(tid, {})

    def update(self, tid, **kw):
        """Cập nhật bản ghi, ghi nhật ký và ảnh chụp."""
        with self.lock:
            self.rec(tid).update(kw)
            with open(self.jrn, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": now(), "id": tid, "kw": kw}, ensure_ascii=False) + "\n")
            self.save()


# ---------------------------------------------------------------- Động cơ
class PipelineEngine:
    """Điều phối toàn bộ dây chuyền. Dùng: e = PipelineEngine(cfg, runner=...); e.open(); e.start(); ...; e.close()."""

    def __init__(self, cfg, client=None, runner=None, on_event=None):
        self.cfg, self.runner = cfg, runner
        self.ctx = AgentContext(cfg, client=client, log=self._log, on_token=self._on_token)
        self.store = StateStore(self.ctx.workspace)
        self.events = queue.Queue()
        self.subs = [on_event] if on_event else []
        self.tasks, self.running = {}, set()
        self._lock = threading.RLock()
        self._srv_lock = threading.Lock()
        self._tl = threading.local()
        self._pause, self._stop = threading.Event(), threading.Event()
        self._thread, self._pools = None, {}
        self.tok = {"tok_s": 0.0, "tokens": 0}

    # ------------------------------------------------------------ Sự kiện
    def emit(self, type_, **kw):
        """Đẩy sự kiện cho giao diện (hàng đợi + callback)."""
        ev = {"type": type_, "t": now(), **kw}
        self.events.put(ev)
        for cb in self.subs:
            try: cb(ev)
            except Exception: pass  # noqa

    def _log(self, level, msg):
        self.emit("log", level=level, task=getattr(self._tl, "tid", None), msg=msg)

    def _on_token(self, kind, text, tok_s):
        self.tok["tok_s"], self.tok["tokens"] = tok_s, self.tok["tokens"] + 1
        if self.tok["tokens"] % 20 == 0:
            self.emit("token", task=getattr(self._tl, "tid", None), kind=kind, tok_s=round(tok_s, 1), tokens=self.tok["tokens"])

    # ------------------------------------------------------------ Mở / đóng / đồ thị
    def stations(self):
        """Các trạm đang bật."""
        return [s for s in self.cfg["pipeline"].get("stations", list(AGENTS)) if s in AGENTS]

    def open(self):
        """Khoá dự án, nạp trạng thái, dựng đồ thị. Gọi trước start()."""
        self.store.acquire()
        self.store.load()
        self.build_graph()

    def close(self):
        """Dừng nếu đang chạy rồi nhả khoá."""
        self.stop()
        self.store.save()
        self.store.release()

    def agent(self, station):
        """Agent mới cho mỗi lần chạy (đọc dữ liệu tươi, không giữ trạng thái chéo luồng)."""
        return AGENTS[station](self.ctx)

    def build_graph(self):
        """Gộp kế hoạch của các agent với task sinh động đã lưu (trùng id = cập nhật phụ thuộc)."""
        tasks = {}
        for st in self.stations():
            for t in self.agent(st).plan_tasks():
                tasks[t.id] = t
        for tid, rec in self.store.data["tasks"].items():
            d = rec.get("def")
            if not d or d["station"] not in self.stations(): continue
            if tid in tasks:
                tasks[tid].depends_on, tasks[tid].params, tasks[tid].kind = d["depends_on"], d["params"], d["kind"]
            else:
                tasks[tid] = Task(**d)
        self.tasks = tasks
        for tid in tasks: self.store.rec(tid).setdefault("status", "PENDING")
        return tasks

    def deps(self, t):
        """Phụ thuộc còn hiệu lực (bỏ qua trạm bị tắt)."""
        en = set(self.stations())
        return [d for d in t.depends_on if d.split(":")[0] in en]

    # ------------------------------------------------------------ Đối chiếu khi mở lại
    def reconcile(self, rerun_stale=True):
        """Quyết định lại trạng thái từng task: gián đoạn → PENDING; hash đổi → STALE; sửa tay → USER_EDITED."""
        info = {"interrupted": 0, "stale": 0, "user_edited": 0, "missing_output": 0}
        for tid, t in self.tasks.items():
            r = self.store.rec(tid)
            st = r.get("status", "PENDING")
            if st in ("RUNNING", "CANCELLED"):
                st = "PENDING"; info["interrupted"] += 1
            elif st == "PASS":
                outs = r.get("outputs", [])
                if outs and any(not Path(p).exists() for p in outs):
                    st = "PENDING"; info["missing_output"] += 1
                else:
                    try: ih = self.agent(t.station).input_hash(t)
                    except Exception: ih = None  # noqa
                    if ih and r.get("input_hash") and ih != r["input_hash"]: st = "STALE"
                    elif outs and r.get("output_hash") and file_digest(outs) != r["output_hash"]: st = "USER_EDITED"; info["user_edited"] += 1
            r["status"] = st
        info["stale"] = sum(self.store.rec(t).get("status") == "STALE" for t in self.tasks)
        for tid in self.tasks:
            r = self.store.rec(tid)
            if r["status"] == "STALE":
                r["status"] = "PENDING" if rerun_stale else "PASS"
                if rerun_stale: r["note"] = "Dữ liệu đầu vào đã đổi → chạy lại"
        self.store.save()
        return info

    def downstream(self, ids):
        """Mọi task phụ thuộc (bắc cầu) vào tập ids."""
        out, frontier = set(), set(ids)
        while frontier:
            nxt = {tid for tid, t in self.tasks.items() if tid not in out and set(self.deps(t)) & frontier}
            out |= nxt; frontier = nxt
        return out

    def resume_info(self):
        """Dữ liệu cho hộp thoại 'Phiên dang dở'."""
        c = self.summary()
        first = next((st for st in sorted(self.stations()) if any(self.store.rec(t).get("status") not in DONE for t in self.tasks if t.startswith(st + ":"))), None)
        return {"counts": c["status"], "total": c["total"], "first_incomplete_station": first, "recovered_from_journal": self.store.recovered,
                "run_id": self.store.data.get("run_id")}

    # ------------------------------------------------------------ Điều khiển
    def start(self, rerun_stale=True, fresh=False):
        """Bắt đầu hoặc chạy tiếp (fresh=True: coi mọi task là chưa làm)."""
        if self.is_running(): return
        self._stop.clear(); self._pause.clear(); self.ctx.cancel.clear()
        if fresh:
            for tid in self.tasks: self.store.rec(tid).update(status="PENDING", input_hash="", output_hash="", outputs=[], note="")
            self.store.save()
        else:
            self.emit("reconcile", **self.reconcile(rerun_stale))
        llm_n, cpu_n = int(self.cfg["pipeline"]["max_llm_parallel"]), int(self.cfg["pipeline"]["max_cpu_parallel"])
        self._cap = {"llm": max(1, llm_n), "cpu": max(1, cpu_n)}
        self._pools = {k: ThreadPoolExecutor(max_workers=v, thread_name_prefix=k) for k, v in self._cap.items()}
        self._thread = threading.Thread(target=self._loop, name="engine", daemon=True)
        self._thread.start()

    def pause(self):
        """Không giao thêm việc; các việc đang chạy chạy nốt."""
        self._pause.set(); self.emit("paused")

    def resume(self):
        """Bỏ tạm dừng."""
        self._pause.clear(); self.emit("resumed")

    def stop(self, wait=True, timeout=30):
        """Dừng khẩn: huỷ yêu cầu Qwen, đợi luồng điều phối kết thúc, lưu trạng thái."""
        if not self._thread: return
        self._stop.set(); self.ctx.cancel.set()
        if wait: self._thread.join(timeout)

    def is_running(self):
        """True nếu luồng điều phối còn chạy."""
        return bool(self._thread and self._thread.is_alive())

    def join(self, timeout=None):
        """Chờ dây chuyền xong (dùng cho test/CLI)."""
        if self._thread: self._thread.join(timeout)

    # ------------------------------------------------------------ Điều phối
    def ready_tasks(self):
        """Task PENDING đã đủ phụ thuộc, theo thứ tự ưu tiên."""
        out = []
        for tid, t in self.tasks.items():
            if self.store.rec(tid).get("status") != "PENDING" or tid in self.running: continue
            if all(d in self.tasks and self.store.rec(d).get("status") in DONE for d in self.deps(t)):
                out.append(t)
        return sorted(out, key=lambda t: (PRIORITY.get(t.station, 9), t.id))

    def _loop(self):
        self.emit("started", **self.summary())
        try:
            while not self._stop.is_set():
                launched = False
                if not self._pause.is_set():
                    with self._lock:
                        for t in self.ready_tasks():
                            if sum(1 for r in self.running if self.tasks[r].pool == t.pool) < self._cap.get(t.pool, 1):
                                self.running.add(t.id); launched = True
                                self.store.update(t.id, status="RUNNING", started=now(), note="")
                                self.emit("task", id=t.id, status="RUNNING")
                                self._pools[t.pool if t.pool in self._pools else "cpu"].submit(self._work, t.id)
                if not self.running and not launched and not self._pause.is_set(): break
                time.sleep(0.2)
            end = time.time() + 30
            while self.running and time.time() < end: time.sleep(0.1)
        finally:
            for p in self._pools.values(): p.shutdown(wait=False, cancel_futures=True)
            self.store.save()
            self.emit("finished", stopped=self._stop.is_set(), **self.summary())

    def _ensure_server(self):
        """Khởi động Qwen nếu chưa chạy (khi mode=api và auto_start_qwen)."""
        if not self.runner or self.cfg["qwen"].get("mode") != "api" or not self.cfg["pipeline"].get("auto_start_qwen", True): return
        with self._srv_lock:
            if self.runner.is_ready(): return
            self.emit("server", state="starting")
            self.runner.start(cancel=self.ctx.cancel)
            self.emit("server", state="ready")

    def _work(self, tid):
        t, self._tl.tid = self.tasks[tid], tid
        try:
            if t.pool == "llm": self._ensure_server()
            res = self.agent(t.station).execute(t)
            if t.kind == "apk" and res.status == "NEEDS_CLAUDE": res = self._compile_loop(t, res)
        except qr.RunnerError as e:
            res = TaskResult(status="FAILED", note=str(e), issues=[issue(tid, str(e), "Blocker", "Kiểm tra cấu hình Qwen/Runtime")])
        except Exception as e:  # noqa
            res = TaskResult(status="FAILED", note=f"{type(e).__name__}: {e}", issues=[issue(tid, traceback.format_exc()[-400:], "Blocker", "Xem log")])
        finally:
            with self._lock: self.running.discard(tid)
        self._finish(t, res)

    def _compile_loop(self, t, res):
        """Lỗi biên dịch Unity → CodeAgent sửa theo từng hệ thống → build lại (tối đa max_retries vòng)."""
        code, pk = CodeAgent(self.ctx), self.agent("s7")
        for rnd in range(1, int(self.cfg["pipeline"]["max_retries"]) + 1):
            by_sys, man = {}, code.load_manifest()["systems"]
            for i in res.issues:
                f = i["loc"].split(":")[0]
                s = next((k for k, v in man.items() if f in v), None)
                if s: by_sys.setdefault(s, []).append(i)
            if not by_sys: break
            for s, iss in by_sys.items():
                self._log("info", f"Sửa lỗi biên dịch hệ thống {s} (vòng {rnd})")
                try: code.fix_from_compile(s, iss)
                except (ModelOutputError, MissingInputError) as e: self._log("warn", f"Sửa {s} thất bại: {e}")
            res = pk.execute(t)
            if res.status != "NEEDS_CLAUDE": break
        return res

    def _finish(self, t, res):
        r = self.store.rec(t.id)
        prev_out = r.get("output_hash")
        kw = {"status": res.status, "attempts": res.attempts, "tokens": r.get("tokens", 0) + res.tokens, "note": res.note, "finished": now(),
              "issues": [{k: i.get(k) for k in ("loc", "err", "sev", "fix", "ptr")} for i in res.issues[:25]]}
        if res.input_hash: kw["input_hash"] = res.input_hash
        if res.status == "PASS":
            kw.update(outputs=res.outputs, output_hash=res.output_hash)
            try: kw["input_hash"] = self.agent(t.station).input_hash(t)   # trạng thái SAU khi ghi (QA/manifest tự đổi đầu vào của chính mình)
            except Exception: pass  # noqa
        if res.status == "NEEDS_CLAUDE":
            try:
                kw["bundle"] = str(export_claude_bundle(self.ctx, t, res)); self.emit("bundle", id=t.id, path=kw["bundle"])
            except Exception as e:  # noqa
                kw["bundle_error"] = str(e)
        self.store.update(t.id, **kw)
        if res.status == "PASS":
            for sp in res.spawn:
                d = {"id": sp.id, "station": sp.station, "kind": sp.kind, "depends_on": sp.depends_on, "params": sp.params, "pool": sp.pool, "effort": sp.effort}
                self.tasks[sp.id] = sp
                self.store.update(sp.id, **({"def": d} if sp.id in self.store.data["tasks"] else {"def": d, "status": "PENDING"}))
                self.store.rec(sp.id).setdefault("status", "PENDING")
            if prev_out and prev_out != res.output_hash:   # đầu ra đổi → task phụ thuộc nào có input_hash đổi thật sự thì chạy lại
                for d in sorted(self.downstream({t.id})):
                    r2 = self.store.rec(d)
                    if r2.get("status") != "PASS": continue
                    try: ih = self.agent(self.tasks[d].station).input_hash(self.tasks[d])
                    except Exception: ih = None  # noqa
                    if ih is None or ih != r2.get("input_hash"):
                        self.store.update(d, status="PENDING", note=f"Đầu ra của {t.id} đã đổi")
            for tid, rr in list(self.store.data["tasks"].items()):   # file dùng chung (QA sửa chương) không bị coi là sửa tay
                if tid != t.id and rr.get("outputs") and set(rr["outputs"]) & set(res.outputs):
                    self.store.update(tid, output_hash=file_digest(rr["outputs"]))
        self.emit("task", id=t.id, status=res.status, note=res.note, attempts=res.attempts)
        self.emit("state", **self.summary())

    # ------------------------------------------------------------ Thao tác của người dùng
    def reset_tasks(self, ids, dependents=True):
        """Đưa task (và phụ thuộc) về PENDING; không xoá file đầu ra."""
        ids = set(ids) | (self.downstream(ids) if dependents else set())
        for tid in ids:
            if tid in self.tasks: self.store.update(tid, status="PENDING", input_hash="", output_hash="", note="Chạy lại theo yêu cầu")
        self.emit("state", **self.summary())
        return sorted(ids)

    def reset_station(self, station):
        """Chạy lại cả một trạm."""
        return self.reset_tasks([t for t in self.tasks if t.startswith(station + ":")])

    def retry_task(self, tid):
        """Thử lại một task FAILED/NEEDS_CLAUDE."""
        return self.reset_tasks([tid], dependents=False)

    def apply_claude_patch(self, tid, text):
        """Áp phản hồi của Claude (JSON patch / JSON thay thế / khối EDIT / khối FILE) lên bản dở dang của task.
        Hợp lệ → commit, đánh dấu PASS và (nếu đang chạy) dây chuyền tự đi tiếp. Trả {ok, ...}."""
        t = self.tasks.get(tid)
        last = self.ctx.workspace / "runs" / tid.replace(":", "_") / "last_output.json"
        if not t or not last.exists():
            return {"ok": False, "error": "Không có bản dở dang (last_output.json) cho task này."}
        agent, obj = self.agent(t.station), json.loads(last.read_text(encoding="utf-8"))
        try:
            new = self._apply_reply(obj, text)
            new = agent.sanitize(t, new)
            issues = agent.check(t, new)
        except (ModelOutputError, qc.QwenError, MissingInputError, KeyError, ValueError) as e:
            return {"ok": False, "error": f"Không áp dụng được phản hồi: {e}"}
        blockers = [i for i in issues if i["sev"] == "Blocker"]
        if blockers:
            last.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
            self.store.update(tid, issues=[{k: i.get(k) for k in ("loc", "err", "sev", "fix", "ptr")} for i in issues[:25]], note="Đã áp bản vá nhưng còn Blocker")
            return {"ok": False, "error": "Còn Blocker sau khi áp bản vá", "issues": blockers[:10]}
        res = TaskResult(status="PASS", outputs=[str(p) for p in agent.commit(t, new)], issues=issues, attempts=0, note="PASS nhờ bản vá của Claude")
        res.output_hash = file_digest(res.outputs)
        try: res.input_hash = agent.input_hash(t)
        except Exception: pass  # noqa
        res.spawn = agent.after_pass(t, new)
        self._finish(t, res)
        return {"ok": True, "outputs": res.outputs, "warnings": len(issues)}

    @staticmethod
    def _apply_reply(obj, text):
        """Hiểu phản hồi của Claude và trả đối tượng mới."""
        if "=== EDIT:" in text and isinstance(obj, dict) and "files" in obj:
            return {"files": CodeAgent.apply_edit_blocks(obj["files"], text)}
        if "=== FILE:" in text and isinstance(obj, dict) and "files" in obj:
            files = dict(obj["files"]); files.update(CodeAgent.parse_blocks(text))
            return {"files": files}
        body = qc.extract_json(text)
        if isinstance(body, dict) and isinstance(body.get("patch"), list):
            return apply_patch(obj, body["patch"])
        if isinstance(body, dict) and set(body) & set(obj if isinstance(obj, dict) else ()):
            return body   # thay thế nguyên đối tượng
        raise ModelOutputError("Phản hồi không phải patch, khối EDIT/FILE hay đối tượng thay thế hợp lệ")

    def export_bundle(self, tid):
        """Xuất lại Gói Claude cho một task có lỗi; trả đường dẫn."""
        t, r = self.tasks[tid], self.store.rec(tid)
        res = TaskResult(status=r.get("status", ""), issues=r.get("issues", []), note=r.get("note", ""))
        p = export_claude_bundle(self.ctx, t, res)
        self.store.update(tid, bundle=str(p))
        return p

    # ------------------------------------------------------------ Tóm tắt
    def summary(self):
        """Đếm trạng thái tổng và theo trạm; task bị chặn do phụ thuộc chưa xong."""
        st, per, blocked = {}, {}, 0
        for tid, t in self.tasks.items():
            s = self.store.rec(tid).get("status", "PENDING")
            st[s] = st.get(s, 0) + 1
            p = per.setdefault(t.station, {"total": 0, "PASS": 0})
            p["total"] += 1; p[s] = p.get(s, 0) + 1
            if s == "PENDING" and not all(self.store.rec(d).get("status") in DONE for d in self.deps(t) if d in self.tasks): blocked += 1
        return {"status": st, "stations": per, "total": len(self.tasks), "blocked": blocked, "running": sorted(self.running),
                "tok_s": round(self.tok["tok_s"], 1)}


def main():
    """CLI tối thiểu: python pipeline_engine.py [run|status|fresh]."""
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    cfg = qr.load_config()
    runner = qr.QwenRunner(cfg, log=print)
    e = PipelineEngine(cfg, runner=runner, on_event=lambda ev: print(ev["t"][-8:], ev["type"], {k: v for k, v in ev.items() if k not in ("type", "t")}) if ev["type"] in ("task", "bundle", "finished", "server") else None)
    e.open()
    try:
        if cmd == "status":
            print(json.dumps(e.resume_info(), ensure_ascii=False, indent=2)); return
        e.start(fresh=(cmd == "fresh"))
        while e.is_running(): time.sleep(0.5)
    except KeyboardInterrupt:
        print("Đang dừng…"); e.stop()
    finally:
        e.close()


if __name__ == "__main__":
    main()
