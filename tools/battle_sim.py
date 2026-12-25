#!/usr/bin/env python3
"""tools/battle_sim.py - AI chấm điểm + mô phỏng nhiều trận để tìm kẹt lượt và đơn vị mạnh/yếu bất thường (MIT).

Dùng:  python tools/battle_sim.py --demo -n 500        (bản đồ mẫu có sẵn)
       python tools/battle_sim.py -n 500               (mọi Data/maps/*.json)
Giới hạn: cả hai phe đều do AI điều khiển và CHƯA mô phỏng skill chủ động/bị động (chỉ có hồi máu của Y sư),
nên kết quả chỉ có giá trị SO SÁNH TƯƠNG ĐỐI, không thay cho playtest.
"""
import argparse, json, random, sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TERRAIN = {"P": "Plain", "R": "Road", "F": "Forest", "H": "Hill", "M": "Mountain", "W": "River", "B": "Bridge", "V": "Village", "K": "Fort", "S": "Swamp"}
CYCLE = {"Giao": "Dao", "Dao": "Phu", "Phu": "Giao"}
# Chỉ số quân thường theo lớp [HƯ CẤU]: hp,str,skl,spd,lck,def,res,mov
GENERIC = {"Dân binh": (18, 4, 3, 4, 2, 2, 1, 5), "Cung thủ": (18, 5, 6, 5, 3, 2, 2, 5), "Nỏ thủ": (19, 5, 5, 3, 2, 3, 2, 4), "Kỵ binh": (22, 6, 5, 6, 3, 4, 2, 7),
           "Voi chiến": (34, 9, 3, 2, 2, 8, 2, 4), "Y sư": (16, 1, 4, 4, 5, 1, 7, 5), "Hào trưởng": (28, 8, 6, 5, 4, 5, 3, 5)}
DEFAULT_GENERIC = (21, 6, 5, 4, 3, 4, 2, 5)
CHAR_CLASS = {"Lord": "Chỉ huy", "Mentor": "Chỉ huy", "Rival General": "Chỉ huy", "Scheming Warlord": "Chỉ huy", "Proud Remnant": "Chỉ huy",
              "Brave Companion": "Phủ binh", "Tactician": "Cung thủ", "Cleric": "Y sư", "Young Cavalier": "Kỵ binh"}
DEMO = {"id": "demo", "rows": ["PPFPPHPPFPPP", "PPPPPPPPPPHP", "PFRRRRRRRFPP", "PPPPMMPPPPPP", "WWWBWWWWBWWW", "PPPPPPPPPPPP", "PHPPFPPMPPFP", "PPPPPPPPPPPP", "PVPPPPHPPPKP", "PPPPPPPPPPPP"],
        "player_spawns": [{"x": x, "y": 9} for x in (1, 2, 3, 4, 5, 6)],
        "enemy_spawns": [{"unit_ref": "unit_generic_cuop", "class": c, "x": x, "y": 1} for x, c in zip((1, 2, 3, 4, 6, 8, 9), ("Dân binh",) * 4 + ("Cung thủ", "Giáo binh", "Hào trưởng"))]}


class Unit:
    def __init__(self, uid, cls, stats, team, x, y, weapon, gc, commander=False):
        self.id, self.cls, self.team, self.x, self.y, self.commander = uid, cls, team, x, y, commander
        self.hp = self.max = stats[0]
        self.str, self.skl, self.spd, self.lck, self.df, self.res, self.mov = stats[1:]
        self.kind, self.w = weapon, gc["weapon_kinds"][weapon]
        self.move = gc["classes"][cls]["move_class"]
        self.dealt = 0


