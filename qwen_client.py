#!/usr/bin/env python3
"""qwen_client.py v2 - Client gọi Qwen4 qua API tương thích OpenAI (/chat/completions). Chỉ dùng thư viện chuẩn.

Hai giao diện dùng chung một lõi:
1) QwenClient (nhà máy): stream SSE, huỷ giữa chừng, đo tok/s, tách JSON an toàn.
2) load_cfg / save_cfg / chat / ping (GUI cũ dcv_studio.py): cấu hình PHẲNG, giữ nguyên chữ ký.

Cấu hình thật nằm ở config.json (dạng lồng, khối "qwen"); xem qwen_runner.load_config.
"""
import json, os, re, socket, threading, time, urllib.error, urllib.request
from pathlib import Path

import qwen_runner as qr

CONFIG_PATH = qr.CONFIG_PATH

# Cấu hình phẳng mặc định cho GUI cũ.
DEFAULTS = {
    "mode": "manual", "endpoint": "http://127.0.0.1:8080/v1", "model": "qwen4-35b-a3b", "api_key": "",
    "temperature": 0.3, "max_tokens": 8192, "timeout": 1200,
    "send_reasoning": True, "reasoning_param": "reasoning_effort", "json_mode": True,
}

# Mức reasoning của giao diện -> giá trị server (runtime của bạn nhận none/low/high/xhigh).
EFFORT_MAP = {"off": "none", "none": "none", "low": "low", "high": "high", "xhigh": "xhigh"}


class QwenError(Exception):
    """Lỗi gọi Qwen4 (thông báo tiếng Việt)."""


class QwenCancelled(QwenError):
    """Yêu cầu bị người dùng huỷ."""


# ---------------------------------------------------------------- Cấu hình phẳng <-> lồng
def flat_from_nested(cfg):
    """Rút cấu hình phẳng từ cấu hình lồng (khối qwen)."""
    q = cfg["qwen"]
    return {"mode": q.get("mode", "api"), "endpoint": qr.endpoint(cfg), "model": q["model"], "api_key": q.get("api_key", ""),
            "temperature": q["temperature"], "max_tokens": q["max_tokens"], "timeout": q["timeouts"]["generate"],
            "send_reasoning": q["send_reasoning"], "reasoning_param": q["reasoning_param"], "json_mode": q["json_mode"],
            "effort_map": q.get("effort_map") or EFFORT_MAP}


def load_cfg(path=None):
    """Đọc cấu hình phẳng (cho GUI cũ) từ config.json."""
    try:
        return flat_from_nested(qr.load_config(path))
    except qr.RunnerError as e:
        raise QwenError(str(e))


def save_cfg(flat, path=None):
    """Ghi cấu hình phẳng ngược vào khối qwen của config.json (giữ nguyên các khối khác)."""
    p = Path(path) if path else qr.CONFIG_PATH
    try:
        nested = qr.load_config(p)
    except qr.RunnerError as e:
        raise QwenError(str(e))
    q = nested["qwen"]
    q.update(mode=flat["mode"], endpoint=flat["endpoint"], model=flat["model"], api_key=flat["api_key"],
             temperature=flat["temperature"], max_tokens=flat["max_tokens"], send_reasoning=flat["send_reasoning"],
             reasoning_param=flat["reasoning_param"], json_mode=flat["json_mode"])
    q["timeouts"]["generate"] = int(flat["timeout"])
    qr.save_config(nested, p)


def chat_url(endpoint):
    """Chuẩn hoá endpoint thành URL /chat/completions."""
    u = endpoint.strip().rstrip("/")
    return u if u.endswith("/chat/completions") else u + "/chat/completions"


# ---------------------------------------------------------------- Lõi HTTP
def _body(flat, system, user, effort, max_tokens, json_mode, stream):
    body = {"model": flat["model"], "temperature": float(flat["temperature"]),
            "max_tokens": int(max_tokens or flat["max_tokens"]), "stream": bool(stream),
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]}
    if flat.get("send_reasoning") and effort and flat.get("reasoning_param"):
        body[flat["reasoning_param"]] = (flat.get("effort_map") or EFFORT_MAP).get(effort, effort)
    if flat["json_mode"] if json_mode is None else json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


