# ARCHITECTURE_CHARTER — DCV Game Factory & Render Engine

**Dự án:** Đại Cồ Việt — Vạn Thắng Vương (Tactical RPG mobile, Unity 2022.3 LTS, Android, phát hành miễn phí)
**Thiết bị mục tiêu:** Samsung Galaxy S20 Ultra (Snapdragon 865, Adreno 650, Vulkan 1.1)
**Máy dựng:** Windows 10/11 · RX 6700 XT 12GB · RAM 32GB · Qwen4-35B-A3B local
**Phiên bản:** 1.0 — người dùng có thể bổ sung/chỉnh sửa file này bất cứ lúc nào; Claude sẽ tiếp tục thực hiện ngay sau khi xuất file mà không chờ duyệt.

> Quy ước nhãn: **[ĐÃ CHẠY]** = đã chạy thử trong môi trường của Claude (Qwen giả/Unity giả/ComfyUI giả) · **[CHƯA KIỂM CHỨNG]** = viết xong nhưng chưa chạy với công cụ thật · **[ĐỀ XUẤT]** = số liệu/quyết định do Claude đề xuất, chưa đo.

---

## 1. Hiện trạng và những gì sẽ làm

### 1.1 Đã có (Bước 0–8)

| Thành phần | Trạng thái | Ghi chú |
|---|---|---|
| `validate.py` | [ĐÃ CHẠY] | Ngưỡng Good 24/20/16/6; vét cạn 24 Good · 38 Neutral · 19 Bad |
| `Data/` (acts, characters 11 người, choices, endings, meta) | [ĐÃ CHẠY] | Chỉ số nhân vật là [HƯ CẤU]; mốc lịch sử cần đối chiếu sử liệu |
| `Prompts/` (12 file) | [ĐÃ CHẠY] | 7 gốc + `prompt0a/0b/0c`, `prompt6`, `prompt6b` |
| `qwen_runner.py`, `qwen_client.py` | [ĐÃ CHẠY] với server giả | Chưa thử `llama-server.exe` thật |
| `agents/` (lore, narrative, map, art, code, qa, packager) | [ĐÃ CHẠY] với Qwen giả | Trạm 4 hiện là ảnh giữ chỗ Pillow |
| `pipeline_engine.py` | [ĐÃ CHẠY] 25 task, 2 chương | Song song 2 hồ, checkpoint, resume, NEEDS_CLAUDE, vá lỗi biên dịch |
| `studio_v2/` (theme, main_window) | [ĐÃ CHẠY] dưới màn hình ảo | 6 tab, 5 Slot, phím tắt, toast |
| `Data/render/` (R1) | [ĐÃ CHẠY] | `render_types.json` (16 loại), `asset_spec_templates.json`, `style_bible.json` khởi điểm |
| `comfyui_adapter.py` (R2) | xem mục 11 | |

### 1.2 Sẽ làm và thứ tự thi công (đã điều chỉnh)

`R0 → R6` (Render Engine) → `Bước 9a–12` (Registry, GUI, bridge, test) → `M0 → M1 → M2 → M3 → M4` → `M5a` → `M6a → M6b` → `M7` → `M5b → M5c → M8`.

Lý do đổi thứ tự (xem D14): các agent mở rộng M5b/M5c cần registry (M6a), engine biết đọc registry (M6b) và giao diện hỏi–đáp (M7) mới chạy và kiểm thử được; làm trước sẽ tạo ra mã không có chỗ cắm.

---

## 2. Cấu trúc hoạt động

