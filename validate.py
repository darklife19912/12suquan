#!/usr/bin/env python3
"""DCV validate.py - kiem tra du lieu Dai Co Viet. Dung: python validate.py [--data Data] [--html report.html] [--brute]"""
import argparse, itertools, json, re, sys
from collections import deque
from pathlib import Path

ID = {
    "char": r"^char_[a-z0-9_]+$", "unit": r"^unit_generic_[a-z0-9_]+$",
    "act": r"^act_0[1-5]$", "chapter": r"^ch_a[1-5]_[0-9]{2}$",
    "scene": r"^sc_a[1-5]_[0-9]{2}_[0-9]{2}$", "line": r"^ln_a[1-5]_[0-9]{2}_[0-9]{2}_[0-9]{3}$",
    "map": r"^map_a[1-5]_[0-9]{2}$", "choice": r"^choice_a[2-5]$", "flag": r"^flag_[a-z0-9_]+$",
}
VARS = ["prestige", "allies", "stability", "control"]
START, LO, HI = 10, 0, 50
PASSABLE_BLOCK = set("MW")
TERRAIN = set("PRFHMWBVKS")
BANNED = ["marth", "ike", "ylisse", "awakening", "fire emblem", "elfire", "tellius"]  # bo sung them
DEFAULT_CHOICES = {  # fallback = ma tran Phan 4.2
    "choice_a2": {"A": (8, 10, 4, -2), "B": (5, -4, -3, 10), "C": (2, 12, 1, -5)},
    "choice_a3": {"A": (6, 6, 8, -2), "B": (4, -6, -5, 10), "C": (2, 2, 4, 4)},
    "choice_a4": {"A": (8, 8, 4, -4), "B": (1, -4, -2, 10), "C": (3, 4, 3, 1)},
    "choice_a5": {"A": (4, 8, 4, -6), "B": (4, -6, -6, 14), "C": (3, 3, 4, 3)},
}

BANNED_RE = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, BANNED)) + r")(?!\w)", re.I)
MERC_RE = re.compile(r"\bmercenar(?:y|ies)\b|\bmercs?\b", re.I)
# năm chỉ tính trong ngữ cảnh năm: "năm 965", "năm 965–967" hoặc khoảng 800–1100 dạng "965–967"
YEAR_RE = re.compile(r"(?<!\w)[Nn]ăm\s+(\d{3,4})(?:\s*[–-]\s*(\d{3,4}))?")
RANGE_RE = re.compile(r"(?<![\d.])(\d{3,4})\s*[–-]\s*(\d{3,4})(?![\d.])")


def find_years(text):
    """Các năm được nhắc trong câu (bỏ qua số quân, số bước…)."""
    out = [y for m in YEAR_RE.finditer(text) for y in m.groups() if y]
    out += [y for m in RANGE_RE.finditer(text) if all(800 <= int(x) <= 1100 for x in m.groups()) for y in m.groups()]
    return list(dict.fromkeys(out))


issues = []
def add(loc, err, sev, fix=""):
    issues.append((loc, err, sev, fix))

def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception as e:  # noqa
        add(str(p), f"JSON loi: {e}", "Blocker", "Sua cu phap / sinh lai")
        return None

def _rule(rule, s):
    if rule.get("always"): return True
    if "all" in rule: return all(_rule(r, s) for r in rule["all"])
    if "any" in rule: return any(_rule(r, s) for r in rule["any"])
    a, b = s[rule["var"]], rule["value"]
    return {"<=": a <= b, ">=": a >= b, "<": a < b, ">": a > b, "==": a == b}[rule["op"]]

DEFAULT_ENDINGS = {"order": ["ending_bad", "ending_good", "ending_neutral"], "endings": [
    {"id": "ending_bad", "rule": {"any": [{"var": "allies", "op": "<=", "value": 8}, {"var": "stability", "op": "<=", "value": 8},
                                          {"all": [{"var": "control", "op": ">=", "value": 40}, {"var": "allies", "op": "<", "value": 15}]}]}},
    {"id": "ending_good", "rule": {"all": [{"var": "prestige", "op": ">=", "value": 24}, {"var": "allies", "op": ">=", "value": 20},
                                           {"var": "stability", "op": ">=", "value": 16}, {"var": "control", "op": ">=", "value": 6}]}},
    {"id": "ending_neutral", "rule": {"always": True}}]}

