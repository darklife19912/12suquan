#!/usr/bin/env python3
"""agents/qa_agent.py - Trạm 6: Auto-QA Gatekeeper Agent.

Cổng chất lượng ĐỘC LẬP với các trạm sản xuất (kiểm lại từ file trên đĩa):
  s6:qa:<chương>      luật cứng + validate.py + (AI) prompt5b schema & prompt5a lịch sử; Blocker/Major → sửa bằng patch tối đa N vòng
  s6:qa_map:<map>     luật map + validate.py
  s6:qa_data          anchors, nhân vật, art_manifest, choice_registry/endings và vét cạn các đường kết thúc
  s6:qa_code          kiểm tĩnh toàn bộ mã C# đã sinh
  s6:gate             validate.py toàn cục + đủ chương/map; Packager chỉ chạy khi gate PASS
Phát hiện của AI chỉ được chấp nhận nghiêm trọng khi phần "evidence" có thật trong dữ liệu (chống báo giả);
UNVERIFIABLE luôn là Minor (không phải lỗi). Skill export_claude_bundle() tạo Gói Claude khi cần.
"""
import itertools, json, re, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import qwen_runner as qr
from agents.base_agent import (BaseAgent, MissingInputError, ModelOutputError, Task, SEV, V, issue, pointer_for_id, slug)
from agents.art_agent import ArtAgent
from agents.code_agent import CodeAgent, SYSTEMS
from agents.lore_agent import LoreAgent
from agents.map_agent import MapAgent
from agents.narrative_agent import NarrativeAgent

TEXT_TYPES = ("ANCHOR_VIOLATION", "ANACHRONISM", "FE_LEAK", "VOICE_DRIFT", "CHAR_TIMELINE")


def norm(s):
    """Chuẩn hoá để so khớp trích dẫn."""
    return re.sub(r"\s+", " ", (s or "").casefold()).strip()


def eval_rule(rule, s):
    """Đánh giá quy tắc dạng object trong endings.json (all/any/always/{var,op,value}); không eval chuỗi."""
    if rule.get("always"): return True
    if "all" in rule: return all(eval_rule(r, s) for r in rule["all"])
    if "any" in rule: return any(eval_rule(r, s) for r in rule["any"])
    a, b = s[rule["var"]], rule["value"]
    return {"<=": a <= b, ">=": a >= b, "<": a < b, ">": a > b, "==": a == b}[rule["op"]]


