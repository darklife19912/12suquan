using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace DCV.Core
{
    public static class Level
    {
        /// <summary>Dựng trận từ JSON bản đồ. roster: id nhân vật ("char_…") hoặc tên lớp quân.</summary>
        public static Battle Load(Rules rules, string mapJson, uint seed)
        {
            var m = Json.Obj(Json.Parse(mapJson));
            var rows = Json.Arr(m["rows"]).ConvertAll(o => (string)o).ToArray();
            var b = new Battle(rules, rows, seed);
            var spawns = Json.Arr(m["player_spawns"]); var roster = Json.Arr(m["player_roster"]);
            string lead = "";
            for (int i = 0; i < spawns.Count && i < roster.Count; i++)
            {
                var p = Json.Obj(spawns[i]); var id = (string)roster[i]; int x = Json.Int(p, "x"), y = Json.Int(p, "y");
                Unit u;
                if (id.StartsWith("char_")) { u = rules.NewCommander(id, 0, x, y); if (lead == "") lead = id; }
                else { u = rules.NewUnit("p" + i, id, 0, x, y); u.Tier = id == "Dân binh" ? 2 : 1; u.Leader = lead; }
                b.Units.Add(u);
            }
            var obj = Json.Obj(m["objective"]); var prm = Json.Obj(obj["params"]);
            b.MapId = Json.Text(m, "id", ""); b.Goal = Json.Text(obj, "type", "rout"); b.GoalTurns = Json.Int(prm, "turns"); b.BossId = Json.Text(prm, "boss_id", "");
            int n = 0;
            foreach (var o in Json.Arr(m["enemy_spawns"]))
            {
                var e = Json.Obj(o); var r = Json.Text(e, "unit_ref"); int x = Json.Int(e, "x"), y = Json.Int(e, "y");
                Unit u;
                if (r.StartsWith("char_")) u = rules.NewCommander(r, 1, x, y);
                else { u = rules.NewUnit("e" + n++, Json.Text(e, "class"), 1, x, y); u.Name = "Địch · " + u.Class; }
                int up = Json.Int(e, "level", 1) - 1; u.Str += up / 2; u.Def += up / 3; u.MaxHp += up; u.Hp = u.MaxHp;
                if (r == b.BossId) u.Id = r;
                b.Units.Add(u);
            }
            return b;
        }
    }

    /// <summary>Lưu giữa trận: có số phiên bản, checksum, ghi nguyên tử, giữ bản .bak khi file hỏng.</summary>
    public static class SaveSystem
    {
        public const int Version = 2;

        static string Checksum(string s)
        {
            uint h = 2166136261; foreach (var c in Encoding.UTF8.GetBytes(s)) { h ^= c; h *= 16777619; }
            return h.ToString("x8");
        }

        public static string Serialize(Battle b)
        {
            var units = new List<object>();
            foreach (var u in b.Units)
            {
                var st = new List<object>();
                foreach (var s in u.Statuses) st.Add(new Dictionary<string, object> { { "stat", s.Stat }, { "pct", s.Pct }, { "add", s.Add }, { "turns", s.Turns } });
                var d = new Dictionary<string, object>
                {
                    {"id",u.Id},{"name",u.Name},{"class",u.Class},{"weapon",u.Weapon},{"move",u.Move},{"leader",u.Leader},{"team",u.Team},{"x",u.X},{"y",u.Y},
                    {"maxhp",u.MaxHp},{"hp",u.Hp},{"str",u.Str},{"skl",u.Skl},{"spd",u.Spd},{"lck",u.Lck},{"def",u.Def},{"res",u.Res},{"mov",u.Mov},{"tier",u.Tier},
                    {"level",u.Level},{"exp",u.Exp},{"life",u.Life},{"steps",u.Steps},{"acted",u.Acted},{"lord",u.Lord},{"skills",u.Skills},{"items",u.Items},
                    {"statuses",st},{"cooldown",u.Cooldown},{"used",u.Used},{"growth",u.Growth}
                };
                units.Add(d);
            }
            var payload = Json.Write(new Dictionary<string, object> { { "rows", b.Rows }, { "map", b.MapId }, { "goal", b.Goal }, { "boss", b.BossId }, { "goalturns", b.GoalTurns }, { "turn", b.Turn }, { "phase", b.Phase }, { "seed", (double)b.Seed }, { "units", units } });
            return Json.Write(new Dictionary<string, object> { { "version", Version }, { "checksum", Checksum(payload) }, { "payload", payload } });
        }

        public static Battle Deserialize(Rules rules, string text)
        {
            var w = Json.Obj(Json.Parse(text));
            int version = Json.Int(w, "version"); var payload = Json.Text(w, "payload");
            if (version < 1 || version > Version) throw new InvalidDataException("Phiên bản file lưu không hỗ trợ: " + version);
            if (payload == null || Checksum(payload) != Json.Text(w, "checksum")) throw new InvalidDataException("File lưu hỏng (sai checksum)");
            var p = Json.Obj(Json.Parse(payload));
            var b = new Battle(rules, Json.Arr(p["rows"]).ConvertAll(o => (string)o).ToArray(), (uint)Json.Num(p, "seed", 1));
            b.MapId = Json.Text(p, "map", ""); b.Goal = Json.Text(p, "goal", "rout"); b.BossId = Json.Text(p, "boss", ""); b.GoalTurns = Json.Int(p, "goalturns"); b.Turn = Json.Int(p, "turn", 1); b.Phase = Json.Int(p, "phase"); // bản 1 chưa có phase → 0
            foreach (var o in Json.Arr(p["units"]))
            {
                var d = Json.Obj(o);
                var u = new Unit
                {
                    Id = Json.Text(d, "id"), Name = Json.Text(d, "name"), Class = Json.Text(d, "class"), Weapon = Json.Text(d, "weapon"), Move = Json.Text(d, "move"), Leader = Json.Text(d, "leader", ""),
                    Team = Json.Int(d, "team"), X = Json.Int(d, "x"), Y = Json.Int(d, "y"), MaxHp = Json.Int(d, "maxhp"), Hp = Json.Int(d, "hp"), Str = Json.Int(d, "str"), Skl = Json.Int(d, "skl"),
                    Spd = Json.Int(d, "spd"), Lck = Json.Int(d, "lck"), Def = Json.Int(d, "def"), Res = Json.Int(d, "res"), Mov = Json.Int(d, "mov"), Tier = Json.Int(d, "tier"),
                    Level = Json.Int(d, "level", 1), Exp = Json.Int(d, "exp"), Life = Json.Int(d, "life", -1), Steps = Json.Int(d, "steps"),
                    Acted = d.TryGetValue("acted", out var a) && a is bool ab && ab, Lord = d.TryGetValue("lord", out var l) && l is bool lb && lb
                };
                foreach (var s in Json.Arr(d["skills"])) u.Skills.Add((string)s);
                foreach (var s in Json.Arr(d["items"])) u.Items.Add((string)s);
                foreach (var s in Json.Arr(d["statuses"])) { var x = Json.Obj(s); u.Statuses.Add(new Status { Stat = Json.Text(x, "stat"), Pct = Json.Num(x, "pct"), Add = Json.Int(x, "add"), Turns = Json.Int(x, "turns") }); }
                foreach (var kv in Json.Obj(d["cooldown"])) u.Cooldown[kv.Key] = (int)(double)kv.Value;
                foreach (var kv in Json.Obj(d["used"])) u.Used[kv.Key] = (int)(double)kv.Value;
                foreach (var kv in Json.Obj(d["growth"])) u.Growth[kv.Key] = (int)(double)kv.Value;
                b.Units.Add(u);
            }
            return b;
        }

        public static void Save(string path, Battle b)
        {
            var tmp = path + ".tmp";
            File.WriteAllText(tmp, Serialize(b), new UTF8Encoding(false));
            if (File.Exists(path)) File.Replace(tmp, path, path + ".bak"); else File.Move(tmp, path);
        }

        /// <summary>Đọc file chính; hỏng thì dùng .bak; cả hai hỏng hoặc không có → null.</summary>
        public static Battle Load(Rules rules, string path)
        {
            foreach (var p in new[] { path, path + ".bak" })
            {
                try { if (File.Exists(p)) return Deserialize(rules, File.ReadAllText(p)); }
                catch (Exception) { /* file hỏng: thử bản dự phòng */ }
            }
            return null;
        }
    }
}
