#!/usr/bin/env python3
"""tools/progress_report.py - Quản lý báo cáo tiến độ cho người giám sát (mã nguồn mở, giấy phép MIT).

Trạng thái lưu ở docs/PROGRESS/progress_state.json; báo cáo docs/PROGRESS/PROGRESS_REPORT.md được dựng lại sau MỖI lệnh,
nên cập nhật "Việc tiếp theo" sau từng việc chỉ tốn một lệnh ngắn, mất kết nối cũng không mất tiến độ.

Lệnh (thao tác trên phiên hiện tại = phiên cuối):
  session --n 2 --reason "hết token"        mở phiên mới (mang theo bảng tiến độ, câu hỏi chưa đóng, việc tiếp theo)
  done "<mục>" --evidence "<lệnh → kết quả>" --label DA_CHAY|CHUA_KIEM_CHUNG|DE_XUAT
  blocked "<mục>" "<nguyên nhân>"           chưa xong/bị chặn (mục 3)
  delivered --zip TEN.zip --files N         file giao (mục 4)
  manual "<việc chủ dự án làm tay>"         mục 5
  decision "<quyết định/giả định + lý do>"  mục 6
  ask "<câu hỏi>" "<phương án mặc định>"    mục 7
  diff "<sai khác so với Charter/cảnh báo>" mục 8
  risk "<rủi ro mới>"                       mục 9
  tokens --out N --ctx N --calls N --note "…"  mục 10 (ƯỚC TÍNH)
  next "<việc 1>" "<việc 2>" …              mục 11 (thay toàn bộ danh sách)
  task N <chưa làm|đang làm|xong|bị chặn> PCT   mục 12 (N = 1..11)
  warn "<cảnh báo nổi bật>"                 hiện ở đầu báo cáo
"""
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "docs" / "PROGRESS"
STATE, REPORT = DIR / "progress_state.json", DIR / "PROGRESS_REPORT.md"
LABELS = {"DA_CHAY": "[ĐÃ CHẠY]", "CHUA_KIEM_CHUNG": "[CHƯA KIỂM CHỨNG]", "DE_XUAT": "[ĐỀ XUẤT]"}
TASKS = ["Xử lý file trùng, .gitignore, README, requirements, config", "Định nghĩa 13 skill + hành động Skill/Heal", "Vũ khí, MoveClass thủy, bảng lớp quân, vai trò res",
         "Progression, Equipment, Save/Load (đặc tả + kế hoạch test)", "AI địch chấm điểm + mô phỏng kẹt lượt", "Sửa validate.py (+ exit code 2)",
         "Mô phỏng cân bằng chiến đấu", "Tài liệu ComfyUI RX 6700 XT + script kiểm node/model", "Kế hoạch âm thanh (VieNeu-TTS) + checklist vòng đời Android",
         "qwen_bench.py (đo một lần, cập nhật timeouts)", "Lộ trình Charter R2–R6, Bước 9a–12, M0–M8"]


def load():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"warnings": [], "sessions": [new_session(1, "khởi tạo", None)]}


def new_session(n, reason, prev):
    s = {"n": n, "time": time.strftime("%Y-%m-%d %H:%M"), "reason": reason, "done": [], "blocked": [], "delivered": None, "manual": [], "decisions": [], "asks": [],
         "diffs": [], "risks": [], "tokens": {}, "next": [], "tasks": [{"status": "chưa làm", "pct": 0} for _ in TASKS]}
    if prev:
        s["tasks"], s["next"] = json.loads(json.dumps(prev["tasks"])), list(prev["next"])
        s["asks"] = [a for a in prev["asks"]]
    return s