```mermaid
flowchart TD
    IN["Kịch bản.txt + config.json"] --> HP["HardwareProbeAgent<br/>RAM · VRAM · tok/s"]
    HP --> S1["s1 Lore & Nhân vật"]
    S1 --> S3["s3 Bản đồ"]
    S1 --> S2["s2 Cốt truyện & Thoại"]
    S3 --> S2
    S1 --> R["s4r Render Engine<br/>(RenderAgent — 16 render_type)"]
    R -->|thiếu ảnh mẫu| QT["QuestionTicket<br/>Asset Spec Request"]
    QT -->|người dùng trả lời| R
    R --> AP["Cổng duyệt của người<br/>(ChoiceTicket)"]
    AP --> ART["Data/art + art_masters"]
    S1 --> S5["s5 Mã Unity C#"]
    S2 --> S6["s6 QA Gatekeeper<br/>validate · 5a · 5b · render QA"]
    S3 --> S6
    ART --> S6
    S5 --> S6
    S6 -->|Blocker × 3 vòng| CB["Gói Claude"]
    CB -->|bản vá| S6
    S6 --> S7["s7 Đóng gói → Unity → APK"]
    MEM["MemoryAgent<br/>bài học + hitl_log"] -.-> S6
    HITL["PromptInjection · ManualOverride<br/>ChoiceTicket"] -.-> S1 & S2 & S3 & R
    TL["TeamLead · Plan<br/>(không tự duyệt khi hết hạn)"] -.-> HP
    S7 --> APK["APK Android"]
    DEV["Máy dựng (ComfyUI, Qwen4)"] -. "chỉ chạy ở máy dev,<br/>KHÔNG có trong APK" .-> R
```

**Nguyên tắc cốt lõi:** mọi việc sinh nội dung (Qwen4, ComfyUI, train LoRA) chạy **ngoại tuyến trên máy dựng**; APK chỉ chứa dữ liệu và ảnh đã sinh sẵn, đã qua QA và qua mắt người.

---

## 3. Quyết định hướng render (A / B / C)

| Tiêu chí | **A. 2D hand-painted** (ComfyUI → PNG, Unity chỉ load Sprite) | **B. 3D voxel procedural** | **C. 3D stylized từ ảnh** (TRELLIS/Tripo + Blender) |
|---|---|---|---|
| Khớp phong cách Fire Emblem Engage / Langrisser | Cao (chân dung, UI) | Thấp (khác hẳn hướng nghệ thuật anime fantasy) | Cao |
| Hiệu năng S20 Ultra | Rất nhẹ | Nhẹ | Trung bình (phải kiểm LOD, micro-triangle) |
| Nhất quán nhân vật | Tốt với ảnh mẫu + IP-Adapter, vẫn cần duyệt tay | Tuyệt đối theo seed | Trung bình, phải dọn topology từng nhân vật |
| Khối lượng công việc thủ công | Vừa | Thấp | Cao (rig, anim, UV) |
| Rủi ro công cụ (chưa cài, chưa kiểm chứng) | ComfyUI trên AMD Windows | Không có | TRELLIS/Tripo/Blender/Rigify |
| **Quyết định** | **MẶC ĐỊNH** | Không dùng, chỉ giữ làm phương án khẩn cấp cho Quân/Dân quân nếu A không đạt | **Thử nghiệm P1** cho tối đa 1–3 Chỉ huy sau khi A ổn |

**Mặc định áp dụng:** A cho chân dung, UI, địa hình, ảnh biểu cảm hội thoại; sprite chibi của Quân/Dân quân sinh bằng ComfyUI + ControlNet pose (cùng quy trình A). **Fallback:** ảnh giữ chỗ Pillow (đã có, `s4:art`) — chỉ dùng khi người dùng chủ động chấp nhận cho từng mục. **Lý do:** nhẹ nhất cho S20 Ultra, ít phụ thuộc công cụ nhất, và giữ nguyên "gu" Fire Emblem.

---

## 4. Ngân sách kỹ thuật (S20 Ultra)

### 4.1 Hình ảnh 2D

