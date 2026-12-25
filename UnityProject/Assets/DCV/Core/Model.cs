using System.Collections.Generic;

namespace DCV.Core
{
    public sealed class Status { public string Stat; public double Pct; public int Add; public int Turns; }

    public sealed class Unit
    {
        public string Id, Name, Class, Weapon, Move, Leader = "";
        public int Team, X, Y, MaxHp, Hp, Str, Skl, Spd, Lck, Def, Res, Mov, Tier, Level = 1, Exp, Life = -1, Steps;
        public bool Acted, Lord;
        public List<string> Skills = new List<string>();
        public List<Status> Statuses = new List<Status>();
        public Dictionary<string, int> Cooldown = new Dictionary<string, int>(), Used = new Dictionary<string, int>();
        public Dictionary<string, int> Growth = new Dictionary<string, int>();
        public List<string> Items = new List<string>();
        public bool Alive => Hp > 0;
    }

    public sealed class WeaponKind { public int Min, Max, Might, Hit; public bool Heal; }
    public sealed class Forecast { public int Hit, Damage, Crit, Strikes; }
}