def render(st):
    L = ["# PROGRESS_REPORT — Đại Cồ Việt: Vạn Thắng Vương", "",
         "_File này do `tools/progress_report.py` sinh ra; người giám sát chỉ cần đọc file này, `CHANGES.md` và gói zip. Nhãn: [ĐÃ CHẠY] có bằng chứng · [CHƯA KIỂM CHỨNG] viết xong nhưng chưa chạy với công cụ thật · [ĐỀ XUẤT] chưa đo._", ""]
    if st["warnings"]:
        L += ["## ⚠ CẢNH BÁO NỔI BẬT", ""] + [f"- {w}" for w in st["warnings"]] + [""]
    for s in st["sessions"]:
        L += ["---", "", f"## Phiên {s['n']} — {s['time']}", "", f"### 1. Phiên, thời gian, lý do dừng", f"Phiên {s['n']} · {s['time']} · lý do dừng: **{s['reason']}**", "",
              "### 2. Đã xong (kèm bằng chứng)"]
        L += [f"- {LABELS.get(d['label'], '')} **{d['item']}** — _bằng chứng:_ {d['evidence']}" for d in s["done"]] or ["Không có."]
        L += ["", "### 3. Chưa xong / bị chặn"] + ([f"- **{b[0]}** — {b[1]}" for b in s["blocked"]] or ["Không có."])
        d = s["delivered"]
        L += ["", "### 4. File giao", (f"Zip: `{d['zip']}` · {d['files']} file · danh sách thay đổi: `CHANGES.md` (nằm trong zip)." if d else "Chưa giao zip trong phiên này.")]
        L += ["", "### 5. Việc chủ dự án cần làm bằng tay"] + ([f"- {x}" for x in s["manual"]] or ["Không có."])
        L += ["", "### 6. Quyết định đã tự đưa ra và giả định"] + ([f"- {x}" for x in s["decisions"]] or ["Không có."])
        L += ["", "### 7. HÀNG ĐỢI CẦN HỎI (không hỏi trên chat)"] + ([f"- **Hỏi:** {a[0]} → _mặc định đã chọn:_ {a[1]}" for a in s["asks"]] or ["Không có."])
        L += ["", "### 8. Sai khác so với Charter và cảnh báo của người giám sát"] + ([f"- {x}" for x in s["diffs"]] or ["Không có."])
        L += ["", "### 9. Rủi ro mới"] + ([f"- {x}" for x in s["risks"]] or ["Không có."])
        t = s["tokens"]
        L += ["", "### 10. Token (ƯỚC TÍNH)",
              (f"Đầu ra cộng dồn ≈ **{t.get('out', '?')}** token · ngữ cảnh khi dừng ≈ **{t.get('ctx', '?')}** · lượt gọi công cụ ≈ **{t.get('calls', '?')}**. {t.get('note', '')}" if t else "Chưa ghi."),
              "_Cách tính: tổng ký tự đầu ra (file + lời trả lời), ASCII chia 3,8 và ký tự có dấu nhân 0,9 — tiếng Việt xấp xỉ 2,2 ký tự/token; sai số ±30%. Nền tảng không cung cấp số liệu sử dụng thật cho tôi._"]
        L += ["", "### 11. Việc tiếp theo"] + ([f"{i}. {x}" for i, x in enumerate(s["next"], 1)] or ["Chưa ghi."])
        L += ["", "### 12. Tiến độ tổng", "| # | Việc | Trạng thái | Ước tính |", "|---|---|---|---|"]
        L += [f"| {i} | {TASKS[i - 1]} | {x['status']} | {x['pct']}% |" for i, x in enumerate(s["tasks"], 1)]
        L += [f"| | **Tổng** | | **{round(sum(x['pct'] for x in s['tasks']) / len(TASKS))}%** |", ""]
    return "\n".join(L)


def save(st):
    DIR.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    REPORT.write_text(render(st), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd"); ap.add_argument("args", nargs="*")
    ap.add_argument("--n", type=int); ap.add_argument("--reason", default=""); ap.add_argument("--evidence", default=""); ap.add_argument("--label", default="DA_CHAY")
    ap.add_argument("--zip", default=""); ap.add_argument("--files", type=int, default=0); ap.add_argument("--out"); ap.add_argument("--ctx"); ap.add_argument("--calls"); ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    st = load(); cur = st["sessions"][-1]
    if a.cmd == "session":
        st["sessions"].append(new_session(a.n or cur["n"] + 1, a.reason or "đang làm", cur))
    elif a.cmd == "reason": cur["reason"] = a.args[0]
    elif a.cmd == "done": cur["done"].append({"item": a.args[0], "evidence": a.evidence, "label": a.label})
    elif a.cmd == "blocked": cur["blocked"].append(a.args[:2])
    elif a.cmd == "delivered": cur["delivered"] = {"zip": a.zip, "files": a.files}
    elif a.cmd == "manual": cur["manual"].append(a.args[0])
    elif a.cmd == "decision": cur["decisions"].append(a.args[0])
    elif a.cmd == "ask": cur["asks"].append(a.args[:2])
    elif a.cmd == "diff": cur["diffs"].append(a.args[0])
    elif a.cmd == "risk": cur["risks"].append(a.args[0])
    elif a.cmd == "tokens": cur["tokens"] = {"out": a.out, "ctx": a.ctx, "calls": a.calls, "note": a.note}
    elif a.cmd == "next": cur["next"] = list(a.args)
    elif a.cmd == "task": cur["tasks"][int(a.args[0]) - 1] = {"status": a.args[1], "pct": int(a.args[2])}
    elif a.cmd == "warn": st["warnings"].append(a.args[0])
    elif a.cmd != "render": sys.exit(f"Lệnh lạ: {a.cmd}")
    save(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
