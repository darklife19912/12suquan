#!/usr/bin/env python3
"""qwen_runner.py - Nạp cấu hình nhà máy và quản lý tiến trình llama-server (Qwen4).

Dùng từ dòng lệnh:  python qwen_runner.py status | health | start | stop
Dùng từ code:       runner = QwenRunner(load_config()); runner.start(); ...; runner.stop()

Nguyên tắc:
- Mọi đường dẫn đọc từ config.json (không hard-code máy tác giả).
- Chỉ dừng server do chính ứng dụng này khởi động (trừ khi force=True).
- Không bao giờ chặn luồng giao diện: hàm start/wait_ready được gọi từ luồng nền.
"""
import copy, json, os, socket, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
EXAMPLE_PATH = ROOT / "config.example.json"

# Cấu hình mặc định; config.example.json được sinh từ chính dict này để luôn đồng bộ.
DEFAULT_CONFIG = {
    "_ghi_chu": "Sao chép file này thành config.json rồi sửa. Đường dẫn tương đối tính từ thư mục dự án (paths.project_root).",
    "project": {"name": "DaiCoViet", "title": "Đại Cồ Việt — Vạn Thắng Vương"},
    "paths": {
        "project_root": ".",
        "data": "Data",
        "prompts": "Prompts",
        "workspace": "Workspace",
        "unity_project": "UnityProject",
        "source_text": "Kịch bản.txt"
    },
    "qwen": {
        "_ghi_chu": "runtime_dir tương đối tính từ project_root; server_exe và model_path tương đối tính từ runtime_dir.",
        "mode": "api",
        "runtime_dir": "E:/AI/Game",
        "server_exe": "llama-server.exe",
        "model_path": "E:/AI/Game/models/UD-IQ2_XXS/Qwen4-35B-A3B-UD-IQ2_XXS-00001-of-00002.gguf",
        "host": "127.0.0.1",
        "port": 8080,
        "endpoint": "",
        "ctx_size": 32768,
        "gpu_layers": 99,
        "parallel_slots": 1,
        "extra_args": [ "--min-p", "0.01",
  "--presence-penalty", "0"],
        "command_override": [],
        "model": "qwen4-35b-a3b",
        "api_key": "",
        "temperature": 0.3,
        "max_tokens": 26384,
        "send_reasoning": True,
        "reasoning_param": "reasoning_effort",
        "json_mode": True,
        "timeouts": {"health": 2, "startup": 180, "generate": 1200}
    },
    "pipeline": {
        "max_llm_parallel": 1,
        "max_cpu_parallel": 4,
        "max_retries": 3,
        "auto_start_qwen": True,
        "stations": ["s1", "s2", "s3", "s4", "s5", "s6", "s7"],
        "autosave_sec": 30,
        "effort": {
            "s1_lore": "high", "s2_narrative": "high", "s2_key_scene": "xhigh",
            "s3_map": "high", "s5_code": "high", "s6_schema": "low", "s6_history": "xhigh", "fix": "high"
        }
    },
    "tools": {
        "comfyui": {
            "endpoint": "http://127.0.0.1:8188", "cmd": [], "cwd": "", "args": [],
            "health_timeout": 2, "startup_timeout": 180, "job_timeout": 600, "poll_interval": 1.0,
            "upload_subfolder": "dcv_refs",
            "models": {"checkpoint": "auto:xl", "lora_style": "", "controlnet_openpose": "auto:openpose", "controlnet_lineart": "auto:lineart",
                       "ipadapter_preset_face": "PLUS FACE (portraits)", "ipadapter_preset_style": "PLUS (high strength)", "upscale": "auto:esrgan"}
        }
    },
    "render": {
        "allow_placeholder": False, "ipadapter_mode": "plus_face", "use_facedetailer": True, "use_upscale": True,
        "face_cosine_min": 0.84, "face_auto_calibrate": True, "palette_delta_e_signature": 10, "palette_delta_e_general": 18, "palette_coverage_min": 0.60,
        "max_retries": 3, "ship_scales": ["@2x"], "seed_base": 20260101, "min_free_vram_train_gb": 8,
        "refs_dir": "Data/art_refs", "masters_dir": "Data/art_masters", "workflows_dir": "Data/render/workflows", "style_bible": "Data/render/style_bible.json"
    },
    "lore": {"regenerate": False, "chunk_chars": 6000},
    "art": {"backend": "pillow", "_ghi_chu": "backend: pillow (giữ chỗ) hoặc comfyui (ảnh AI)", "portrait_size": 256, "token_size": 128, "tile_size": 64, "font_path": ""},
    "unity": {"exe": "", "build_method": "BuildScript.BuildAndroid", "timeout_sec": 3600, "allow_partial": False, "apk_name": "DCV.apk"},
    "qa": {"ai_history": True, "ai_schema": True, "max_ai_rounds": 2, "chunk_chars": 9000},
    "claude": {"bundle_dir": "Workspace/claude_bundles", "max_error_rows": 15, "max_excerpt_lines": 40},
    "ui": {"theme": "dark", "min_width": 1440, "min_height": 900}
}