| Loại | Sinh (gen) | Bản gốc (master, lưu ngoài APK) | Giao (deliver) | Nén Unity |
|---|---|---|---|---|
| Chân dung Chỉ huy (bán thân) | 1024×1024 | 1024×1024 | @3x 1024 · **@2x 512** · @1x 256 | ASTC 4×4 |
| Chân dung toàn thân | 832×1216 → phóng | 1024×1536 | 1024×1536 · **512×768** · 256×384 | ASTC 6×6 |
| Sprite Quân/Dân quân | 1024×1024 | 512×512 | 512 · **256** · 128 | ASTC 4×4 |
| Ô địa hình | 1024×1024 | 512×512 | **512** · 256 | ASTC 6×6 |
| Icon | 1024×1024 | 512×512 | 192 · **128** · 64 | ASTC 4×4 |

**Chỉ đưa vào APK bản @2x** (`render.ship_scales`); bản master nằm ở `Data/art_masters/` (không đồng bộ vào Unity) để xuất lại khi cần.

Bộ nhớ texture [ĐỀ XUẤT, tính từ định dạng nén]: ASTC 4×4 = 8 bit/pixel (1024² ≈ 1 MB); ASTC 6×6 ≈ 3,56 bit/pixel (2048² ≈ 1,8 MB); RGBA không nén 1024² = 4 MB. Trần tổng texture một màn chơi: **≤ 200 MB** [ĐỀ XUẤT]; atlas một màn ≤ 2048×2048; mỗi asset ≤ 2 MB PNG hoặc ≤ 512 KB sau import.

### 4.2 3D (nếu làm — hướng C thử nghiệm)

| Hạng mục | Ngân sách | Ghi chú |
|---|---|---|
| Chỉ huy / Quân / Dân quân | ≤ 15k / 8k / 3k tam giác | LOD0/1/2 bắt buộc |
| Tổng đỉnh hiển thị | ≤ 200k | Mesh ≤ 65.535 đỉnh (chỉ số 16-bit) |
| Draw call | ≤ 150 | SRP Batcher + GPU Instancing |
| Tam giác nhỏ | Không < 2 pixel ở khoảng cách gameplay | Kiểm bằng Frame Debugger/GPU profiler |
| FPS | ≥ 30 ổn định với 8–10 đơn vị | **Phải đo trên máy thật** |

### 4.3 Thiết lập URP trên Unity 2022.3 LTS [ĐỀ XUẤT]

Tắt Depth Texture, Opaque Texture, HDR; giảm độ phân giải shadow; MSAA tắt hoặc 2×; outline cel-shading ở pass độ phân giải thấp. **Không dùng GPU Resident Drawer** (chỉ có từ Unity 6) — xem D9.

---

## 5. Thành quả dự kiến (game cuối)

15 chương / 5 hồi theo mốc lịch sử khoá 944 – 965–967 – 968; gameplay hai tầng đơn vị (Chỉ huy + Quân + Dân quân) với 4 slot trang bị và unique của tướng lịch sử; kết thúc Good/Neutral/Bad theo ma trận lựa chọn đã vét cạn; nghệ thuật 2D hand-painted nhất quán theo `style_bible.json`; âm thanh (giọng + SFX + BGM có credit đầy đủ); dây chuyền tự động có hỏi–đáp với người (QuestionTicket/ChoiceTicket), TeamLead và Plan; build APK Android.

---

## 6. Bảng phân công Agent

| Nhóm | Agent | Việc chính | Trạng thái |
|---|---|---|---|
| Nội dung | Lore, Narrative, Map | Anchors, nhân vật, chương, thoại, bản đồ 12×10 | [ĐÃ CHẠY] (Qwen giả) |
| Mã | Code (+ fix_from_compile) | C# Unity theo hệ thống | [ĐÃ CHẠY] (kiểm tĩnh) |
| Kiểm | QA Gatekeeper | validate + 5a/5b + gate | [ĐÃ CHẠY] |
| Đóng gói | Packager | manifest, sync, APK | [ĐÃ CHẠY] (Unity giả) |
| Mỹ thuật | **RenderAgent** (hợp nhất ArtDirector; 16 render_type), Trainer | Ảnh AI, QA ảnh, LoRA | R4 |
| Hạ tầng | HardwareProbe, Memory, TeamLead, Plan | RAM/VRAM/tok/s, bài học, báo cáo, kế hoạch | M1, M2, M5a |
| Gameplay | Stats, BalanceDesign, MetaProgression, ClassTree, Progression, Skill, LoreAnalyzer, SkillSynthesizer, CombatSimulator | Cân bằng, kỹ năng, mô phỏng | M5a |
| Mở rộng | Support, Base, Militia, CombatArt, ClassVisual, Monster, Quest, Deployment, CombatFormula, FogOfWar, Capture, Escape, Arena, Forge, Descendant, PairUp, Save, UI, Terrain | Từng hệ thống gameplay mở rộng | M5b (sau M6/M7) |
| 3D/Âm thanh | Model3D, Animator, Cutscene, HiddenEvent, CinematicDirector, Audio | Tuỳ chọn / thử nghiệm | M5c, M8 |

