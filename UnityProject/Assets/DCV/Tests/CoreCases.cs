using System;
using System.Collections.Generic;
using System.IO;
using DCV.Core;

namespace DCV.Tests
{
    /// <summary>Test luật, chạy được bằng cả dotnet và Unity Test Runner.</summary>
    public static class CoreCases
    {
        static Rules rules; static string dataDir;
        static void Ok(bool c, string what) { if (!c) throw new Exception("SAI: " + what); }
        static string Read(string f) => File.ReadAllText(Path.Combine(dataDir, f));

        static Battle Flat(uint seed = 7)
        {
            var rows = new string[10]; for (int i = 0; i < 10; i++) rows[i] = "PPPPPPPPPPPP";
            rows[4] = "PPPPPPPPWWPP"; rows[7] = "PPPPPPPPPPKP";
            return new Battle(rules, rows, seed);
        }
        static Unit Add(Battle b, Unit u) { b.Units.Add(u); return u; }
        static Unit G(Battle b, string cls, int team, int x, int y, string id = null) => Add(b, rules.NewUnit(id ?? cls + team + x + y, cls, team, x, y));
        static Unit C(Battle b, string id, int team, int x, int y) => Add(b, rules.NewCommander(id, team, x, y));

        public static List<KeyValuePair<string, Action>> All(string streamingData)
        {
            dataDir = streamingData;
            rules = new Rules(Read("meta/game_config.json"), Read("skills/skill_definitions.json"), Read("characters/characters.json"));
            var t = new List<KeyValuePair<string, Action>>();
            void T(string n, Action a) => t.Add(new KeyValuePair<string, Action>(n, a));

            T("di_chuyen_dia_hinh_va_thuy_quan", () =>
            {
                var b = Flat(); var foot = G(b, "Giáo binh", 0, 8, 3); var boat = G(b, "Thủy binh", 0, 8, 4);
                Ok(!b.Reachable(foot).ContainsKey(4 * 12 + 9), "bộ binh không xuống sông");
                Ok(b.Reachable(boat).ContainsKey(4 * 12 + 9) && !b.Reachable(boat).ContainsKey(5 * 12 + 8), "thủy binh chỉ đi trên nước");
            });
            T("cung_tam_xa_khong_bi_phan_can_chien", () =>
            {
                var b = Flat(); var bow = G(b, "Cung thủ", 0, 2, 2); var e = G(b, "Đao binh", 1, 4, 2);
                Ok(b.InRange(bow, e, 2, 2) && !b.InRange(e, bow, 4, 2), "tầm cung 2–3");
                var nx = G(b, "Nỏ thủ", 0, 4, 0); Ok(b.InRange(nx, e, 4, 0) && !b.InRange(nx, e, 4, 1), "nỏ không bắn kề");
                int hp = bow.Hp; Ok(b.DoAttack(bow, 2, 2, e) && bow.Hp == hp, "không phản công");
            });
            T("tam_giac_vu_khi_va_phan_cong", () =>
            {
                var b = Flat(); var a = G(b, "Giáo binh", 0, 2, 2); var d = G(b, "Đao binh", 1, 3, 2); var p = G(b, "Phủ binh", 1, 2, 3);
                Ok(b.Predict(a, d).Hit > b.Predict(a, p).Hit, "Giáo lợi trước Đao hơn Phủ");
                for (int i = 0; i < 20 && a.Hp == a.MaxHp; i++) { a.Acted = false; d.Hp = d.MaxHp; b.DoAttack(a, 2, 2, d); }
                Ok(a.Hp < a.MaxHp, "có phản công");
            });
            T("hoi_mau_theo_res", () =>
            {
                var b = Flat(); var h = C(b, "char_duong_van_nga", 0, 2, 2); var a = G(b, "Giáo binh", 0, 3, 2); a.Hp = 2; G(b, "Đao binh", 1, 9, 9);
                Ok(b.DoSkill(h, 2, 2, "skill_chua_thuong", 3, 2), "dùng được"); Ok(a.Hp == Math.Min(a.MaxHp, 2 + 8 + h.Res), "lượng hồi = 8 + res");
            });
            T("res_khang_muu_ke", () =>
            {
                var b = Flat(); var u = C(b, "char_le_hoan", 0, 2, 2); var lo = G(b, "Đao binh", 1, 4, 2); var hi = G(b, "Y sư", 1, 5, 2);
                var e = Json.Obj(rules.Skills["skill_mieu_toan"]["effect"]);
                Ok(b.Chance(u, lo, e) > b.Chance(u, hi, e), "res cao khó trúng kế");
            });
            T("13_skill_deu_chay", () =>
            {
                Ok(rules.Skills.Count == 13, "đủ 13 skill");
                foreach (var kv in rules.Skills)
                {
                    var s = kv.Value; var owner = (string)Json.Arr(s["owners"])[0];
                    var b = Flat(); var u = C(b, owner, 0, 2, 2); Ok(u.Skills.Contains(kv.Key), owner + " có " + kv.Key);
                    var ally = G(b, "Giáo binh", 0, 2, 3); ally.Hp -= 5; var foe = G(b, "Đao binh", 1, 3, 2);
                    if (Json.Text(s, "kind") == "active")
                    {
                        string target = Json.Text(s, "target");
                        int tx = target == "enemy" ? 3 : 2, ty = target == "ally" ? 3 : 2;
                        if (target == "tile") { tx = 1; ty = 2; }
                        if (target == "enemy" && !b.InRange(u, foe, 2, 2) && Json.Text(Json.Obj(s["effect"]), "type") == "damage") { foe.X = 2 + rules.Weapons[u.Weapon].Min; tx = foe.X; }
                        int before = b.Units.Count;
                        Ok(b.DoSkill(u, 2, 2, kv.Key, tx, ty), "kích hoạt " + kv.Key);
                        Ok(u.Acted && !b.SkillReady(u, kv.Key) || s.ContainsKey("uses_per_battle"), "cooldown " + kv.Key);
                        if (kv.Key == "skill_co_lau_tap_tran") Ok(b.Units.Count == before + 2, "gọi 2 dân binh");
                        if (kv.Key == "skill_tran_giu") Ok(u.Statuses.Count == 1, "tăng thủ");
                    }
                }
            });
            T("bi_dong_co_tac_dung", () =>
            {
                var b = Flat(); var th = C(b, "char_do_canh_thac", 1, 2, 2); var a = G(b, "Phủ binh", 0, 3, 2);
                int open = b.Predict(a, th).Damage; th.X = 10; th.Y = 7; Ok(b.Predict(a, th).Damage < open, "Thành Lũy giảm sát thương");
                var lam = C(b, "char_tran_lam", 0, 6, 2); int land = b.Attack(lam); lam.X = 8; lam.Y = 4; Ok(b.Attack(lam) > land, "Thủy Chiến");
                var bac = C(b, "char_nguyen_bac", 0, 5, 8); int alone = b.Defense(bac); G(b, "Giáo binh", 0, 6, 8); Ok(b.Defense(bac) > alone, "Trận Pháp");
                var lien = C(b, "char_dinh_lien", 0, 0, 8); var x = G(b, "Đao binh", 1, 1, 8); int d0 = b.Predict(lien, x).Damage; lien.Steps = 3; Ok(b.Predict(lien, x).Damage > d0, "Kỵ Xung");
                var lord = C(b, "char_dinh_bo_linh", 0, 0, 0); var m = G(b, "Đao binh", 0, 1, 0); var y = G(b, "Đao binh", 1, 1, 1);
                int hit = b.Predict(m, y).Hit; lord.X = 11; Ok(b.Predict(m, y).Hit < hit, "Uy Linh");
                var ngo = C(b, "char_ngo_nhat_khanh", 1, 1, 2); Ok(b.Predict(y, m).Hit >= 0 && ngo.Skills.Contains("skill_dong_ngo"), "Dòng Ngô");
            });
            T("mat_chi_huy_thi_quan_tan_ra", () =>
            {
                var b = Flat(); var boss = C(b, "char_pham_bach_ho", 1, 5, 5); var m = G(b, "Giáo binh", 1, 6, 5); m.Leader = boss.Id;
                var a = C(b, "char_dinh_bo_linh", 0, 4, 5); a.Str = 99; a.Skl = 60; boss.Hp = 1;
                Ok(b.DoAttack(a, 4, 5, boss) && !m.Alive, "quân tan"); Ok(b.Outcome() == 0, "thắng"); Ok(a.Exp > 0, "nhận EXP");
            });
            T("thua_khi_chu_tuong_bi_ha", () => { var b = Flat(); var l = C(b, "char_dinh_bo_linh", 0, 1, 1); G(b, "Giáo binh", 0, 2, 1); G(b, "Giáo binh", 1, 9, 9); l.Hp = 0; Ok(b.Outcome() == 1, "thua"); });
            T("thang_cap_va_trang_bi", () =>
            {
                var b = Flat(); var l = C(b, "char_dinh_bo_linh", 0, 1, 1); var o = C(b, "char_nguyen_bac", 0, 2, 1);
                Ok(!b.Equip(o, "co_lau_vua") && b.Equip(l, "co_lau_vua"), "đồ riêng đúng chủ");
                int atk = b.Attack(l); Ok(b.Equip(l, "mau_sat") && b.Attack(l) == atk + 2, "vũ khí +2");
                Ok(b.Equip(l, "khien_may") && !b.Equip(l, "giay_co") && b.Equip(l, "giap_da"), "tối đa 4 ô");
                l.Exp = 95; var f = G(b, "Đao binh", 1, 1, 2); f.Hp = 1; l.Skl = 60; l.Str = 99; b.DoAttack(l, 1, 1, f); Ok(l.Level == 2, "lên cấp");
            });
            T("luu_tai_giong_het", () =>
            {
                var path = Path.Combine(Path.GetTempPath(), "dcv_" + Guid.NewGuid() + ".sav");
                var b = Level.Load(rules, Read("maps/map_a1_01.json"), 99);
                for (int i = 0; i < 5 && b.Outcome() < 0; i++) Ai.RunPhase(b);
                SaveSystem.Save(path, b); var c = SaveSystem.Load(rules, path);
                Ok(SaveSystem.Serialize(c) == SaveSystem.Serialize(b), "tải lại đúng trạng thái");
                for (int i = 0; i < 4 && b.Outcome() < 0; i++) { Ai.RunPhase(b); Ai.RunPhase(c); }
                Ok(SaveSystem.Serialize(c) == SaveSystem.Serialize(b), "chơi tiếp cho kết quả giống hệt");
                SaveSystem.Save(path, b); File.WriteAllText(path, "{hỏng");
                Ok(SaveSystem.Load(rules, path) != null, "file hỏng thì dùng .bak");
                File.WriteAllText(path + ".bak", "rác"); Ok(SaveSystem.Load(rules, path) == null, "cả hai hỏng → null, không crash");
            });
            T("500_tran_tu_dong_khong_ket_luot", () =>
            {
                int win = 0, lose = 0, stuck = 0; long turns = 0; var json = Read("maps/map_a1_01.json");
                for (uint s = 1; s <= 500; s++)
                {
                    var b = Level.Load(rules, json, s * 7919);
                    while (b.Outcome() < 0 && b.Turn <= 40) Ai.RunPhase(b);
                    var r = b.Outcome(); if (r == 0) win++; else if (r == 1) lose++; else stuck++; turns += b.Turn;
                    for (int i = 0; i < b.Units.Count; i++) if (b.Units[i].Alive) Ok(b.At(b.Units[i].X, b.Units[i].Y) == b.Units[i], "không chồng ô");
                }
                Console.WriteLine($"    map_a1_01: thắng {win} · thua {lose} · kẹt {stuck} · lượt TB {turns / 500.0:F1}");
                Ok(stuck == 0, "kẹt lượt " + stuck);
            });
            return t;
        }
    }
}
