#!/usr/bin/env python3
"""agents/packager_agent.py - Trạm 7: Unity Packager & Android Builder Agent.

Ba việc nối tiếp (chỉ chạy khi s6:gate PASS):
  s7:manifest  sinh Data/chapters_manifest.json (danh sách hồi/chương, trạng thái ready/missing)
  s7:sync      chép JSON + PNG vào <UnityProject>/Assets/StreamingAssets/Data (chỉ file đổi; xoá file thừa do lần đồng bộ trước)
  s7:apk       gọi Unity CLI (batchmode) build APK; đọc log để lấy lỗi biên dịch thành issue 'đường_dẫn:dòng'
Chỉ dùng Unity CLI chính thức. Unity.exe lấy từ config.json (unity.exe). Chưa có Unity thì s7:apk báo FAILED rõ ràng.
Lỗi biên dịch Unity trả về qua parse_unity_log(); engine chuyển cho CodeAgent.fix_from_compile().
"""
import hashlib, json, re, shutil, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import qwen_runner as qr
import qwen_client as qc
from agents.base_agent import BaseAgent, MissingInputError, Task, issue

SYNC_DIRS = ("acts", "skills", "characters", "chapters", "maps", "choices", "endings", "meta", "art")
EXCLUDE = {"meta/map_plan.json", "meta/chapter_plan.json"}     # dữ liệu soạn thảo, không cần trong game
COMPILE_ERR = re.compile(r"^(Assets[^\s(]*)\((\d+),(\d+)\):\s*error\s+(CS\d+):\s*(.+)$", re.M)

BUILD_SCRIPT = '''using System;
using System.Collections.Generic;
using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEngine;

/// <summary>Điểm vào build Android bằng dòng lệnh: -executeMethod BuildScript.BuildAndroid -dcvOutput đường_dẫn.apk.</summary>
public static class BuildScript
{
    /// <summary>Build APK Android từ các scene đang bật trong Build Settings.</summary>
    public static void BuildAndroid()
    {
        string output = GetArg("-dcvOutput") ?? Path.Combine("Builds", "DCV.apk");
        var scenes = new List<string>();
        foreach (var s in EditorBuildSettings.scenes)
        {
            if (s.enabled) scenes.Add(s.path);
        }
        if (scenes.Count == 0)
        {
            Debug.LogError("Không có scene nào được bật trong Build Settings.");
            EditorApplication.Exit(2);
            return;
        }
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(output)));
        EditorUserBuildSettings.buildAppBundle = false;
        var options = new BuildPlayerOptions { scenes = scenes.ToArray(), locationPathName = output, target = BuildTarget.Android, options = BuildOptions.None };
        BuildReport report = BuildPipeline.BuildPlayer(options);
        bool ok = report.summary.result == BuildResult.Succeeded;
        Debug.Log("Build Finished, Result: " + report.summary.result);
        EditorApplication.Exit(ok ? 0 : 1);
    }

    private static string GetArg(string name)
    {
        string[] a = Environment.GetCommandLineArgs();
        for (int i = 0; i < a.Length - 1; i++)
        {
            if (a[i] == name) return a[i + 1];
        }
        return null;
    }
}
'''


def parse_unity_log(text):
    """Trích lỗi biên dịch C# từ log Unity thành issue (loc = đường_dẫn:dòng)."""
    seen, out = set(), []
    for m in COMPILE_ERR.finditer(text):
        path, line, col, code, msg = m.groups()
        key = (path, line, code, msg)
        if key in seen: continue
        seen.add(key)
        out.append(issue(f"{path}:{line}", f"{code}: {msg.strip()}", "Blocker", "Sửa lỗi biên dịch C#"))
    return out


def file_hash(p):
    """SHA-256 rút gọn của file."""
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


