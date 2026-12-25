#!/usr/bin/env python3
"""qwen_bench.py - Đo tốc độ Qwen4 local và đề xuất cấu hình (timeout, max_tokens, n_cpu_moe).

Dùng:
  python qwen_bench.py                      đo server đang chạy (hoặc tự bật theo config)
  python qwen_bench.py --sweep 41,35,30,25  thử lần lượt từng giá trị --n-cpu-moe (mỗi lần khởi động lại server), chọn giá trị nhanh nhất chạy được
  python qwen_bench.py --apply              ghi đề xuất vào config.json (qwen.timeouts.generate, qwen.max_tokens, qwen.n_cpu_moe nếu có quét)
Kết quả luôn lưu ở Workspace/state/qwen_bench.json. Mọi con số "ước tính" bên dưới là [ĐỀ XUẤT], hiệu chỉnh lại sau vài lần chạy thật.
"""
import argparse, copy, json, math, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_client as qc
import qwen_runner as qr

# Số token đầu ra điển hình của từng loại việc (chưa tính suy luận) và hệ số suy luận theo mức reasoning. [ĐỀ XUẤT]
TASK_TOKENS = {"trich_moc_hoac_roster_moi_doan": 700, "ho_so_nhan_vat": 1800, "chuong_game": 5500, "ban_do": 1800, "ma_csharp_moi_he_thong": 3500,
               "ban_va_loi": 500, "qa_moi_phan_chuong": 900}
TASK_EFFORT = {"trich_moc_hoac_roster_moi_doan": "s1_lore", "ho_so_nhan_vat": "s1_lore", "chuong_game": "s2_key_scene", "ban_do": "s3_map",
               "ma_csharp_moi_he_thong": "s5_code", "ban_va_loi": "fix", "qa_moi_phan_chuong": "s6_history"}
EFFORT_MULT = {"off": 1.0, "low": 1.3, "high": 2.0, "xhigh": 3.0}
FILLER = "Đinh Bộ Lĩnh lớn lên ở Hoa Lư, tập trận cờ lau cùng trẻ chăn trâu, rồi chiêu mộ hào kiệt dẹp loạn. "


