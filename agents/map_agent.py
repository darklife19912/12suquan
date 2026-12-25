#!/usr/bin/env python3
"""agents/map_agent.py - Trạm 3: Map & Level Agent.

Sinh Data/maps/<map_id>.json (lưới 12×10, ký tự P R F H M W B V K S) bằng Prompt 3.
Kế hoạch từng map (độ khó, mục tiêu, boss, quân) đọc từ Data/meta/map_plan.json [HƯ CẤU], sửa tay được.

Luật cứng kiểm bằng code (không tin Qwen): kích thước, ký tự, tỉ lệ vật cản, spawn, liên thông (BFS),
điểm nghẽn thật (chặn một ô thì địch bị tách khỏi ta), địa hình phòng thủ gần địch, không đối xứng gương.
"""
import json, re, sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.base_agent import (BaseAgent, MissingInputError, Task, V, HIST, chapter_key, issue)

TERRAIN = set("PRFHMWBVKS")
BLOCK = set("MW")
DIFF_RANGE = {"easy": (6, 8), "normal": (9, 12), "hard": (12, 14)}
OBJECTIVES = ("rout", "seize", "defend_turns", "escort", "kill_boss")
AI_KINDS = ("aggressive", "guard", "hold_until_turn", "patrol")
FEATURES = ("gate", "chest", "village_visit", "bridge", "lever")
RIVAL_ARCH = {"Rival General", "Scheming Warlord", "Proud Remnant"}
ALLY_TITLES = ("Quy phục", "Trọng thần", "Công thần", "Đồng minh")
W, H = 12, 10


def bfs(rows, start, blocked=None):
    """Tập ô đi được từ start (4 hướng), bỏ qua M/W và ô blocked."""
    seen, q = {start}, deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (x + dx, y + dy)
            if 0 <= n[0] < W and 0 <= n[1] < H and n not in seen and rows[n[1]][n[0]] not in BLOCK and n != blocked:
                seen.add(n); q.append(n)
    return seen


