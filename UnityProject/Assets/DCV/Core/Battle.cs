using System;
using System.Collections.Generic;

namespace DCV.Core
{
    /// <summary>Trạng thái một trận trên lưới 12×10 và mọi luật di chuyển, giao chiến, skill, lượt.</summary>
    public sealed partial class Battle
    {
        public const int W = 12, H = 10;
        public readonly Rules Rules;
        public readonly string[] Rows;
        public readonly List<Unit> Units = new List<Unit>();
        public readonly List<string> Log = new List<string>();
        public int Turn = 1, Phase = 0, GoalTurns;
        public string Goal = "rout", BossId = "", MapId = "";
        public uint Seed;
        static readonly int[] DX = { 1, -1, 0, 0 }, DY = { 0, 0, 1, -1 };

        public Battle(Rules rules, string[] rows, uint seed) { Rules = rules; Rows = rows; Seed = seed == 0 ? 1 : seed; }

        /// <summary>Số ngẫu nhiên 0–99, trạng thái nằm trong Seed nên lưu/tải cho kết quả giống hệt.</summary>
        public int Roll() { Seed ^= Seed << 13; Seed ^= Seed >> 17; Seed ^= Seed << 5; return (int)(Seed % 100); }

        public static bool Inside(int x, int y) => x >= 0 && x < W && y >= 0 && y < H;
        public static int Dist(int x1, int y1, int x2, int y2) => Math.Abs(x1 - x2) + Math.Abs(y1 - y2);
        public Unit At(int x, int y) => Units.Find(u => u.Alive && u.X == x && u.Y == y);

        /// <summary>Ô đi tới được (khoá y*12+x → chi phí); không đi xuyên địch, không dừng trên ô có người.</summary>
        public Dictionary<int, int> Reachable(Unit u, int bonus = 0)
        {
            int budget = Math.Max(0, u.Mov + bonus + AddOf(u, "mov"));
            var best = new Dictionary<int, int> { { u.Y * W + u.X, 0 } };
            var open = new Queue<int>(); open.Enqueue(u.Y * W + u.X);
            while (open.Count > 0)
            {
                int k = open.Dequeue();
                for (int i = 0; i < 4; i++)
                {
                    int x = k % W + DX[i], y = k / W + DY[i];
                    if (!Inside(x, y)) continue;
                    var o = At(x, y);
                    if (o != null && o.Team != u.Team) continue;
                    int c = Rules.MoveCost(Rows[y][x], u.Move), n = y * W + x;
                    if (c < 0 || best[k] + c > budget || (best.TryGetValue(n, out var old) && old <= best[k] + c)) continue;
                    best[n] = best[k] + c; open.Enqueue(n);
                }
            }
            var stops = new Dictionary<int, int>();
            foreach (var kv in best) { var o = At(kv.Key % W, kv.Key / W); if (o == null || o == u) stops[kv.Key] = kv.Value; }
            return stops;
        }

        // ---------- chỉ số hiệu lực ----------
        double PctOf(Unit u, string stat) { double p = 0; foreach (var s in u.Statuses) if (s.Stat == stat) p += s.Pct; return p; }
        int AddOf(Unit u, string stat) { int a = 0; foreach (var s in u.Statuses) if (s.Stat == stat) a += s.Add; return a; }
        public int ItemBonus(Unit u, string stat) { int a = 0; foreach (var i in u.Items) a += Json.Int(Rules.Item(i), stat); return a; }

        IEnumerable<Dictionary<string, object>> Passives(Unit u, string trigger)
        {
            foreach (var id in u.Skills)
            {
                if (!Rules.Skills.TryGetValue(id, out var s) || Json.Text(s, "kind") != "passive") continue;
                var e = Json.Obj(s["effect"]);
                if (Json.Text(e, "trigger") == trigger) yield return s;
            }
        }
        bool OnTiles(Unit u, Dictionary<string, object> effect) => Json.Arr(effect["tiles"]).Contains(Rows[u.Y][u.X].ToString());

        int Aura(Unit u, string stat)
        {
            int a = 0;
            foreach (var o in Units)
            {
                if (!o.Alive || o.Team != u.Team) continue;
                foreach (var s in Passives(o, "aura"))
                    if (Json.Text(Json.Obj(s["effect"]), "stat") == stat && Dist(o.X, o.Y, u.X, u.Y) <= Json.Int(s, "radius")) a += Json.Int(Json.Obj(s["effect"]), "add");
            }
            return a;
        }