class QAAgent(BaseAgent):
    """Gatekeeper: mỗi loại kiểm tra là một Task riêng để chạy song song và chạy lại độc lập."""

    station = "s6"
    name = "Auto-QA Gatekeeper"
    fix_kind = "Chapter (chương game)"
    fix_rules = "Sửa tối thiểu đúng chỗ lỗi; không thêm sự kiện lịch sử; câu thoại ≤ 140 ký tự; giữ id và nhãn historicity."

    def __init__(self, ctx):
        super().__init__(ctx)
        self.nar, self.map, self.lore = NarrativeAgent(ctx), MapAgent(ctx), LoreAgent(ctx)
        self.code, self.art = CodeAgent(ctx), ArtAgent(ctx)
        self._rounds = {}

    # ------------------------------------------------------------ Kế hoạch
    def plan_tasks(self):
        """Task QA cho từng chương/map, dữ liệu, mã, rồi cổng tổng."""
        eff, tasks = self.ctx.cfg["pipeline"]["effort"], []
        for cid, ch in self.ctx.chapter_plan().items():
            tasks.append(Task(f"s6:qa:{cid}", "s6", "qa_chapter", [f"s2:{cid}"], {"chapter_id": cid}, "llm", eff["s6_history"]))
            tasks.append(Task(f"s6:qa_map:{ch['map_id']}", "s6", "qa_map", [f"s3:{ch['map_id']}"], {"map_id": ch["map_id"], "chapter_id": cid}, "cpu", "off"))
        tasks.append(Task("s6:qa_data", "s6", "qa_data", ["s1:characters", "s4:art"], {}, "cpu", "off"))
        tasks.append(Task("s6:qa_code", "s6", "qa_code", [f"s5:{k}" for k in SYSTEMS], {}, "cpu", "off"))
        tasks.append(Task("s6:gate", "s6", "gate", [t.id for t in tasks], {}, "cpu", "off"))
        return tasks

    def retries(self, task):
        """Chỉ chương được tự sửa bằng AI; các loại khác báo lỗi thẳng."""
        return int(self.ctx.cfg["pipeline"]["max_retries"]) if task.kind == "qa_chapter" else 0

    def inputs_for_hash(self, task):
        """Băm theo dữ liệu đang kiểm (đổi dữ liệu → kiểm lại)."""
        cx, k = self.ctx, task.kind
        if k == "qa_chapter": return [k, cx.read(f"chapters/{task.params['chapter_id']}.json"), cx.cfg["qa"], task.effort]
        if k == "qa_map": return [k, cx.read(f"maps/{task.params['map_id']}.json")]
        if k == "qa_data":
            return [k] + [cx.read(f) for f in ("meta/history_anchors.json", "characters/characters.json", "choices/choice_registry.json", "endings/endings.json", "art/art_manifest.json")]
        if k == "qa_code": return [k, {s: self.code.system_files(s) for s in SYSTEMS}]
        return [k, time.strftime("%Y%m%d")]   # gate: luôn kiểm lại theo ngày

    # ------------------------------------------------------------ Sinh (đọc từ đĩa, không dùng AI)
    def generate(self, task, feedback=None):
        """Nạp đối tượng cần kiểm từ file đang có."""
        cx, k = self.ctx, task.kind
        if k == "qa_chapter":
            ch = cx.read(f"chapters/{task.params['chapter_id']}.json")
            if ch is None: raise MissingInputError(f"Chưa có chapters/{task.params['chapter_id']}.json")
            return ch, "", 0
        if k == "qa_map":
            m = cx.read(f"maps/{task.params['map_id']}.json")
            if m is None: raise MissingInputError(f"Chưa có maps/{task.params['map_id']}.json")
            return m, "", 0
        if k == "qa_code":
            return {"systems": {s: self.code.system_files(s) for s in SYSTEMS}}, "", 0
        return {"checked": True}, "", 0

    # ------------------------------------------------------------ Kiểm
    def validate_for(self, key):
        """Lỗi của validate.py có vị trí chứa `key` (id chương/map)."""
        return [i for i in self.tools.run_validate() if key in i["loc"]]

    @staticmethod
    def dedupe(issues):
        """Bỏ dòng lỗi trùng (cùng vị trí và nội dung)."""
        seen, out = set(), []
        for i in issues:
            k = (i["loc"], i["err"])
            if k not in seen: seen.add(k); out.append(i)
        return out

    def check(self, task, o):
        """Điều phối kiểm theo loại task."""
        k = task.kind
        if k == "qa_chapter": return self.check_chapter(task, o)
        if k == "qa_map":
            t = Task(f"s3:{task.params['map_id']}", "s3", "map", [], dict(task.params), "llm", "high")
            return self.dedupe(self.map.check(t, o) + self.validate_for(task.params["map_id"]))
        if k == "qa_data": return self.check_data()
        if k == "qa_code":
            out = []
            for s, files in o["systems"].items():
                out += [dict(i, loc=i["loc"]) for i in (self.code.check_files(s, files) if files else [issue(f"s5:{s}", f"Hệ thống {s} chưa có file", "Blocker", "Chạy trạm 5")])]
            return out
        return self.check_gate()

    def check_chapter(self, task, ch):
        """Luật cứng + validate.py + AI (nếu bật và còn lượt)."""
        cid = task.params["chapter_id"]
        nt = Task(f"s2:{cid}", "s2", "chapter", [], {"chapter_id": cid}, "llm", "high")
        out = self.nar.check(nt, ch) + self.validate_for(cid)
        n = self._rounds.get(task.id, 0)
        if n < int(self.ctx.cfg["qa"]["max_ai_rounds"]) and not any(i["sev"] == "Blocker" and i["loc"] == cid for i in out):
            self._rounds[task.id] = n + 1
            out += self.ai_review(task, ch)
        return self.dedupe(out)

    def schema_text(self):
        """Dòng SCHEMA (Chapter/Scene/Line) trích từ prompt1."""
        txt = self.tools.read_prompt("prompt1")
        return "\n".join(l for l in txt.splitlines() if re.match(r"^(Chapter|Scene|Line) \{", l))

    def split_chapter(self, ch, limit):
        """Chia chương theo cảnh thành các phần ≤ limit ký tự để vừa ngữ cảnh."""
        head = {k: v for k, v in ch.items() if k != "scenes"}
        parts, cur = [], []
        for s in ch["scenes"]:
            if cur and len(json.dumps(head | {"scenes": cur + [s]}, ensure_ascii=False)) > limit:
                parts.append(head | {"scenes": cur}); cur = []
            cur.append(s)
        return parts + [head | {"scenes": cur}] if cur else parts

    def ai_review(self, task, ch):
        """Chạy prompt5b (schema) và prompt5a (lịch sử) trên từng phần chương; lọc báo giả bằng evidence."""
        q, cx = self.ctx.cfg["qa"], self.ctx
        if not (q["ai_history"] or q["ai_schema"]): return []
        eff, chars = cx.cfg["pipeline"]["effort"], cx.characters()
        m = re.match(r"^ch_a(\d)_", ch["id"]); act_n = m.group(1) if m else "1"
        plan = cx.chapter_plan().get(ch["id"], {}); chid = self.nar.choice_id(plan)
        base_5a = {"HISTORY_ANCHORS": self.nar.relevant_anchors(act_n), "BANNED_TERMS": V.BANNED,
                   "CHARACTERS": [{"id": k, "historicity": c["historicity"], "join_chapter": c.get("join_chapter"), "relations": c.get("relations", [])} for k, c in chars.items()]}
        base_5b = {"SCHEMA": self.schema_text(), "CHOICE_REGISTRY": cx.choices().get(chid) if chid else "null",
                   "CHARACTERS_VOICE": [{"id": k, "forbidden_words": c["voice_tone"]["forbidden_words"], "address_as": c["voice_tone"]["address_as"]} for k, c in chars.items()],
                   "ID_INDEX": {"characters": list(chars), "maps": [c["map_id"] for c in cx.chapter_plan().values()], "choices": list(cx.choices())}}
        whole, found, issues = norm(json.dumps(ch, ensure_ascii=False)), [], []
        for part in self.split_chapter(ch, int(q["chunk_chars"])):
            for on, prefix, base, eff_k in ((q["ai_schema"], "prompt5b", base_5b, "s6_schema"), (q["ai_history"], "prompt5a", base_5a, "s6_history")):
                if not on: continue
                try:
                    user = self.tools.render(self.tools.read_prompt(prefix), dict(base, INPUT_JSON=part))
                    obj, raw, _ = self.tools.call_json(user, eff[eff_k])
                    self.tools.save_raw(f"{task.id}_{prefix}", self._rounds.get(task.id, 1), raw)
                    found += obj.get("findings", []) if isinstance(obj, dict) else []
                except ModelOutputError as e:
                    issues.append(issue(ch["id"], f"QA AI ({prefix}) trả định dạng lỗi, bỏ qua lượt này: {e}", "Minor", ""))
        for f in found:
            typ, sev, ev = str(f.get("type", "")), f.get("severity"), str(f.get("evidence", ""))
            sev = "Minor" if typ == "UNVERIFIABLE" else (sev if sev in SEV else "Major")
            note = ""
            if typ in TEXT_TYPES and (not ev or norm(ev) not in whole):
                sev, note = "Minor", " [chưa xác minh: trích dẫn không có trong dữ liệu]"
            loc = str(f.get("loc", ch["id"]))
            ptr = pointer_for_id(ch, loc.split("/")[-1])
            if ptr and typ in TEXT_TYPES + ("MISSING_TAG",):
                ptr += "/historicity" if typ == "MISSING_TAG" else "/text"
            issues.append(issue(loc, f"[AI {typ}] {ev[:120]}{note}", sev, str(f.get("suggested_fix", "")), ptr))
        return issues

    def check_data(self):
        """Anchors, nhân vật, art, choice/ending và vét cạn kết thúc."""
        cx, out = self.ctx, []
        out += self.lore.check_anchors(cx.read("meta/history_anchors.json"))
        chars = cx.read("characters/characters.json")
        out += self.lore.check(Task("s1:characters", "s1", "adopt_characters"), chars) if chars else [issue("characters.json", "Chưa có file", "Blocker", "Chạy trạm 1")]
        out += self.art.verify_assets()
        reg, end = cx.read("choices/choice_registry.json"), cx.read("endings/endings.json")
        gc = cx.read("meta/game_config.json") or {}
        if not reg or not end:
            return out + [issue("choices/endings", "Thiếu choice_registry.json hoặc endings.json", "Blocker", "Tạo file")]
        for c in reg["choices"]:
            if sorted(o["id"] for o in c["options"]) != ["A", "B", "C"]:
                out.append(issue(c["choice_id"], "Choice phải có đúng 3 phương án A, B, C", "Blocker", "Sửa registry"))
        start, lim = gc.get("start_state", dict.fromkeys(V.VARS, 10)), gc.get("clamp", {"min": 0, "max": 50})
        ids = sorted(c["choice_id"] for c in reg["choices"])
        eff = {c["choice_id"]: {o["id"]: o["effects"] for o in c["options"]} for c in reg["choices"]}
        counts, order = dict.fromkeys((e["id"] for e in end["endings"]), 0), end["order"]
        rules = {e["id"]: e["rule"] for e in end["endings"]}
        for picks in itertools.product("ABC", repeat=len(ids)):
            s = dict(start)
            for cid, p in zip(ids, picks):
                for v in V.VARS: s[v] = max(lim["min"], min(lim["max"], s[v] + eff[cid][p][v]))
            counts[next(e for e in order if eval_rule(rules[e], s))] += 1
        for e, n in counts.items():
            if n == 0: out.append(issue(e, f"Kết thúc {e} không đạt được ở đường đi nào", "Blocker", "Chỉnh ngưỡng trong endings.json"))
        want = V.brute({c: {o: tuple(eff[c][o][v] for v in V.VARS) for o in eff[c]} for c in eff})
        got = {k.replace("ending_", ""): v for k, v in counts.items()}
        if got != want:
            out.append(issue("validate.py", f"Ngưỡng cứng trong validate.py ({want}) lệch endings.json ({got})", "Major", "Đồng bộ eval_ending() với endings.json"))
        self.ending_counts = counts
        return out

    def check_gate(self):
        """validate.py toàn cục + đủ chương/map theo kế hoạch."""
        cx, out = self.ctx, list(self.tools.run_validate())
        partial = bool(cx.cfg["unity"].get("allow_partial"))
        for cid, c in cx.chapter_plan().items():
            for rel, what in ((f"chapters/{cid}.json", "chương"), (f"maps/{c['map_id']}.json", "map")):
                if not (cx.data / rel).exists():
                    out.append(issue(rel, f"Thiếu {what} theo chapter_plan", "Minor" if partial else "Blocker", "Chạy trạm tương ứng hoặc bật unity.allow_partial"))
        return out

    # ------------------------------------------------------------ Ghi
    def commit(self, task, o):
        """Chương được sửa thì ghi lại; các loại khác không ghi dữ liệu."""
        if task.kind == "qa_chapter":
            return [self.tools.write_json(f"chapters/{o['id']}.json", o)]
        return []


