#!/usr/bin/env python3
"""agents/narrative_agent.py - Trạm 2: Narrative & Dialogue Agent.

Sinh chương ch_aX_NN.json (cảnh, thoại, choice) bằng Prompt 1 và tự sửa tất định những lỗi máy móc
(id cảnh/câu, chuỗi next, map_id, effects/flags/next_scene của choice) để Qwen4 chỉ phải sửa nội dung.

Thứ tự cảnh:
- Không choice: intro, pre_battle, battle, post_battle        (_01.._04)
- Có choice   : intro, pre_battle, battle, choice, post_battle (_01.._05); next_scene của choice = cảnh _05.
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.base_agent import (BaseAgent, MissingInputError, Task, chapter_key, issue, sha, HIST)

LINE_RANGE = {"intro": (8, 12), "pre_battle": (10, 16), "post_battle": (8, 12)}


class NarrativeAgent(BaseAgent):
    """Mỗi chương là một Task độc lập `s2:<chapter_id>`; phụ thuộc map của chương và dữ liệu Trạm 1."""

    station = "s2"
    name = "Narrative & Dialogue Agent"
    fix_kind = "Chapter (chương game: cảnh, thoại, lựa chọn)"
    fix_rules = ("Câu thoại ≤ 140 ký tự; speaker chỉ thuộc nhân vật cho phép hoặc narrator; mỗi câu có historicity; "
                 "không nhắc năm ngoài anchors; không dùng từ Fire Emblem; không đổi id, effects, next_scene.")

    # ------------------------------------------------------------ Kế hoạch
    def plan_tasks(self):
        """Một Task cho mỗi chương trong chapter_plan.json."""
        eff = self.ctx.cfg["pipeline"]["effort"]
        out = []
        for cid, ch in self.ctx.chapter_plan().items():
            has_choice = self.choice_id(ch) is not None
            out.append(Task(id=f"s2:{cid}", station="s2", kind="chapter", pool="llm",
                            depends_on=["s1:anchors", "s1:characters", f"s3:{ch['map_id']}"],
                            params={"chapter_id": cid}, effort=eff["s2_key_scene"] if has_choice else eff["s2_narrative"]))
        return out

    # ------------------------------------------------------------ Dữ liệu đầu vào
    @staticmethod
    def choice_id(plan_entry):
        """Suy choice_id từ chuỗi 'CHOICE aN' trong brief_vi của kế hoạch chương; None nếu không có."""
        m = re.search(r"CHOICE\s+(a[2-5])", plan_entry.get("brief_vi", ""), re.I)
        return f"choice_{m.group(1).lower()}" if m else None

    def info(self, task):
        """Gom mọi dữ liệu đầu vào của một chương."""
        cx = self.ctx
        cid = task.params["chapter_id"]
        plan = cx.chapter_plan().get(cid)
        if not plan:
            raise MissingInputError(f"{cid} không có trong chapter_plan.json")
        m = re.match(r"^ch_a(\d)_(\d{2})$", cid)
        if not m:
            raise MissingInputError(f"id chương sai quy ước: {cid}")
        act_n, ch_n = m.group(1), m.group(2)
        act_id = f"act_0{act_n}"
        mp = cx.map_data(plan["map_id"])
        if mp is None:
            raise MissingInputError(f"Chưa có Data/maps/{plan['map_id']}.json (Trạm 3 phải xong trước)")
        chid = self.choice_id(plan)
        reg = cx.choices().get(chid) if chid else None
        if chid and reg is None:
            raise MissingInputError(f"{chid} không có trong choice_registry.json")
        act = cx.acts().get(act_id, {})
        enemies = {e["unit_ref"] for e in mp.get("enemy_spawns", []) if str(e.get("unit_ref", "")).startswith("char_")}
        boss = (mp.get("objective", {}).get("params") or {}).get("boss_id")
        if boss: enemies.add(boss)
        chars = cx.characters()
        allowed = {}
        for k, c in chars.items():
            jc = c.get("join_chapter")
            if jc is None or chapter_key(jc) <= chapter_key(cid) or k in enemies:
                allowed[k] = c
        return {"cid": cid, "plan": plan, "act_id": act_id, "act_n": act_n, "ch_n": ch_n, "map": mp, "choice_id": chid,
                "registry": reg, "act": act, "allowed": allowed, "enemies": enemies}

    def relevant_anchors(self, act_n):
        """Chọn mốc có liên quan tới hồi (theo trường use); nếu không chọn được thì lấy tất cả."""
        sel = []
        for a in self.ctx.anchors():
            use = a.get("use", "")
            ok = (f"act_0{act_n}" in use or any(t in use for t in ("toàn game", "bối cảnh", "nhân vật", "tham chiếu")))
            m = re.search(r"act_0(\d)\.\.act_0(\d)", use)
            if m and int(m.group(1)) <= int(act_n) <= int(m.group(2)): ok = True
            m = re.search(r"act_0(\d)\+", use)
            if m and int(act_n) >= int(m.group(1)): ok = True
            if ok: sel.append(a)
        return sel or self.ctx.anchors()

    @staticmethod
    def slim_char(c, allowed_ids):
        """Rút gọn nhân vật cho prompt: giữ giọng nói và quan hệ nằm trong nhóm cho phép."""
        return {"id": c["id"], "name": c["name"], "historicity": c["historicity"], "join_chapter": c.get("join_chapter"),
                "voice_tone": c["voice_tone"], "relations": [r for r in c.get("relations", []) if r["target_id"] in allowed_ids]}

    def context_background(self, inf):
        """Soạn BỐI CẢNH CHƯƠNG có nhãn lịch sử (không thêm sự kiện ngoài kế hoạch)."""
        p, a = inf["plan"], inf["act"]
        return (f"[CAN_KIEM_CHUNG] Hồi: {a.get('title_vi', '')}, giai đoạn {a.get('year_range', '')} (chia mốc trong 965–967 là HU_CAU). "
                f"Địa điểm: {p['location_vi']}. [HU_CAU] Nội dung màn: {p['brief_vi']}. Tên chương: {p['title_vi']}.")

    def mapping(self, inf):
        """Bảng thay biến cho prompt1_chapter."""
        allowed_ids = set(inf["allowed"])
        mp = inf["map"]
        return {"CHAPTER_ID": inf["cid"], "ACT_ID": inf["act_id"], "MAP_ID": inf["plan"]["map_id"],
                "CHOICE_ID": inf["choice_id"] or "null", "BOI_CANH": self.context_background(inf),
                "HISTORY_ANCHORS": self.relevant_anchors(inf["act_n"]),
                "CHARACTERS_ALLOWED": [self.slim_char(c, allowed_ids) for c in inf["allowed"].values()],
                "MAP_OBJECTIVE": {"map_id": mp.get("id"), "objective": mp.get("objective"), "lose_conditions": mp.get("lose_conditions")},
                "CHOICE_REGISTRY": inf["registry"] if inf["registry"] else "null"}

    def inputs_for_hash(self, task):
        """Mọi thứ làm đổi nội dung chương: prompt, dữ liệu đầu vào, model, effort."""
        inf = self.info(task)
        return [self.tools.read_prompt("prompt1"), self.tools.system_prompt(), self.mapping(inf), task.effort, self.ctx.cfg["qwen"]["model"]]

    # ------------------------------------------------------------ Sinh
    def generate(self, task, feedback=None):
        """Gọi Qwen4 với Prompt 1 (kèm phản hồi lỗi parse nếu lần trước hỏng)."""
        inf = self.info(task)
        user = self.tools.render(self.tools.read_prompt("prompt1"), self.mapping(inf))
        if feedback:
            user += f"\n\nLẦN TRƯỚC ĐẦU RA LỖI: {feedback}\nHãy xuất lại JSON Chapter đầy đủ và hợp lệ."
        return self.tools.call_json(user, task.effort)

    # ------------------------------------------------------------ Sửa tất định
    def expected_types(self, has_choice):
        """Chuỗi loại cảnh mong đợi."""
        return ["intro", "pre_battle", "battle", "choice", "post_battle"] if has_choice else ["intro", "pre_battle", "battle", "post_battle"]

    def sanitize(self, task, ch):
        """Chuẩn hoá cơ học: id, schema, thứ tự cảnh, id cảnh/câu, next, map_id, objective_ref, choice."""
        if not isinstance(ch, dict):
            return ch
        inf = self.info(task)
        ch["schema_version"], ch["id"], ch["act_id"] = "1.0", inf["cid"], inf["act_id"]
        ch.setdefault("unlock", {"requires_chapters": [], "requires_flags": []})
        ch.setdefault("generic_units", [])
        scenes = ch.get("scenes")
        if not isinstance(scenes, list):
            return ch
        want = self.expected_types(inf["choice_id"] is not None)
        got = [s.get("type") for s in scenes if isinstance(s, dict)]
        if sorted(got) == sorted(want):  # đủ cảnh, chỉ sai thứ tự → sắp lại
            scenes.sort(key=lambda s: want.index(s["type"]))
        prefix = f"sc_a{inf['act_n']}_{inf['ch_n']}_"
        for i, s in enumerate(scenes, 1):
            if not isinstance(s, dict): continue
            s["id"] = f"{prefix}{i:02d}"
            for j, ln in enumerate(s.get("lines", []) or [], 1):
                if isinstance(ln, dict): ln["id"] = f"ln_a{inf['act_n']}_{inf['ch_n']}_{i:02d}_{j:03d}"
            t = s.get("type")
            s["next"] = None if t in ("choice", "post_battle") or i == len(scenes) else f"{prefix}{i + 1:02d}"
            if t == "battle" and isinstance(s.get("battle"), dict):
                s["battle"]["map_id"] = inf["plan"]["map_id"]
                s["battle"]["objective_ref"] = (inf["map"].get("objective") or {}).get("type", s["battle"].get("objective_ref"))
            if t == "choice" and isinstance(s.get("choice"), dict) and inf["registry"]:
                s["choice"]["choice_id"] = inf["choice_id"]
                reg = {o["id"]: o for o in inf["registry"]["options"]}
                for o in s["choice"].get("options", []):
                    r = reg.get(o.get("id"))
                    if r:  # sao chép NGUYÊN VĂN từ registry
                        o["effects"], o["flags_set"], o["next_scene"] = dict(r["effects"]), list(r["flags_set"]), r["next_scene"]
        return ch

    # ------------------------------------------------------------ Kiểm
    def check(self, task, ch):
        """Luật cứng của chương: cấu trúc, cảnh, thoại, battle, choice, giới hạn mobile."""
        inf, laws = self.info(task), self.laws
        cid, out = inf["cid"], []
        if not isinstance(ch, dict) or not isinstance(ch.get("scenes"), list):
            return [issue(cid, "Thiếu mảng scenes", "Blocker", "Sinh lại chương đúng schema")]
        if ch.get("historicity") not in HIST:
            out.append(issue(cid, "Chương thiếu/sai historicity", "Major", "Gắn nhãn lịch sử", "/historicity"))
        if not isinstance(ch.get("summary_vi"), str) or not ch["summary_vi"].strip():
            out.append(issue(cid, "Thiếu summary_vi", "Major", "Viết tóm tắt ≤ 300 ký tự", "/summary_vi"))
        elif len(ch["summary_vi"]) > 300:
            out.append(issue(cid, f"summary_vi {len(ch['summary_vi'])} ký tự > 300", "Major", "Rút gọn", "/summary_vi"))
        yh = str(ch.get("year_hint", ""))
        for y in re.findall(r"\b(\d{3,4})\b", yh):
            if y not in laws.years:
                out.append(issue(cid, f"year_hint chứa năm {y} ngoài anchors", "Major", "Dùng mốc trong anchors", "/year_hint"))
        generics = set()
        for k, g in enumerate(ch.get("generic_units", []) or []):
            gid = g.get("id", "") if isinstance(g, dict) else ""
            if not laws.id_ok("unit", gid):
                out.append(issue(cid, f"generic_units id '{gid}' sai quy ước unit_generic_*", "Blocker", "Đổi id", f"/generic_units/{k}/id"))
            generics.add(gid)
        speakers = set(inf["allowed"]) | generics | {"narrator"}
        scenes = ch["scenes"]
        want = self.expected_types(inf["choice_id"] is not None)
        got = [s.get("type") if isinstance(s, dict) else None for s in scenes]
        if got != want:
            out.append(issue(cid, f"Thứ tự/loại cảnh {got} khác yêu cầu {want}", "Blocker", "Sinh lại đủ cảnh đúng thứ tự"))
            return out
        for si, s in enumerate(scenes):
            t, sp = s["type"], f"/scenes/{si}"
            lines = s.get("lines") or []
            if t in LINE_RANGE:
                lo, hi = LINE_RANGE[t]
                if not lo <= len(lines) <= hi:
                    out.append(issue(f"{cid}/{s['id']}", f"Cảnh {t} có {len(lines)} câu, yêu cầu {lo}–{hi}", "Major", "Thêm/bớt câu cho đủ khoảng", sp + "/lines"))
            if len(lines) > 40:
                out.append(issue(f"{cid}/{s['id']}", "Cảnh > 40 câu", "Major", "Cắt bớt", sp + "/lines"))
            for li, ln in enumerate(lines):
                out += laws.check_line(ln, f"{sp}/lines/{li}", f"{cid}/{ln.get('id', '?')}", speakers)
            if t == "battle":
                b = s.get("battle") or {}
                if not isinstance(b, dict) or not b:
                    out.append(issue(f"{cid}/{s['id']}", "Cảnh battle thiếu khối battle", "Blocker", "Bổ sung battle", sp + "/battle")); continue
                for k, rid in enumerate(b.get("player_roster", []) or []):
                    if rid not in inf["allowed"] or rid in inf["enemies"]:
                        out.append(issue(f"{cid}/{s['id']}", f"player_roster có '{rid}' không hợp lệ", "Blocker", "Chỉ dùng nhân vật đã gia nhập", f"{sp}/battle/player_roster/{k}"))
                if not b.get("player_roster"):
                    out.append(issue(f"{cid}/{s['id']}", "player_roster rỗng", "Blocker", "Liệt kê đội hình", sp + "/battle/player_roster"))
                boss = b.get("boss_id")
                if boss and boss not in inf["allowed"]:
                    out.append(issue(f"{cid}/{s['id']}", f"boss_id '{boss}' không có trong CONTEXT", "Blocker", "Dùng nhân vật địch của map", sp + "/battle/boss_id"))
                if "turn_limit" not in b:
                    out.append(issue(f"{cid}/{s['id']}", "Thiếu turn_limit (int hoặc null)", "Major", "Thêm turn_limit", sp + "/battle/turn_limit"))
            if t == "choice":
                c = s.get("choice") or {}
                opts = c.get("options") or []
                if sorted(o.get("id") for o in opts if isinstance(o, dict)) != ["A", "B", "C"]:
                    out.append(issue(f"{cid}/{s['id']}", "Choice phải có đúng 3 phương án A, B, C", "Blocker", "Bổ sung phương án", sp + "/choice/options"))
                if not c.get("prompt_vi"):
                    out.append(issue(f"{cid}/{s['id']}", "Thiếu prompt_vi", "Major", "Viết câu hỏi lựa chọn", sp + "/choice/prompt_vi"))
                for k, o in enumerate(opts):
                    if len(o.get("label_vi", "")) > 60 or not o.get("label_vi"):
                        out.append(issue(f"{cid}/{s['id']}/{o.get('id')}", "label_vi trống hoặc > 60 ký tự", "Major", "Viết ≤ 60 ký tự", f"{sp}/choice/options/{k}/label_vi"))
                    if len(o.get("preview_vi", "")) > 100 or not o.get("preview_vi"):
                        out.append(issue(f"{cid}/{s['id']}/{o.get('id')}", "preview_vi trống hoặc > 100 ký tự", "Major", "Viết ≤ 100 ký tự", f"{sp}/choice/options/{k}/preview_vi"))
        if inf["choice_id"] and scenes[-1]["id"] not in {o.get("next_scene") for s in scenes if s["type"] == "choice" for o in s["choice"].get("options", [])}:
            out.append(issue(cid, "next_scene của choice không trỏ tới cảnh post_battle cuối chương", "Blocker", "Đồng bộ với choice_registry"))
        return out

    # ------------------------------------------------------------ Ghi
    def commit(self, task, ch):
        """Ghi Data/chapters/<id>.json."""
        return [self.tools.write_json(f"chapters/{ch['id']}.json", ch)]
