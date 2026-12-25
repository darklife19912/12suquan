#!/usr/bin/env python3
"""tools/gen_maps.py - Sinh bản đồ [HƯ CẤU] cho các chương theo chapter_plan/map_plan rồi chỉnh độ khó bằng mô phỏng của lõi C# (MIT).

Dùng: python tools/gen_maps.py          (cần dotnet; không ghi đè bản đồ đã có, thêm --force để sinh lại)
Sau khi sinh: chép vào UnityProject/Assets/StreamingAssets/Data và ghi maps/index.txt.
"""
import json, random, re, shutil, subprocess, sys, tempfile
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, SA = ROOT / "Data", ROOT / "UnityProject/Assets/StreamingAssets/Data"
load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
RANGE = {"easy": (6, 8), "normal": (9, 12), "hard": (12, 14)}
ALLIES = ["char_dinh_bo_linh", "char_nguyen_bac", "char_dinh_dien", "char_dinh_lien", "char_le_hoan", "char_tran_lam", "char_duong_van_nga"]


def terrain(theme, seed):
    r = random.Random(seed); g = [["P"] * 12 for _ in range(10)]; t = theme.lower()
    def scatter(ch, n, ys=range(1, 8)):
        for _ in range(n): g[r.choice(list(ys))][r.randrange(12)] = ch
    scatter("F", 16 if "rừng" in t else 9); scatter("H", 12 if any(k in t for k in ("đồi", "núi", "đèo")) else 5)
    if any(k in t for k in ("núi", "đèo", "đá vôi")): scatter("M", 9, range(2, 7))
    if any(k in t for k in ("lầy", "ruộng nước", "đầm")): scatter("S", 8)
    if "làng" in t: scatter("V", 5)
    x = r.randrange(3, 9)
    for y in range(10): g[y][x] = "R"
    if any(k in t for k in ("sông", "hồ", "cửa biển", "cửa sông")):
        g[5] = ["W"] * 12
        for bx in {x, r.randrange(0, 3), r.randrange(9, 12)}: g[5][bx] = "B"
    if any(k in t for k in ("thành", "luỹ", "lũy", "đồn", "doanh trại", "lễ đài")):
        cx = r.randrange(3, 8)
        for dx in range(3): g[2][cx + dx] = "K"
    return ["".join(row) for row in g]


def reachable(rows, a):
    seen, q = {a}, deque([a])
    while q:
        x, y = q.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= n[0] < 12 and 0 <= n[1] < 10 and n not in seen and rows[n[1]][n[0]] not in "MW":
                seen.add(n); q.append(n)
    return seen


def build(ch, plan, chars, count, level):
    mid, cid = ch["map_id"], ch["id"]; p = plan[mid]; boss = p.get("boss") or ""
    seed = sum(ord(c) * (i + 1) for i, c in enumerate(mid))
    for attempt in range(200):
        rows = terrain(p["theme"], seed + attempt)
        r = random.Random(seed + attempt + 1000)
        free = lambda ys: [(x, y) for y in ys for x in range(12) if rows[y][x] not in "MW"]
        ps = sorted(free((8, 9)), key=lambda c: (abs(c[0] - 5), -c[1]))[:8]
        conn = reachable(rows, ps[0]); es = [c for c in free((0, 1, 2, 3)) if c in conn]
        if len(es) >= count and all(c in conn for c in ps): break
    order = lambda c: tuple(int(v) for v in re.findall(r"\d+", c))
    joined = [a for a in ALLIES if a != boss and (not chars[a].get("join_chapter") or order(chars[a]["join_chapter"]) <= order(cid))]
    lead = joined[:1] + joined[1:][-3:]
    troops = ["Dân binh"] * 5 if cid == "ch_a1_01" else ["Giáo binh", "Cung thủ", "Đao binh", "Kỵ binh", "Y sư", "Phủ binh", "Nỏ thủ"]
    roster = (lead + troops)[:6 if cid.startswith("ch_a1") else 8]
    r.shuffle(es); spots = es[:count]; enemies = []
    pool = ["Dân binh", "Dân binh", "Giáo binh", "Đao binh", "Cung thủ"] + ([] if cid.startswith("ch_a1") else ["Phủ binh", "Nỏ thủ", "Kỵ binh"])
    if boss:
        enemies.append({"unit_ref": boss, "class": "Chỉ huy", "level": level, "x": spots[0][0], "y": spots[0][1], "ai": "guard"})
    for (x, y) in spots[len(enemies):]:
        cls = "Hào trưởng" if not enemies and not boss else r.choice(pool)
        enemies.append({"unit_ref": "unit_generic_" + ("thuyet" if cls == "Thủy binh" else "dich"), "class": cls, "level": level, "x": x, "y": y, "ai": "aggressive"})
    goal = p["objective"]["type"]
    obj = {"type": "defend_turns", "params": {"turns": p["objective"].get("params_hint", {}).get("turns", 8)}} if goal == "defend_turns" else \
          {"type": "kill_boss", "params": {"boss_id": boss}} if goal == "kill_boss" and boss else {"type": "rout", "params": {"team": "enemy"}}
    return {"schema_version": "1.0", "id": mid, "name_vi": ch["title_vi"], "theme_vi": p["theme"], "historicity": "HU_CAU", "width": 12, "height": 10, "rows": rows,
            "player_spawns": [{"slot": i + 1, "x": x, "y": y} for i, (x, y) in enumerate(ps[:len(roster)])], "player_roster": roster,
            "enemy_spawns": enemies, "features": [], "objective": obj, "lose_conditions": ["char_dinh_bo_linh bị hạ"], "reinforcements": [], "est_turns": 10}


