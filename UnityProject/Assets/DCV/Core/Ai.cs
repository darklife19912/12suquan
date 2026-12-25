using System;
using System.Collections.Generic;

namespace DCV.Core
{
    /// <summary>AI chấm điểm: chọn mục tiêu, tránh nguy hiểm, dùng địa hình, giữ Chỉ huy, rút lui, dùng skill.</summary>
    public static class Ai
    {
        static double Danger(Battle b, Unit u, int x, int y)
        {
            double sum = 0;
            foreach (var e in b.Units)
            {
                if (!e.Alive || e.Team == u.Team || b.Rules.Weapons[e.Weapon].Heal) continue;
                var w = b.Rules.Weapons[e.Weapon];
                if (Battle.Dist(e.X, e.Y, x, y) <= e.Mov + w.Max) sum += Math.Max(0, b.Attack(e) - b.Defense(u));
            }
            return sum;
        }

        public static void Act(Battle b, Unit u)
        {
            if (!u.Alive || u.Acted || u.Team != b.Phase || b.Outcome() >= 0) return;
            // Chỉ rút lui khi còn đồng đội khỏe đánh thay và trận chưa kéo dài, tránh hai bên chạy mãi.
            bool weak = u.Hp < u.MaxHp * 0.35 && b.Turn < 15 && b.Units.Exists(o => o.Alive && o != u && o.Team == u.Team && o.Hp >= o.MaxHp * 0.35 && !b.Rules.Weapons[o.Weapon].Heal), healer = b.Rules.Weapons[u.Weapon].Heal;
            var lord = b.Units.Find(o => o.Alive && o.Team == u.Team && o.Tier == 0 && o != u && (o.Lord || o.Id == u.Leader));
            double best = double.NegativeInfinity; Func<bool> plan = null;
            void Consider(double score, Func<bool> act) { if (score > best) { best = score; plan = act; } }

            var cells = b.Reachable(u);
            foreach (var key in cells.Keys)
            {
                int x = key % Battle.W, y = key / Battle.W;
                b.Rules.TerrainBonus(b.Rows[y][x], out var tdef, out _);
                double safe = -Danger(b, u, x, y) * (weak ? 0.5 : u.Tier == 0 ? 0.2 : 0.08) + tdef * 2;
                if (lord != null && Battle.Dist(x, y, lord.X, lord.Y) <= 1) safe += 2;
                foreach (var t in b.Units)
                {
                    if (!t.Alive || t.Team == u.Team || healer || !b.InRange(u, t, x, y)) continue;
                    var f = b.Predict(u, t); double dmg = Math.Min(t.Hp, f.Damage * f.Strikes);
                    double score = safe + f.Hit / 100.0 * dmg * 2 + (dmg >= t.Hp ? 40 * f.Hit / 100.0 : 0) + (t.Lord ? 10 : t.Tier == 0 ? 5 : 0) - (weak ? 8 : 0);
                    var tt = t; int px = x, py = y; Consider(score, () => b.DoAttack(u, px, py, tt));
                }
            }
            foreach (var id in u.Skills)
            {
                if (!b.SkillReady(u, id)) continue;
                var s = b.Rules.Skills[id]; var e = Json.Obj(s["effect"]); string type = Json.Text(e, "type");
                foreach (var key in b.Reachable(u, b.BonusMove(id)).Keys)
                {
                    int x = key % Battle.W, y = key / Battle.W;
                    double safe = -Danger(b, u, x, y) * (weak ? 0.5 : 0.2);
                    for (int ty = 0; ty < Battle.H; ty++)
                        for (int tx = 0; tx < Battle.W; tx++)
                        {
                            if (!b.CanSkill(u, id, x, y, tx, ty)) continue;
                            var t = b.At(tx, ty); double score = double.NegativeInfinity;
                            bool near = b.Units.Exists(o => o.Alive && o.Team != u.Team && Battle.Dist(o.X, o.Y, x, y) <= 4);
                            if (type == "heal") score = safe + (t.MaxHp - t.Hp) * 3;
                            else if (type == "damage") { var f = b.Predict(u, t, Json.Num(e, "mult", 1)); score = safe + f.Hit / 100.0 * Math.Min(t.Hp, f.Damage) * 2 + (f.Damage >= t.Hp ? 40 : 0) + 3; }
                            else if (type == "debuff") score = safe + b.Chance(u, t, e) / 10.0;
                            else if (type == "buff" && near) score = safe + 5;
                            else if (type == "summon" && near) score = safe + 12;
                            int px = x, py = y, qx = tx, qy = ty; string sid = id; Consider(score, () => b.DoSkill(u, px, py, sid, qx, qy));
                        }
                }
            }
            if (plan != null && (!weak || best > 0) && plan()) return;

            // Không có mục tiêu: tiến theo khoảng cách đường đi (vòng qua núi, sông); yếu thì lùi.
            var dist = new Dictionary<int, int>(); var q = new Queue<int>();
            foreach (var f in b.Units) if (f.Alive && f.Team != u.Team) { dist[f.Y * Battle.W + f.X] = 0; q.Enqueue(f.Y * Battle.W + f.X); }
            int[] dx = { 1, -1, 0, 0 }, dy = { 0, 0, 1, -1 };
            while (q.Count > 0)
            {
                int k = q.Dequeue();
                for (int i = 0; i < 4; i++)
                {
                    int x = k % Battle.W + dx[i], y = k / Battle.W + dy[i], n = y * Battle.W + x;
                    if (!Battle.Inside(x, y) || dist.ContainsKey(n) || b.Rules.MoveCost(b.Rows[y][x], u.Move) < 0) continue;
                    dist[n] = dist[k] + 1; q.Enqueue(n);
                }
            }
            int goal = u.Y * Battle.W + u.X; double bv = double.PositiveInfinity;
            foreach (var key in cells.Keys)
            {
                int d = dist.TryGetValue(key, out var v) ? v : 999;
                double val = weak ? -d + Danger(b, u, key % Battle.W, key / Battle.W) : d + Danger(b, u, key % Battle.W, key / Battle.W) * 0.01;
                if (val < bv) { bv = val; goal = key; }
            }
            b.DoWait(u, goal % Battle.W, goal / Battle.W);
        }

        public static void RunPhase(Battle b)
        {
            foreach (var u in b.Units.ToArray()) Act(b, u);
            b.EndPhase();
        }
    }
}
