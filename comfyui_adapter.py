#!/usr/bin/env python3
"""comfyui_adapter.py - Cầu nối tới ComfyUI local (HTTP) cho Trạm Mỹ thuật. Chỉ dùng thư viện chuẩn.

Điểm thiết kế chính
- Quy trình dựng ảnh chạy NGOẠI TUYẾN trên máy dev (ComfyUI ở 127.0.0.1:8188); APK chỉ chứa ảnh đã sinh sẵn.
- normalize_workflow(): đối chiếu workflow với /object_info của CHÍNH server của bạn — tự điền giá trị mặc định cho input
  thiếu, bỏ input mà phiên bản node không còn, kiểm tra liên kết/kiểu/giá trị combo (tên model chưa tải sẽ được báo rõ).
  Nhờ đó workflow không vỡ khi custom node (IPAdapter, Impact-Pack…) đổi tên input giữa các phiên bản.
- Placeholder {{KHOÁ}} trong workflow được thay bằng tham số; "auto:từ_khoá" chọn model đầu tiên có chứa từ khoá.
- Không tự dùng ảnh giữ chỗ: server không chạy → ComfyUnavailable; người gọi quyết định (render.allow_placeholder).
Mọi hàm chặn (blocking) → gọi từ luồng nền, truyền threading.Event để huỷ.
"""
import copy, hashlib, io, json, os, re, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_runner as qr

PH = re.compile(r"\{\{\s*([A-Z0-9_]+)\s*\}\}")
LINK_TYPES = {"MODEL", "CLIP", "VAE", "CONDITIONING", "LATENT", "IMAGE", "MASK", "CONTROL_NET", "CLIP_VISION", "IPADAPTER", "UPSCALE_MODEL",
              "BBOX_DETECTOR", "SEGM_DETECTOR", "SAM_MODEL", "INSIGHTFACE", "STYLE_MODEL", "GLIGEN"}


class ComfyError(Exception):
    """Lỗi ComfyUI (thông báo tiếng Việt). issues: danh sách dòng lỗi dạng bảng khi có."""
    def __init__(self, msg, issues=None):
        super().__init__(msg)
        self.issues = issues or []


class ComfyUnavailable(ComfyError):
    """Không kết nối được tới ComfyUI."""


class ComfyCancelled(ComfyError):
    """Người dùng huỷ."""


@dataclass
class RenderResult:
    """Kết quả một lần dựng ảnh."""
    images: list = field(default_factory=list)       # danh sách bytes PNG
    prompt_id: str = ""
    seconds: float = 0.0
    workflow_hash: str = ""
    params: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def _issue(loc, err, sev, fix=""):
    return {"loc": loc, "err": err, "sev": sev, "fix": fix, "ptr": None}


# ---------------------------------------------------------------- Điền tham số
def fill(obj, params):
    """Thay {{KHOÁ}} trong mọi chuỗi: chuỗi khớp nguyên văn giữ đúng kiểu (int/float/bool); chuỗi lẫn thì thay văn bản. Trả (obj_mới, các_khoá_thiếu)."""
    missing = set()

    def walk(v):
        if isinstance(v, dict): return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list): return [walk(x) for x in v]
        if isinstance(v, str):
            m = PH.fullmatch(v.strip())
            if m:
                if m.group(1) in params: return params[m.group(1)]
                missing.add(m.group(1)); return v
            def sub(mm):
                if mm.group(1) in params: return str(params[mm.group(1)])
                missing.add(mm.group(1)); return mm.group(0)
            return PH.sub(sub, v)
        return v
    return walk(obj), sorted(missing)


# ---------------------------------------------------------------- Chuẩn hoá theo /object_info
def _spec(info, name):
    sp = (info.get("input", {}).get("required", {}) | info.get("input", {}).get("optional", {})).get(name)
    return sp


def _combo_options(spec):
    """Danh sách lựa chọn của input dạng combo (cả định dạng cũ [[...]] lẫn mới ["COMBO",{options}]); None nếu không phải combo."""
    if not spec: return None
    t = spec[0]
    if isinstance(t, list): return t
    if t == "COMBO" and len(spec) > 1 and isinstance(spec[1], dict): return spec[1].get("options", [])
    return None


