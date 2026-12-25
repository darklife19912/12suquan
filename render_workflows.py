#!/usr/bin/env python3
"""render_workflows.py - Dựng workflow ComfyUI (API Format) cho 5 loại ảnh của Trạm Render.

portrait_head · portrait_fullbody · unit_sprite · map_tile · ui_icon

Mỗi workflow gồm các khối tuỳ chọn: lora · ipadapter (face|style) · controlnet (openpose|lineart) · facedetailer · upscale.
Chỉ khai báo các input QUAN TRỌNG; phần còn lại do comfyui_adapter.normalize_workflow() điền theo /object_info của server bạn
(nên không vỡ khi custom node đổi tên input). Tham số dạng {{KHOÁ}} được điền lúc dựng ảnh.

CLI:  python render_workflows.py            → ghi 5 file *_api.json vào Data/render/workflows/
      python render_workflows.py check URL  → kiểm 5 workflow với ComfyUI đang chạy (in bảng lỗi)
"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import qwen_runner as qr

# Tham số mặc định (người gọi ghi đè). Chuỗi {{KHOÁ}} trong workflow lấy từ đây hoặc từ render_types.json/config.
DEFAULT_PARAMS = {
    "CKPT": "auto:xl", "LORA": "", "LORA_STRENGTH": 0.8, "PROMPT": "", "NEGATIVE": "", "SEED": 20260101, "STEPS": 30, "CFG": 6.0,
    "SAMPLER": "dpmpp_2m", "SCHEDULER": "karras", "DENOISE": 1.0, "WIDTH": 1024, "HEIGHT": 1024, "PREFIX": "dcv/render",
    "IPA_PRESET": "PLUS FACE (portraits)", "IPA_WEIGHT": 0.75, "IPA_TYPE": "linear", "IPA_START": 0.0, "IPA_END": 1.0,
    "CN_MODEL": "auto:openpose", "CN_STRENGTH": 0.7, "CN_START": 0.0, "CN_END": 0.8,
    "FD_DENOISE": 0.35, "FD_DETECTOR": "bbox/face_yolov8m.pt", "UPSCALE_MODEL": "auto:esrgan", "TARGET_W": 1024, "TARGET_H": 1536,
}

# Cấu hình từng workflow: kích thước sinh mặc định, tính năng mặc định, mô tả
SPECS = {
    "portrait_head": {"desc": "Chân dung Chỉ huy bán thân 1024×1024: bám mặt (IP-Adapter) + tư thế (OpenPose) + FaceDetailer",
                      "features": {"lora": True, "ipadapter": "face", "controlnet": "openpose", "facedetailer": True, "upscale": False}, "size": (1024, 1024)},
    "portrait_fullbody": {"desc": "Chân dung toàn thân: sinh 832×1216 rồi phóng lên 1024×1536",
                          "features": {"lora": True, "ipadapter": "face", "controlnet": "openpose", "facedetailer": True, "upscale": True}, "size": (832, 1216)},
    "unit_sprite": {"desc": "Sprite Quân/Dân quân chibi: tư thế (OpenPose) + prompt theo binh chủng + khoá palette (không bám mặt)",
                    "features": {"lora": True, "ipadapter": None, "controlnet": "openpose", "facedetailer": False, "upscale": False}, "size": (1024, 1024)},
    "map_tile": {"desc": "Ô địa hình/vật thể/phông nền: IP-Adapter chỉ lấy phong cách (weight thấp)",
                 "features": {"lora": True, "ipadapter": "style", "controlnet": None, "facedetailer": False, "upscale": False}, "size": (1024, 1024)},
    "ui_icon": {"desc": "Icon/nút giao diện: ControlNet Lineart + IP-Adapter chỉ lấy phong cách",
                "features": {"lora": True, "ipadapter": "style", "controlnet": "lineart", "facedetailer": False, "upscale": False}, "size": (1024, 1024)},
}
STYLE_OVERRIDES = {"IPA_PRESET": "PLUS (high strength)", "IPA_WEIGHT": 0.45, "IPA_TYPE": "style transfer"}
LINEART_OVERRIDES = {"CN_MODEL": "auto:lineart"}


class Graph:
    """Dựng đồ thị node: add() trả id; ref() trả liên kết [id, ngõ ra]."""
    def __init__(self):
        self.nodes, self._i = {}, 0

    def add(self, cls, **inputs):
        self._i += 1
        self.nodes[str(self._i)] = {"class_type": cls, "inputs": inputs}
        return str(self._i)

    @staticmethod
    def ref(nid, slot=0):
        return [nid, slot]


def build(workflow_id, features=None):
    """Dựng workflow. features ghi đè mặc định (ví dụ {'ipadapter': None, 'facedetailer': False}). Trả (graph, meta)."""
    spec = SPECS[workflow_id]
    f = dict(spec["features"]); f.update(features or {})
    g = Graph()
    ck = g.add("CheckpointLoaderSimple", ckpt_name="{{CKPT}}")
    model, clip, vae = g.ref(ck, 0), g.ref(ck, 1), g.ref(ck, 2)
    refs, requires = {}, ["CheckpointLoaderSimple", "CLIPTextEncode", "EmptyLatentImage", "KSampler", "VAEDecode", "SaveImage"]
    if f.get("lora"):
        lo = g.add("LoraLoader", model=model, clip=clip, lora_name="{{LORA}}", strength_model="{{LORA_STRENGTH}}", strength_clip="{{LORA_STRENGTH}}")
        model, clip = g.ref(lo, 0), g.ref(lo, 1); requires.append("LoraLoader")
    if f.get("ipadapter"):
        ldr = g.add("IPAdapterUnifiedLoader", model=model, preset="{{IPA_PRESET}}")
        img = g.add("LoadImage", image="{{REF_STYLE}}" if f["ipadapter"] == "style" else "{{REF_FACE}}")
        ipa = g.add("IPAdapterAdvanced", model=g.ref(ldr, 0), ipadapter=g.ref(ldr, 1), image=g.ref(img, 0), weight="{{IPA_WEIGHT}}", weight_type="{{IPA_TYPE}}",
                    combine_embeds="concat", start_at="{{IPA_START}}", end_at="{{IPA_END}}", embeds_scaling="V only")
        model = g.ref(ipa, 0); requires += ["IPAdapterUnifiedLoader", "IPAdapterAdvanced", "LoadImage"]
        refs["REF_STYLE" if f["ipadapter"] == "style" else "REF_FACE"] = {"required": True, "desc": "ảnh tham chiếu " + ("phong cách" if f["ipadapter"] == "style" else "khuôn mặt")}
    pos = g.add("CLIPTextEncode", text="{{PROMPT}}", clip=clip)
    neg = g.add("CLIPTextEncode", text="{{NEGATIVE}}", clip=clip)
    pos_r, neg_r = g.ref(pos), g.ref(neg)
    if f.get("controlnet"):
        pose = g.add("LoadImage", image="{{POSE}}")
        cn = g.add("ControlNetLoader", control_net_name="{{CN_MODEL}}")
        ap = g.add("ControlNetApplyAdvanced", positive=pos_r, negative=neg_r, control_net=g.ref(cn), image=g.ref(pose), strength="{{CN_STRENGTH}}",
                   start_percent="{{CN_START}}", end_percent="{{CN_END}}", vae=vae)
        pos_r, neg_r = g.ref(ap, 0), g.ref(ap, 1); requires += ["ControlNetLoader", "ControlNetApplyAdvanced", "LoadImage"]
        refs["POSE"] = {"required": True, "desc": "ảnh khung xương tư thế (OpenPose) hoặc ảnh nét (Lineart)"}
    lat = g.add("EmptyLatentImage", width="{{WIDTH}}", height="{{HEIGHT}}", batch_size=1)
    ks = g.add("KSampler", model=model, positive=pos_r, negative=neg_r, latent_image=g.ref(lat), seed="{{SEED}}", steps="{{STEPS}}", cfg="{{CFG}}",
               sampler_name="{{SAMPLER}}", scheduler="{{SCHEDULER}}", denoise="{{DENOISE}}")
    image = g.ref(g.add("VAEDecode", samples=g.ref(ks), vae=vae))
    if f.get("facedetailer"):
        det = g.add("UltralyticsDetectorProvider", model_name="{{FD_DETECTOR}}")
        fd = g.add("FaceDetailer", image=image, model=model, clip=clip, vae=vae, positive=pos_r, negative=neg_r, seed="{{SEED}}", steps="{{STEPS}}", cfg="{{CFG}}",
                   sampler_name="{{SAMPLER}}", scheduler="{{SCHEDULER}}", denoise="{{FD_DENOISE}}", bbox_detector=g.ref(det, 0))
        image = g.ref(fd, 0); requires += ["FaceDetailer", "UltralyticsDetectorProvider"]
    if f.get("upscale"):
        um = g.add("UpscaleModelLoader", model_name="{{UPSCALE_MODEL}}")
        up = g.add("ImageUpscaleWithModel", upscale_model=g.ref(um), image=image)
        sc = g.add("ImageScale", image=g.ref(up), upscale_method="lanczos", width="{{TARGET_W}}", height="{{TARGET_H}}", crop="disabled")
        image = g.ref(sc); requires += ["UpscaleModelLoader", "ImageUpscaleWithModel", "ImageScale"]
    g.add("SaveImage", images=image, filename_prefix="{{PREFIX}}")
    meta = {"schema": "dcv_workflow/1", "id": workflow_id, "description": spec["desc"], "features": f, "requires": sorted(set(requires)), "refs": refs,
            "params": default_params(workflow_id, f)}
    return g.nodes, meta


def default_params(workflow_id, features=None):
    """Tham số mặc định của một workflow (kích thước, kiểu IP-Adapter, mô hình ControlNet…)."""
    p, spec = dict(DEFAULT_PARAMS), SPECS[workflow_id]
    f = features or spec["features"]
    p["WIDTH"], p["HEIGHT"] = spec["size"]
    if f.get("ipadapter") == "style": p.update(STYLE_OVERRIDES)
    if f.get("controlnet") == "lineart": p.update(LINEART_OVERRIDES)
    return p


def to_file(workflow_id, features=None):
    """Đối tượng JSON để ghi file: {meta..., 'workflow': graph}. ComfyUI chỉ nhận phần 'workflow'."""
    wf, meta = build(workflow_id, features)
    return {**meta, "workflow": wf}


def load(path):
    """Đọc file workflow (định dạng dcv_workflow/1 hoặc API Format thuần). Trả (workflow, meta|None)."""
    j = json.loads(Path(path).read_text(encoding="utf-8"))
    return (j["workflow"], {k: v for k, v in j.items() if k != "workflow"}) if j.get("schema") == "dcv_workflow/1" else (j, None)


def for_runtime(workflow_id, caps, cfg, custom_dir=None):
    """Chọn workflow theo khả năng thực của server. Trả (workflow, params, warnings, degraded).
    degraded liệt kê tính năng BỊ MẤT (ví dụ 'ipadapter') — RenderAgent phải coi là cảnh báo, không im lặng chấp nhận.
    Nếu có file người dùng tự xuất ở custom_dir/<id>_api.json thì ưu tiên dùng (ManualOverride)."""
    custom = Path(custom_dir or "") / f"{workflow_id}_api.json" if custom_dir else None
    if custom and custom.exists():
        wf, meta = load(custom)
        return wf, default_params(workflow_id), [f"Dùng workflow tự xuất: {custom.name}"], []
    spec, rc = SPECS[workflow_id], cfg.get("render", {})
    f, warns, degraded = dict(spec["features"]), [], []
    ipa = f.get("ipadapter")
    if ipa and not caps.get("ipadapter_plus"):
        f["ipadapter"] = None; degraded.append("ipadapter"); warns.append("Thiếu node IPAdapter (ComfyUI_IPAdapter_plus): mất bám mặt/phong cách")
    if f.get("controlnet") and not caps.get("controlnet"):
        f["controlnet"] = None; degraded.append("controlnet"); warns.append("Thiếu ControlNet: mất khống chế tư thế")
    if f.get("lora") and not caps.get("lora"):
        f["lora"] = False
    if f.get("facedetailer") and (not caps.get("facedetailer") or not rc.get("use_facedetailer", True)):
        if rc.get("use_facedetailer", True): degraded.append("facedetailer"); warns.append("Thiếu Impact-Pack (FaceDetailer): bỏ bước chỉnh mặt")
        f["facedetailer"] = False
    if f.get("upscale") and (not caps.get("upscale") or not rc.get("use_upscale", True)):
        if rc.get("use_upscale", True): degraded.append("upscale"); warns.append("Thiếu node phóng ảnh: bỏ bước phóng, ảnh sẽ nhỏ hơn kích thước giao")
        f["upscale"] = False
    wf, meta = build(workflow_id, f)
    return wf, meta["params"], warns, degraded


def write_all(out_dir=None):
    """Ghi 5 file *_api.json (đủ tính năng) để bạn xem/chỉnh và để kiểm tra với ComfyUI."""
    d = Path(out_dir) if out_dir else ROOT / "Data" / "render" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    for wid in SPECS:
        (d / f"{wid}_api.json").write_text(json.dumps(to_file(wid), ensure_ascii=False, indent=2), encoding="utf-8")
    return sorted(p.name for p in d.glob("*_api.json"))


def check_against_server(url):
    """Kiểm cả 5 workflow với ComfyUI đang chạy; in bảng lỗi. Trả số Blocker."""
    from comfyui_adapter import ComfyClient, fill, normalize_workflow
    cfg = qr.load_config(); cfg["tools"]["comfyui"]["endpoint"] = url
    cl = ComfyClient(cfg)
    if not cl.healthy():
        print(f"Không kết nối được ComfyUI tại {url}. Hãy bật ComfyUI rồi chạy lại."); return -1
    oi, total = cl.object_info(), 0
    print("Khả năng:", json.dumps(cl.capabilities(), ensure_ascii=False))
    for wid in SPECS:
        wf, meta = build(wid)
        params = dict(meta["params"], **{k: "x.png" for k in meta["refs"]})
        filled, _ = fill(wf, params)
        _, iss = normalize_workflow(filled, oi)
        b = [i for i in iss if i["sev"] == "Blocker"]; total += len(b)
        print(f"\n[{wid}] {'ĐẠT' if not b else str(len(b)) + ' Blocker'} · {len(iss) - len(b)} ghi chú")
        for i in iss: print(f"  - [{i['sev']}] {i['loc']}: {i['err']}" + (f"  → {i['fix']}" if i.get("fix") else ""))
    return total


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "check":
        sys.exit(1 if check_against_server(sys.argv[2]) else 0)
    print("Đã ghi:", ", ".join(write_all()))