# ---------------------------------------------------------------- Gói Claude
def export_claude_bundle(ctx, task, result, title="Đại Cồ Việt — Vạn Thắng Vương"):
    """Ghi Gói Claude (CONTEXT PACK v1, ngắn gọn) vào claude.bundle_dir; trả đường dẫn file .md."""
    cfg = ctx.cfg["claude"]
    d = qr.resolve(ctx.cfg, cfg["bundle_dir"]); d.mkdir(parents=True, exist_ok=True)
    path = d / f"{slug(task.id)}_{time.strftime('%Y%m%d_%H%M%S')}.md"
    rows = sorted(result.issues, key=lambda i: SEV[i["sev"]])[: int(cfg["max_error_rows"])]
    table = "\n".join(f"| {i['loc']} | {i['err'].replace('|', '/')} | {i['sev']} | {i.get('fix', '').replace('|', '/')} |" for i in rows)
    last = ctx.workspace / "runs" / task.id.replace(":", "_") / "last_output.json"
    obj = json.loads(last.read_text(encoding="utf-8")) if last.exists() else None
    excerpt, budget = [], int(cfg["max_excerpt_lines"])
    for i in rows:
        if budget <= 0: break
        if obj is not None and i.get("ptr"):
            cur = obj
            try:
                for k in i["ptr"].strip("/").split("/"):
                    cur = cur[int(k)] if isinstance(cur, list) else cur[k]
                ln = json.dumps(cur, ensure_ascii=False, indent=1).splitlines()[:budget]
                excerpt += [f"# {i['ptr']}"] + ln; budget -= len(ln) + 1
            except (KeyError, IndexError, ValueError): pass
        elif obj is not None and isinstance(obj, dict) and "files" in obj and ":" in i["loc"]:
            f, _, n = i["loc"].partition(":")
            if f in obj["files"] and n.isdigit():
                src = obj["files"][f].splitlines(); a = max(0, int(n) - 3)
                seg = [f"{a + j + 1:4d}| {t}" for j, t in enumerate(src[a:a + 6])]
                excerpt += [f"# {f}"] + seg; budget -= len(seg) + 1
    ids = sorted(set(re.findall(r"\b(?:char|map|choice|sc|ch|ln)_[a-z0-9_]+", " ".join(i["loc"] + " " + i["err"] for i in rows))))[:30]
    md = (f"[CONTEXT PACK v1]\nDự án: {title} (Unity, Tactical RPG mobile).\nKhóa cố định: schema v1.0; mốc 944/965–967/968; clamp biến 0–50; câu thoại ≤ 140 ký tự.\n"
          f"Mục tiêu lượt này: sửa các lỗi còn lại của `{task.id}` ({result.note}).\n\nBẢNG LỖI:\n| Vị trí | Lỗi | Mức độ | Đề xuất sửa |\n|---|---|---|---|\n{table}\n\n"
          f"TRÍCH ĐOẠN (≤ {cfg['max_excerpt_lines']} dòng):\n```\n" + ("\n".join(excerpt) or "(không có; xem file trong Data/ hoặc Workspace/runs)") + f"\n```\n\n"
          f"Id liên quan: {', '.join(ids) or '(không)'}\n\n"
          "YÊU CẦU: trả lời bằng MỘT khối duy nhất:\n- Dữ liệu JSON: ```json {\"patch\":[{\"op\":\"replace\",\"path\":\"/json/pointer\",\"value\":...}]} ```\n"
          "- Mã C#: các khối `=== EDIT: <file> ===` với `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` / `=== END EDIT ===`.\n"
          "Sửa tối thiểu; không thêm sự kiện lịch sử ngoài anchors; nếu cần đổi schema thì nêu rõ và tăng schema_version.\n")
    path.write_text(md, encoding="utf-8")
    return path