def normalize_workflow(wf, oi):
    """Đối chiếu workflow với object_info. Trả (workflow_mới, issues). Blocker nghĩa là server sẽ từ chối."""
    out, issues = copy.deepcopy(wf), []
    for nid, node in out.items():
        ct = node.get("class_type")
        info = oi.get(ct)
        if not info:
            issues.append(_issue(f"node {nid}", f"Server chưa có node '{ct}' (thiếu custom node?)", "Blocker", "Cài custom node tương ứng — xem docs/SETUP_TOOLS.md"))
            continue
        req, opt = info.get("input", {}).get("required", {}), info.get("input", {}).get("optional", {})
        inputs, allowed = node.setdefault("inputs", {}), set(req) | set(opt)
        for k in [k for k in inputs if k not in allowed]:
            issues.append(_issue(f"node {nid}.{k}", f"Input '{k}' không còn ở {ct} của phiên bản này → bỏ qua", "Minor")); del inputs[k]
        for k, sp in req.items():
            if k in inputs: continue
            t, opts = sp[0], (sp[1] if len(sp) > 1 and isinstance(sp[1], dict) else {})
            co = _combo_options(sp)
            if co: inputs[k] = co[0]
            elif "default" in opts: inputs[k] = opts["default"]
            elif t in ("INT", "FLOAT"): inputs[k] = opts.get("min", 0)
            elif t == "STRING": inputs[k] = ""
            elif t == "BOOLEAN": inputs[k] = False
            else: issues.append(_issue(f"node {nid}.{k}", f"{ct} thiếu liên kết bắt buộc '{k}' ({t})", "Blocker", "Nối dây từ node cung cấp kiểu này"))
        for k, v in list(inputs.items()):
            sp = _spec(info, k)
            if isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)) and str(v[0]) in out:      # liên kết
                src = out[str(v[0])]; sinfo = oi.get(src.get("class_type"))
                if sinfo:
                    outs = sinfo.get("output", [])
                    if not isinstance(v[1], int) or v[1] >= len(outs):
                        issues.append(_issue(f"node {nid}.{k}", f"Liên kết tới {src['class_type']}[{v[1]}] không tồn tại", "Blocker"))
                    elif sp and isinstance(sp[0], str) and sp[0] in LINK_TYPES and outs[v[1]] != sp[0]:
                        issues.append(_issue(f"node {nid}.{k}", f"Sai kiểu: cần {sp[0]}, nhận {outs[v[1]]} từ {src['class_type']}", "Blocker"))
            elif isinstance(v, list) and len(v) == 2 and isinstance(v[0], (str, int)):
                issues.append(_issue(f"node {nid}.{k}", f"Liên kết tới node '{v[0]}' không có trong workflow", "Blocker"))
            else:
                co = _combo_options(sp)
                if co is not None and isinstance(v, str):
                    if v.startswith("auto:"):
                        key = v[5:].lower()
                        hit = next((o for o in co if key in str(o).lower()), None)
                        if hit is None:
                            issues.append(_issue(f"node {nid}.{k}", f"Không có model chứa '{key}' trong danh sách của server ({', '.join(map(str, co[:5])) or 'rỗng'})", "Blocker", "Tải model vào thư mục models tương ứng hoặc đặt tên cụ thể trong config"))
                        else: inputs[k] = hit
                    elif v not in co:
                        issues.append(_issue(f"node {nid}.{k}", f"Giá trị '{v}' không có trong danh sách của server (có: {', '.join(map(str, co[:5])) or 'rỗng'})", "Blocker", "Tải model hoặc sửa tên trong config.tools.comfyui.models"))
    return out, issues