def eval_ending(s, endings=None):
    e = endings or DEFAULT_ENDINGS
    rules = {x["id"]: x["rule"] for x in e["endings"]}
    return next(i for i in e["order"] if _rule(rules[i], s)).replace("ending_", "")

def run_path(choices, picks):
    s = dict.fromkeys(VARS, START)
    for cid, opt in zip(sorted(choices), picks):
        for v, d in zip(VARS, choices[cid][opt]):
            s[v] = max(LO, min(HI, s[v] + d))
    return s

def brute(choices, endings=None):
    res = {"good": 0, "neutral": 0, "bad": 0}
    for picks in itertools.product("ABC", repeat=len(choices)):
        res[eval_ending(run_path(choices, picks), endings)] += 1
    return res

NAVAL_CLASS = "Thủy binh"

def check_rules(d, chars):
    """Skill được tham chiếu phải có định nghĩa; lớp quân ↔ vũ khí ↔ MoveClass phải khớp."""
    gc = load(d / "meta" / "game_config.json") if (d / "meta" / "game_config.json").exists() else None
    sk = load(d / "skills" / "skill_definitions.json") if (d / "skills" / "skill_definitions.json").exists() else None
    if sk:
        defs = {x["id"]: x for x in sk["skills"]}
        for c in chars.values():
            for sid in c.get("skills", []):
                if sid not in defs: add(f"characters/{c['id']}", f"skill '{sid}' chua dinh nghia", "Blocker", "Them vao skill_definitions.json")
        for x in sk["skills"]:
            loc = f"skills/{x['id']}"
            if x["kind"] == "active" and not (3 <= x.get("cooldown", 0) <= 6 or x.get("uses_per_battle")):
                add(loc, "active can cooldown 3-6 hoac uses_per_battle", "Major")
            e = x.get("effect", {})
            if abs(e.get("pct", 0)) > 0.30: add(loc, "buff/debuff > 30%", "Major")
            if e.get("mult", 1) > 2.0: add(loc, "he so sat thuong > 200%", "Major")
            if e.get("duration", 0) > 3: add(loc, "duration > 3", "Major")
    if gc and "classes" in gc:
        kinds, moves = gc.get("weapon_kinds", {}), {m for v in gc.get("move_cost", {}).values() if v for m in v}
        for n, c in gc["classes"].items():
            if c["move_class"] not in moves: add(f"classes/{n}", f"MoveClass '{c['move_class']}' khong co trong move_cost", "Blocker")
            for w in c["weapons"]:
                if w not in kinds: add(f"classes/{n}", f"vu khi '{w}' khong co trong weapon_kinds", "Blocker")
        mp = load(d / "meta" / "map_plan.json") if (d / "meta" / "map_plan.json").exists() else None
        for n in (mp or {}).get("classes", []):
            if n not in gc["classes"]: add("meta/map_plan.json", f"lop quan '{n}' chua co trong game_config.classes", "Major")

