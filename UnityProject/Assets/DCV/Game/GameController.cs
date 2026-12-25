using System.Collections;
using System.Collections.Generic;
using System.IO;
using DCV.Core;
using UnityEngine;
using UnityEngine.Networking;

namespace DCV.Game
{
    /// <summary>Màn chơi: dựng bàn cờ bằng khối 3D tạm, điều khiển cảm ứng (IMGUI), phase địch, lưu/tải, bảng FPS.</summary>
    public sealed class GameController : MonoBehaviour
    {
        Rules rules; Battle battle; string mapJson, error;
        Camera cam; Shader shader;
        readonly List<GameObject> marks = new List<GameObject>();
        readonly Dictionary<Unit, GameObject> views = new Dictionary<Unit, GameObject>();
        Unit selected; int destX = -1, destY = -1; string skill; bool busy, showFps; float fps = 60, zoom = 1;
        GUIStyle button, label;
        string[] chapters = new string[0]; string[] talk = new string[0]; int talkAt; bool menu = true;
        string SavePath => Path.Combine(Application.persistentDataPath, "battle.sav");

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot() { new GameObject("DCV").AddComponent<GameController>(); }

        IEnumerator Start()
        {
            Application.targetFrameRate = 60;
            Screen.sleepTimeout = SleepTimeout.NeverSleep;
            shader = Resources.Load<Shader>("DCVToon");
            cam = Camera.main != null ? Camera.main : new GameObject("Camera").AddComponent<Camera>();
            cam.clearFlags = CameraClearFlags.SolidColor; cam.backgroundColor = new Color(0.07f, 0.09f, 0.13f); cam.fieldOfView = 35;
            var files = new[] { "meta/game_config.json", "skills/skill_definitions.json", "characters/characters.json", "maps/index.txt" };
            var texts = new string[files.Length];
            for (int i = 0; i < files.Length; i++)
            {
                var path = Application.streamingAssetsPath + "/Data/" + files[i];
                if (!path.Contains("://")) path = "file://" + path;
                using (var req = UnityWebRequest.Get(path))
                {
                    yield return req.SendWebRequest();
                    if (req.result != UnityWebRequest.Result.Success) { error = "Không đọc được " + files[i] + ": " + req.error; yield break; }
                    texts[i] = req.downloadHandler.text;
                }
            }
            rules = new Rules(texts[0], texts[1], texts[2]);
            chapters = texts[3].Split(new[] { '\n' }, System.StringSplitOptions.RemoveEmptyEntries);
        }

        IEnumerator OpenChapter(string id)
        {
            string map = null, lines = "";
            yield return Read("maps/" + id + ".json", s => map = s);
            if (map == null) { error = "Không đọc được bản đồ " + id; yield break; }
            yield return Read("dialogue/" + id + ".txt", s => lines = s);
            mapJson = map; talk = lines.Split(new[] { '\n' }, System.StringSplitOptions.RemoveEmptyEntries); talkAt = 0; menu = false; NewBattle();
        }

        static IEnumerator Read(string file, System.Action<string> done)
        {
            var path = Application.streamingAssetsPath + "/Data/" + file;
            if (!path.Contains("://")) path = "file://" + path;
            using (var req = UnityWebRequest.Get(path))
            {
                yield return req.SendWebRequest();
                if (req.result == UnityWebRequest.Result.Success) done(req.downloadHandler.text);
            }
        }

        void NewBattle() { battle = Level.Load(rules, mapJson, (uint)System.Environment.TickCount); Rebuild(); }

