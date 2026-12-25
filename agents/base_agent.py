#!/usr/bin/env python3
"""agents/base_agent.py - Lớp nền cho 7 agent của nhà máy DCV.

Mỗi agent gồm:
- tools : đọc/ghi Data an toàn, gọi Qwen4, chạy validate.py.
- laws  : điều kiện cứng (từ SYS_COMMON.txt) kiểm trên đối tượng Python.
- skills: các hàm chuyên biệt nằm trong lớp con.

Engine chỉ cần: agent.plan_tasks() để lấy danh sách việc, agent.execute(task) để chạy một việc.
execute() tự lo vòng "sinh → kiểm → sửa bằng patch" tối đa pipeline.max_retries lần;
còn Blocker thì trả NEEDS_CLAUDE (engine sẽ xuất Gói Claude).
"""
import copy, hashlib, json, os, re, subprocess, sys, tempfile, threading, time, unicodedata
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_client as qc
import qwen_runner as qr
import validate as V  # tái dùng ID regex và danh sách từ cấm Fire Emblem

SEV = {"Blocker": 0, "Major": 1, "Minor": 2}
HIST = ("SU_THUC", "TRUYEN_THUYET", "CAN_KIEM_CHUNG", "HU_CAU")
EMOTIONS = ("neutral", "angry", "sad", "resolute", "smile", "worried", "proud")


# ---------------------------------------------------------------- Kiểu dữ liệu & lỗi
class ModelOutputError(Exception):
    """Đầu ra của Qwen không dùng được (JSON hỏng, patch sai). Tính vào số vòng sửa."""
    def __init__(self, msg, raw=""):
        super().__init__(msg)
        self.raw = raw


class MissingInputError(Exception):
    """Thiếu dữ liệu đầu vào (không phải lỗi của model); trạm trước phải bổ sung."""


class NeedsHuman(Exception):
    """Cần người quyết định/bổ sung: task chuyển NEEDS_HUMAN kèm QuestionTicket."""
    def __init__(self, question, category="missing_data", severity="blocker"):
        super().__init__(question)
        self.category, self.severity = category, severity