---

## 7. Rủi ro và phương án dự phòng

| Rủi ro | Mức | Dự phòng |
|---|---|---|
| ComfyUI trên RX 6700 XT (Windows) không chạy ổn | Cao | Thử ZLUDA hoặc DirectML; adapter đọc lệnh từ `config.json`; ảnh giữ chỗ khi người dùng chấp nhận (docs/SETUP_TOOLS.md) |
| Ảnh AI không đủ "AAA" dù qua QA tự động | Cao | Cổng duyệt của người bắt buộc cho Chỉ huy; ảnh tự vẽ qua ManualOverride luôn thắng |
| Nhất quán khuôn mặt (InsightFace khó nhận mặt anime) | Trung bình | IP-Adapter `plus_face` làm mặc định; điểm face chỉ tính khi nhận được mặt, ngưỡng hiệu chỉnh từ chính ảnh mẫu |
| Qwen sinh mã C# không biên dịch | Cao | Kiểm tĩnh + vòng sửa theo log Unity + Gói Claude |
| S20 Ultra tụt FPS với nhiều đơn vị | Trung bình | Hướng A (2D) trước; mọi quyết định 3D chờ số đo thật |
| Quy mô gameplay mở rộng (~50 agent) quá lớn | Cao | Làm theo lát cắt dọc: Hồi 1–2 chơi được trước; mỗi hệ thống mở rộng cần schema + mô phỏng đạt mới vào APK |
| Sai lệch lịch sử | Trung bình | Anchors khoá, nhãn historicity, QA 5a; trait/skill suy ra từ lore phải có nguồn |

---

## 8. Việc người dùng cần bổ sung / xác nhận

1. **Hướng render:** mặc định đã áp dụng là **A**; nếu muốn khác, sửa mục 3 (và `art.backend`).
2. **Ảnh mẫu** theo Asset Spec (`Data/render/asset_spec_templates.json`) — làm **Hồi 1 trước**: Đinh Bộ Lĩnh, Nguyễn Bặc, Đinh Điền, Đinh Liễn (mỗi người ≥ 4 ảnh) + ảnh chung cho 3 binh chủng đầu + 2–3 ảnh môi trường + 1 ảnh style icon.
3. **Cài ComfyUI và custom node** theo `docs/SETUP_TOOLS.md` (R5), rồi chạy `tools/check_workflows.py` để biết chính xác còn thiếu node/model nào.
4. **Kịch bản thật** thay `Kịch bản.txt` mẫu (nếu rỗng, Trạm 1 sẽ tạo QuestionTicket blocker).
5. **Xác nhận phiên bản Unity** (giả định 2022.3 LTS) và có **một chiếc S20 Ultra thật** để đo FPS/triangle.
6. Duyệt lịch sử: đối chiếu `history_anchors.json` và các trait/skill suy ra từ lore với sử liệu.

---

## 9. Điều chỉnh so với thiết kế cũ