def _open(flat, body):
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("DCV_QWEN_KEY") or flat.get("api_key")
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(chat_url(flat["endpoint"]), json.dumps(body).encode("utf-8"), headers, method="POST")
    try:
        return urllib.request.urlopen(req, timeout=float(flat["timeout"]))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        hint = " (server đang nạp model, thử lại sau)" if e.code == 503 else ""
        raise QwenError(f"HTTP {e.code}{hint}: {detail}")
    except urllib.error.URLError as e:
        raise QwenError(f"Không kết nối được {flat['endpoint']}: {e.reason}")
    except (socket.timeout, TimeoutError):
        raise QwenError("Hết thời gian chờ kết nối tới server Qwen.")


def _abort(resp):
    """Ngắt cứng kết nối đang đọc (gọi từ luồng khác) để đánh thức lần đọc bị chặn."""
    # Chỉ shutdown socket (không close): luồng đang đọc sẽ nhận EOF/lỗi và tự dọn dẹp.
    try:
        resp.fp.raw._sock.shutdown(socket.SHUT_RDWR)
    except Exception:  # noqa
        pass


def strip_think(text):
    """Bỏ khối <think>…</think> nếu model chèn suy luận vào nội dung."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def extract_json(text):
    """Tách đối tượng/mảng JSON đầu tiên trong văn bản (bỏ rào ```json và lời dẫn). Ném QwenError nếu hỏng."""
    t = strip_think(text)
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t.strip())
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise QwenError("Không thấy JSON trong phản hồi.")
    i = min(starts)
    depth, in_str, esc = 0, False, False
    for j in range(i, len(t)):
        c = t[j]
        if in_str:
            if esc: esc = False
            elif c == "\\": esc = True
            elif c == '"': in_str = False
            continue
        if c == '"': in_str = True
        elif c in "{[": depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[i:j + 1])
                except json.JSONDecodeError as e:
                    raise QwenError(f"JSON sai cú pháp tại vị trí {e.pos}: {e.msg}")
    raise QwenError("JSON bị cắt dở (có thể hết max_tokens).")


# ---------------------------------------------------------------- Client nhà máy
class QwenClient:
    """Client dùng trong dây chuyền: luôn gọi từ luồng nền, huỷ được bằng threading.Event."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.flat = flat_from_nested(cfg)
        self.last_tok_s = 0.0

    def generate(self, system, user, effort="high", max_tokens=None, json_mode=None, cancel=None, on_token=None):
        """Sinh nội dung bằng stream SSE. Trả dict {text, tokens, seconds, tok_s, finish, reasoning_chars}.
        on_token(kind, text, tok_s): kind = 'content' | 'reasoning'; cancel: threading.Event."""
        if cancel is not None and cancel.is_set():
            raise QwenCancelled("Đã huỷ trước khi gửi.")
        resp = _open(self.flat, _body(self.flat, system, user, effort, max_tokens, json_mode, True))
        done = threading.Event()
        cancelled = {"v": False}

        def watch():
            while not done.is_set():
                if cancel is not None and cancel.wait(0.25):
                    cancelled["v"] = True
                    _abort(resp)
                    return
                if cancel is None:
                    done.wait(0.25)

        threading.Thread(target=watch, daemon=True).start()
        parts, n_chunks, reasoning, finish, server_tps = [], 0, 0, None, None
        t0 = time.time()
        deadline = t0 + float(self.flat["timeout"])
        try:
            while True:
                line = resp.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    ev = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if "error" in ev:
                    raise QwenError("Server báo lỗi: " + json.dumps(ev["error"], ensure_ascii=False)[:400])
                tm = ev.get("timings")
                if tm and tm.get("predicted_per_second"):
                    server_tps = float(tm["predicted_per_second"])
                for ch in ev.get("choices", []):
                    d = ch.get("delta", {})
                    rs, ct = d.get("reasoning_content"), d.get("content")
                    if rs:
                        reasoning += len(rs); n_chunks += 1
                    if ct:
                        parts.append(ct); n_chunks += 1
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
                    if on_token and (rs or ct):
                        el = max(time.time() - t0, 1e-6)
                        on_token("reasoning" if rs and not ct else "content", rs or ct, server_tps or n_chunks / el)
                if time.time() > deadline:
                    raise QwenError(f"Quá {int(self.flat['timeout'])}s mà chưa sinh xong.")
        except (OSError, ValueError, AttributeError) as e:  # đọc bị ngắt hoặc hết thời gian
            if cancelled["v"]:
                raise QwenCancelled("Đã huỷ khi đang sinh.")
            raise QwenError(f"Mất kết nối khi đang nhận dữ liệu: {e}")
        finally:
            done.set()
            try:
                resp.close()
            except Exception:  # noqa
                pass
        if cancelled["v"]:
            raise QwenCancelled("Đã huỷ khi đang sinh.")
        secs = max(time.time() - t0, 1e-6)
        tps = server_tps or n_chunks / secs
        self.last_tok_s = tps
        text = "".join(parts)
        if not text.strip():
            why = "hết max_tokens trong lúc suy luận — tăng max_tokens hoặc hạ mức reasoning" if finish == "length" else "phản hồi rỗng"
            raise QwenError(f"Qwen không trả nội dung ({why}).")
        return {"text": text, "tokens": n_chunks, "seconds": secs, "tok_s": tps, "finish": finish, "reasoning_chars": reasoning}

    def generate_json(self, system, user, effort="high", cancel=None, on_token=None, max_tokens=None):
        """Sinh và tách JSON. Trả (đối_tượng, kết_quả_thô). Ném QwenError nếu JSON hỏng hoặc Qwen báo MISSING_INPUT."""
        res = self.generate(system, user, effort, max_tokens, True, cancel, on_token)
        try:
            obj = extract_json(res["text"])
        except QwenError:
            if res["finish"] == "length":
                raise QwenError("JSON bị cắt vì hết max_tokens; tăng qwen.max_tokens.")
            raise
        if isinstance(obj, dict) and obj.get("error") == "MISSING_INPUT":
            raise QwenError("Qwen báo thiếu dữ liệu đầu vào: " + ", ".join(map(str, obj.get("missing", []))))
        return obj, res

    def ping(self):
        """Kiểm tra nhanh: gửi yêu cầu tối thiểu, trả chuỗi mô tả."""
        r = self.generate("", "Trả lời đúng một từ: OK", effort="off", max_tokens=16, json_mode=False)
        return f"Kết nối OK · {r['tok_s']:.1f} tok/s · trả lời: {r['text'].strip()[:40]!r}"


# ---------------------------------------------------------------- API cũ (GUI dcv_studio.py)
def chat(cfg, system, user, effort="high", max_tokens=None, json_mode=None):
    """Gửi 1 lượt chat không stream (cấu hình phẳng); trả nội dung văn bản."""
    flat = dict(cfg)
    flat.setdefault("effort_map", EFFORT_MAP)
    resp = _open(flat, _body(flat, system, user, effort, max_tokens, json_mode, False))
    try:
        data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:  # noqa
        raise QwenError(f"Phản hồi không đọc được: {e}")
    finally:
        resp.close()
    try:
        return data["choices"][0]["message"]["content"] or ""
    except Exception:
        raise QwenError("Phản hồi không đúng định dạng OpenAI: " + json.dumps(data, ensure_ascii=False)[:400])


def ping(cfg):
    """Kiểm tra kết nối (cấu hình phẳng); trả chuỗi mô tả."""
    out = chat(cfg, "", "Trả lời đúng một từ: OK", effort="off", max_tokens=16, json_mode=False)
    return f"Kết nối OK. Model trả lời: {out.strip()[:60]!r}"