class RunnerError(Exception):
    """Lỗi quản lý server Qwen (thông báo tiếng Việt, hiển thị thẳng cho người dùng)."""


# ---------------------------------------------------------------- Cấu hình
def deep_merge(base, extra):
    """Trộn đệ quy: giá trị trong extra ghi đè base."""
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def load_config(path=None):
    """Đọc config.json (nếu có) và trộn lên mặc định. Thiếu file thì dùng mặc định."""
    p = Path(path) if path else CONFIG_PATH
    user = {}
    if p.exists():
        try:
            user = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa
            raise RunnerError(f"config.json lỗi cú pháp: {e}")
    return deep_merge(DEFAULT_CONFIG, user)


def save_config(cfg, path=None):
    """Ghi cấu hình ra config.json."""
    Path(path or CONFIG_PATH).write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def write_example(path=None):
    """Sinh config.example.json từ DEFAULT_CONFIG."""
    save_config(DEFAULT_CONFIG, path or EXAMPLE_PATH)


def project_root(cfg):
    """Thư mục gốc dự án (tuyệt đối)."""
    r = Path(cfg["paths"]["project_root"])
    return (r if r.is_absolute() else (ROOT / r)).resolve()


def resolve(cfg, key_or_path):
    """Đổi khoá trong cfg['paths'] (hoặc đường dẫn bất kỳ) thành Path tuyệt đối theo project_root."""
    raw = cfg["paths"].get(key_or_path, key_or_path)
    p = Path(raw)
    return p if p.is_absolute() else (project_root(cfg) / p).resolve()


def endpoint(cfg):
    """URL gốc OpenAI-compatible (…/v1). Nếu để trống thì suy ra từ host:port."""
    q = cfg["qwen"]
    return q["endpoint"].strip() or f"http://{q['host']}:{q['port']}/v1"