def write_ticket(workspace, task_id, agent, err):
    """Ghi Workspace/questions/Q-*.json và một dòng hitl_log.jsonl."""
    d = Path(workspace) / "questions"; d.mkdir(parents=True, exist_ok=True)
    tid = f"Q-{time.strftime('%Y%m%d_%H%M%S')}-{slug(task_id)}"
    t = {"ticket_id": tid, "created_by": agent, "task_id": task_id, "severity": err.severity, "category": err.category, "question": str(err), "options": [], "status": "OPEN"}
    (d / f"{tid}.json").write_text(json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(Path(workspace) / "hitl_log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"event_type": "question_created", "ticket_id": tid, "agent_id": agent, "action": "open", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
    return tid


@dataclass
class Task:
    """Một mục việc độc lập, có thể chạy song song nếu đã thoả phụ thuộc."""
    id: str
    station: str
    kind: str
    depends_on: list = field(default_factory=list)
    params: dict = field(default_factory=dict)
    pool: str = "llm"          # llm | cpu
    effort: str = "high"


@dataclass
class TaskResult:
    """Kết quả một lần execute()."""
    status: str = "FAILED"     # PASS | NEEDS_CLAUDE | FAILED | CANCELLED
    outputs: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    attempts: int = 0
    tokens: int = 0
    note: str = ""
    spawn: list = field(default_factory=list)
    input_hash: str = ""
    output_hash: str = ""


def issue(loc, err, sev, fix="", ptr=None):
    """Tạo một dòng trong bảng lỗi (Vị trí | Lỗi | Mức độ | Đề xuất sửa)."""
    return {"loc": loc, "err": err, "sev": sev, "fix": fix, "ptr": ptr}


def slug(s):
    """Chuỗi không dấu, chữ thường, nối bằng gạch dưới (dùng làm id)."""
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def chapter_key(cid):
    """(hồi, số chương) từ id ch_aX_NN để so sánh thứ tự."""
    m = re.match(r"^ch_a(\d)_(\d{2})$", cid or "")
    return (int(m.group(1)), int(m.group(2))) if m else (99, 99)


def sha(obj):
    """Băm SHA-256 của đối tượng JSON (khoá sắp xếp) để phát hiện dữ liệu đầu vào thay đổi."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:16]


def pointer_for_id(obj, target, path=""):
    """Tìm JSON Pointer của phần tử có khoá id == target; None nếu không thấy."""
    if isinstance(obj, dict):
        if obj.get("id") == target:
            return path or "/"
        for k, v in obj.items():
            r = pointer_for_id(v, target, f"{path}/{k}")
            if r: return r
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            r = pointer_for_id(v, target, f"{path}/{i}")
            if r: return r
    return None


def apply_patch(obj, ops):
    """Áp patch JSON-Pointer rút gọn (replace/add/remove) lên bản sao; ném ModelOutputError nếu sai."""
    out = copy.deepcopy(obj)
    for n, op in enumerate(ops):
        try:
            kind, path = op["op"], op["path"]
            keys = [k.replace("~1", "/").replace("~0", "~") for k in path.split("/")[1:]]
            if not keys:
                raise KeyError("path rỗng")
            cur = out
            for k in keys[:-1]:
                cur = cur[int(k)] if isinstance(cur, list) else cur[k]
            last = keys[-1]
            if isinstance(cur, list):
                if kind == "add":
                    cur.append(op["value"]) if last == "-" else cur.insert(int(last), op["value"])
                elif kind == "replace":
                    cur[int(last)] = op["value"]
                elif kind == "remove":
                    del cur[int(last)]
                else:
                    raise KeyError(f"op lạ: {kind}")
            else:
                if kind in ("add", "replace"):
                    if kind == "replace" and last not in cur:
                        raise KeyError(f"không có khoá '{last}' để replace")
                    cur[last] = op["value"]
                elif kind == "remove":
                    del cur[last]
                else:
                    raise KeyError(f"op lạ: {kind}")
        except (KeyError, IndexError, ValueError, TypeError) as e:
            raise ModelOutputError(f"Patch #{n + 1} không áp dụng được ({op.get('path', '?') if isinstance(op, dict) else op}): {e}")
    return out


# ---------------------------------------------------------------- Ngữ cảnh dùng chung
class AgentContext:
    """Gói dữ liệu dùng chung: cấu hình, client Qwen, token huỷ, log, cache đọc file Data."""

    def __init__(self, cfg, client=None, cancel=None, log=None, on_token=None):
        self.cfg = cfg
        self.client = client if client is not None else qc.QwenClient(cfg)
        self.cancel = cancel or threading.Event()
        self.log = log or (lambda level, msg: None)
        self.on_token = on_token
        self.root = qr.project_root(cfg)
        self.data = qr.resolve(cfg, "data")
        self.prompts = qr.resolve(cfg, "prompts")
        self.workspace = qr.resolve(cfg, "workspace")
        self._cache = {}
        self._lock = threading.Lock()

    def check_cancel(self):
        """Ném QwenCancelled nếu người dùng đã bấm Dừng."""
        if self.cancel.is_set():
            raise qc.QwenCancelled("Đã huỷ.")

    def read(self, rel):
        """Đọc JSON trong Data (cache theo mtime); None nếu chưa có file."""
        p = self.data / rel
        try:
            st = p.stat()
        except OSError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            hit = self._cache.get(str(p))
            if hit and hit[0] == key:
                return hit[1]
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa
            raise MissingInputError(f"{rel} lỗi cú pháp JSON: {e}")
        with self._lock:
            self._cache[str(p)] = (key, obj)
        return obj

    def characters(self):
        """Dict id → nhân vật."""
        return {c["id"]: c for c in (self.read("characters/characters.json") or {}).get("characters", [])}

    def anchors(self):
        """Danh sách mốc lịch sử."""
        return (self.read("meta/history_anchors.json") or {}).get("anchors", [])

    def chapter_plan(self):
        """Dict id chương → mục kế hoạch."""
        return {c["id"]: c for c in (self.read("meta/chapter_plan.json") or {}).get("chapters", [])}

    def acts(self):
        """Dict id hồi → file act."""
        out = {}
        for p in sorted((self.data / "acts").glob("act_*.json")) if (self.data / "acts").exists() else []:
            a = self.read(f"acts/{p.name}")
            if a: out[a["id"]] = a
        return out

    def choices(self):
        """Dict choice_id → mục registry."""
        return {c["choice_id"]: c for c in (self.read("choices/choice_registry.json") or {}).get("choices", [])}

    def map_data(self, map_id):
        """Dữ liệu một map hoặc None."""
        return self.read(f"maps/{map_id}.json")

    def allowed_years(self):
        """Tập năm hợp lệ: mốc khoá + năm trong anchors (kể cả khoảng year..year_end)."""
        ys = {"944", "965", "966", "967", "968"}
        for a in self.anchors():
            if a.get("year"): ys.add(str(a["year"]))
            if a.get("year") and a.get("year_end"):
                ys.update(str(y) for y in range(int(a["year"]), int(a["year_end"]) + 1))
        return ys


# ---------------------------------------------------------------- Công cụ
class Tools:
    """Công cụ của agent: file Data, prompt, Qwen4, validate.py."""

    PH = re.compile(r"\{\{\s*([A-Z0-9_]+)[^}]*\}\}")

    def __init__(self, ctx):
        self.ctx = ctx

    def write_json(self, path, obj):
        """Ghi JSON nguyên tử (file tạm rồi os.replace). path tuyệt đối hoặc tương đối với Data."""
        p = Path(path) if Path(path).is_absolute() else self.ctx.data / path
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return p

    def read_prompt(self, prefix):
        """Đọc template Prompts/<prefix>*.txt; bỏ dòng hướng dẫn [reasoning_effort…] ở đầu."""
        hits = sorted(self.ctx.prompts.glob(prefix + "*.txt"))
        if not hits:
            raise MissingInputError(f"Thiếu template Prompts/{prefix}*.txt")
        text = hits[0].read_text(encoding="utf-8")
        lines = text.splitlines()
        if lines and lines[0].lstrip().startswith("[reasoning_effort"):
            text = "\n".join(lines[1:]).lstrip("\n")
        return text

    def system_prompt(self):
        """Nội dung SYS_COMMON.txt (luật chung)."""
        p = self.ctx.prompts / "SYS_COMMON.txt"
        if not p.exists():
            raise MissingInputError("Thiếu Prompts/SYS_COMMON.txt")
        return p.read_text(encoding="utf-8")

    def render(self, template, mapping):
        """Thay {{KHOÁ …}} bằng giá trị; ném MissingInputError nếu còn khoá chưa điền."""
        missing = set()

        def sub(m):
            k = m.group(1)
            if k in mapping:
                v = mapping[k]
                return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
            missing.add(k)
            return m.group(0)

        out = self.PH.sub(sub, template)
        if missing:
            raise MissingInputError("Template còn biến chưa điền: " + ", ".join(sorted(missing)))
        return out

    def save_raw(self, task_id, attempt, text):
        """Lưu đầu ra thô của mỗi lần gọi Qwen4 để tra cứu và làm Gói Claude."""
        d = self.ctx.workspace / "runs" / task_id.replace(":", "_")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"attempt_{attempt}.raw.txt").write_text(text or "", encoding="utf-8")

    def call_json(self, user, effort, system=None):
        """Gọi Qwen4, tách JSON. Trả (đối_tượng, văn_bản_thô, số_token). Lỗi kết nối ném QwenError."""
        res = self.ctx.client.generate(system if system is not None else self.system_prompt(), user, effort=effort,
                                       cancel=self.ctx.cancel, on_token=self.ctx.on_token)
        try:
            obj = qc.extract_json(res["text"])
        except qc.QwenError as e:
            msg = "JSON bị cắt vì hết max_tokens" if res.get("finish") == "length" else str(e)
            raise ModelOutputError(msg, res["text"])
        if isinstance(obj, dict) and obj.get("error") == "MISSING_INPUT":
            raise MissingInputError("Qwen báo thiếu dữ liệu: " + ", ".join(map(str, obj.get("missing", []))))
        return obj, res["text"], res.get("tokens", 0)

    def run_validate(self, require_data=False, allow_missing=""):
        """Chạy validate.py trên Data và đọc bảng lỗi thành danh sách issue."""
        r = subprocess.run([sys.executable, str(ROOT / "validate.py"), "--data", str(self.ctx.data), "--allow-missing", allow_missing],
                           capture_output=True, text=True, encoding="utf-8")
        if require_data and r.returncode == 2:
            why = next((l for l in r.stdout.splitlines() if l.startswith("CHUA CO DU LIEU")), "CHUA CO DU LIEU")
            raise NeedsHuman(why + ". Hãy tạo dữ liệu (chạy trạm tương ứng) rồi chạy lại.")
        out = []
        for ln in r.stdout.splitlines():
            if not ln.startswith("| ") or ln.startswith("| Vi tri") or ln.startswith("|---"):
                continue
            c = [x.strip() for x in ln.strip().strip("|").split(" | ")]
            if len(c) >= 3 and c[2] in SEV:
                out.append(issue(c[0], c[1], c[2], c[3] if len(c) > 3 else ""))
        return out


# ---------------------------------------------------------------- Luật cứng
class Laws:
    """Điều kiện cứng mã hoá từ SYS_COMMON.txt, kiểm trên đối tượng đã parse."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.chars = ctx.characters()
        self.years = ctx.allowed_years()

    def check_line(self, ln, ptr, loc, allowed_speakers):
        """Kiểm một câu thoại: speaker, độ dài, nhãn historicity, năm, FE_LEAK, từ cấm, emotion."""
        out, sp, tx = [], ln.get("speaker"), ln.get("text", "") or ""
        if sp != "narrator" and sp not in allowed_speakers:
            out.append(issue(loc, f"speaker '{sp}' không được phép (chưa gia nhập/không có trong CONTEXT)", "Blocker", "Đổi speaker hợp lệ", ptr + "/speaker"))
        if len(tx) > 140:
            out.append(issue(loc, f"Câu {len(tx)} ký tự > 140", "Major", "Rút gọn ≤ 140 ký tự", ptr + "/text"))
        if ln.get("historicity") not in HIST:
            out.append(issue(loc, "Thiếu/sai historicity", "Major", "Gắn SU_THUC|TRUYEN_THUYET|CAN_KIEM_CHUNG|HU_CAU", ptr + "/historicity"))
        if ln.get("emotion") not in EMOTIONS:
            out.append(issue(loc, f"emotion '{ln.get('emotion')}' ngoài danh sách", "Major", "Chọn trong " + "/".join(EMOTIONS), ptr + "/emotion"))
        bad = [y for y in V.find_years(tx) if y not in self.years]
        if bad:
            out.append(issue(loc, f"Năm {bad} ngoài anchors", "Major", "Xoá năm hoặc gắn CAN_KIEM_CHUNG", ptr + "/text"))
        for w in V.BANNED:
            if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", tx, re.I):
                out.append(issue(loc, f"Rò rỉ Fire Emblem: '{w}'", "Major", "Xoá từ này", ptr + "/text"))
        for w in (self.chars.get(sp) or {}).get("voice_tone", {}).get("forbidden_words", []):
            if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", tx, re.I):
                out.append(issue(loc, f"Dùng từ cấm '{w}' của {sp}", "Major", "Thay bằng từ khác đúng giọng", ptr + "/text"))
        return out

    @staticmethod
    def id_ok(kind, value):
        """Kiểm id theo regex quy ước (V.ID)."""
        return bool(re.match(V.ID[kind], value or ""))


# ---------------------------------------------------------------- Lớp nền
class BaseAgent:
    """Khung chung: plan_tasks → execute(task). Lớp con cài generate/check/commit (và tuỳ chọn sanitize)."""

    station = "s0"
    name = "Base"
    pool = "llm"
    fix_kind = "dữ liệu JSON"
    fix_rules = "Giữ nguyên cấu trúc, id và nhãn historicity."

    def __init__(self, ctx):
        self.ctx, self.tools, self.laws = ctx, Tools(ctx), Laws(ctx)

    # --- Giao diện cho engine
    def plan_tasks(self):
        """Trả danh sách Task khởi đầu của trạm."""
        raise NotImplementedError

    def inputs_for_hash(self, task):
        """Danh sách đối tượng ảnh hưởng đầu ra (prompt, dữ liệu vào, model, effort) để băm input_hash."""
        return [task.id, task.effort, self.ctx.cfg["qwen"]["model"]]

    def input_hash(self, task):
        """Băm dữ liệu đầu vào của task."""
        return sha(self.inputs_for_hash(task))

    def retries(self, task):
        """Số vòng sửa tối đa cho task (mặc định theo cấu hình; lớp con có thể trả 0 cho việc không dùng AI)."""
        return int(self.ctx.cfg["pipeline"]["max_retries"])

    def generate(self, task, feedback=None):
        """Sinh đầu ra lần đầu. Trả (output, raw, tokens)."""
        raise NotImplementedError

    def sanitize(self, task, output):
        """Sửa tất định (không tốn token) những lỗi máy móc: id, schema_version, sao chép từ registry…"""
        return output

    def check(self, task, output):
        """Trả danh sách issue của output."""
        raise NotImplementedError

    def commit(self, task, output):
        """Ghi output ra file khi đã hợp lệ; trả danh sách đường dẫn đã ghi."""
        raise NotImplementedError

    def after_pass(self, task, output):
        """Trả danh sách Task mới (mở rộng đồ thị) sau khi task PASS."""
        return []

    # --- Sửa bằng patch
    def excerpt(self, output, issues, limit=12000):
        """Trích phần liên quan tới lỗi (theo cấp hai của JSON Pointer) để gửi Qwen; nhỏ thì gửi cả."""
        whole = json.dumps(output, ensure_ascii=False)
        if len(whole) <= limit:
            return {"": output}
        parts = {}
        for i in issues:
            ptr = i.get("ptr")
            if not ptr:
                continue
            keys = ptr.strip("/").split("/")
            head = "/" + "/".join(keys[:2]) if len(keys) >= 2 else "/" + keys[0]
            cur = output
            try:
                for k in head.strip("/").split("/"):
                    cur = cur[int(k)] if isinstance(cur, list) else cur[k]
                parts[head] = cur
            except (KeyError, IndexError, ValueError):
                pass
        if not parts:
            parts = {"_cắt_bớt": whole[:limit]}
        return parts

    def repair(self, task, output, issues):
        """Gửi bảng lỗi + trích đoạn cho Qwen, nhận patch, áp dụng. Trả (output_mới, raw, tokens)."""
        rows = sorted(issues, key=lambda i: SEV[i["sev"]])[: int(self.ctx.cfg["claude"]["max_error_rows"])]
        table = "\n".join(f"- [{i['sev']}] ptr={i.get('ptr') or '?'} | vị trí={i['loc']} | {i['err']} | gợi ý: {i.get('fix', '')}" for i in rows)
        user = self.tools.render(self.tools.read_prompt("prompt6"), {
            "KIND": self.fix_kind, "RULES": self.fix_rules, "ISSUES": table,
            "EXCERPT": json.dumps(self.excerpt(output, rows), ensure_ascii=False)})
        obj, raw, tk = self.tools.call_json(user, self.ctx.cfg["pipeline"]["effort"]["fix"])
        ops = obj.get("patch") if isinstance(obj, dict) else None
        if not isinstance(ops, list):
            raise ModelOutputError("Phản hồi sửa lỗi thiếu mảng 'patch'", raw)
        if not ops:
            raise ModelOutputError("Qwen không đề xuất được bản vá: " + str(obj.get("reason", "")), raw)
        try:
            return apply_patch(output, ops), raw, tk
        except ModelOutputError as e:
            e.raw = raw
            raise

    # --- Vòng thực thi
    def execute(self, task):
        """Chạy một task: sinh → sanitize → check → (sửa tối đa max_retries lần) → commit."""
        cx = self.ctx
        max_r = self.retries(task)
        res = TaskResult()
        output, issues, feedback = None, [], None
        try:
            res.input_hash = self.input_hash(task)   # thiếu dữ liệu đầu vào → FAILED rõ ràng, không văng lỗi
            for attempt in range(1, max_r + 2):
                cx.check_cancel()
                res.attempts = attempt
                try:
                    if output is None:
                        out, raw, tk = self.generate(task, feedback)
                    else:
                        out, raw, tk = self.repair(task, output, issues)
                    res.tokens += tk
                    self.tools.save_raw(task.id, attempt, raw)
                    output = self.sanitize(task, out)
                    issues, feedback = self.check(task, output), None
                    cx.log("info", f"{task.id}: lần {attempt} — {sum(i['sev'] == 'Blocker' for i in issues)} Blocker, {sum(i['sev'] == 'Major' for i in issues)} Major")
                except ModelOutputError as e:
                    self.tools.save_raw(task.id, attempt, e.raw)
                    cx.log("warn", f"{task.id}: lần {attempt} — {e}")
                    if output is None:   # chưa có đầu ra nào: coi là Blocker và sinh lại
                        issues = [issue(task.id, f"Đầu ra Qwen không dùng được: {e}", "Blocker", "Sinh lại đúng định dạng")]
                        feedback = str(e)
                    else:                # sửa thất bại: giữ nguyên lỗi thật của đầu ra hiện có (để Gói Claude/PASS kèm cảnh báo đúng)
                        res.note = f"Lần sửa {attempt} thất bại: {e}"
                    continue
                if not [i for i in issues if i["sev"] in ("Blocker", "Major")]:
                    break
        except NeedsHuman as e:
            tid = write_ticket(cx.workspace, task.id, self.name, e)
            res.status, res.note, res.issues = "NEEDS_HUMAN", str(e), [issue(task.id, str(e), "Blocker", f"Trả lời ticket {tid}")]
            return res
        except qc.QwenCancelled:
            res.status, res.note = "CANCELLED", "Đã huỷ"
            return res
        except (qc.QwenError, MissingInputError) as e:
            res.status, res.note = "FAILED", str(e)
            res.issues = [issue(task.id, str(e), "Blocker", "Kiểm tra Qwen4/đầu vào rồi bấm thử lại")]
            return res
        res.issues = issues
        if output is None or any(i["sev"] == "Blocker" for i in issues):
            res.status, res.note = "NEEDS_CLAUDE", f"Còn Blocker sau {res.attempts} lần"
            if output is not None:
                self.tools.write_json(cx.workspace / "runs" / task.id.replace(":", "_") / "last_output.json", output)
            return res
        res.outputs = [str(p) for p in self.commit(task, output)]
        res.output_hash = hashlib.sha256(b"".join(Path(p).read_bytes() for p in res.outputs if Path(p).exists())).hexdigest()[:16]
        res.spawn = self.after_pass(task, output)
        res.status = "PASS"
        res.note = "" if not issues else f"PASS kèm {len(issues)} cảnh báo"
        return res