        GameObject Box(PrimitiveType type, Vector3 pos, Vector3 scale, Color color)
        {
            var o = GameObject.CreatePrimitive(type);
            o.transform.SetParent(transform, false); o.transform.position = pos; o.transform.localScale = scale;
            var m = new Material(shader); m.color = color; m.enableInstancing = true; o.GetComponent<Renderer>().sharedMaterial = m;
            return o;
        }
        static Color TileColor(char c)
        {
            switch (c)
            {
                case 'R': return new Color(0.72f, 0.62f, 0.42f); case 'F': return new Color(0.16f, 0.40f, 0.20f); case 'H': return new Color(0.55f, 0.50f, 0.30f);
                case 'M': return new Color(0.45f, 0.48f, 0.52f); case 'W': return new Color(0.16f, 0.35f, 0.62f); case 'B': return new Color(0.55f, 0.38f, 0.22f);
                case 'V': return new Color(0.75f, 0.55f, 0.35f); case 'K': return new Color(0.40f, 0.40f, 0.44f); case 'S': return new Color(0.35f, 0.38f, 0.22f);
                default: return new Color(0.42f, 0.62f, 0.30f);
            }
        }
        static float Height(char c) => c == 'M' ? 0.9f : c == 'H' ? 0.45f : c == 'K' ? 0.5f : c == 'W' ? 0.08f : 0.2f;
        static Vector3 World(int x, int y, float h) => new Vector3(x - 5.5f, h, 4.5f - y);

        void Rebuild()
        {
            foreach (Transform c in transform) Destroy(c.gameObject);
            views.Clear(); marks.Clear(); Select(null);
            for (int y = 0; y < Battle.H; y++)
                for (int x = 0; x < Battle.W; x++)
                {
                    char t = battle.Rows[y][x]; float h = Height(t);
                    Box(PrimitiveType.Cube, World(x, y, h / 2), new Vector3(0.96f, h, 0.96f), TileColor(t));
                }
            Refresh();
        }

        void Refresh()
        {
            foreach (var u in battle.Units)
            {
                if (!views.TryGetValue(u, out var v))
                {
                    var color = u.Team == 0 ? new Color(0.18f, 0.44f, 0.86f) : new Color(0.78f, 0.23f, 0.18f);
                    float s = u.Tier == 0 ? 0.62f : u.Tier == 1 ? 0.5f : 0.4f;
                    v = Box(u.Tier == 0 ? PrimitiveType.Capsule : PrimitiveType.Cylinder, Vector3.zero, new Vector3(s, s * 0.7f, s), u.Lord ? new Color(0.95f, 0.75f, 0.2f) : color);
                    views[u] = v;
                }
                v.SetActive(u.Alive);
                v.transform.position = World(u.X, u.Y, Height(battle.Rows[u.Y][u.X]) + v.transform.localScale.y);
            }
        }

        void Mark(int x, int y, Color c) { marks.Add(Box(PrimitiveType.Cube, World(x, y, Height(battle.Rows[y][x]) + 0.03f), new Vector3(0.7f, 0.04f, 0.7f), c)); }

        void Select(Unit u)
        {
            foreach (var m in marks) Destroy(m); marks.Clear();
            selected = u; destX = destY = -1; skill = null;
            if (u != null) foreach (var k in battle.Reachable(u).Keys) Mark(k % Battle.W, k / Battle.W, new Color(0.35f, 0.75f, 1f));
        }

        void Choose(int x, int y)
        {
            foreach (var m in marks) Destroy(m); marks.Clear();
            destX = x; destY = y; Mark(x, y, Color.white);
            foreach (var e in battle.Units)
                if (e.Alive && e.Team != selected.Team && !rules.Weapons[selected.Weapon].Heal && battle.InRange(selected, e, x, y)) Mark(e.X, e.Y, new Color(1f, 0.55f, 0.1f));
        }

        void Done(bool ok)
        {
            if (!ok) return;
            Select(null); Refresh();
            foreach (var u in battle.Units) if (u.Alive && u.Team == 0 && !u.Acted) return;
            EndTurn();
        }

        void EndTurn() { if (!busy && battle.Phase == 0 && battle.Outcome() < 0) StartCoroutine(EnemyTurn()); }

        IEnumerator EnemyTurn()
        {
            busy = true; Select(null); battle.EndPhase();
            foreach (var u in battle.Units.ToArray())
            {
                if (u.Team != 1 || !u.Alive || battle.Outcome() >= 0) continue;
                Ai.Act(battle, u); Refresh();
                yield return new WaitForSeconds(0.35f);
            }
            battle.EndPhase(); Refresh(); busy = false; TrySave();
        }