        /// <summary>Quân đứng trong 2 ô quanh Chỉ huy của mình: +10% công (trừ Dân quân) và +10% thủ.</summary>
        bool Led(Unit u) => u.Leader != "" && Units.Exists(o => o.Alive && o.Id == u.Leader && Dist(o.X, o.Y, u.X, u.Y) <= 2);

        public int Attack(Unit u)
        {
            double a = u.Str + Rules.Weapons[u.Weapon].Might + ItemBonus(u, "atk"), p = PctOf(u, "atk");
            if (u.Tier == 1 && Led(u)) p += 0.1;
            foreach (var s in Passives(u, "terrain")) { var e = Json.Obj(s["effect"]); if (Json.Text(e, "stat") == "atk_def" && OnTiles(u, e)) p += Json.Num(e, "pct"); }
            return (int)Math.Round(a * (1 + p));
        }
        public int Defense(Unit u)
        {
            Rules.TerrainBonus(Rows[u.Y][u.X], out var tdef, out _);
            double d = u.Def + ItemBonus(u, "def"), p = PctOf(u, "def");
            if (Led(u)) p += 0.1;
            foreach (var s in Passives(u, "terrain")) { var e = Json.Obj(s["effect"]); if (Json.Text(e, "stat") == "atk_def" && OnTiles(u, e)) p += Json.Num(e, "pct"); }
            foreach (var s in Passives(u, "on_defend"))
                if (u.Steps == 0 && Units.Exists(o => o != u && o.Alive && o.Team == u.Team && Dist(o.X, o.Y, u.X, u.Y) == 1)) d += Json.Int(Json.Obj(s["effect"]), "add");
            return (int)Math.Round(d * (1 + p)) + tdef;
        }
        public int Speed(Unit u) => (int)Math.Round((u.Spd + ItemBonus(u, "spd")) * (1 + PctOf(u, "spd")));

        static int Triangle(string a, string d)
        {
            if ((a == "Giao" && d == "Dao") || (a == "Dao" && d == "Phu") || (a == "Phu" && d == "Giao")) return 1;
            if ((d == "Giao" && a == "Dao") || (d == "Dao" && a == "Phu") || (d == "Phu" && a == "Giao")) return -1;
            return 0;
        }

        public Forecast Predict(Unit a, Unit d, double mult = 1.0)
        {
            var w = Rules.Weapons[a.Weapon]; int tri = Triangle(a.Weapon, d.Weapon);
            Rules.TerrainBonus(Rows[d.Y][d.X], out _, out var avoid);
            int hit = a.Skl * 2 + a.Lck / 2 + w.Hit + tri * 10 + Aura(a, "hit") + ItemBonus(a, "hit") - (Speed(d) * 2 + d.Lck / 2 + avoid);
            double dmg = Math.Max(0, Attack(a) + tri - Defense(d)) * mult;
            foreach (var s in Passives(a, "on_attack")) if (a.Steps >= 3) dmg *= 1 + Json.Num(Json.Obj(s["effect"]), "pct");
            foreach (var s in Passives(d, "terrain")) { var e = Json.Obj(s["effect"]); if (Json.Text(e, "stat") == "damage_taken" && OnTiles(d, e)) dmg *= 1 + Json.Num(e, "pct"); }
            return new Forecast { Hit = Math.Max(0, Math.Min(100, hit)), Damage = (int)Math.Round(dmg), Crit = Math.Max(0, Math.Min(100, a.Skl / 2 - d.Lck)), Strikes = Speed(a) - Speed(d) >= Rules.DoubleSpd ? 2 : 1 };
        }

        public bool InRange(Unit a, Unit d, int x, int y) { var w = Rules.Weapons[a.Weapon]; int r = Dist(x, y, d.X, d.Y); return r >= w.Min && r <= w.Max; }

        void Strike(Unit a, Unit d, double mult)
        {
            var f = Predict(a, d, mult);
            for (int i = 0; i < f.Strikes && a.Alive && d.Alive; i++)
            {
                if (Roll() >= f.Hit) { Log.Add(a.Name + " đánh trượt " + d.Name); continue; }
                int dmg = Roll() < f.Crit ? f.Damage * 3 : f.Damage;
                d.Hp = Math.Max(0, d.Hp - dmg); Log.Add(a.Name + " gây " + dmg + " cho " + d.Name);
                GainExp(a, d.Alive ? 10 : 30);
                if (!d.Alive) Die(d);
            }
        }

