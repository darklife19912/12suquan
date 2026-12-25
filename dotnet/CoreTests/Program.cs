using System;
using System.IO;

var dir = AppContext.BaseDirectory;
while (dir != null && !Directory.Exists(Path.Combine(dir, "UnityProject"))) dir = Path.GetDirectoryName(dir);
var data = Path.Combine(dir, "UnityProject", "Assets", "StreamingAssets", "Data");
if (args.Length > 0 && args[0] == "--sim")
{
    string R(string f) => File.ReadAllText(Path.Combine(data, f));
    var rules = new DCV.Core.Rules(R("meta/game_config.json"), R("skills/skill_definitions.json"), R("characters/characters.json"));
    var files = Directory.GetFiles(Path.Combine(data, "maps"), "*.json"); Array.Sort(files);
    foreach (var f in files)
    {
        int win = 0, stuck = 0; var json = File.ReadAllText(f); var runs = 200;
        for (uint s = 1; s <= runs; s++)
        {
            var b = DCV.Core.Level.Load(rules, json, s * 7919);
            while (b.Outcome() < 0 && b.Turn <= 40) DCV.Core.Ai.RunPhase(b);
            if (b.Outcome() == 0) win++; else if (b.Outcome() < 0) stuck++;
        }
        Console.WriteLine($"SIM {Path.GetFileNameWithoutExtension(f)} {win * 100 / runs} {stuck * 100.0 / runs:F1}");
    }
    return 0;
}
int fail = 0, n = 0;
foreach (var t in DCV.Tests.CoreCases.All(data))
{
    n++;
    try { t.Value(); Console.WriteLine("ĐẠT  " + t.Key); }
    catch (Exception e) { fail++; Console.WriteLine("LỖI  " + t.Key + ": " + e.Message); }
}
Console.WriteLine($"{n - fail}/{n} test đạt");
return fail == 0 ? 0 : 1;