class MapAgent(BaseAgent):
    """Mỗi map là một Task `s3:<map_id>`; chỉ cần dữ liệu nhân vật (Trạm 1)."""

    station = "s3"
    name = "Map & Level Agent"
    fix_kind = "BattleMap (lưới 12 cột × 10 hàng)"
    fix_rules = ("rows đúng 10 chuỗi × 12 ký tự thuộc P R F H M W B V K S; spawn nằm trên ô đi được (không M/W), không trùng ô; "
                 "mọi spawn liên thông; cần ≥ 2 điểm nghẽn; không đối xứng gương; unit_ref địch chỉ lấy từ danh sách cho phép.")

    # ------------------------------------------------------------ Kế hoạch & đầu vào
    def plan_tasks(self):
        """Một Task cho mỗi map_id trong chapter_plan.json."""
        eff = self.ctx.cfg["pipeline"]["effort"]["s3_map"]
        return [Task(f"s3:{c['map_id']}", "s3", "map", ["s1:characters"], {"map_id": c["map_id"], "chapter_id": cid}, "llm", eff)
                for cid, c in self.ctx.chapter_plan().items()]

    def plan_data(self):
        """Nội dung map_plan.json (hoặc rỗng nếu chưa có)."""
        return self.ctx.read("meta/map_plan.json") or {}

    def info(self, task):
        """Gom đầu vào của một map: kế hoạch, boss, quân địch cho phép, đội hình ta."""
        cx, mid, cid = self.ctx, task.params["map_id"], task.params["chapter_id"]
        chap = cx.chapter_plan().get(cid)
        if not chap:
            raise MissingInputError(f"{cid} không có trong chapter_plan.json")
        pl = (self.plan_data().get("maps") or {}).get(mid) or {
            "difficulty": "normal", "objective": {"type": "rout"}, "theme": chap["location_vi"], "boss": None,
            "enemy_units": ["unit_generic_quan_dich"], "player_extra_units": [], "note": "Không có trong map_plan.json: dùng mặc định."}
        chars, act = cx.characters(), f"act_0{cid[4]}"
        boss = pl.get("boss") or None
        if boss and boss not in chars and not boss.startswith("unit_generic_"):
            raise MissingInputError(f"map_plan: boss '{boss}' không có trong characters.json")
        enemy_chars = [boss] if boss and boss in chars else []
        roster = []
        for k, c in chars.items():
            jc = c.get("join_chapter")
            if k in enemy_chars or (jc and chapter_key(jc) > chapter_key(cid)):
                continue
            title = (c.get("title_by_act") or {}).get(act, "")
            rival = c.get("class_archetype") in RIVAL_ARCH and not any(t in title for t in ALLY_TITLES)
            if not rival:
                roster.append({"id": k, "class_archetype": c.get("class_archetype")})
        roster += [{"id": u, "class_archetype": "generic"} for u in pl.get("player_extra_units", [])]
        allowed_enemy = ([{"id": b, "role": "boss"} for b in ([boss] if boss else [])] +
                         [{"id": u, "role": "enemy"} for u in pl.get("enemy_units", [])])
        return {"map_id": mid, "cid": cid, "chapter": chap, "plan": pl, "boss": boss, "roster": roster,
                "allowed_enemy": allowed_enemy, "chars": chars, "classes": self.plan_data().get("classes", [])}

    def mapping(self, inf):
        """Bảng thay biến cho prompt3_map."""
        pl, obj = inf["plan"], inf["plan"]["objective"]
        hint = f" {json.dumps(obj['params_hint'], ensure_ascii=False)}" if obj.get("params_hint") else ""
        note = (pl.get("note", "") + f" Chương: {inf['chapter']['title_vi']} — {inf['chapter']['brief_vi']}. "
                "Trường class chỉ chọn trong: " + ", ".join(inf["classes"]) + ". "
                "unit_ref của quân địch chỉ lấy trong NHÂN VẬT ĐỊCH/BOSS CHO PHÉP. [HƯ CẤU]")
        return {"MAP_ID": inf["map_id"], "THEME": pl["theme"], "DIFFICULTY": pl["difficulty"],
                "OBJECTIVE": obj["type"] + hint, "DICH_BOSS": inf["allowed_enemy"], "ROSTER": inf["roster"], "GHI_CHU": note}

    def inputs_for_hash(self, task):
        """Mọi thứ làm đổi map: prompt, kế hoạch, đội hình, model, effort."""
        inf = self.info(task)
        return [self.tools.read_prompt("prompt3"), self.tools.system_prompt(), self.mapping(inf), task.effort, self.ctx.cfg["qwen"]["model"]]

    # ------------------------------------------------------------ Sinh & sửa tất định
    def generate(self, task, feedback=None):
        """Gọi Qwen4 với Prompt 3."""
        user = self.tools.render(self.tools.read_prompt("prompt3"), self.mapping(self.info(task)))
        if feedback:
            user += f"\n\nLẦN TRƯỚC ĐẦU RA LỖI: {feedback}\nXuất lại đúng một object BattleMap."
        return self.tools.call_json(user, task.effort)

    def sanitize(self, task, m):
        """Chuẩn hoá cơ học: id, kích thước, nhãn, objective theo kế hoạch, giá trị mặc định."""
        if not isinstance(m, dict):
            return m
        inf = self.info(task)
        m["schema_version"], m["id"], m["width"], m["height"] = "1.0", inf["map_id"], W, H
        if m.get("historicity") not in HIST: m["historicity"] = "HU_CAU"
        m.setdefault("name_vi", inf["chapter"]["title_vi"]); m.setdefault("theme_vi", inf["plan"]["theme"])
        if isinstance(m.get("rows"), list):
            m["rows"] = [str(r).strip().upper() for r in m["rows"]]
        for e in m.get("enemy_spawns", []) or []:
            if isinstance(e, dict) and isinstance(e.get("level"), str) and e["level"].isdigit(): e["level"] = int(e["level"])
        obj = m.get("objective")
        want = inf["plan"]["objective"]
        if isinstance(obj, dict):
            obj["type"] = want["type"]
            params = obj.setdefault("params", {})
            if want["type"] == "kill_boss" and inf["boss"]: params["boss_id"] = inf["boss"]
            if want["type"] == "defend_turns" and "turns" not in params and isinstance(want.get("params_hint"), dict):
                params["turns"] = want["params_hint"].get("turns")
        if not m.get("lose_conditions"): m["lose_conditions"] = ["char_dinh_bo_linh bị hạ"]
        if isinstance(m.get("est_turns"), str) and m["est_turns"].strip().isdigit(): m["est_turns"] = int(m["est_turns"])
        if not isinstance(m.get("est_turns"), int): m["est_turns"] = 10
        m.setdefault("features", []); m.setdefault("reinforcements", [])
        return m

    # ------------------------------------------------------------ Kiểm
    def check(self, task, m):
        """Luật cứng của map (xem docstring đầu file)."""
        inf, out, mid = self.info(task), [], task.params["map_id"]
        rows = m.get("rows") if isinstance(m, dict) else None
        if not isinstance(rows, list) or len(rows) != H:
            return [issue(mid, f"rows phải có đúng {H} chuỗi", "Blocker", "Sinh lại rows", "/rows")]
        bad = False
        for y, r in enumerate(rows):
            if len(r) != W:
                out.append(issue(mid, f"Hàng {y} dài {len(r)}, cần {W}", "Blocker", "Sửa đủ 12 ký tự", f"/rows/{y}")); bad = True
            elif set(r) - TERRAIN:
                out.append(issue(mid, f"Hàng {y} có ký tự lạ {sorted(set(r) - TERRAIN)}", "Blocker", "Chỉ dùng P R F H M W B V K S", f"/rows/{y}")); bad = True
        if bad:
            return out
        flat = "".join(rows)
        if sum(flat.count(c) for c in BLOCK) / (W * H) > 0.15:
            out.append(issue(mid, "Ô không đi được (M,W) > 15%", "Major", "Giảm núi/sông", "/rows"))
        if (flat.count("P") + flat.count("R")) / (W * H) < 0.35:
            out.append(issue(mid, "Đồng bằng + đường (P,R) < 35%", "Major", "Thêm P/R", "/rows"))
        if sum(r == r[::-1] for r in rows) >= 8 or rows == rows[::-1]:
            out.append(issue(mid, "Bản đồ đối xứng gương", "Major", "Phá đối xứng bằng địa hình khác nhau", "/rows"))
        out += self.check_spawns(m, inf, mid, rows)
        out += self.check_objective(m, inf, mid)
        for i, f in enumerate(m.get("features") or []):
            if not isinstance(f, dict) or f.get("type") not in FEATURES or not (0 <= f.get("x", -1) < W and 0 <= f.get("y", -1) < H):
                out.append(issue(mid, f"features[{i}] sai type hoặc toạ độ", "Major", "Sửa theo gate|chest|village_visit|bridge|lever", f"/features/{i}"))
        for i, rf in enumerate(m.get("reinforcements") or []):
            for j, s in enumerate((rf or {}).get("spawn", [])):
                if not (0 <= s.get("x", -1) < W and 0 <= s.get("y", -1) < H) or rows[s["y"]][s["x"]] in BLOCK:
                    out.append(issue(mid, f"Tiếp viện [{i}.{j}] đứng ngoài lưới hoặc trên M/W", "Major", "Dời sang ô đi được", f"/reinforcements/{i}/spawn/{j}"))
        return out

    def check_spawns(self, m, inf, mid, rows):
        """Kiểm spawn ta/địch: số lượng, vị trí, trùng ô, liên thông, nghẽn, phòng thủ, unit_ref."""
        out, ps, es = [], m.get("player_spawns") or [], m.get("enemy_spawns") or []
        used, ok_pts = set(), True

        def pos(s, kind, i):
            nonlocal ok_pts
            x, y = s.get("x", -1), s.get("y", -1)
            if not (isinstance(x, int) and isinstance(y, int) and 0 <= x < W and 0 <= y < H):
                out.append(issue(mid, f"{kind}[{i}] ngoài lưới ({x},{y})", "Blocker", "Dời vào trong lưới", f"/{kind}/{i}")); ok_pts = False; return
            if rows[y][x] in BLOCK and not (rows[y][x] == "W" and s.get("class") == "Thủy binh"):
                out.append(issue(mid, f"{kind}[{i}] đứng trên ô không đi được '{rows[y][x]}' ({x},{y})", "Blocker", "Dời sang ô kề đi được", f"/{kind}/{i}")); ok_pts = False
            if (x, y) in used:
                out.append(issue(mid, f"{kind}[{i}] trùng ô ({x},{y})", "Blocker", "Dời sang ô khác", f"/{kind}/{i}")); ok_pts = False
            used.add((x, y))

        for i, s in enumerate(ps): pos(s, "player_spawns", i)
        for i, s in enumerate(es): pos(s, "enemy_spawns", i)
        if not 6 <= len(ps) <= 8:
            out.append(issue(mid, f"player_spawns có {len(ps)}, yêu cầu 6–8", "Major", "Thêm/bớt spawn", "/player_spawns"))
        lo, hi = DIFF_RANGE[inf["plan"]["difficulty"]]
        if not lo <= len(es) <= hi:
            out.append(issue(mid, f"enemy_spawns có {len(es)}, độ khó {inf['plan']['difficulty']} cần {lo}–{hi}", "Major", "Thêm/bớt quân địch", "/enemy_spawns"))
        if len(es) > 14:
            out.append(issue(mid, "Quá 14 quân địch (ngân sách mobile)", "Major", "Giảm xuống ≤ 14", "/enemy_spawns"))
        if ps:
            xs, ys = [s.get("x", 0) for s in ps if isinstance(s.get("x"), int)], [s.get("y", 0) for s in ps if isinstance(s.get("y"), int)]
            if xs and ys and not ((max(xs) - min(xs) <= 2 and (min(xs) == 0 or max(xs) == W - 1)) or (max(ys) - min(ys) <= 2 and (min(ys) == 0 or max(ys) == H - 1))):
                out.append(issue(mid, "player_spawns không tập trung trong 3 cột/hàng sát một mép", "Major", "Gom quân ta về một mép", "/player_spawns"))
        allowed = {a["id"] for a in inf["allowed_enemy"]}
        for i, e in enumerate(es):
            ref = e.get("unit_ref", "")
            if ref.startswith("char_"):
                if ref not in inf["chars"] or ref not in allowed:
                    out.append(issue(mid, f"unit_ref '{ref}' không nằm trong danh sách địch cho phép", "Blocker", "Dùng id trong DICH_BOSS", f"/enemy_spawns/{i}/unit_ref"))
            elif not re.match(V.ID["unit"], ref):
                out.append(issue(mid, f"unit_ref '{ref}' sai quy ước (char_* hoặc unit_generic_*)", "Blocker", "Đổi id", f"/enemy_spawns/{i}/unit_ref"))
            if e.get("ai") not in AI_KINDS:
                out.append(issue(mid, f"enemy_spawns[{i}].ai '{e.get('ai')}' ngoài danh sách", "Major", "Chọn " + "|".join(AI_KINDS), f"/enemy_spawns/{i}/ai"))
            if not isinstance(e.get("level"), int) or not e.get("class"):
                out.append(issue(mid, f"enemy_spawns[{i}] thiếu level (int) hoặc class", "Major", "Bổ sung", f"/enemy_spawns/{i}"))
            elif inf["classes"] and e["class"] not in inf["classes"]:
                out.append(issue(mid, f"class '{e['class']}' ngoài danh sách lớp quân", "Minor", "Chọn lớp trong map_plan.classes", f"/enemy_spawns/{i}/class"))
        if inf["boss"] and inf["plan"]["objective"]["type"] == "kill_boss" and inf["boss"] not in {e.get("unit_ref") for e in es}:
            out.append(issue(mid, f"Thiếu boss '{inf['boss']}' trong enemy_spawns", "Blocker", "Thêm boss vào enemy_spawns", "/enemy_spawns"))
        if not ok_pts or not ps or not es:
            if not es: out.append(issue(mid, "Không có enemy_spawns", "Blocker", "Thêm quân địch", "/enemy_spawns"))
            return out
        start = (ps[0]["x"], ps[0]["y"])
        reach = bfs(rows, start)
        for kind, lst in (("player_spawns", ps), ("enemy_spawns", es)):
            for i, s in enumerate(lst):
                if (s["x"], s["y"]) not in reach and s.get("class") != "Thủy binh":
                    out.append(issue(mid, f"{kind}[{i}] ({s['x']},{s['y']}) không liên thông với quân ta", "Blocker", "Mở đường (B/R/P) hoặc dời spawn", f"/{kind}/{i}"))
        if out and any(i["sev"] == "Blocker" and "liên thông" in i["err"] for i in out):
            return out
        choke_tiles = set()
        for t in sorted(reach - used):
            r2 = bfs(rows, start, blocked=t)
            if any((e["x"], e["y"]) not in r2 for e in es if e.get("class") != "Thủy binh"):
                choke_tiles.add(t)
        chokes, seen_c = 0, set()   # gom các ô nghẽn kề nhau thành một điểm nghẽn (cầu dài 2 ô vẫn là 1 điểm)
        for t in choke_tiles:
            if t in seen_c: continue
            chokes += 1
            st = [t]
            while st:
                c = st.pop()
                if c in seen_c: continue
                seen_c.add(c)
                st += [(c[0] + dx, c[1] + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if (c[0] + dx, c[1] + dy) in choke_tiles]
        if chokes < 2:
            out.append(issue(mid, f"Chỉ có {chokes} điểm nghẽn thật (chặn 1 ô là tách địch khỏi ta; các ô kề nhau tính là 1), cần ≥ 2", "Major", "Thu hẹp đường qua cầu/đèo/cổng ở 2 chỗ", "/rows"))
        if not any(rows[y][x] in "HKF" and min(abs(x - e["x"]) + abs(y - e["y"]) for e in es) <= 3 for y in range(H) for x in range(W)):
            out.append(issue(mid, "Không có địa hình phòng thủ (H/K/F) trong 3 ô quanh quân địch", "Major", "Thêm H/K/F gần vùng địch", "/rows"))
        return out

    def check_objective(self, m, inf, mid):
        """Kiểm objective, lose_conditions, tham số theo loại mục tiêu."""
        o, out = m.get("objective"), []
        if not isinstance(o, dict) or o.get("type") not in OBJECTIVES:
            return [issue(mid, "objective thiếu hoặc type sai", "Blocker", "Dùng rout|seize|defend_turns|escort|kill_boss", "/objective")]
        p, t = o.get("params"), o["type"]
        if not isinstance(p, dict) or not p:
            out.append(issue(mid, "objective.params rỗng", "Major", "Điền tham số theo loại mục tiêu", "/objective/params"))
        elif t == "defend_turns" and not isinstance(p.get("turns"), int):
            out.append(issue(mid, "defend_turns cần params.turns (int)", "Major", "Thêm turns", "/objective/params/turns"))
        elif t == "kill_boss" and p.get("boss_id") not in {e.get("unit_ref") for e in m.get("enemy_spawns") or []}:
            out.append(issue(mid, "kill_boss: boss_id không có trong enemy_spawns", "Blocker", "Đồng bộ boss_id với spawn", "/objective/params/boss_id"))
        if not m.get("lose_conditions"):
            out.append(issue(mid, "Thiếu lose_conditions", "Major", "Thêm điều kiện thua", "/lose_conditions"))
        return out

    # ------------------------------------------------------------ Ghi
    def commit(self, task, m):
        """Ghi Data/maps/<id>.json."""
        return [self.tools.write_json(f"maps/{m['id']}.json", m)]