        void Die(Unit d)
        {
            Log.Add(d.Name + " bị hạ");
            foreach (var o in Units) if (o.Alive && o.Leader == d.Id) { o.Hp = 0; Log.Add(o.Name + " tan rã vì mất Chỉ huy"); }
        }

        void GainExp(Unit u, int exp)
        {
            if (u.Team != 0 || u.Tier != 0 || !u.Alive) return;
            u.Exp += exp;
            while (u.Exp >= 100 && u.Level < 30)
            {
                u.Exp -= 100; u.Level++;
                if (Grow(u, "hp")) { u.MaxHp++; u.Hp++; }
                if (Grow(u, "str")) u.Str++; if (Grow(u, "skl")) u.Skl++; if (Grow(u, "spd")) u.Spd++;
                if (Grow(u, "lck")) u.Lck++; if (Grow(u, "def")) u.Def++; if (Grow(u, "res")) u.Res++;
                if (u.Level == 10) { u.Str += 2; u.Def += 2; u.Res += 2; u.Mov++; u.MaxHp += 4; u.Hp += 4; Log.Add(u.Name + " chuyển chức"); }
            }
        }
        bool Grow(Unit u, string k) => u.Growth.TryGetValue(k, out var g) && Roll() < g;

        /// <summary>Trang bị: ô weapon/armor mỗi loại 1, misc tối đa 2; đồ riêng chỉ đúng chủ; chỉ Chỉ huy.</summary>
        public bool Equip(Unit u, string itemId)
        {
            var it = Rules.Item(itemId); string slot = Json.Text(it, "slot"), owner = Json.Text(it, "owner");
            if (u.Tier != 0 || (owner != null && owner != u.Id) || u.Items.Contains(itemId)) return false;
            if (u.Items.FindAll(i => Json.Text(Rules.Item(i), "slot") == slot).Count >= (slot == "misc" ? 2 : 1)) return false;
            u.Items.Add(itemId); return true;
        }

        // ---------- hành động ----------
        bool Place(Unit u, int x, int y, int bonus)
        {
            if (!u.Alive || u.Acted || u.Team != Phase || Outcome() >= 0) return false;
            if (!Reachable(u, bonus).ContainsKey(y * W + x)) return false;
            u.Steps = Dist(u.X, u.Y, x, y); u.X = x; u.Y = y; return true;
        }

        public bool DoWait(Unit u, int x, int y) { if (!Place(u, x, y, 0)) return false; u.Acted = true; return true; }

        public bool DoAttack(Unit u, int x, int y, Unit t)
        {
            if (t == null || !t.Alive || t.Team == u.Team || Rules.Weapons[u.Weapon].Heal || !InRange(u, t, x, y) || !Place(u, x, y, 0)) return false;
            Strike(u, t, 1);
            if (t.Alive && u.Alive && !Rules.Weapons[t.Weapon].Heal && InRange(t, u, t.X, t.Y)) Strike(t, u, 1);
            u.Acted = true; return true;
        }

        public bool SkillReady(Unit u, string id)
        {
            var s = Rules.Skills[id];
            if (Json.Text(s, "kind") != "active" || !u.Skills.Contains(id)) return false;
            if (u.Cooldown.TryGetValue(id, out var cd) && cd > 0) return false;
            return !(s.ContainsKey("uses_per_battle") && u.Used.TryGetValue(id, out var n) && n >= Json.Int(s, "uses_per_battle"));
        }
        public int BonusMove(string id) => Json.Int(Json.Obj(Rules.Skills[id]["effect"]), "bonus_move");
        public int Chance(Unit u, Unit t, Dictionary<string, object> effect) => Math.Max(10, Math.Min(95, Json.Int(effect, "base_success", 60) + u.Skl * 2 - t.Res * 4));

