#!/usr/bin/env python3
"""agents/lore_agent.py - Trạm 1: Lore & Character Agent.

Hai chế độ cho mỗi đầu ra (history_anchors.json, characters.json):
- NHẬN SẴN CÓ (adopt): file đã tồn tại (do bạn kiểm chứng) và lore.regenerate = false → chỉ kiểm cấu trúc,
  KHÔNG gọi Qwen, KHÔNG ghi đè.
- SINH MỚI: trích từ văn bản thô (paths.source_text) theo từng đoạn; nhân vật đi qua 3 bước
  roster → hồ sơ từng người (s1:char:<id>, chạy song song được) → gộp (s1:characters).

Mốc khoá 944 / 965–967 / 968 luôn được chèn, không phụ thuộc kết quả của Qwen.
Khi task mở rộng đồ thị (spawn), task có id trùng id cũ nghĩa là CẬP NHẬT phụ thuộc của task đó.
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.base_agent import (BaseAgent, MissingInputError, ModelOutputError, Task, V, HIST, issue, sha, slug)

CERT = ("SU_THUC", "TRUYEN_THUYET", "CAN_KIEM_CHUNG")
ARCHETYPES = ("Lord", "Mentor", "Rival General", "Scheming Warlord", "Proud Remnant", "Brave Companion",
              "Tactician", "Cleric", "Young Cavalier")
BASE_FORBIDDEN = ["ok", "tuyệt vời", "fan", "cool", "sếp"]
STAT_KEYS = ["hp", "str", "skl", "spd", "lck", "def", "res", "mov"]
GROWTH_KEYS = ["hp", "str", "skl", "spd", "lck", "def", "res"]
REQUIRED = ["id", "name", "historicity", "class_archetype", "fe_reference", "viet_identity", "personality_core", "motivation",
            "voice_tone", "title_by_act", "relations", "stats", "skills", "join_chapter", "notes_history"]

# Ba mốc khoá theo yêu cầu dự án (không để Qwen quyết định).
LOCKED = [
    {"id": "anc_944", "year": "944", "text_vi": "Ngô Quyền mất; Dương Tam Kha cướp ngôi, nhà Ngô suy yếu, mầm loạn sứ quân.",
     "certainty": "SU_THUC", "source_note": "Đại Việt sử ký toàn thư", "use": "act_01"},
    {"id": "anc_965_967", "year": "965", "year_end": "967", "text_vi": "Giai đoạn loạn 12 sứ quân và Đinh Bộ Lĩnh dẹp loạn, hoàn tất khoảng năm 967.",
     "certainty": "SU_THUC", "source_note": "Đại Việt sử ký toàn thư; chi tiết từng trận là HU_CAU", "use": "act_02..act_04"},
    {"id": "anc_968", "year": "968", "text_vi": "Đinh Bộ Lĩnh lên ngôi Hoàng đế, đặt quốc hiệu Đại Cồ Việt, đóng đô Hoa Lư.",
     "certainty": "SU_THUC", "source_note": "Đại Việt sử ký toàn thư", "use": "act_05"},
]


def norm(s):
    """Chuẩn hoá để so khớp trích dẫn: chữ thường, gộp khoảng trắng."""
    return re.sub(r"\s+", " ", (s or "").casefold()).strip()


class LoreAgent(BaseAgent):
    """Trạm 1: đưa văn bản thô thành history_anchors.json và characters.json (hoặc nhận bản sẵn có)."""

    station = "s1"
    name = "Lore & Character Agent"
    fix_kind = "hồ sơ nhân vật / mốc lịch sử"
    fix_rules = "Chỉ dùng thông tin trong văn bản nguồn; không bịa lịch sử; chi tiết gameplay gắn HU_CAU; không nhắc Fire Emblem."

    # ------------------------------------------------------------ Đường dẫn & nguồn
    @property
    def state_dir(self):
        """Thư mục trung gian Workspace/state."""
        return self.ctx.workspace / "state"

    def source_text(self):
        """Đọc văn bản thô (paths.source_text)."""
        import qwen_runner as qr
        p = qr.resolve(self.ctx.cfg, "source_text")
        if not p.exists():
            raise MissingInputError(f"Không thấy văn bản nguồn: {p}")
        return p.read_text(encoding="utf-8-sig")

    def chunks(self):
        """Chia văn bản nguồn theo dòng thành các đoạn ≤ lore.chunk_chars ký tự."""
        n = int(self.ctx.cfg.get("lore", {}).get("chunk_chars", 6000))
        out, cur = [], ""
        for ln in self.source_text().splitlines():
            while len(ln) > n:
                if cur: out.append(cur); cur = ""
                out.append(ln[:n]); ln = ln[n:]
            if len(cur) + len(ln) + 1 > n and cur:
                out.append(cur); cur = ""
            cur += ln + "\n"
        if cur.strip(): out.append(cur)
        return out

    def regenerate(self):
        """True nếu cấu hình bắt sinh lại dù đã có file."""
        return bool(self.ctx.cfg.get("lore", {}).get("regenerate", False))

    # ------------------------------------------------------------ Kế hoạch
    def plan_tasks(self):
        """Nhận sẵn có nếu file đã tồn tại; ngược lại lập đường sinh mới."""
        cx, eff = self.ctx, self.ctx.cfg["pipeline"]["effort"]["s1_lore"]
        tasks = []
        have_a = (cx.data / "meta/history_anchors.json").exists() and not self.regenerate()
        have_c = (cx.data / "characters/characters.json").exists() and not self.regenerate()
        tasks.append(Task("s1:anchors", "s1", "adopt_anchors" if have_a else "anchors", [], {}, "cpu" if have_a else "llm", eff))
        if have_c:
            tasks.append(Task("s1:characters", "s1", "adopt_characters", ["s1:anchors"], {}, "cpu", "off"))
        else:
            tasks.append(Task("s1:roster", "s1", "roster", ["s1:anchors"], {}, "llm", eff))
            tasks.append(Task("s1:characters", "s1", "merge_characters", ["s1:roster"], {}, "cpu", "off"))
        return tasks

    def retries(self, task):
        """Việc không dùng AI (nhận sẵn có, gộp) không có vòng sửa bằng Qwen."""
        return 0 if task.kind in ("adopt_anchors", "adopt_characters", "merge_characters") else super().retries(task)

    def inputs_for_hash(self, task):
        """Băm theo loại: nhận sẵn có → nội dung file; sinh mới → prompt + nguồn + model."""
        cx, k = self.ctx, task.kind
        if k == "adopt_anchors": return [k, cx.read("meta/history_anchors.json")]
        if k == "adopt_characters": return [k, cx.read("characters/characters.json")]
        base = [k, task.params, task.effort, cx.cfg["qwen"]["model"], self.tools.system_prompt()]
        if k == "anchors": return base + [self.tools.read_prompt("prompt0a"), self.source_text()]
        if k == "roster": return base + [self.tools.read_prompt("prompt0b"), self.source_text()]
        if k == "character": return base + [self.tools.read_prompt("prompt0c"), self.source_text(), self.load_roster()]
        return base + [sorted(p.name for p in (self.state_dir / "characters_parts").glob("*.json")) if (self.state_dir / "characters_parts").exists() else []]

    # ------------------------------------------------------------ Sinh
    def generate(self, task, feedback=None):
        """Điều phối theo task.kind."""
        k = task.kind
        if k == "adopt_anchors": return self.ctx.read("meta/history_anchors.json"), "", 0
        if k == "adopt_characters": return self.ctx.read("characters/characters.json"), "", 0
        if k == "anchors": return self.gen_anchors(task)
        if k == "roster": return self.gen_roster(task)
        if k == "character": return self.gen_character(task, feedback)
        if k == "merge_characters": return self.gen_merge(task)
        raise MissingInputError(f"Loại task lạ: {k}")

    def per_chunk(self, prefix, task):
        """Gọi Qwen cho từng đoạn nguồn; thử lại 1 lần nếu JSON hỏng. Trả (danh_sách_đối_tượng, raw, tokens)."""
        parts, raws, tokens, chs = [], [], 0, self.chunks()
        tpl = self.tools.read_prompt(prefix)
        for i, ch in enumerate(chs, 1):
            self.ctx.check_cancel()
            user = self.tools.render(tpl, {"CHUNK_INDEX": i, "CHUNK_TOTAL": len(chs), "SOURCE_CHUNK": ch})
            for tries in (1, 2):
                try:
                    obj, raw, tk = self.tools.call_json(user, task.effort)
                    break
                except ModelOutputError:
                    if tries == 2: raise
            raws.append(f"--- đoạn {i}/{len(chs)} ---\n{raw}"); tokens += tk; parts.append(obj)
        return parts, "\n".join(raws), tokens

    def gen_anchors(self, task):
        """Trích mốc từng đoạn, chèn mốc khoá, gộp trùng, kiểm chứng trích dẫn với nguồn."""
        parts, raw, tk = self.per_chunk("prompt0a", task)
        src = norm(self.source_text())
        out, seen = [dict(a) for a in LOCKED], {(a["year"], a.get("year_end"), slug(a["text_vi"])[:40]) for a in LOCKED}
        ids = {a["id"] for a in out}
        for part in parts:
            for a in (part.get("anchors") if isinstance(part, dict) else None) or []:
                years = re.findall(r"\b(\d{3,4})\b", str(a.get("year", "")))
                if not years or not a.get("text_vi"):
                    continue
                year, yend = years[0], (re.findall(r"\b(\d{3,4})\b", str(a.get("year_end", ""))) or [None])[0]
                key = (year, yend, slug(a["text_vi"])[:40])
                if key in seen:
                    continue
                seen.add(key)
                cert = a.get("certainty") if a.get("certainty") in CERT else "CAN_KIEM_CHUNG"
                ev = (a.get("evidence") or "").strip()
                verified = bool(ev) and norm(ev) in src
                if not verified and cert == "SU_THUC":
                    cert = "CAN_KIEM_CHUNG"   # không đối chiếu được trích dẫn → hạ độ chắc chắn
                aid = a["id"] if re.match(r"^anc_[a-z0-9_]+$", str(a.get("id", ""))) else f"anc_{year}_{slug(a['text_vi'])[:18]}"
                base, n = aid, 2
                while aid in ids:
                    aid, n = f"{base}_{n}", n + 1
                ids.add(aid)
                rec = {"id": aid, "year": year, **({"year_end": yend} if yend else {}), "text_vi": a["text_vi"].strip(),
                       "certainty": cert, "source_note": (f"Văn bản đầu vào: “{ev}”" if verified else "Trích dẫn chưa đối chiếu được với văn bản nguồn; cần kiểm chứng"),
                       "use": a.get("use") or "bối cảnh"}
                out.append(rec)
        return {"schema_version": "1.0", "global_rules": [
            "Không viết sự kiện sau 968 ngoài đoạn hậu vận HU_CAU của kết thúc.",
            "Không dùng súng đạn, tiền giấy, chữ quốc ngữ, thuật ngữ hiện đại.",
            "Mọi chi tiết ngoài anchors phải gắn HU_CAU hoặc CAN_KIEM_CHUNG.",
            "Không đảo thứ tự: 944 → 965 → 965–967 → 968."], "anchors": out}, raw, tk

    def gen_roster(self, task):
        """Liệt kê nhân vật có tên từng đoạn rồi gộp theo tên không dấu; bỏ tên không có trong nguồn."""
        parts, raw, tk = self.per_chunk("prompt0b", task)
        src, merged = norm(self.source_text()), {}
        for part in parts:
            for r in (part.get("roster") if isinstance(part, dict) else None) or []:
                name = (r.get("name") or "").strip()
                if not name or norm(name) not in src:
                    continue   # tên không có trong nguồn → có thể bịa
                cid = "char_" + slug(name)
                hist = r.get("historicity") if r.get("historicity") in HIST else "CAN_KIEM_CHUNG"
                if cid in merged:
                    if merged[cid]["historicity"] != hist: merged[cid]["historicity"] = "CAN_KIEM_CHUNG"
                    continue
                merged[cid] = {"id": cid, "name": name, "historicity": hist, "role_vi": (r.get("role_vi") or "")[:80],
                               "faction": r.get("faction") or "other"}
        return {"roster": list(merged.values())}, raw, tk

    def load_roster(self):
        """Đọc Workspace/state/roster.json (do task s1:roster ghi)."""
        p = self.state_dir / "roster.json"
        if not p.exists():
            raise MissingInputError("Chưa có roster.json (task s1:roster chưa PASS)")
        return json.loads(p.read_text(encoding="utf-8"))["roster"]

    def excerpts_for(self, name):
        """Gom các dòng nguồn có nhắc tên (tối đa ~2500 ký tự) để cấp cho prompt hồ sơ."""
        key, out, size = norm(name), [], 0
        for ln in self.source_text().splitlines():
            if key in norm(ln) and ln.strip():
                out.append(ln.strip()); size += len(ln)
                if size > 2500: break
        return "\n".join(out) or "(không có trích đoạn)"

    def gen_character(self, task, feedback):
        """Sinh hồ sơ một nhân vật bằng prompt0c."""
        roster = self.load_roster()
        entry = next((r for r in roster if r["id"] == task.params["char_id"]), None)
        if not entry:
            raise MissingInputError(f"{task.params['char_id']} không có trong roster")
        user = self.tools.render(self.tools.read_prompt("prompt0c"), {
            "CHAR_ENTRY": entry, "ALL_IDS": [r["id"] for r in roster], "CHAPTER_IDS": list(self.ctx.chapter_plan()),
            "ANCHORS": self.ctx.anchors(), "EXCERPTS": self.excerpts_for(entry["name"])})
        if feedback:
            user += f"\n\nLẦN TRƯỚC ĐẦU RA LỖI: {feedback}\nXuất lại đúng một object Character."
        return self.tools.call_json(user, task.effort)

    def gen_merge(self, task):
        """Gộp các hồ sơ thành characters.json theo thứ tự roster."""
        roster, parts_dir, chars = self.load_roster(), self.state_dir / "characters_parts", []
        for r in roster:
            p = parts_dir / f"{r['id']}.json"
            if not p.exists():
                raise MissingInputError(f"Thiếu hồ sơ {r['id']} (task s1:char:{r['id']} chưa PASS)")
            chars.append(json.loads(p.read_text(encoding="utf-8")))
        return {"schema_version": "1.0", "characters": chars}, "", 0

    # ------------------------------------------------------------ Sửa tất định
    def sanitize(self, task, o):
        """Chuẩn hoá cơ học theo loại task."""
        if task.kind == "character" and isinstance(o, dict):
            o["id"] = task.params["char_id"]
            vt = o.get("voice_tone")
            if isinstance(vt, dict):   # luôn có bộ từ cấm nền của dự án
                fw = vt.setdefault("forbidden_words", [])
                for w in BASE_FORBIDDEN:
                    if w not in fw: fw.append(w)
        if task.kind == "merge_characters" and isinstance(o, dict):   # bỏ quan hệ trỏ tới nhân vật không tồn tại
            ids = {c.get("id") for c in o["characters"]}
            for c in o["characters"]:
                c["relations"] = [r for r in c.get("relations", []) if r.get("target_id") in ids]
                if isinstance(c.get("voice_tone", {}).get("address_as"), dict):
                    c["voice_tone"]["address_as"] = {k: v for k, v in c["voice_tone"]["address_as"].items() if k in ids}
        return o

    # ------------------------------------------------------------ Kiểm
    def check(self, task, o):
        """Kiểm theo loại task."""
        k = task.kind
        if k in ("adopt_anchors", "anchors"): return self.check_anchors(o)
        if k == "roster": return self.check_roster(o)
        if k == "character":
            ids = {r["id"] for r in self.load_roster()}
            return self.check_character(o, ids)
        chars = o.get("characters", []) if isinstance(o, dict) else []
        out, ids = [], {c.get("id") for c in chars}
        if not chars:
            return [issue("characters.json", "Không có nhân vật nào", "Blocker", "Chạy lại trạm 1")]
        if len(ids) != len(chars):
            out.append(issue("characters.json", "Trùng id nhân vật", "Blocker", "Đổi id trùng"))
        for c in chars:
            out += self.check_character(c, ids)
        return out

    def check_anchors(self, o):
        """Cấu trúc mốc, id không trùng, đủ ba mốc khoá."""
        out, a = [], (o or {}).get("anchors") if isinstance(o, dict) else None
        if not isinstance(a, list) or not a:
            return [issue("history_anchors.json", "Thiếu mảng anchors", "Blocker", "Sinh lại")]
        seen = set()
        for i, x in enumerate(a):
            loc = f"anchors[{i}] {x.get('id', '?')}"
            if not re.match(r"^anc_[a-z0-9_]+$", x.get("id", "")):
                out.append(issue(loc, "id sai quy ước anc_*", "Blocker", "Đổi id", f"/anchors/{i}/id"))
            if x.get("id") in seen:
                out.append(issue(loc, "Trùng id", "Blocker", "Đổi id", f"/anchors/{i}/id"))
            seen.add(x.get("id"))
            if not re.match(r"^\d{3,4}$", str(x.get("year", ""))):
                out.append(issue(loc, "year không phải 3–4 chữ số", "Blocker", "Sửa năm", f"/anchors/{i}/year"))
            if x.get("certainty") not in CERT:
                out.append(issue(loc, "certainty sai", "Major", "Dùng SU_THUC|TRUYEN_THUYET|CAN_KIEM_CHUNG", f"/anchors/{i}/certainty"))
            if not x.get("text_vi"):
                out.append(issue(loc, "Thiếu text_vi", "Major", "Viết nội dung", f"/anchors/{i}/text_vi"))
        have = {(x.get("year"), x.get("year_end")) for x in a}
        for y, ye in (("944", None), ("965", "967"), ("968", None)):
            if (y, ye) not in have:
                out.append(issue("history_anchors.json", f"Thiếu mốc khoá {y}{'–' + ye if ye else ''}", "Blocker", "Thêm mốc khoá"))
        return out

    def check_roster(self, o):
        """Roster không rỗng, id hợp lệ, không trùng."""
        r = (o or {}).get("roster") if isinstance(o, dict) else None
        if not r:
            return [issue("roster", "Không trích được nhân vật nào từ văn bản", "Blocker", "Kiểm tra paths.source_text và prompt0b")]
        ids = [x["id"] for x in r]
        out = [issue(f"roster {i}", "id sai quy ước char_*", "Blocker", "Đổi id") for i in ids if not re.match(V.ID["char"], i)]
        if len(set(ids)) != len(ids):
            out.append(issue("roster", "Trùng id", "Blocker", "Gộp mục trùng"))
        return out

    def check_character(self, c, ids):
        """Kiểm một hồ sơ nhân vật theo schema Phần 2.1."""
        if not isinstance(c, dict):
            return [issue("character", "Không phải object", "Blocker", "Sinh lại")]
        loc, out = c.get("id", "?"), []
        for f in REQUIRED:
            if f not in c:
                out.append(issue(loc, f"Thiếu trường {f}", "Blocker", "Bổ sung", f"/{f}"))
        if out:
            return out
        if not re.match(V.ID["char"], c["id"]): out.append(issue(loc, "id sai quy ước", "Blocker", "Đổi id", "/id"))
        if c["historicity"] not in HIST: out.append(issue(loc, "historicity sai", "Major", "Chọn nhãn hợp lệ", "/historicity"))
        if c["class_archetype"] not in ARCHETYPES: out.append(issue(loc, f"class_archetype '{c['class_archetype']}' ngoài danh sách", "Major", "Chọn " + "/".join(ARCHETYPES), "/class_archetype"))
        if not (isinstance(c["personality_core"], list) and len(c["personality_core"]) == 3): out.append(issue(loc, "personality_core phải có đúng 3 mục", "Major", "Sửa đủ 3", "/personality_core"))
        vt = c["voice_tone"] if isinstance(c["voice_tone"], dict) else {}
        for f in ("register", "sentence_style", "speech_habits", "forbidden_words", "address_as"):
            if f not in vt: out.append(issue(loc, f"voice_tone thiếu {f}", "Blocker", "Bổ sung", f"/voice_tone/{f}"))
        for k in vt.get("address_as", {}) if isinstance(vt.get("address_as"), dict) else []:
            if k not in ids: out.append(issue(loc, f"address_as trỏ id lạ '{k}'", "Major", "Chỉ dùng id trong danh sách", f"/voice_tone/address_as/{k}"))
        st = c["stats"] if isinstance(c["stats"], dict) else {}
        caps = (self.ctx.read("meta/game_config.json") or {}).get("stat_caps", {})
        for k in STAT_KEYS:
            v = st.get(k)
            if not isinstance(v, int) or v < 1 or v > caps.get(k, 60):
                out.append(issue(loc, f"stats.{k}={v} ngoài khoảng 1–{caps.get(k, 60)}", "Major", "Sửa số hợp lệ", f"/stats/{k}"))
        for k in GROWTH_KEYS:
            v = (st.get("growth") or {}).get(k)
            if not isinstance(v, int) or not 0 <= v <= 100:
                out.append(issue(loc, f"growth.{k}={v} ngoài 0–100", "Major", "Sửa số hợp lệ", f"/stats/growth/{k}"))
        for i, r in enumerate(c["relations"]):
            if r.get("target_id") not in ids: out.append(issue(loc, f"relations trỏ id lạ '{r.get('target_id')}'", "Major", "Xoá hoặc đổi id", f"/relations/{i}/target_id"))
        for i, s in enumerate(c["skills"]):
            if not re.match(V.ID["skill"] if "skill" in V.ID else r"^skill_[a-z0-9_]+$", s): out.append(issue(loc, f"skill '{s}' sai quy ước", "Major", "Đổi dạng skill_xxx", f"/skills/{i}"))
        jc = c["join_chapter"]
        if jc is not None and jc not in self.ctx.chapter_plan(): out.append(issue(loc, f"join_chapter '{jc}' không có trong chapter_plan", "Major", "Chọn chương có thật hoặc null", "/join_chapter"))
        for a in ("act_01", "act_02", "act_03", "act_04", "act_05"):
            if a not in (c["title_by_act"] if isinstance(c["title_by_act"], dict) else {}): out.append(issue(loc, f"title_by_act thiếu {a}", "Major", "Bổ sung", f"/title_by_act/{a}"))
        for w in V.BANNED:
            if re.search(r"\b" + re.escape(w) + r"\b", json.dumps(c, ensure_ascii=False), re.I) and w not in c["fe_reference"].lower():
                out.append(issue(loc, f"Rò rỉ Fire Emblem '{w}'", "Major", "Xoá"))
        if re.search(r"fire emblem|marth|\bike\b", c["fe_reference"], re.I): out.append(issue(loc, "fe_reference nêu tên tác phẩm/nhân vật FE", "Major", "Chỉ mô tả vai trò", "/fe_reference"))
        if "HU_CAU" not in c["notes_history"] and "HƯ CẤU" not in c["notes_history"]: out.append(issue(loc, "notes_history chưa tách phần HU_CAU", "Major", "Ghi rõ phần hư cấu", "/notes_history"))
        return out

    # ------------------------------------------------------------ Ghi & mở rộng
    def commit(self, task, o):
        """Ghi đầu ra: anchors/characters vào Data; roster và hồ sơ lẻ vào Workspace/state."""
        k, cx = task.kind, self.ctx
        if k == "adopt_anchors": return [cx.data / "meta/history_anchors.json"]
        if k == "adopt_characters": return [cx.data / "characters/characters.json"]
        if k == "anchors": return [self.tools.write_json("meta/history_anchors.json", o)]
        if k == "roster": return [self.tools.write_json(self.state_dir / "roster.json", o)]
        if k == "character": return [self.tools.write_json(self.state_dir / "characters_parts" / f"{o['id']}.json", o)]
        return [self.tools.write_json("characters/characters.json", o)]

    def after_pass(self, task, o):
        """Sau roster: sinh task hồ sơ từng người + cập nhật phụ thuộc của s1:characters."""
        if task.kind != "roster":
            return []
        eff = self.ctx.cfg["pipeline"]["effort"]["s1_lore"]
        kids = [Task(f"s1:char:{r['id']}", "s1", "character", ["s1:roster"], {"char_id": r["id"]}, "llm", eff) for r in o["roster"]]
        merge = Task("s1:characters", "s1", "merge_characters", ["s1:anchors"] + [t.id for t in kids], {}, "cpu", "off")
        return kids + [merge]