| # | Điều chỉnh | Lý do |
|---|---|---|
| D1 | Workflow ComfyUI đặt ở `Data/render/workflows/` (có thể chép sang `Assets/Editor/ComfyWorkflows/`), **không** đặt ở `StreamingAssets` | `StreamingAssets` bị đóng vào APK; workflow chỉ dùng ở máy dựng |
| D2 | **Không gọi ComfyUI lúc chạy trên điện thoại.** Luồng "cache → gọi ComfyUI" chỉ tồn tại ở Editor/máy dựng | Điện thoại không truy cập được server trên PC; APK phải tự chứa ảnh |
| D3 | Palette: ΔE ≤ 10 bắt buộc cho **màu signature** (màu vai/phe); phần còn lại ΔE ≤ 18 trên ≥ 60% điểm ảnh | Khuếch tán không khớp từng vùng màu; ngưỡng cũ không đo được theo vùng |
| D4 | Face cosine ≥ 0.84 chỉ tính khi nhận được mặt; ngưỡng hiệu chỉnh từ ảnh mẫu của chính nhân vật; không nhận được mặt → bỏ điểm và **bắt buộc người duyệt** | InsightFace thường không nhận mặt anime |
| D5 | Toàn thân sinh 832×1216 rồi phóng lên 1024×1536 | 1024×1536 không phải khung gốc của SDXL |
| D6 | Nền trong suốt: sinh trên nền phẳng rồi tách nền (rembg nếu có, không thì flood-fill + khử viền) | SDXL không xuất kênh alpha |
| D7 | IP-Adapter mặc định `plus_face` (CLIP-vision); FaceID để tuỳ chọn | FaceID cần InsightFace nhận mặt |
| D8 | Chuẩn hoá workflow theo `/object_info` (điền mặc định, bỏ input cũ, kiểm model) | Custom node đổi tên input giữa các phiên bản |
| D9 | **Không dùng GPU Resident Drawer** (Unity 2022.3); dùng SRP Batcher + GPU Instancing | Tính năng này chỉ có từ Unity 6 |
| D10 | Kiểm cấm "mercenary" bằng regex ranh giới từ (`\bmercenar(y|ies)\b`, `\bmerc\b`), không dò chuỗi con | Dữ liệu hiện có `flag_a3_mercy` (khoan hồng) — dò "merc" sẽ báo sai |
| D11 | `studio_v2` **chưa có** `register_tab()`/`register_slot_widget()`; Bước 9d sẽ thêm hai hàm này (chỉ bổ sung, không đổi logic khác) | Tài liệu bàn giao nhầm; hiện có `show_tab`, `Slot.mount` |
| D12 | Layout hiện là 5 Slot (không có "4 vùng A/B/C/D") | Đính chính mô tả |
| D13 | `RenderAgent` là agent duy nhất (16 render_type); `art_director_agent.py` chỉ là lớp vỏ gọi lại; task mới đặt tên `s4r:*`; `s4:art` (Pillow) giữ làm fallback | Tránh hai agent trùng việc; không đụng ID Bước 7 |
| D14 | Đổi thứ tự thi công (mục 1.2) | Phụ thuộc kỹ thuật |
| D15 | Chọn hướng render A mặc định, C thử nghiệm, B không khuyến nghị (mục 3) | Khớp phong cách, nhẹ máy, ít rủi ro |
| D16 | Không thể đo FPS/micro-triangle S20 Ultra bằng script; chỉ cung cấp công cụ kiểm ngân sách trên file và checklist đo trên máy thật | Cần thiết bị thật |
| D17 | `mercenary` chỉ cấm trong **giá trị hiển thị/nội dung**; tên khoá kỹ thuật dùng `unit` | Giữ nhất quán với yêu cầu mới nhất |

---

## 10. Tiến độ

- [x] Bước 0–8
- [x] R0 (mục 9) · [x] R1 (`Data/render/*`)
- [ ] R2 `comfyui_adapter.py` — xem mục 11 · [ ] R3 workflow · [ ] R4 · [ ] R5 · [ ] R6
- [ ] Bước 9a → 12 · [ ] M0 → M8

## 11. Trạng thái cập nhật gần nhất

Được ghi bởi Claude ở cuối mỗi lượt làm việc (xem phần trả lời).