        public bool CanSkill(Unit u, string id, int x, int y, int tx, int ty)
        {
            if (!SkillReady(u, id) || !Inside(tx, ty)) return false;
            var s = Rules.Skills[id]; var r = Json.Obj(s["range"]); var target = Json.Text(s, "target"); var t = At(tx, ty);
            if (target == "self") return tx == x && ty == y;
            int d = Dist(x, y, tx, ty);
            if (d < Json.Int(r, "min") || d > Json.Int(r, "max")) return false;
            if (target == "enemy") return t != null && t.Team != u.Team;
            if (target == "ally") return t != null && t != u && t.Team == u.Team && t.Hp < t.MaxHp;
            return (t == null || (t == u && (u.X != x || u.Y != y))) && Rules.MoveCost(Rows[ty][tx], "Foot") >= 0;
        }

        public bool DoSkill(Unit u, int x, int y, string id, int tx, int ty)
        {
            if (!u.Skills.Contains(id) || !CanSkill(u, id, x, y, tx, ty) || !Place(u, x, y, BonusMove(id))) return false;
            var s = Rules.Skills[id]; var e = Json.Obj(s["effect"]); var t = At(tx, ty);
            Log.Add(u.Name + " dùng " + Json.Text(s, "name_vi"));
            switch (Json.Text(e, "type"))
            {
                case "damage":
                    Strike(u, t, Json.Num(e, "mult", 1));
                    if (t.Alive && u.Alive && !Rules.Weapons[t.Weapon].Heal && InRange(t, u, t.X, t.Y)) Strike(t, u, 1);
                    break;
                case "heal": t.Hp = Math.Min(t.MaxHp, t.Hp + Json.Int(e, "base") + (int)(u.Res * Json.Num(e, "res_mult"))); break;
                case "buff": u.Statuses.Add(new Status { Stat = Json.Text(e, "stat"), Pct = Json.Num(e, "pct"), Turns = Json.Int(e, "duration") }); break;
                case "debuff":
                    if (Roll() < Chance(u, t, e)) t.Statuses.Add(new Status { Stat = Json.Text(e, "stat"), Pct = Json.Num(e, "pct"), Add = Json.Int(e, "add"), Turns = Json.Int(e, "duration") });
                    else Log.Add(t.Name + " kháng được");
                    break;
                case "summon":
                    int left = Json.Int(e, "count");
                    for (int i = -1; i < 4 && left > 0; i++)
                    {
                        int px = i < 0 ? tx : tx + DX[i], py = i < 0 ? ty : ty + DY[i];
                        if (!Inside(px, py) || At(px, py) != null || Rules.MoveCost(Rows[py][px], "Foot") < 0) continue;
                        var m = Rules.NewUnit(u.Id + "_dq" + Units.Count, "Dân binh", u.Team, px, py);
                        m.Tier = 2; m.Leader = u.Id; m.Life = Json.Int(e, "duration"); m.Acted = true; Units.Add(m); left--;
                    }
                    break;
            }
            u.Cooldown[id] = Json.Int(s, "cooldown");
            u.Used[id] = (u.Used.TryGetValue(id, out var n) ? n : 0) + 1;
            u.Acted = true; return true;
        }

        public void EndPhase()
        {
            foreach (var u in Units) if (u.Team == Phase && u.Alive && u.Life > 0 && --u.Life == 0) u.Hp = 0;
            Phase = 1 - Phase; if (Phase == 0) Turn++;
            foreach (var u in Units)
            {
                if (u.Team != Phase || !u.Alive) continue;
                u.Acted = false; u.Steps = 0;
                foreach (var s in u.Statuses) s.Turns--;
                u.Statuses.RemoveAll(s => s.Turns <= 0);
                foreach (var k in new List<string>(u.Cooldown.Keys)) if (u.Cooldown[k] > 0) u.Cooldown[k]--;
            }
        }

        /// <summary>-1 đang đánh · 0 ta thắng · 1 ta thua (Chủ tướng bị hạ hoặc hết quân).</summary>
        public int Outcome()
        {
            if (Units.Exists(u => u.Team == 0 && u.Lord && !u.Alive) || !Units.Exists(u => u.Team == 0 && u.Alive)) return 1;
            if (Goal == "kill_boss" && BossId != "" && !Units.Exists(u => u.Id == BossId && u.Alive)) return 0;
            if (Goal == "defend_turns" && GoalTurns > 0 && Turn > GoalTurns) return 0;
            return Units.Exists(u => u.Team == 1 && u.Alive) ? -1 : 0;
        }
    }
}