def check_map(m, loc):
    rows = m.get("rows", [])
    if len(rows) != 10 or any(len(r) != 12 for r in rows):
        return add(loc, "rows khong phai 10x12", "Blocker", "Sinh lai map")
    for y, r in enumerate(rows):
        for x, c in enumerate(r):
            if c not in TERRAIN:
                add(loc, f"Ky tu la '{c}' tai ({x},{y})", "Blocker")
    flat = "".join(rows)
    if sum(flat.count(c) for c in PASSABLE_BLOCK) / 120 > 0.15:
        add(loc, "Vat can (M,W) > 15%", "Major")
    if (flat.count("P") + flat.count("R")) / 120 < 0.35:
        add(loc, "P+R < 35%", "Major")
    seen = set()
    for s in m.get("player_spawns", []) + m.get("enemy_spawns", []):
        x, y = s.get("x", -1), s.get("y", -1)
        if not (0 <= x < 12 and 0 <= y < 10):
            add(loc, f"Spawn ngoai luoi ({x},{y})", "Blocker"); continue
        if rows[y][x] in PASSABLE_BLOCK and not (rows[y][x] == "W" and s.get("class") == NAVAL_CLASS):
            add(loc, f"Spawn tren o khong di duoc ({x},{y})", "Blocker", "Doi sang o ke can")
        if (x, y) in seen:
            add(loc, f"Spawn trung o ({x},{y})", "Blocker")
        seen.add((x, y))
    ps, es = m.get("player_spawns", []), m.get("enemy_spawns", [])
    if ps and es:  # lien thong BFS
        q, vis = deque([(ps[0]["x"], ps[0]["y"])]), {(ps[0]["x"], ps[0]["y"])}
        while q:
            x, y = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < 12 and 0 <= ny < 10 and (nx, ny) not in vis and rows[ny][nx] not in PASSABLE_BLOCK:
                    vis.add((nx, ny)); q.append((nx, ny))
        for e in es:
            if (e["x"], e["y"]) not in vis and e.get("class") != NAVAL_CLASS:
                add(loc, f"Dich ({e['x']},{e['y']}) khong lien thong voi nguoi choi", "Blocker")
    if len(es) > 14:
        add(loc, "Qua 14 quan dich (ngan sach mobile)", "Major")

