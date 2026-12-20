#!/usr/bin/env python3
"""agents/code_agent.py - Trạm 5: Unity Code Agent.

Sinh mã C# (Unity 2022.3 LTS) theo từng hệ thống bằng Prompt 4, theo thứ tự phụ thuộc:
  Core → (GridSystem, ChoiceSystem, EndingEvaluator, ArtLoader) → CombatSystem → TurnSystem; DataLoader sau Grid/Choice/Ending.
Mỗi hệ thống nhận chữ ký public của các hệ thống nó phụ thuộc (TYPES_ĐÃ_CÓ) để tên type/method khớp nhau.

Máy này không có Unity nên "biên dịch" được thay bằng kiểm tĩnh (cặp ngoặc, namespace, LINQ, TODO, API bắt buộc, XML doc,
type trùng…). Lỗi biên dịch thật từ Unity được đọc bằng PackagerAgent.parse_unity_log và sửa qua fix_from_compile().
Sửa lỗi dùng khối SEARCH/REPLACE (rẻ hơn viết lại file). File bạn đã sửa tay không bị ghi đè (ghi sang <tên>.cs.generated).
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import qwen_runner as qr
from agents.base_agent import (BaseAgent, MissingInputError, ModelOutputError, Task, issue, sha)

SYSTEMS = {
    "Core": {"module": "Core", "deps": [], "required": ["GameState", "GameConfig", "IRandom", "SeededRandom", "MoveClass", "Unit", "Weapon", "BattleMapData", "AIAction"]},
    "GridSystem": {"module": "Grid", "deps": ["Core"], "required": ["TerrainType", "class Grid", "InBounds", "Index", "MoveCost", "FillReachable", "TryFindPath", "FillAttackRange", "FromMapData", "TerrainBonus"]},
    "ChoiceSystem": {"module": "Choice", "deps": ["Core"], "required": ["ChoiceService", "ChoiceMatrix", "ChoiceOutcome", "ChoiceException", "OnChoiceApplied", "Apply", "Load"]},
    "EndingEvaluator": {"module": "Ending", "deps": ["Core"], "required": ["EvaluateEnding", "EndingResult", "EndingTable"]},
    "ArtLoader": {"module": "Art", "deps": ["Core"], "required": ["ArtIndex", "ArtLoader", "UnityWebRequestTexture", "art_manifest"]},
    "CombatSystem": {"module": "Combat", "deps": ["Core", "GridSystem"], "required": ["CombatCalculator", "Forecast", "Resolve", "CombatForecast", "CombatResult"]},
    "TurnSystem": {"module": "Turn", "deps": ["Core", "GridSystem", "CombatSystem"], "required": ["TurnPhase", "UnitTurnState", "TurnManager", "IEnemyAI", "TurnController", "StartBattle", "EndPhase", "OnPhaseStart", "OnTurnChanged"]},
    "DataLoader": {"module": "Data", "deps": ["Core", "GridSystem", "ChoiceSystem", "EndingEvaluator"], "required": ["IDataSource", "StreamingAssetsSource", "FileSource", "DataParser", "DataRepository", "UnityWebRequest"]},
}
ALLOWED_USING = ("System", "UnityEngine", "UnityEditor", "Newtonsoft.Json", "NUnit.Framework", "DaiCoViet")
LINQ = re.compile(r"\.(Select|Where|OrderBy|OrderByDescending|First|FirstOrDefault|Any|All|Sum|ToList|Skip|Take)\s*\(")
BLOCK = re.compile(r"===\s*FILE:\s*(.+?)\s*===\s*\n(.*?)\n\s*===\s*END FILE\s*===", re.S)
EDIT = re.compile(r"===\s*EDIT:\s*(.+?)\s*===\s*\n<<<<<<< SEARCH\n(.*?)\n?=======\n(.*?)\n?>>>>>>> REPLACE\s*\n\s*===\s*END EDIT\s*===", re.S)
TYPE_DECL = re.compile(r"public\s+(?:static\s+|sealed\s+|abstract\s+|partial\s+|readonly\s+)*(?:class|struct|enum|interface)\s+(\w+)")


def strip_noncode(code):
    """Bỏ chú thích và chuỗi ký tự để đếm ngoặc/tìm từ khoá không bị nhiễu."""
    out, i, n = [], 0, len(code)
    while i < n:
        c, d = code[i], code[i:i + 2]
        if d == "//":
            while i < n and code[i] != "\n": i += 1
        elif d == "/*":
            j = code.find("*/", i + 2); i = n if j < 0 else j + 2
        elif c == '"':
            i += 1
            while i < n and code[i] != '"':
                i += 2 if code[i] == "\\" else 1
            i += 1; out.append('""')
        elif c == "'":
            i += 1
            while i < n and code[i] != "'":
                i += 2 if code[i] == "\\" else 1
            i += 1; out.append("''")
        else:
            out.append(c); i += 1
    return "".join(out)


def method_body(code, name):
    """Thân của các phương thức tên `name` (ghép lại); rỗng nếu không có."""
    out = ""
    for m in re.finditer(r"\b" + name + r"\s*\([^)]*\)\s*\{", code):
        i, depth = m.end(), 1
        while i < len(code) and depth:
            depth += (code[i] == "{") - (code[i] == "}"); i += 1
        out += code[m.end():i]
    return out


def api_lines(code, cap=3500):
    """Chữ ký public (type, enum đủ thân, member) để làm TYPES_ĐÃ_CÓ cho hệ thống sau."""
    out, enums = [], set()
    for m in re.finditer(r"public\s+enum\s+\w+\s*\{[^}]*\}", code):
        out.append(re.sub(r"\s+", " ", m.group(0))); enums.add(m.start())
    for ln in code.splitlines():
        t = ln.strip()
        if t.startswith("public ") and not t.startswith("public enum") and len(ln) - len(ln.lstrip()) <= 8:
            out.append(t.rstrip("{ ").rstrip()[:170])
    return "\n".join(out)[:cap]


class CodeAgent(BaseAgent):
    """Một Task `s5:<Hệ thống>` cho mỗi mục trong SYSTEMS."""

    station = "s5"
    name = "Unity Code Agent"
    fix_kind = "mã C# Unity"
    fix_rules = ("C# 9 / Unity 2022.3; không LINQ, không package ngoài (trừ Newtonsoft.Json); mỗi file 1 type, tên file = tên type; "
                 "namespace DaiCoViet.<Module>; mọi API public có XML doc 1 dòng; không TODO/pseudo-code.")

    # ------------------------------------------------------------ Kế hoạch & đường dẫn
    def plan_tasks(self):
        """Một Task cho mỗi hệ thống, phụ thuộc theo bảng SYSTEMS."""
        eff = self.ctx.cfg["pipeline"]["effort"]["s5_code"]
        return [Task(f"s5:{k}", "s5", "code", [f"s5:{d}" for d in v["deps"]], {"system": k}, "llm", eff) for k, v in SYSTEMS.items()]

    @property
    def unity_root(self):
        """Thư mục dự án Unity (paths.unity_project)."""
        return qr.resolve(self.ctx.cfg, "unity_project")

    @property
    def manifest_path(self):
        """Sổ ghi file mã đã sinh: hash nội dung để nhận ra file bị sửa tay."""
        return self.ctx.workspace / "state" / "code_manifest.json"

    def load_manifest(self):
        """Đọc code_manifest.json (rỗng nếu chưa có)."""
        try:
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"systems": {}, "files": {}}

    def system_files(self, system):
        """Nội dung các file đã ghi của một hệ thống (đọc từ dự án Unity)."""
        out = {}
        for rel in self.load_manifest()["systems"].get(system, []):
            p = self.unity_root / rel
            if p.exists(): out[rel] = p.read_text(encoding="utf-8")
        return out

    def types_so_far(self, deps):
        """Chữ ký public của các hệ thống phụ thuộc, ghép lại (≤ ~12 KB)."""
        parts = []
        for d in deps:
            for rel, code in self.system_files(d).items():
                if "/Tests/" in rel: continue
                parts.append(f"// {rel}\n{api_lines(code)}")
        txt = "\n".join(parts)
        return txt[:12000] if txt else "(chưa có)"

    def data_samples(self):
        """Mẫu JSON thật (rút gọn) để Qwen khớp tên trường."""
        cx, out = self.ctx, {}
        def cut(o, n=1100): return json.dumps(o, ensure_ascii=False, separators=(",", ":"))[:n]
        gc = cx.read("meta/game_config.json"); out["game_config.json"] = cut(gc) if gc else "(chưa có)"
        ch = (cx.read("choices/choice_registry.json") or {}).get("choices", [])
        out["choice_registry.json"] = cut({"schema_version": "1.0", "choices": ch[:1]}) if ch else "(chưa có)"
        en = cx.read("endings/endings.json"); out["endings.json"] = cut(en, 1400) if en else "(chưa có)"
        maps = sorted((cx.data / "maps").glob("map_*.json")) if (cx.data / "maps").exists() else []
        out["map_*.json"] = cut(cx.read(f"maps/{maps[0].name}"), 1500) if maps else "(chưa có map; theo schema BattleMap của Prompt 3)"
        chs = sorted((cx.data / "chapters").glob("ch_*.json")) if (cx.data / "chapters").exists() else []
        if chs:
            c = dict(cx.read(f"chapters/{chs[0].name}")); c["scenes"] = [dict(s, lines=(s.get("lines") or [])[:1]) for s in c.get("scenes", [])[:5]]
            out["chapter"] = cut(c, 1800)
        else:
            out["chapter"] = "(chưa có; theo schema Chapter của Prompt 1)"
        chars = (cx.read("characters/characters.json") or {}).get("characters", [])
        out["characters.json"] = cut({"characters": chars[:1]}, 1500) if chars else "(chưa có)"
        am = cx.read("art/art_manifest.json"); out["art_manifest.json"] = cut(dict(am, entries=dict(list(am["entries"].items())[:2])), 1200) if am else "(chưa có)"
        cm = cx.read("chapters_manifest.json"); out["chapters_manifest.json"] = cut(cm, 900) if cm else "(sẽ do Trạm 7 sinh: acts[].chapters[] {id,title_vi,map_id,file,map_file,status})"
        return out

    def inputs_for_hash(self, task):
        """Prompt, chữ ký phụ thuộc, mẫu dữ liệu, model, effort."""
        s = SYSTEMS[task.params["system"]]
        stable = {k: v for k, v in self.data_samples().items() if k in ("game_config.json", "choice_registry.json", "endings.json")}   # map/chương/art thay đổi liên tục, không làm mã cũ đi
        return [self.tools.read_prompt("prompt4"), self.tools.system_prompt(), task.params["system"], self.types_so_far(s["deps"]),
                stable, task.effort, self.ctx.cfg["qwen"]["model"]]

    # ------------------------------------------------------------ Sinh
    @staticmethod
    def parse_blocks(text):
        """Tách các khối === FILE: path === … === END FILE ===; bỏ rào ``` nếu có."""
        files = {}
        for path, body in BLOCK.findall(text):
            body = re.sub(r"^```[a-zA-Z#]*\n|\n```\s*$", "", body.strip("\n"))
            files[path.strip().replace("\\", "/")] = body
        return files

    def generate(self, task, feedback=None):
        """Gọi Qwen4 với Prompt 4 (không ép JSON) và tách các file."""
        name = task.params["system"]
        user = self.tools.render(self.tools.read_prompt("prompt4"), {"SYSTEM_NAME": name, "TYPES_DA_CO": self.types_so_far(SYSTEMS[name]["deps"]),
                                                                       "DATA_SAMPLES": self.data_samples()})
        if feedback:
            user += f"\n\nLẦN TRƯỚC ĐẦU RA LỖI: {feedback}\nXuất lại đủ các khối === FILE ===."
        res = self.ctx.client.generate(self.tools.system_prompt(), user, effort=task.effort, json_mode=False, cancel=self.ctx.cancel, on_token=self.ctx.on_token)
        files = self.parse_blocks(res["text"])
        if not files:
            raise ModelOutputError("Không thấy khối === FILE: … === trong phản hồi", res["text"])
        if res.get("finish") == "length":
            raise ModelOutputError("Mã bị cắt vì hết max_tokens (tăng qwen.max_tokens hoặc chia nhỏ hệ thống)", res["text"])
        return {"files": files}, res["text"], res.get("tokens", 0)

    def sanitize(self, task, out):
        """Chuẩn hoá cơ học: dấu xuống dòng, newline cuối file."""
        if isinstance(out, dict):
            out["files"] = {p: c.replace("\r\n", "\n").rstrip() + "\n" for p, c in out.get("files", {}).items()}
        return out

    # ------------------------------------------------------------ Kiểm tĩnh
    def check(self, task, out):
        """Kiểm tĩnh toàn bộ file của hệ thống (xem docstring đầu file)."""
        files = out.get("files") if isinstance(out, dict) else None
        if not files:
            return [issue(task.id, "Không có file nào", "Blocker", "Sinh lại")]
        return self.check_files(task.params["system"], files)

    def check_files(self, system, files):
        """Trả danh sách issue cho một hệ thống (loc dạng đường_dẫn:dòng)."""
        spec, out = SYSTEMS[system], []
        deps_types = set()
        for d in spec["deps"]:
            for rel, code in self.system_files(d).items():
                deps_types.update(TYPE_DECL.findall(code))
        alltext = "\n".join(files.values())
        if not any(p.startswith("Assets/Tests/EditMode/") for p in files):
            out.append(issue(system, "Thiếu file test NUnit trong Assets/Tests/EditMode/", "Blocker", "Thêm <Tên>Tests.cs có [Test]"))
        for path, code in files.items():
            clean, is_test = strip_noncode(code), path.startswith("Assets/Tests/EditMode/")
            ok_path = re.match(r"^Assets/Scripts/(\w+)/(\w+)\.cs$", path) or re.match(r"^Assets/Tests/EditMode/(\w+)\.cs$", path)
            if not ok_path:
                out.append(issue(path, "Đường dẫn file sai quy ước Assets/Scripts/<Module>/<Tên>.cs hoặc Assets/Tests/EditMode/<Tên>Tests.cs", "Blocker", "Đổi đường dẫn")); continue
            stem = Path(path).stem
            if not is_test:
                if ok_path.group(1) != spec["module"]:
                    out.append(issue(path, f"Thư mục module '{ok_path.group(1)}' khác '{spec['module']}'", "Major", "Đặt vào đúng thư mục module"))
                if f"namespace DaiCoViet.{spec['module']}" not in clean:
                    out.append(issue(path, f"Thiếu namespace DaiCoViet.{spec['module']}", "Blocker", "Thêm namespace"))
                names = TYPE_DECL.findall(clean)
                if names and stem not in names: out.append(issue(path, f"Tên file '{stem}' khác type public {names}", "Major", "Đổi tên file hoặc type"))
                if len(names) > 1: out.append(issue(path, f"File chứa {len(names)} type public {names}; mỗi file 1 type", "Major", "Tách file"))
                dup = sorted(set(names) & deps_types)
                if dup: out.append(issue(path, f"Type {dup} đã có ở module phụ thuộc (không sinh lại)", "Blocker", "Xoá bản trùng, dùng type có sẵn"))
            else:
                if "using NUnit.Framework" not in clean or "[Test" not in clean:
                    out.append(issue(path, "File test thiếu 'using NUnit.Framework' hoặc [Test]", "Blocker", "Thêm using và ít nhất một [Test]"))
            for ch_open, ch_close in ("{}", "()", "[]"):
                if clean.count(ch_open) != clean.count(ch_close):
                    out.append(issue(path, f"Ngoặc '{ch_open}{ch_close}' lệch: {clean.count(ch_open)} mở / {clean.count(ch_close)} đóng", "Blocker", "Sửa cho cân (file có thể bị cắt dở)"))
            for i, ln in enumerate(code.splitlines(), 1):
                if re.search(r"\b(TODO|FIXME|NotImplementedException)\b", ln) or re.match(r"^\s*(//\s*)?\.\.\.\s*$", ln) or "pseudo" in ln.lower():
                    out.append(issue(f"{path}:{i}", "Còn TODO/NotImplemented/pseudo-code/'...'", "Blocker", "Viết đầy đủ"))
                mu = re.match(r"^\s*using\s+(?:static\s+)?([\w.]+)\s*;", ln)
                if mu and not mu.group(1).startswith(ALLOWED_USING):
                    out.append(issue(f"{path}:{i}", f"using '{mu.group(1)}' ngoài danh sách cho phép (không package ngoài)", "Major", "Bỏ hoặc thay bằng API chuẩn"))
                if "System.Linq" in ln and ln.strip().startswith("using"):
                    out.append(issue(f"{path}:{i}", "Dùng System.Linq", "Major", "Viết vòng for thủ công"))
            for m in LINQ.finditer(clean):
                line = clean[:m.start()].count("\n") + 1
                out.append(issue(f"{path}:{line}", f"Gọi LINQ .{m.group(1)}()", "Major", "Thay bằng vòng for"))
            for fn in ("Update", "LateUpdate", "FixedUpdate"):
                body = method_body(clean, fn)
                if re.search(r"FindObjectOfType|FindObjectsOfType|GameObject\.Find|GetComponent\s*[<(]|\.Find\w*\(", body):
                    out.append(issue(path, f"Find*/GetComponent trong {fn}()", "Major", "Cache tham chiếu ở Awake/Start"))
            if re.search(r"static\s+[\w<>\[\]]+\s+Instance\b", clean):
                out.append(issue(path, "Singleton tĩnh (static Instance)", "Major", "Dùng constructor injection/interface"))
            lines, undoc = code.splitlines(), []
            for i, ln in enumerate(lines):
                if re.match(r"^\s*public\s+(?!override)", ln) and "=" not in ln.split("(")[0] or re.match(r"^\s*public\s+(class|struct|enum|interface)\b", ln):
                    j = i - 1
                    while j >= 0 and (lines[j].strip().startswith("[") or not lines[j].strip()): j -= 1
                    if j < 0 or not lines[j].strip().startswith("///"):
                        undoc.append(f"{i + 1}")
            if undoc and not is_test:
                out.append(issue(f"{path}:{undoc[0]}", f"{len(undoc)} API public thiếu XML doc (dòng {', '.join(undoc[:5])}…)", "Major", "Thêm /// <summary> 1 dòng"))
        for req in spec["required"]:
            if not re.search(re.escape(req) if " " in req or "_" in req else r"\b" + re.escape(req) + r"\b", alltext):
                out.append(issue(system, f"Thiếu API bắt buộc '{req}' theo SPEC", "Blocker", f"Cài đặt {req}"))
        return out

    # ------------------------------------------------------------ Sửa bằng SEARCH/REPLACE
    def repair(self, task, out, issues):
        """Gửi lỗi + file liên quan; nhận các khối EDIT; áp dụng lên bản sao."""
        files = out["files"]
        rows = sorted(issues, key=lambda i: {"Blocker": 0, "Major": 1, "Minor": 2}[i["sev"]])[: int(self.ctx.cfg["claude"]["max_error_rows"])]
        table = "\n".join(f"- [{i['sev']}] {i['loc']} | {i['err']} | gợi ý: {i.get('fix', '')}" for i in rows)
        hit = {r["loc"].split(":")[0] for r in rows if r["loc"].split(":")[0] in files}
        pick = {p: files[p] for p in (hit or files)}
        blob = "\n".join(f"=== FILE: {p} ===\n{c}=== END FILE ===" for p, c in pick.items())[:15000]
        user = self.tools.render(self.tools.read_prompt("prompt6b"), {"RULES": self.fix_rules, "ISSUES": table, "FILES": blob,
                                                                        "TYPES_DA_CO": self.types_so_far(SYSTEMS[task.params["system"]]["deps"])})
        res = self.ctx.client.generate(self.tools.system_prompt(), user, effort=self.ctx.cfg["pipeline"]["effort"]["fix"], json_mode=False,
                                       cancel=self.ctx.cancel, on_token=self.ctx.on_token)
        return {"files": self.apply_edit_blocks(files, res["text"])}, res["text"], res.get("tokens", 0)

    @staticmethod
    def apply_edit_blocks(files, text):
        """Áp các khối === EDIT === (SEARCH/REPLACE) lên bản sao của files; ném ModelOutputError nếu không áp dụng được."""
        edits = EDIT.findall(text)
        if not edits:
            raise ModelOutputError("Không có khối EDIT hợp lệ", text)
        new = dict(files)
        for path, search, rep in edits:
            path = path.strip().replace("\\", "/")
            if not search.strip():
                if path in new: raise ModelOutputError(f"EDIT tạo file đã tồn tại: {path}", text)
                new[path] = rep.rstrip() + "\n"; continue
            if path not in new: raise ModelOutputError(f"EDIT trỏ file không có: {path}", text)
            src, n = new[path], new[path].count(search)
            if n != 1:
                norm = lambda t: "\n".join(x.rstrip() for x in t.split("\n"))
                src2, s2 = norm(src), norm(search)
                if src2.count(s2) != 1:
                    raise ModelOutputError(f"SEARCH {'không khớp' if n == 0 else 'khớp nhiều chỗ'} trong {path}", text)
                new[path] = src2.replace(s2, rep.rstrip("\n"), 1); continue
            new[path] = src.replace(search, rep.rstrip("\n"), 1)
        return new

    def fix_from_compile(self, system, compile_issues, max_rounds=None):
        """Sửa mã đã commit theo lỗi biên dịch Unity (issue có loc 'đường_dẫn:dòng'); trả TaskResult."""
        task = Task(f"s5:{system}", "s5", "code", [], {"system": system}, "llm", self.ctx.cfg["pipeline"]["effort"]["fix"])
        files = self.system_files(system)
        if not files:
            raise MissingInputError(f"Hệ thống {system} chưa có file đã sinh")
        res_issues = [i for i in compile_issues if i["loc"].split(":")[0] in files]
        out, raw, tk = self.repair(task, {"files": files}, res_issues or compile_issues)
        out = self.sanitize(task, out)
        issues = self.check(task, out)
        if any(i["sev"] == "Blocker" for i in issues):
            return {"ok": False, "issues": issues, "tokens": tk}
        return {"ok": True, "paths": [str(p) for p in self.commit(task, out)], "issues": issues, "tokens": tk}

    # ------------------------------------------------------------ Ghi (không đè file sửa tay)
    def commit(self, task, out):
        """Ghi file vào dự án Unity; file đã bị sửa tay thì ghi sang .cs.generated."""
        man, written, system = self.load_manifest(), [], task.params["system"]
        for rel, code in out["files"].items():
            p = self.unity_root / rel
            h = sha(code)
            if p.exists() and man["files"].get(rel) and sha(p.read_text(encoding="utf-8")) != man["files"][rel]:
                p = p.with_suffix(".cs.generated")   # người dùng đã sửa file này
                self.ctx.log("warn", f"{rel} đã bị sửa tay → ghi bản mới sang {p.name}")
            else:
                man["files"][rel] = h
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(code, encoding="utf-8")
            written.append(p)
        man["systems"][system] = sorted(out["files"])
        self.tools.write_json(self.manifest_path, man)
        return written