def publish():
    (SA / "maps").mkdir(parents=True, exist_ok=True)
    for p in (DATA / "maps").glob("*.json"): shutil.copy(p, SA / "maps" / p.name)
    ids = sorted(p.stem for p in (DATA / "maps").glob("*.json"))
    (SA / "maps" / "index.txt").write_text("\n".join(f"{i}|{load(DATA / 'maps' / (i + '.json'))['name_vi']}" for i in ids), encoding="utf-8")


def simulate():
    tmp = Path(tempfile.mkdtemp())
    for d in ("UnityProject/Assets", "dotnet"):
        shutil.copytree(ROOT / d, tmp / d, ignore=shutil.ignore_patterns("bin", "obj"))
    out = subprocess.run(["dotnet", "run", "-c", "Release", "--project", "dotnet/CoreTests", "--", "--sim"], cwd=tmp, capture_output=True, text=True, timeout=250).stdout
    return {a: (int(b), float(c)) for a, b, c in re.findall(r"SIM (\S+) (\d+) ([\d.]+)", out)}


def main():
    chapters = load(DATA / "meta/chapter_plan.json")["chapters"]; plan = load(DATA / "meta/map_plan.json")["maps"]
    chars = {c["id"]: c for c in load(DATA / "characters/characters.json")["characters"]}
    todo = {}
    for i, ch in enumerate(chapters):
        if (DATA / "maps" / (ch["map_id"] + ".json")).exists() and ("--force" not in sys.argv or ch["map_id"] == "map_a1_01"): continue
        lo, hi = RANGE[plan[ch["map_id"]]["difficulty"]]
        todo[ch["map_id"]] = {"ch": ch, "count": (lo + hi) // 2, "level": 1 + i // 3, "lo": lo, "hi": hi}
    result = {}
    for it in range(7):
        for mid, t in todo.items():
            (DATA / "maps" / (mid + ".json")).write_text(json.dumps(build(t["ch"], plan, chars, t["count"], t["level"]), ensure_ascii=False, indent=2), encoding="utf-8")
        publish(); result = simulate()
        bad = [m for m in todo if not 45 <= result.get(m, (0, 0))[0] <= 90]
        if not bad or it == 6: break
        for m in bad:
            t = todo[m]; hard = result[m][0] < 45
            if it % 2 == 0: t["count"] = max(t["lo"], min(t["hi"], t["count"] + (-2 if hard else 2)))
            else: t["level"] = max(1, t["level"] + (-2 if hard else 3))
    for m, (w, s) in sorted(result.items()): print(f"{m}: thắng {w}% · kẹt {s}%")


if __name__ == "__main__":
    main()