class Battle:
    def __init__(self, m, gc, roster, rng):
        self.m, self.gc, self.rng, self.rows = m, gc, rng, m["rows"]
        self.units = []
        for spawn, c in zip(m["player_spawns"], roster):
            self.units.append(Unit(c[0], c[1], c[2], 0, spawn["x"], spawn["y"], gc["classes"][c[1]]["weapons"][0], gc, c[3]))
        for i, s in enumerate(m["enemy_spawns"]):
            cls = s.get("class") if s.get("class") in gc["classes"] else "Giáo binh"
            self.units.append(Unit(f"{s.get('unit_ref', 'enemy')}#{i}", cls, GENERIC.get(cls, DEFAULT_GENERIC), 1, s["x"], s["y"], gc["classes"][cls]["weapons"][0], gc))

    # ---- địa hình & di chuyển
    def cost(self, u, x, y):
        return (self.gc["move_cost"].get(TERRAIN[self.rows[y][x]]) or {}).get(u.move)

    def alive(self, team=None):
        return [u for u in self.units if u.hp > 0 and (team is None or u.team == team)]

    def reach(self, u, limit):
        """Dijkstra nhỏ: ô đi tới được trong `limit` điểm di chuyển; không đi xuyên địch."""
        foe = {(e.x, e.y) for e in self.alive(1 - u.team)}
        best, q = {(u.x, u.y): 0}, deque([(u.x, u.y)])
        while q:
            x, y = q.popleft()
            for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= nx < 12 and 0 <= ny < 10 and (nx, ny) not in foe:
                    c = self.cost(u, nx, ny)
                    if c is not None and best[(x, y)] + c <= limit and best[(x, y)] + c < best.get((nx, ny), 1e9):
                        best[(nx, ny)] = best[(x, y)] + c; q.append((nx, ny))
        return best

    def bonus(self, x, y):
        return self.gc["terrain_bonus"].get(TERRAIN[self.rows[y][x]], {"def": 0, "avoid": 0})

    # ---- giao chiến (công thức theo prompt4)
    def forecast(self, a, d, pos=None):
        t = self.bonus(*(pos or (d.x, d.y)))
        tri = 1 if CYCLE.get(a.kind) == d.kind else (-1 if CYCLE.get(d.kind) == a.kind else 0)
        hit = max(0, min(100, a.skl * 2 + a.lck // 2 + a.w["hit"] + tri * 10 - (d.spd * 2 + d.lck // 2 + t["avoid"])))
        dmg = max(0, a.str + a.w["might"] + tri - (d.df + t["def"]))
        return hit / 100, dmg, 2 if a.spd - d.spd >= self.gc["combat"]["double_spd_diff"] else 1

    def strike(self, a, d):
        hit, dmg, n = self.forecast(a, d)
        for _ in range(n):
            if d.hp > 0 and self.rng.random() < hit:
                done = min(dmg, d.hp); d.hp -= done; a.dealt += done

    # ---- AI chấm điểm
    def danger(self, u, pos, threat):
        return sum(dmg for cells, dmg in threat if pos in cells)

    def threat_map(self, u):
        out = []
        for e in self.alive(1 - u.team):
            if e.w.get("heal"): continue
            cells = set()
            for (x, y) in self.reach(e, e.mov):
                for dx in range(-e.w["max_range"], e.w["max_range"] + 1):
                    for dy in range(-e.w["max_range"], e.w["max_range"] + 1):
                        if e.w["min_range"] <= abs(dx) + abs(dy) <= e.w["max_range"]: cells.add((x + dx, y + dy))
            _, dmg, n = self.forecast(e, u)
            out.append((cells, dmg * n))
        return out

    def act(self, u):
        occupied = {(o.x, o.y) for o in self.alive() if o is not u}
        tiles = [p for p in self.reach(u, u.mov) if p not in occupied]
        threat = self.threat_map(u)
        weak = u.hp < u.max * 0.35
        lord = next((o for o in self.alive(u.team) if o.commander and o is not u), None)
        best = None
        for p in tiles:
            safety = -self.danger(u, p, threat) * (1.5 if weak else 0.4) + self.bonus(*p)["def"] * 2
            if lord and abs(p[0] - lord.x) + abs(p[1] - lord.y) == 1: safety += 2            # bảo vệ chỉ huy
            if u.commander: safety -= self.danger(u, p, threat) * 0.6
            pool = [a for a in self.alive(u.team) if a is not u and a.hp < a.max] if u.w.get("heal") else self.alive(1 - u.team)
            for t in pool:
                if not u.w["min_range"] <= abs(p[0] - t.x) + abs(p[1] - t.y) <= u.w["max_range"]: continue
                if u.w.get("heal"): score = safety + min(t.max - t.hp, 8 + u.res) * 3
                else:
                    hit, dmg, n = self.forecast(u, t)
                    score = safety + hit * min(dmg * n, t.hp) * 2 + (40 * hit if dmg * n >= t.hp else 0) + (6 if t.commander or t.w.get("heal") else 0) - (8 if weak else 0)
                if best is None or score > best[0]: best = (score, p, t)
        if best and (not weak or best[0] > 0):
            _, (u.x, u.y), t = best
            if u.w.get("heal"): t.hp = min(t.max, t.hp + 8 + u.res)
            else:
                self.strike(u, t)
                if t.hp > 0 and not t.w.get("heal") and t.w["min_range"] <= abs(u.x - t.x) + abs(u.y - t.y) <= t.w["max_range"]: self.strike(t, u)
            return
        foes = self.alive(1 - u.team)
        if not foes or not tiles: return
        if weak: u.x, u.y = max(tiles, key=lambda p: (-self.danger(u, p, threat), min(abs(p[0] - f.x) + abs(p[1] - f.y) for f in foes))); return
        # tiến theo khoảng cách ĐƯỜNG ĐI (vòng qua núi/sông) để không kẹt
        dist, q = {(f.x, f.y): 0 for f in foes}, deque((f.x, f.y) for f in foes)
        while q:
            x, y = q.popleft()
            for n2 in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if 0 <= n2[0] < 12 and 0 <= n2[1] < 10 and n2 not in dist and self.cost(u, *n2) is not None:
                    dist[n2] = dist[(x, y)] + 1; q.append(n2)
        u.x, u.y = min(tiles, key=lambda p: (dist.get(p, 999), self.danger(u, p, threat)))

    def run(self, limit=30):
        for turn in range(1, limit + 1):
            for team in (0, 1):
                for u in self.alive(team):
                    if u.hp > 0: self.act(u)
                    if not self.alive(1 - team) or any(o.commander and o.hp <= 0 for o in self.units):
                        return ("thang" if not self.alive(1) else "thua"), turn
        return "ket_luot", limit


def load_roster(data, gc):
    """Đội mẫu: nhân vật gia nhập sớm + dân binh."""
    chars = json.loads((data / "characters/characters.json").read_text(encoding="utf-8"))["characters"]
    out = []
    for c in chars:
        if c.get("join_chapter") is None or str(c["join_chapter"]).startswith("ch_a1"):
            s = c["stats"]
            out.append((c["id"], CHAR_CLASS.get(c["class_archetype"], "Chỉ huy"), tuple(s[k] for k in ("hp", "str", "skl", "spd", "lck", "def", "res", "mov")), c["id"] == "char_dinh_bo_linh"))
    while len(out) < 8: out.append((f"dan_binh_{len(out)}", "Dân binh", GENERIC["Dân binh"], False))
    return out


def simulate(m, gc, roster, n, seed=1):
    res, turns, stat = {"thang": 0, "thua": 0, "ket_luot": 0}, [], {}
    for i in range(n):
        b = Battle(m, gc, roster, random.Random(seed * 100000 + i))
        r, t = b.run(); res[r] += 1; turns.append(t)
        for u in b.units:
            if u.team == 0:
                s = stat.setdefault(u.id, [0, 0]); s[0] += u.dealt; s[1] += u.hp <= 0
    avg = sum(s[0] for s in stat.values()) / max(len(stat), 1) / n
    units = {k: {"sat_thuong_tb": round(d / n, 1), "ti_le_chet": round(x / n, 2), "co": "mạnh bất thường" if d / n > avg * 2 else ("yếu/bất lợi" if d / n < avg * 0.3 or x / n > 0.6 else "")} for k, (d, x) in stat.items()}
    return {"map": m.get("id"), "so_tran": n, "ti_le_thang": round(res["thang"] / n, 3), "ti_le_ket_luot": round(res["ket_luot"] / n, 3), "so_luot_tb": round(sum(turns) / n, 1), "don_vi": units}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT / "Data")); ap.add_argument("-n", type=int, default=500); ap.add_argument("--demo", action="store_true"); ap.add_argument("--json")
    a = ap.parse_args(argv)
    d = Path(a.data)
    gc = json.loads((d / "meta/game_config.json").read_text(encoding="utf-8"))
    maps = [DEMO] if a.demo else [json.loads(p.read_text(encoding="utf-8")) for p in sorted((d / "maps").glob("*.json"))]
    if not maps: print("CHUA CO DU LIEU: Data/maps trống (dùng --demo để thử)."); return 2
    roster = load_roster(d, gc)
    reports = [simulate(m, gc, roster, a.n) for m in maps]
    for r in reports:
        print(f"{r['map']}: thắng {r['ti_le_thang']:.0%} · kẹt lượt {r['ti_le_ket_luot']:.1%} · {r['so_luot_tb']} lượt · {r['so_tran']} trận")
        for k, v in r["don_vi"].items(): print(f"   {k:22} dmg {v['sat_thuong_tb']:6}  chết {v['ti_le_chet']:.0%}  {v['co']}")
    if a.json: Path(a.json).write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