def years_ok(text, allowed):
    return [y for y in find_years(text) if y not in allowed]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="Data")
    ap.add_argument("--html")
    ap.add_argument("--brute", action="store_true")
    ap.add_argument("--allow-missing", default="", help="vi du: chapters,maps,art hoac all")
    a = ap.parse_args()
    d = Path(a.data)

    reg = d / "choices" / "choice_registry.json"
    choices = DEFAULT_CHOICES
    if reg.exists():
        j = load(reg)
        if j:
            choices = {c["choice_id"]: {o["id"]: tuple(o["effects"][v] for v in VARS) for o in c["options"]} for c in j["choices"]}
    ef = d / "endings" / "endings.json"
    endings = load(ef) if ef.exists() else None
    print("Vet can ending:", brute(choices, endings), "tren", 3 ** len(choices), "duong", "(luat: endings.json)" if endings else "(luat mac dinh)")
    if a.brute and not d.exists():
        return 0

    chars = {}
    cf = d / "characters" / "characters.json"
    if cf.exists():
        j = load(cf)
        for c in (j if isinstance(j, list) else (j or {}).get("characters", [])):
            if not re.match(ID["char"], c.get("id", "")):
                add(f"characters/{c.get('id')}", "id sai regex", "Blocker")
            chars[c["id"]] = c
    anchors_f = d / "meta" / "history_anchors.json"
    allowed_years = {"944", "965", "966", "967", "968"}
    if anchors_f.exists():
        j = load(anchors_f)
        for an in (j if isinstance(j, list) else (j or {}).get("anchors", [])):
            allowed_years.add(str(an.get("year")))
            if an.get("year_end"): allowed_years.update(str(y) for y in range(int(an["year"]), int(an["year_end"]) + 1))

    map_ids = set()
    for p in sorted((d / "maps").glob("*.json")) if (d / "maps").exists() else []:
        m = load(p)
        if not m: continue
        loc = f"maps/{p.name}"
        if not re.match(ID["map"], m.get("id", "")): add(loc, "id sai regex", "Blocker")
        map_ids.add(m.get("id")); check_map(m, loc)

    for p in sorted((d / "chapters").glob("*.json")) if (d / "chapters").exists() else []:
        c = load(p)
        if not c: continue
        cid = c.get("id", "")
        if not re.match(ID["chapter"], cid): add(f"chapters/{p.name}", "id chapter sai regex", "Blocker")
        scenes = c.get("scenes", [])
        sids = {s.get("id") for s in scenes}
        generics = {g["id"] for g in c.get("generic_units", [])}
        for s in scenes:
            sid = s.get("id", "?")
            if not re.match(ID["scene"], sid): add(f"{cid}/{sid}", "id scene sai regex", "Blocker")
            nxt = s.get("next")
            if nxt and nxt not in sids: add(f"{cid}/{sid}", f"next '{nxt}' khong ton tai", "Blocker")
            lines = s.get("lines", [])
            if len(lines) > 40: add(f"{cid}/{sid}", "Canh > 40 cau", "Minor")
            for ln in lines:
                lid, sp, tx = ln.get("id", "?"), ln.get("speaker"), ln.get("text", "")
                loc = f"{cid}/{lid}"
                if not re.match(ID["line"], lid): add(loc, "id line sai regex", "Blocker")
                if sp != "narrator" and sp not in chars and sp not in generics and chars:
                    add(loc, f"speaker '{sp}' khong co trong characters/generic_units", "Blocker")
                if len(tx) > 140: add(loc, f"Cau {len(tx)} ky tu > 140", "Minor")
                if not ln.get("historicity"): add(loc, "Thieu historicity", "Major")
                bad = years_ok(tx, allowed_years)
                if bad: add(loc, f"Nam {bad} ngoai anchors", "Major", "Xoa hoac gan CAN_KIEM_CHUNG")
                for m in BANNED_RE.finditer(tx): add(loc, f"Ro ri Fire Emblem: '{m.group(1)}'", "Major")
                if chars.get(sp):
                    for w in chars[sp].get("voice_tone", {}).get("forbidden_words", []):
                        if w.lower() in tx.lower(): add(loc, f"Dung tu cam '{w}'", "Major")
            b = s.get("battle")
            if b and map_ids and b.get("map_id") not in map_ids:
                add(f"{cid}/{sid}", f"map_id '{b.get('map_id')}' khong ton tai", "Blocker")
            ch = s.get("choice")
            if ch:
                reg_c = choices.get(ch.get("choice_id"))
                if not reg_c: add(f"{cid}/{sid}", "choice_id khong co trong registry", "Blocker")
                else:
                    for o in ch.get("options", []):
                        want = reg_c.get(o["id"])
                        got = tuple(o.get("effects", {}).get(v) for v in VARS)
                        if want and got != want:
                            add(f"{cid}/{sid}/{o['id']}", f"effects {got} khac registry {want}", "Blocker", "Copy nguyen van tu registry")
        size = p.stat().st_size
        if size > 60 * 1024: add(f"chapters/{p.name}", f"{size//1024} KB > 60 KB", "Major")

    check_rules(d, chars)
    for p in sorted(d.rglob("*.json")) if d.exists() else []:
        if MERC_RE.search(p.read_text(encoding="utf-8", errors="replace")): add(p.relative_to(d).as_posix(), "Co chu 'mercenary/merc' (dung 'unit')", "Major")
    need = {"characters": "characters/characters.json", "anchors": "meta/history_anchors.json", "choices": "choices/choice_registry.json", "endings": "endings/endings.json",
            "config": "meta/game_config.json", "skills": "skills/skill_definitions.json", "chapters": "chapters/*.json", "maps": "maps/*.json", "art": "art/art_manifest.json"}
    allowed = set(need) if a.allow_missing == "all" else set(filter(None, a.allow_missing.split(",")))
    missing = [k for k, pat in need.items() if k not in allowed and not any(d.glob(pat))]

    order = {"Blocker": 0, "Major": 1, "Minor": 2}
    issues.sort(key=lambda r: order[r[2]])
    print("\n| Vi tri | Loi | Muc do | De xuat sua |\n|---|---|---|---|")
    for r in issues: print("| " + " | ".join(r) + " |")
    print(f"\nTong: {sum(i[2]=='Blocker' for i in issues)} Blocker, {sum(i[2]=='Major' for i in issues)} Major, {sum(i[2]=='Minor' for i in issues)} Minor")
    if missing: print(f"CHUA CO DU LIEU de kiem (khong phai 0 loi): {', '.join(missing)}")
    if a.html:
        rows = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in issues)
        Path(a.html).write_text(f"<meta charset=utf-8><table border=1 cellpadding=4><tr><th>Vi tri<th>Loi<th>Muc do<th>De xuat sua</tr>{rows}</table>", encoding="utf-8")
    return 1 if any(i[2] == "Blocker" for i in issues) else (2 if missing else 0)

if __name__ == "__main__":
    sys.exit(main())