# ---------------------------------------------------------------- Client HTTP
def multipart(fields, files):
    """Dựng thân multipart/form-data. Trả (bytes, content_type)."""
    b, buf = uuid.uuid4().hex, io.BytesIO()
    for k, v in fields.items():
        buf.write(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for name, fn, data, mime in files:
        buf.write(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="{fn}"\r\nContent-Type: {mime}\r\n\r\n'.encode()); buf.write(data); buf.write(b"\r\n")
    buf.write(f"--{b}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={b}"


class ComfyClient:
    """Gọi API ComfyUI: /system_stats, /object_info, /upload/image, /prompt, /history, /view, /interrupt, /free."""

    def __init__(self, cfg, log=None):
        self.cc, self.log = cfg["tools"]["comfyui"], log or (lambda m: None)
        self.base, self.client_id, self._oi = self.cc["endpoint"].rstrip("/"), uuid.uuid4().hex, None

    def _req(self, method, path, body=None, ctype="application/json", timeout=30):
        h = {"Content-Type": ctype} if body is not None else {}
        req = urllib.request.Request(self.base + path, body, h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            raise ComfyError(self._explain(e.code, raw))
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            raise ComfyUnavailable(f"Không kết nối được ComfyUI tại {self.base}: {getattr(e, 'reason', e)}")

    @staticmethod
    def _explain(code, raw):
        try: j = json.loads(raw)
        except ValueError: return f"HTTP {code}: {raw[:300]}"
        msgs = []
        err = j.get("error")
        if isinstance(err, dict): msgs.append(f"{err.get('type', '')}: {err.get('message', '')} {err.get('details', '')}".strip())
        for nid, ne in (j.get("node_errors") or {}).items():
            for e in ne.get("errors", []): msgs.append(f"node {nid} ({ne.get('class_type', '')}): {e.get('message', '')} {e.get('details', '')}".strip())
        return f"ComfyUI từ chối (HTTP {code}): " + ("; ".join(msgs) or raw[:300])

    def healthy(self):
        """True nếu server trả lời /system_stats trong health_timeout giây."""
        try:
            self._req("GET", "/system_stats", timeout=float(self.cc["health_timeout"])); return True
        except ComfyError:
            return False

    def system_stats(self):
        """Thông tin thiết bị/VRAM của server."""
        return json.loads(self._req("GET", "/system_stats", timeout=float(self.cc["health_timeout"]) + 3))

    def object_info(self, refresh=False):
        """Mô tả mọi node đã cài (cache)."""
        if self._oi is None or refresh:
            self._oi = json.loads(self._req("GET", "/object_info", timeout=60))
        return self._oi

    def capabilities(self):
        """Những khả năng mà server hiện có (quyết định tính năng workflow được bật)."""
        oi = self.object_info()
        has = lambda *n: all(x in oi for x in n)
        return {"controlnet": has("ControlNetLoader", "ControlNetApplyAdvanced"), "ipadapter_plus": has("IPAdapterUnifiedLoader", "IPAdapterAdvanced"),
                "ipadapter_faceid": has("IPAdapterUnifiedLoaderFaceID", "IPAdapterFaceID"), "upscale": has("UpscaleModelLoader", "ImageUpscaleWithModel"),
                "facedetailer": has("FaceDetailer", "UltralyticsDetectorProvider"), "lora": has("LoraLoader"),
                "openpose_preproc": has("OpenposePreprocessor") or has("DWPreprocessor"), "lineart_preproc": has("LineArtPreprocessor"),
                "rembg": any("rembg" in k.lower() or "removebackground" in k.lower() for k in oi)}

    def upload_image(self, path, subfolder=None):
        """Tải ảnh tham chiếu lên thư mục input của ComfyUI; trả tên dùng cho node LoadImage."""
        p, sub = Path(path), subfolder or self.cc["upload_subfolder"]
        mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
        body, ct = multipart({"subfolder": sub, "overwrite": "true", "type": "input"}, [("image", p.name, p.read_bytes(), mime)])
        j = json.loads(self._req("POST", "/upload/image", body, ct, 60))
        return f"{j.get('subfolder') or ''}/{j['name']}".lstrip("/")

    def queue(self, wf):
        """Xếp workflow vào hàng đợi; trả prompt_id."""
        j = json.loads(self._req("POST", "/prompt", json.dumps({"prompt": wf, "client_id": self.client_id}).encode()))
        if j.get("node_errors"):
            raise ComfyError(self._explain(400, json.dumps(j)))
        return j["prompt_id"]

    def wait(self, pid, timeout=None, cancel=None):
        """Chờ job xong (poll /history). Trả mục lịch sử; huỷ → gọi /interrupt và ném ComfyCancelled."""
        end, step = time.time() + float(timeout or self.cc["job_timeout"]), float(self.cc["poll_interval"])
        while True:
            if cancel is not None and cancel.is_set():
                try: self.interrupt()
                finally: raise ComfyCancelled("Đã huỷ khi đang dựng ảnh.")
            h = json.loads(self._req("GET", f"/history/{pid}", timeout=30))
            if pid in h:
                e = h[pid]; st = (e.get("status") or {})
                if st.get("status_str") == "error":
                    msg = next((m[1].get("exception_message", "") for m in st.get("messages", []) if m and m[0] == "execution_error"), "lỗi khi thực thi")
                    raise ComfyError("ComfyUI báo lỗi khi chạy workflow: " + msg.strip()[:400])
                if st.get("completed", True) or e.get("outputs"): return e
            if time.time() > end:
                raise ComfyError(f"Quá {int(end - time.time() + float(timeout or self.cc['job_timeout']))}s mà ComfyUI chưa xong; thử hạ độ phân giải hoặc tăng tools.comfyui.job_timeout.")
            time.sleep(step)

    def fetch_images(self, entry):
        """Tải các ảnh đầu ra (type=output) của một mục lịch sử."""
        out = []
        for node in (entry.get("outputs") or {}).values():
            for im in node.get("images", []):
                if im.get("type", "output") == "temp": continue
                q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
                out.append(self._req("GET", "/view?" + q, timeout=60))
        return out

    def interrupt(self):
        """Dừng job đang chạy."""
        self._req("POST", "/interrupt", b"{}", timeout=10)

    def free(self):
        """Giải phóng VRAM/model đã nạp (dùng trước khi train LoRA)."""
        self._req("POST", "/free", json.dumps({"unload_models": True, "free_memory": True}).encode(), timeout=30)


# ---------------------------------------------------------------- Khởi động server (tuỳ chọn)
class ComfyServer:
    """Khởi động/dừng ComfyUI theo tools.comfyui.cmd (danh sách lệnh) — để trống nếu bạn tự bật server."""

    def __init__(self, cfg, client=None, log=None):
        self.cfg, self.cc, self.log = cfg, cfg["tools"]["comfyui"], log or (lambda m: None)
        self.client, self.proc = client or ComfyClient(cfg), None
        ws = qr.resolve(cfg, "workspace"); self.log_path = ws / "logs" / "comfyui.log"

    def start(self, cancel=None):
        """Bật server nếu chưa chạy và chờ sẵn sàng (startup_timeout)."""
        if self.client.healthy(): return "attached"
        if not self.cc["cmd"]:
            raise ComfyUnavailable("ComfyUI chưa chạy và config.tools.comfyui.cmd để trống. Hãy bật ComfyUI (xem docs/SETUP_TOOLS.md) hoặc điền lệnh khởi động.")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [str(x) for x in self.cc["cmd"]] + [str(a) for a in self.cc["args"]]
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, cwd=self.cc["cwd"] or None, stdout=open(self.log_path, "ab"), stderr=subprocess.STDOUT, creationflags=flags)
        t0 = time.time()
        while time.time() - t0 < float(self.cc["startup_timeout"]):
            if cancel is not None and cancel.is_set(): raise ComfyCancelled("Đã huỷ chờ khởi động ComfyUI.")
            if self.proc.poll() is not None: raise ComfyUnavailable(f"ComfyUI thoát sớm (mã {self.proc.returncode}). Xem {self.log_path}")
            if self.client.healthy(): return "started"
            time.sleep(1.0)
        raise ComfyUnavailable(f"Quá {self.cc['startup_timeout']}s mà ComfyUI chưa sẵn sàng. Xem {self.log_path}")

    def stop(self):
        """Dừng server do mình khởi động."""
        if self.proc and self.proc.poll() is None:
            if os.name == "nt": subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            else: self.proc.terminate()
        self.proc = None


# ---------------------------------------------------------------- Dựng ảnh
class ComfyRenderer:
    """render(workflow, params, refs) → RenderResult. Mỗi lần: kiểm tra server → tải ảnh tham chiếu → điền tham số → chuẩn hoá → xếp hàng → chờ → tải ảnh."""

    def __init__(self, cfg, client=None, log=None):
        self.cfg, self.log = cfg, log or (lambda m: None)
        self.client = client or ComfyClient(cfg, log)

    def prepare(self, wf, params, refs=None, upload=True):
        """Điền + chuẩn hoá workflow. Trả (workflow, warnings, params_cuối). Ném ComfyError(issues) nếu còn Blocker."""
        params = dict(params)
        for key, path in (refs or {}).items():
            if not Path(path).exists(): raise ComfyError(f"Ảnh tham chiếu không tồn tại: {path}")
            params[key] = self.client.upload_image(path) if upload else Path(path).name
        filled, missing = fill(wf, params)
        if missing: raise ComfyError("Workflow còn tham số chưa điền: " + ", ".join(missing))
        norm, issues = normalize_workflow(filled, self.client.object_info())
        blockers = [i for i in issues if i["sev"] == "Blocker"]
        if blockers: raise ComfyError("Workflow chưa hợp lệ với server của bạn: " + "; ".join(i["err"] for i in blockers[:3]), blockers)
        return norm, [i["err"] for i in issues], params

    def render(self, wf, params, refs=None, cancel=None):
        """Dựng ảnh. Ném ComfyUnavailable nếu server không chạy (KHÔNG tự dùng ảnh giữ chỗ)."""
        if cancel is not None and cancel.is_set(): raise ComfyCancelled("Đã huỷ.")
        if not self.client.healthy():
            raise ComfyUnavailable(f"ComfyUI chưa chạy tại {self.client.base}.")
        t0 = time.time()
        norm, warns, params = self.prepare(wf, params, refs)
        pid = self.client.queue(norm)
        entry = self.client.wait(pid, cancel=cancel)
        imgs = self.client.fetch_images(entry)
        if not imgs: raise ComfyError("Workflow chạy xong nhưng không có ảnh đầu ra (thiếu node SaveImage?).")
        return RenderResult(imgs, pid, time.time() - t0, hashlib.sha256(json.dumps(norm, sort_keys=True).encode()).hexdigest()[:12], {k: v for k, v in params.items() if k not in ("PROMPT", "NEGATIVE")}, warns)