# ---------------------------------------------------------------- Runner
class QwenRunner:
    """Khởi động/dừng/kiểm tra llama-server. An toàn khi gọi từ luồng nền."""

    def __init__(self, cfg, log=None):
        self.cfg, self.q = cfg, cfg["qwen"]
        self.log = log or (lambda msg: None)
        self.proc = None
        self.owned = False
        self._logfile = None
        ws = resolve(cfg, "workspace")
        self.log_path = ws / "logs" / "qwen_server.log"
        self.pid_path = ws / "state" / "qwen_server.pid"

    @property
    def base_url(self):
        return f"http://{self.q['host']}:{self.q['port']}"

    # --- Kiểm tra sức khoẻ: ready | loading | down
    def health(self, timeout=None):
        """Gọi GET /health. Trả (trạng_thái, chi_tiết); trạng thái: ready, loading, down."""
        t = timeout if timeout is not None else self.q["timeouts"]["health"]
        try:
            with urllib.request.urlopen(self.base_url + "/health", timeout=t) as r:
                return ("ready", "") if r.status == 200 else ("loading", f"HTTP {r.status}")
        except urllib.error.HTTPError as e:
            return ("loading", "đang nạp model") if e.code == 503 else ("down", f"HTTP {e.code}")
        except Exception as e:  # noqa
            return "down", str(getattr(e, "reason", e))

    def is_ready(self):
        """True nếu server đã sẵn sàng nhận yêu cầu."""
        return self.health()[0] == "ready"

    # --- Dựng lệnh
    def build_command(self):
        """Dựng dòng lệnh khởi động. Có thể ghi đè hoàn toàn bằng qwen.command_override."""
        q = self.q
        if q.get("command_override"):
            return [str(x) for x in q["command_override"]]
        rt = resolve(self.cfg, q["runtime_dir"])
        exe = Path(q["server_exe"]) if Path(q["server_exe"]).is_absolute() else rt / q["server_exe"]
        if not exe.exists():
            raise RunnerError(f"Không thấy server: {exe}\nKiểm tra qwen.runtime_dir và qwen.server_exe trong config.json.")
        if not q["model_path"]:
            raise RunnerError("Chưa đặt qwen.model_path (đường dẫn file .gguf) trong config.json.")
        model = Path(q["model_path"]) if Path(q["model_path"]).is_absolute() else rt / q["model_path"]
        if not model.exists():
            raise RunnerError(f"Không thấy model: {model}")
        # Lưu ý: với -np > 1, llama.cpp chia đều ctx_size cho các slot.
        cmd = [str(exe), "-m", str(model), "--host", q["host"], "--port", str(q["port"]),
               "-c", str(q["ctx_size"]), "-ngl", str(q["gpu_layers"]), "-np", str(q["parallel_slots"])]
        return cmd + [str(a) for a in q.get("extra_args", [])]

    def _port_busy(self):
        s = socket.socket()
        s.settimeout(0.5)
        try:
            return s.connect_ex((self.q["host"], int(self.q["port"]))) == 0
        finally:
            s.close()

    # --- Khởi động / chờ / dừng
    def start(self, wait=True, cancel=None, progress=None):
        """Khởi động server nếu chưa chạy. Nếu đã có server sẵn sàng thì dùng lại (không sở hữu)."""
        state, _ = self.health()
        if state == "ready":
            self.owned = False
            self.log("Đã có server Qwen đang chạy — dùng lại.")
            return "attached"
        if self.proc and self.proc.poll() is None:
            return self.wait_ready(cancel, progress) if wait else "starting"
        if self._port_busy():
            raise RunnerError(f"Cổng {self.q['port']} đang bị chương trình khác dùng nhưng không phải llama-server khoẻ. Đổi qwen.port hoặc tắt chương trình đó.")
        cmd = self.build_command()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.pid_path.parent.mkdir(parents=True, exist_ok=True)
        self._logfile = open(self.log_path, "ab")
        self._logfile.write(("\n=== Khởi động %s ===\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), " ".join(cmd))).encode("utf-8"))
        self._logfile.flush()
        flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if os.name == "nt" else 0
        cwd = Path(cmd[0]).parent if Path(cmd[0]).exists() else None
        try:
            self.proc = subprocess.Popen(cmd, stdout=self._logfile, stderr=subprocess.STDOUT, cwd=cwd, creationflags=flags)
        except OSError as e:
            raise RunnerError(f"Không chạy được server: {e}")
        self.owned = True
        self.pid_path.write_text(str(self.proc.pid), encoding="utf-8")
        self.log(f"Đã khởi động server (PID {self.proc.pid}). Đang chờ nạp model…")
        return self.wait_ready(cancel, progress) if wait else "starting"

    def wait_ready(self, cancel=None, progress=None, timeout=None):
        """Chờ tới khi /health = ready. Ném RunnerError nếu server chết, quá hạn hoặc bị huỷ."""
        limit = timeout if timeout is not None else self.q["timeouts"]["startup"]
        t0 = time.time()
        while True:
            if cancel is not None and cancel.is_set():
                raise RunnerError("Đã huỷ chờ khởi động.")
            if self.proc is not None and self.proc.poll() is not None:
                raise RunnerError(f"Server thoát sớm (mã {self.proc.returncode}). Cuối log:\n{self.log_tail(12)}")
            state, _ = self.health()
            if progress: progress(state, time.time() - t0)
            if state == "ready":
                self.log(f"Server sẵn sàng sau {time.time() - t0:.0f}s.")
                return "ready"
            if time.time() - t0 > limit:
                raise RunnerError(f"Quá {limit}s mà server chưa sẵn sàng. Cuối log:\n{self.log_tail(12)}")
            time.sleep(1.0)

    def stop(self, force=False):
        """Dừng server do ứng dụng khởi động. force=True cho phép dừng cả PID lưu từ phiên trước."""
        pid = self.proc.pid if (self.proc and self.proc.poll() is None) else None
        if pid is None and force and self.pid_path.exists():
            try: pid = int(self.pid_path.read_text().strip())
            except ValueError: pid = None
        if pid is None:
            self.log("Không có server nào do ứng dụng quản lý để dừng.")
            return False
        if not self.owned and not force:
            self.log("Server này không do ứng dụng khởi động — không dừng.")
            return False
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.kill(pid, 15)
            except ProcessLookupError:
                pass
        if self.proc:
            try: self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self._logfile:
            self._logfile.close(); self._logfile = None
        self.pid_path.unlink(missing_ok=True)
        self.owned, self.proc = False, None
        self.log("Đã dừng server Qwen.")
        return True

    # --- Tiện ích
    def log_tail(self, n=20):
        """n dòng cuối của log server."""
        try:
            return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
        except OSError:
            return "(chưa có log)"

    def status(self):
        """Tóm tắt trạng thái để hiển thị trên giao diện."""
        state, detail = self.health()
        return {"state": state, "detail": detail, "owned": self.owned,
                "pid": self.proc.pid if self.proc and self.proc.poll() is None else None,
                "url": endpoint(self.cfg), "log": str(self.log_path)}


def _cli():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    cfg = load_config()
    r = QwenRunner(cfg, log=print)
    try:
        if cmd == "start":
            print(r.start(progress=lambda s, t: print(f"\r  {s} {t:4.0f}s", end="", flush=True)))
            print("Server chạy nền cùng tiến trình này; nhấn Ctrl+C để dừng.")
            while True: time.sleep(1)
        elif cmd == "stop":
            r.stop(force=True)
        else:
            print(json.dumps(r.status(), ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        r.stop()
    except RunnerError as e:
        print("LỖI:", e); sys.exit(1)


if __name__ == "__main__":
    _cli()