class PackagerAgent(BaseAgent):
    """Đóng gói và build; không dùng AI."""

    station = "s7"
    name = "Unity Packager & Android Builder"
    pool = "cpu"

    def plan_tasks(self):
        """manifest → sync → apk, đều đứng sau cổng QA."""
        return [Task("s7:manifest", "s7", "manifest", ["s6:gate"], {}, "cpu", "off"),
                Task("s7:sync", "s7", "sync", ["s7:manifest"], {}, "cpu", "off"),
                Task("s7:apk", "s7", "apk", ["s7:sync"], {}, "cpu", "off")]

    def retries(self, task):
        """Không có vòng sửa bằng AI."""
        return 0

    @property
    def unity_root(self):
        """Thư mục dự án Unity."""
        return qr.resolve(self.ctx.cfg, "unity_project")

    @property
    def dest(self):
        """Thư mục đích Assets/StreamingAssets/Data."""
        return self.unity_root / "Assets" / "StreamingAssets" / "Data"

    @property
    def sync_state(self):
        """File ghi những gì lần đồng bộ trước đã chép."""
        return self.ctx.workspace / "state" / "sync_manifest.json"

    def inputs_for_hash(self, task):
        """Băm theo nội dung Data (đổi dữ liệu → đóng gói lại)."""
        files = {rel: file_hash(p) for rel, p in self.source_files().items() if not (task.kind == "manifest" and rel == "chapters_manifest.json")}
        return [task.kind, files, self.ctx.cfg["unity"]]

    # ------------------------------------------------------------ Nguồn dữ liệu
    def source_files(self):
        """Dict đường_dẫn_tương_đối → file nguồn trong Data (JSON/PNG, trừ file soạn thảo)."""
        d, out = self.ctx.data, {}
        for sub in SYNC_DIRS:
            for p in sorted((d / sub).rglob("*")) if (d / sub).exists() else []:
                rel = p.relative_to(d).as_posix()
                if p.is_file() and p.suffix.lower() in (".json", ".png") and rel not in EXCLUDE:
                    out[rel] = p
        if (d / "chapters_manifest.json").exists(): out["chapters_manifest.json"] = d / "chapters_manifest.json"
        return out

    def build_manifest(self):
        """Dựng nội dung chapters_manifest.json từ acts + chapter_plan + file thực tế."""
        cx = self.ctx
        plan, acts = cx.chapter_plan(), cx.acts()
        out_acts, ready, missing = [], 0, 0
        for aid in sorted(acts):
            a, chs = acts[aid], []
            for cid in a.get("chapters", []):
                c = plan.get(cid, {})
                cf, mf = f"chapters/{cid}.json", f"maps/{c.get('map_id', '')}.json"
                data = cx.read(cf) if (cx.data / cf).exists() else None
                ok = data is not None and (cx.data / mf).exists()
                ready += ok; missing += not ok
                chs.append({"id": cid, "title_vi": c.get("title_vi", ""), "map_id": c.get("map_id"), "file": cf, "map_file": mf,
                            "scene_count": len(data["scenes"]) if data else 0, "has_choice": bool(data and any(s["type"] == "choice" for s in data["scenes"])),
                            "unlock": (data or {}).get("unlock", {"requires_chapters": [], "requires_flags": []}), "status": "ready" if ok else "missing"})
            out_acts.append({"id": aid, "title_vi": a.get("title_vi", ""), "year_range": a.get("year_range", ""), "choice_id": a.get("choice_id"), "chapters": chs})
        return {"schema_version": "1.0", "acts": out_acts, "files": {"characters": "characters/characters.json", "choices": "choices/choice_registry.json",
                "endings": "endings/endings.json", "config": "meta/game_config.json", "anchors": "meta/history_anchors.json", "art": "art/art_manifest.json"},
                "stats": {"ready": ready, "missing": missing}}

    # ------------------------------------------------------------ Sinh / kiểm / ghi
    def generate(self, task, feedback=None):
        """Lập kế hoạch việc cần làm (manifest/sync) hoặc chạy build (apk)."""
        if task.kind == "manifest": return self.build_manifest(), "", 0
        if task.kind == "sync":
            src, old = self.source_files(), {}
            try: old = json.loads(self.sync_state.read_text(encoding="utf-8"))
            except (OSError, ValueError): pass
            copy = [r for r, p in src.items() if old.get(r) != file_hash(p) or not (self.dest / r).exists()]
            return {"copy": copy, "remove": [r for r in old if r not in src], "total": len(src)}, "", 0
        return self.build(task), "", 0

    def check(self, task, o):
        """Manifest: đủ chương/map; sync: nguồn có đủ file cốt lõi; apk: lỗi từ log Unity."""
        partial = bool(self.ctx.cfg["unity"].get("allow_partial"))
        if task.kind == "manifest":
            return [issue(f"{c['id']}", f"Chương {c['id']} thiếu file chương hoặc map", "Minor" if partial else "Blocker", "Chạy trạm 2/3 hoặc bật unity.allow_partial")
                    for a in o["acts"] for c in a["chapters"] if c["status"] != "ready"]
        if task.kind == "sync":
            src = self.source_files()
            return [issue(r, "Thiếu file cốt lõi để đóng gói", "Blocker", "Chạy trạm tương ứng") for r in
                    ("characters/characters.json", "choices/choice_registry.json", "endings/endings.json", "meta/game_config.json", "art/art_manifest.json", "chapters_manifest.json") if r not in src]
        return o["issues"]

    def commit(self, task, o):
        """Ghi manifest / chép file / trả đường dẫn APK."""
        cx = self.ctx
        if task.kind == "manifest":
            return [self.tools.write_json("chapters_manifest.json", o)]
        if task.kind == "apk":
            return [Path(o["apk"])]
        src = self.source_files()
        state = {r: file_hash(p) for r, p in src.items()}
        for r in o["copy"]:
            dst = self.dest / r
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src[r], dst)
        for r in o["remove"]:
            (self.dest / r).unlink(missing_ok=True)
        self.tools.write_json(self.sync_state, state)
        cx.log("info", f"Đồng bộ: chép {len(o['copy'])}, xoá {len(o['remove'])}, tổng {o['total']} file → {self.dest}")
        return [self.dest / r for r in sorted(state)]

    # ------------------------------------------------------------ Build APK
    def ensure_build_script(self):
        """Tạo Assets/Editor/BuildScript.cs nếu dự án chưa có (không ghi đè)."""
        p = self.unity_root / "Assets" / "Editor" / "BuildScript.cs"
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(BUILD_SCRIPT, encoding="utf-8")
        return p

    def build(self, task):
        """Chạy Unity -batchmode; trả {ok, rc, apk, issues, log}. Thiếu cấu hình → MissingInputError."""
        cx, u = self.ctx, self.ctx.cfg["unity"]
        exe = u.get("exe", "")
        if not exe or not Path(exe).exists():
            raise MissingInputError("Chưa cấu hình unity.exe trong config.json (đường dẫn Unity.exe của phiên bản Editor dùng cho dự án).")
        if not (self.unity_root / "ProjectSettings" / "ProjectVersion.txt").exists():
            raise MissingInputError(f"{self.unity_root} chưa phải dự án Unity (thiếu ProjectSettings/ProjectVersion.txt).")
        self.ensure_build_script()
        apk = cx.workspace / "builds" / u.get("apk_name", "DCV.apk")
        log = cx.workspace / "logs" / "unity_build.log"
        apk.parent.mkdir(parents=True, exist_ok=True); log.parent.mkdir(parents=True, exist_ok=True)
        apk.unlink(missing_ok=True)
        cmd = [exe, "-batchmode", "-quit", "-nographics", "-projectPath", str(self.unity_root), "-executeMethod", u["build_method"],
               "-buildTarget", "Android", "-logFile", str(log), "-dcvOutput", str(apk)]
        cx.log("info", "Chạy Unity: " + " ".join(cmd))
        proc, t0 = subprocess.Popen(cmd), time.time()
        while proc.poll() is None:
            if cx.cancel.is_set():
                proc.terminate(); proc.wait(15)
                raise qc.QwenCancelled("Đã huỷ build.")
            if time.time() - t0 > float(u["timeout_sec"]):
                proc.kill()
                raise MissingInputError(f"Build quá {u['timeout_sec']}s, đã dừng.")
            time.sleep(0.5)
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        issues = parse_unity_log(text)
        ok = proc.returncode == 0 and apk.exists()
        if not ok and not issues:
            tail = "\n".join([l for l in text.splitlines() if re.search(r"error|exception|failed", l, re.I)][-6:]) or "(log trống)"
            issues = [issue("unity_build.log", f"Unity thoát mã {proc.returncode}, không có APK. Dòng lỗi cuối:\n{tail}", "Blocker", "Mở Workspace/logs/unity_build.log")]
        return {"ok": ok, "rc": proc.returncode, "apk": str(apk), "issues": issues, "log": str(log)}