        void TrySave()
        {
            if (battle == null || busy || battle.Outcome() >= 0) return;
            try { SaveSystem.Save(SavePath, battle); } catch (IOException e) { error = "Không lưu được (kiểm tra dung lượng): " + e.Message; }
        }
        // Ra nền, có cuộc gọi hoặc sắp bị hệ thống đóng: lưu ngay.
        void OnApplicationPause(bool paused) { if (paused) TrySave(); }
        void OnApplicationFocus(bool focus) { if (!focus) TrySave(); }

        void Update()
        {
            fps = Mathf.Lerp(fps, 1f / Mathf.Max(Time.unscaledDeltaTime, 0.0001f), 0.05f);
            if (cam == null) return;
            // Camera nghiêng, lùi xa hơn khi màn hình hẹp để luôn thấy đủ 12 cột.
            float aspect = (float)Screen.width / Screen.height;
            float dist = Mathf.Max(17f, 30f / aspect) / zoom;
            var rot = Quaternion.Euler(55, 0, 0);
            cam.transform.SetPositionAndRotation(rot * new Vector3(0, 0, -dist), rot);
        }

        void OnGUI()
        {
            float dp = (Screen.dpi > 0 ? Screen.dpi : 160f) / 160f;
            float bh = Mathf.Min(48 * dp, Screen.height / 9f), bw = bh * 3f;
            if (button == null) { button = new GUIStyle(GUI.skin.button); label = new GUIStyle(GUI.skin.label); label.wordWrap = false; }
            label.wordWrap = true; button.fontSize = label.fontSize = Mathf.RoundToInt(bh * 0.32f);
            var safe = Screen.safeArea;
            var area = new Rect(safe.x, Screen.height - safe.yMax, safe.width, safe.height);
            if (error != null) GUI.Label(new Rect(area.x + 10, area.y + area.height / 2, area.width, bh), error, label);
            if (rules == null) return;
            if (menu)
            {
                GUI.Label(new Rect(area.x + 8, area.y + 4, area.width, bh), "Chọn chương", label);
                float cw = area.width / 3f - 8;
                for (int i = 0; i < chapters.Length; i++)
                {
                    var part = chapters[i].Trim().Split('|');
                    if (GUI.Button(new Rect(area.x + 6 + (i % 3) * (cw + 6), area.y + bh + (i / 3) * (bh + 4), cw, bh), (i + 1) + ". " + part[part.Length - 1], button)) StartCoroutine(OpenChapter(part[0]));
                }
                if (GUI.Button(new Rect(area.x + 6, area.yMax - bh - 6, bw, bh), "Tiếp tục trận đã lưu", button))
                {
                    var b = SaveSystem.Load(rules, SavePath);
                    if (b != null) { battle = b; menu = false; talk = new string[0]; Rebuild(); StartCoroutine(Read("maps/" + b.MapId + ".json", s => mapJson = s)); }
                    else error = "Chưa có file lưu hợp lệ";
                }
                return;
            }
            if (battle == null) return;
            if (talkAt < talk.Length)
            {
                var box = new Rect(area.x + 20, area.yMax - bh * 3, area.width - 40, bh * 2.8f);
                GUI.Box(box, "");
                GUI.Label(new Rect(box.x + 12, box.y + 10, box.width - 24, bh), talk[talkAt].Trim(), label);
                if (GUI.Button(new Rect(box.xMax - bw - 8, box.yMax - bh - 8, bw, bh), "Tiếp", button)) talkAt++;
                return;
            }

            var used = new List<Rect>();
            bool Button(Rect r, string text) { used.Add(r); return GUI.Button(r, text, button); }

            GUI.Label(new Rect(area.x + 8, area.y + 4, area.width, bh), "Lượt " + battle.Turn + (battle.Phase == 0 ? " · Quân ta" : " · Quân địch"), label);
            float right = area.xMax - bw - 6, ry = area.y + 6;
            if (Button(new Rect(right, ry, bw, bh), "Chương") && !busy) { TrySave(); menu = true; } ry += bh + 4;
            if (Button(new Rect(right, ry, bw, bh), "Lưu")) TrySave(); ry += bh + 4;
            if (Button(new Rect(right, ry, bw, bh), "Tải") && !busy) { var b = SaveSystem.Load(rules, SavePath); if (b != null) { battle = b; Rebuild(); } else error = "Chưa có file lưu hợp lệ"; } ry += bh + 4;
            if (Button(new Rect(right, ry, bw / 2 - 2, bh), "+")) zoom = Mathf.Min(1.8f, zoom + 0.2f);
            if (Button(new Rect(right + bw / 2 + 2, ry, bw / 2 - 2, bh), "−")) zoom = Mathf.Max(0.8f, zoom - 0.2f); ry += bh + 4;
            if (Button(new Rect(right, ry, bw, bh), "FPS " + Application.targetFrameRate)) { showFps = !showFps; Application.targetFrameRate = showFps ? 60 : 30; }
            if (showFps) GUI.Label(new Rect(area.x + 8, area.y + bh, area.width, bh), fps.ToString("F0") + " FPS · " + (System.GC.GetTotalMemory(false) >> 20) + " MB", label);
            if (!busy && battle.Outcome() < 0 && Button(new Rect(right, area.yMax - bh - 6, bw, bh), "Kết thúc lượt")) EndTurn();

            if (battle.Outcome() >= 0)
            {
                if (Button(new Rect(area.center.x - bw, area.center.y, bw * 2, bh * 1.5f), battle.Outcome() == 0 ? "THẮNG — chơi lại" : "THUA — chơi lại")) NewBattle();
                return;
            }

            float x = area.x + 6, y = area.yMax - bh - 6;
            if (selected != null && !busy)
            {
                GUI.Label(new Rect(x, y - bh, area.width, bh), selected.Name + "  HP " + selected.Hp + "/" + selected.MaxHp + "  Công " + battle.Attack(selected) + "  Thủ " + battle.Defense(selected), label);
                if (destX >= 0 && Button(new Rect(x, y, bw, bh), "Chờ")) Done(battle.DoWait(selected, destX, destY));
                x += bw + 4;
                if (selected != null)
                    foreach (var id in selected.Skills)
                    {
                        if (!battle.SkillReady(selected, id)) continue;
                        if (Button(new Rect(x, y, bw, bh), (skill == id ? "▶ " : "") + Json.Text(rules.Skills[id], "name_vi"))) { skill = id; if (destX < 0) Choose(selected.X, selected.Y); }
                        x += bw + 4;
                    }
                if (selected != null && Button(new Rect(x, y, bw, bh), "Hủy")) Select(null);
            }

            foreach (var u in battle.Units)
            {
                if (!u.Alive) continue;
                var p = cam.WorldToScreenPoint(World(u.X, u.Y, 1.1f));
                GUI.Label(new Rect(p.x - bh / 3, Screen.height - p.y - bh / 3, bh * 2, bh), u.Hp + (u.Acted && u.Team == 0 ? " ✓" : ""), label);
            }

            var ev = Event.current;
            if (busy || battle.Phase != 0 || ev.type != EventType.MouseDown || used.Exists(r => r.Contains(ev.mousePosition))) return;
            var ray = cam.ScreenPointToRay(new Vector3(ev.mousePosition.x, Screen.height - ev.mousePosition.y, 0));
            if (!new Plane(Vector3.up, new Vector3(0, 0.3f, 0)).Raycast(ray, out var d)) return;
            var hit = ray.GetPoint(d);
            int gx = Mathf.RoundToInt(hit.x + 5.5f), gy = Mathf.RoundToInt(4.5f - hit.z);
            if (!Battle.Inside(gx, gy)) return;
            ev.Use();
            Tap(gx, gy);
        }

        void Tap(int x, int y)
        {
            var u = battle.At(x, y);
            if (selected != null && destX >= 0 && skill != null && battle.CanSkill(selected, skill, destX, destY, x, y)) { Done(battle.DoSkill(selected, destX, destY, skill, x, y)); return; }
            if (selected != null && destX >= 0 && u != null && u.Team != 0) { Done(battle.DoAttack(selected, destX, destY, u)); return; }
            if (selected != null && battle.Reachable(selected).ContainsKey(y * Battle.W + x)) { skill = null; Choose(x, y); return; }
            Select(u != null && u.Team == 0 && !u.Acted ? u : null);
        }
    }
}