def measure(client, gen_tokens=160, prompt_chars=8000, runs=2, effort="off"):
    """Đo: thời gian tới token đầu (xấp xỉ tốc độ nạp prompt) và tok/s sinh. Trả dict trung bình các lần chạy."""
    prompt = (FILLER * (prompt_chars // len(FILLER) + 1))[:prompt_chars] + "\n\nHãy viết tiếp một đoạn văn dài về hành trình dẹp loạn."
    rows = []
    for _ in range(runs):
        t0, first = time.time(), []
        r = client.generate("", f"[lần {time.time_ns()}] " + prompt, effort=effort, max_tokens=gen_tokens, json_mode=False, on_token=lambda k, t, s: first.append(time.time()) if not first else None)
        ttft = (first[0] - t0) if first else r["seconds"]
        rows.append({"ttft_s": round(ttft, 2), "gen_tok_s": round(r["tok_s"], 2), "tokens": r["tokens"], "seconds": round(r["seconds"], 2)})
    n = len(rows)
    return {"runs": rows, "ttft_s": round(sum(x["ttft_s"] for x in rows) / n, 2), "gen_tok_s": round(sum(x["gen_tok_s"] for x in rows) / n, 2),
            "pp_tok_s_est": round((len(prompt) / 2.3) / max(sum(x["ttft_s"] for x in rows) / n, 1e-6), 1)}


def recommend(tok_s, cfg):
    """Từ tok/s đo được, ước thời gian từng loại việc và đề xuất timeout/max_tokens theo mức reasoning đang cấu hình."""
    eff, q = cfg["pipeline"]["effort"], cfg["qwen"]
    table = {}
    for name, toks in TASK_TOKENS.items():
        e = eff.get(TASK_EFFORT[name], "high")
        total = toks * EFFORT_MULT.get(e, 2.0)
        table[name] = {"effort": e, "token_uoc_tinh": int(total), "giay_uoc_tinh": int(total / max(tok_s, 0.1))}
    worst = max(v["giay_uoc_tinh"] for v in table.values())
    timeout = int(min(3600, max(300, math.ceil(worst * 1.5 / 60) * 60)))
    max_tokens = int(max(2048, min(8192, (int(q["ctx_size"]) - 9000) // 500 * 500)))   # chừa chỗ cho prompt ~9k token trong ngữ cảnh
    notes = []
    if worst * 1.5 > 3600: notes.append("Việc chậm nhất vượt 1 giờ: hạ mức reasoning của chương có choice (xhigh → high) hoặc tăng tok/s (n_cpu_moe).")
    if int(q["ctx_size"]) - 9000 < 4096: notes.append("ctx_size nhỏ so với prompt+đầu ra: cân nhắc tăng ctx_size (tốn RAM cho KV cache) hoặc rút gọn prompt.")
    if q.get("timeouts", {}).get("generate", 600) < worst:
        notes.append(f"timeouts.generate hiện {q['timeouts']['generate']}s < ước tính việc chậm nhất {worst}s → có thể bị cắt giữa chừng.")
    return {"bang_uoc_tinh": table, "timeout_generate_de_xuat": timeout, "max_tokens_de_xuat": max_tokens, "ghi_chu": notes}


def sweep(cfg, candidates, make_runner, make_client, gen_tokens, prompt_chars, runs, log=print):
    """Thử từng n_cpu_moe: khởi động lại server, đo, dừng. Giá trị không khởi động được (thường do hết VRAM) ghi lỗi và bỏ qua."""
    out = []
    for n in candidates:
        c = copy.deepcopy(cfg); c["qwen"]["n_cpu_moe"] = int(n)
        runner = make_runner(c)
        log(f"→ n_cpu_moe={n}: khởi động server…")
        try:
            runner.stop(force=True); runner.start()
            m = measure(make_client(c), gen_tokens, prompt_chars, runs)
            out.append({"n_cpu_moe": n, "ok": True, **m}); log(f"   {m['gen_tok_s']} tok/s, ttft {m['ttft_s']}s")
        except (qr.RunnerError, qc.QwenError) as e:
            out.append({"n_cpu_moe": n, "ok": False, "error": str(e).splitlines()[0][:200]}); log(f"   lỗi: {str(e).splitlines()[0][:120]}")
        finally:
            runner.stop(force=True)
    good = [x for x in out if x["ok"]]
    return out, (max(good, key=lambda x: x["gen_tok_s"])["n_cpu_moe"] if good else None)


def apply_config(path, changes):
    """Chỉ sửa đúng các khóa trong khối qwen của config.json thật; sao lưu .bak; không tạo file mới."""
    path = Path(path)
    if not path.exists(): return {}
    raw = path.read_text(encoding="utf-8"); cfg = json.loads(raw); out = {}
    bak = path.with_name(path.name + ".bak")
    if not bak.exists(): bak.write_text(raw, encoding="utf-8")
    for key, val in changes.items():
        node = cfg.setdefault("qwen", {}); *parents, last = key.split(".")
        for k in parents: node = node.setdefault(k, {})
        out[key] = f"{node.get(last)} → {val}"; node[last] = val
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def tickets(cfg, runner):
    """Hai phiếu nhỏ để đo tỉ lệ JSON đúng cấu trúc."""
    cases = [('Xuất đúng JSON {"lines":[{"speaker":"Đinh Bộ Lĩnh","text":"..."}]} gồm 3 câu thoại tiếng Việt trước trận.', "lines"),
             ('Xuất đúng JSON {"items":[{"id":"...","name_vi":"...","def":1}]} gồm 3 món giáp thời thế kỷ X.', "items")]
    ok = 0
    try:
        runner.start(); client = qc.QwenClient(cfg)
        for prompt, key in cases:
            try:
                obj, _ = client.generate_json("", prompt, effort="off", max_tokens=600); ok += isinstance(obj.get(key), list) and len(obj[key]) == 3
            except (qc.QwenError, AttributeError): pass
    except (qr.RunnerError, qc.QwenError) as e:
        return f"không chạy được: {e}"
    return f"{ok}/{len(cases)} đạt"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=2); ap.add_argument("--gen", type=int, default=160); ap.add_argument("--prompt-chars", type=int, default=8000)
    ap.add_argument("--sweep", default=""); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    cfg = qr.load_config(); runner = qr.QwenRunner(cfg, log=print)
    result = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "n_cpu_moe_hien_tai": cfg["qwen"].get("n_cpu_moe"), "threads": cfg["qwen"].get("threads")}
    best = None
    try:
        if a.sweep:
            cand = [int(x) for x in a.sweep.split(",") if x.strip()]
            rows, best = sweep(cfg, cand, lambda c: qr.QwenRunner(c, log=print), lambda c: qc.QwenClient(c), a.gen, a.prompt_chars, a.runs)
            result["sweep"] = rows
            if best is not None:
                cfg["qwen"]["n_cpu_moe"] = best; runner = qr.QwenRunner(cfg, log=print); runner.start()
                result["measure"] = measure(qc.QwenClient(cfg), a.gen, a.prompt_chars, a.runs); runner.stop(force=True)
        else:
            runner.start(); result["measure"] = measure(qc.QwenClient(cfg), a.gen, a.prompt_chars, a.runs)
    except (qr.RunnerError, qc.QwenError) as e:
        print("LỖI:", e); return 1
    if "measure" not in result:
        print("Không có cấu hình nào chạy được. Xem Workspace/logs/qwen_server.log."); json.dump(result, open(ROOT / "bench_failed.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2); return 1
    rec = recommend(result["measure"]["gen_tok_s"], cfg); result["de_xuat"] = rec
    if best is not None: result["de_xuat"]["n_cpu_moe"] = best
    p = qr.resolve(cfg, "workspace") / "state" / "qwen_bench.json"; p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result["measure"], ensure_ascii=False)); print("Đề xuất:", json.dumps({k: v for k, v in rec.items() if k != "bang_uoc_tinh"}, ensure_ascii=False, indent=1))
    if a.apply:
        changed = apply_config(qr.CONFIG_PATH, {"timeouts.generate": rec["timeout_generate_de_xuat"], "max_tokens": rec["max_tokens_de_xuat"]})
        print("config.json (cũ → mới):", changed or "không có config.json nên không sửa")
    if not a.sweep:
        result["phieu_thu"] = tickets(cfg, runner); p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"); print("Phiếu thử:", result["phieu_thu"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
