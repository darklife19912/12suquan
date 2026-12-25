using System.Collections.Generic;

namespace DCV.Core
{
    /// <summary>Luật đọc từ game_config.json, skill_definitions.json, characters.json. Số liệu [HƯ CẤU].</summary>
    public sealed class Rules
    {
        public static readonly Dictionary<char, string> Terrain = new Dictionary<char, string>
        { {'P',"Plain"},{'R',"Road"},{'F',"Forest"},{'H',"Hill"},{'M',"Mountain"},{'W',"River"},{'B',"Bridge"},{'V',"Village"},{'K',"Fort"},{'S',"Swamp"} };
        readonly Dictionary<string, object> config;
        public readonly Dictionary<string, WeaponKind> Weapons = new Dictionary<string, WeaponKind>();
        public readonly Dictionary<string, Dictionary<string, object>> Skills = new Dictionary<string, Dictionary<string, object>>();
        public readonly Dictionary<string, Dictionary<string, object>> Characters = new Dictionary<string, Dictionary<string, object>>();
        public readonly int DoubleSpd;

        public Rules(string configJson, string skillsJson, string charactersJson)
        {
            config = Json.Obj(Json.Parse(configJson));
            foreach (var kv in Json.Obj(config["weapon_kinds"]))
            {
                var w = Json.Obj(kv.Value);
                Weapons[kv.Key] = new WeaponKind { Min = Json.Int(w, "min_range"), Max = Json.Int(w, "max_range"), Might = Json.Int(w, "might"), Hit = Json.Int(w, "hit"), Heal = w.ContainsKey("heal") };
            }
            foreach (var s in Json.Arr(Json.Obj(Json.Parse(skillsJson))["skills"])) Skills[Json.Text(Json.Obj(s), "id")] = Json.Obj(s);
            foreach (var c in Json.Arr(Json.Obj(Json.Parse(charactersJson))["characters"])) Characters[Json.Text(Json.Obj(c), "id")] = Json.Obj(c);
            DoubleSpd = Json.Int(Json.Obj(config["combat"]), "double_spd_diff", 4);
        }

        public int MoveCost(char terrain, string moveType)
        {
            var row = Json.Obj(config["move_cost"])[Terrain[terrain]] as Dictionary<string, object>;
            return row != null && row.TryGetValue(moveType, out var v) && v is double d ? (int)d : -1;
        }
        public void TerrainBonus(char terrain, out int def, out int avoid)
        {
            def = 0; avoid = 0;
            if (Json.Obj(config["terrain_bonus"]).TryGetValue(Terrain[terrain], out var o)) { def = Json.Int(Json.Obj(o), "def"); avoid = Json.Int(Json.Obj(o), "avoid"); }
        }
        public Dictionary<string, object> Item(string id) => Json.Obj(Json.Obj(config["items"])[id]);

        public Unit NewUnit(string id, string cls, int team, int x, int y)
        {
            var c = Json.Obj(Json.Obj(config["classes"])[cls]);
            var u = new Unit { Id = id, Name = cls, Class = cls, Team = team, X = x, Y = y, Move = Json.Text(c, "move_class"), Weapon = (string)Json.Arr(c["weapons"])[0], Tier = 1 };
            var g = Json.Obj(config["generic_stats"]);
            var s = Json.Arr(g.ContainsKey(cls) ? g[cls] : g["default"]);
            u.MaxHp = u.Hp = (int)(double)s[0]; u.Str = (int)(double)s[1]; u.Skl = (int)(double)s[2]; u.Spd = (int)(double)s[3];
            u.Lck = (int)(double)s[4]; u.Def = (int)(double)s[5]; u.Res = (int)(double)s[6]; u.Mov = (int)(double)s[7];
            return u;
        }

        public Unit NewCommander(string charId, int team, int x, int y)
        {
            var ch = Characters[charId];
            var cls = Json.Text(Json.Obj(config["archetype_class"]), Json.Text(ch, "class_archetype"), "Chỉ huy");
            var u = NewUnit(charId, cls, team, x, y);
            var s = Json.Obj(ch["stats"]);
            u.Name = Json.Text(ch, "name"); u.Tier = 0; u.Lord = Json.Text(ch, "class_archetype") == "Lord";
            u.MaxHp = u.Hp = Json.Int(s, "hp"); u.Str = Json.Int(s, "str"); u.Skl = Json.Int(s, "skl"); u.Spd = Json.Int(s, "spd");
            u.Lck = Json.Int(s, "lck"); u.Def = Json.Int(s, "def"); u.Res = Json.Int(s, "res"); u.Mov = Json.Int(s, "mov");
            foreach (var k in Json.Arr(ch["skills"])) u.Skills.Add((string)k);
            if (s.ContainsKey("growth")) foreach (var kv in Json.Obj(s["growth"])) u.Growth[kv.Key] = (int)(double)kv.Value;
            return u;
        }
    }
}
