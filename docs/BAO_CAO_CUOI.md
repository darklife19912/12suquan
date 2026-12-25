# BÁO CÁO CUỐI

**Chưa phải "xong dự án".** Đã có lõi game chạy được và 15 màn đấu thử; chưa có APK, hình 3D thật, âm thanh, cốt truyện đầy đủ.

## Đã làm, có bằng chứng
| Việc | Nhãn | Bằng chứng |
|---|---|---|
| Lõi luật C# (di chuyển, giao chiến, phản công, 13 skill, cung/nỏ, thủy quân, hồi máu, res, mất Chỉ huy, EXP, đổi class, 4 ô trang bị, AI, lưu/tải) | [ĐÃ CHẠY] | `dotnet run -c Release --project dotnet/CoreTests` → 12/12 đạt (.NET 8.0.134) |
| Không kẹt lượt | [ĐÃ CHẠY] | 500 trận màn 1.1: thắng 384, thua 116, kẹt 0 |
| 15 bản đồ | [ĐÃ CHẠY] | `-- --sim`, 200 trận/màn, kẹt 0%; bảng dưới |
| Lớp Unity (cảm ứng, camera, khối tạm, FPS, chọn chương, hội thoại 1.1), BuildScript | [CHƯA KIỂM CHỨNG] | chỉ biên dịch với bộ giả lập UnityEngine: 0 lỗi; chưa mở bằng Unity |
| GUI xưởng nối engine (run_factory.bat) | [ĐÃ CHẠY] | chạy trên Linux, Qwen giả: 25 task, NEEDS_CLAUDE → dán bản vá → 25/25. Chưa chạy trên Windows |
| Engine: checkpoint, chạy tiếp, khóa phiên | [ĐÃ CHẠY] | bộ thử engine, Qwen và Unity giả |
| validate.py | [ĐÃ CHẠY] | 0 lỗi, mã 2 vì chưa có `chapters`, `art` |
| py_compile | [ĐÃ CHẠY] | đạt |

### Tỉ lệ thắng khi AI đấu AI [HƯ CẤU], chỉ để so tương đối
1.1 74 · 1.2 74 · 1.3 81 · 2.1 61 · 2.2 47 · 2.3 88 · 3.1 70 · 3.2 66 · **3.3 29** · 4.1 46 · 4.2 85 · 4.3 52 · 5.1 54 · 5.2 55 · 5.3 77 (%). Số lấy trước lần chỉnh cuối, trừ 2.2 và 3.3.

## Chưa làm được
| Việc | Lý do |
|---|---|
| Build APK, đo FPS/nhiệt, thử vòng đời, chơi 30 phút | không có Unity và điện thoại |
| `qwen_bench.py`, tỉ lệ 2 phiếu thử, tok/s | không có model và GPU. Chạy: `python qwen_bench.py --apply` (không `--sweep`) |
| Giọng VieNeu-TTS | tải được mã/gói, không tải được model (Hugging Face bị chặn). Chạy: `pip install vieneu` rồi `python tools/voice_gen.py` |
| Model, rig, animation, VFX, SFX, nhạc; phát âm thanh trong game | chưa tải asset, chưa viết phần phát |
| ComfyUI | chưa cài, adapter chưa thử với server thật |
| Hội thoại chương 2–15, lựa chọn phân nhánh và kết thúc trong game, giữ tiến trình giữa các chương | chưa làm |
| Mục tiêu seize/escort, màn trang bị, ba mức đồ họa, các phiếu mở rộng | chưa làm (BACKLOG.md). Seize/escort đang chơi như diệt địch |

## Việc bạn làm tay (theo thứ tự)
1. Sao lưu thư mục dự án, giải nén đè tại thư mục gốc.
2. Zip không có `config.json`. Trong file của bạn đặt: `qwen.server_exe` = `C:\Users\admin\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_Microsoft.Winget.Source_8wekyb3d8bbwe\llama-server.exe`; `qwen.model_path` = `E:\AI\Game\models\UD-IQ2_XXS\Qwen4-35B-A3B-UD-IQ2_XXS-00001-of-00002.gguf`; `qwen.api_key` = `""`. Trong JSON viết `\\` thay `\`.
3. `pip install -r requirements.txt`, chạy `run_factory.bat`, rồi `python validate.py`.
4. Theo HUONG_DAN_BUILD_APK.md; điền phiếu đo. Nếu Unity báo lỗi biên dịch, gửi log.
5. Làm repo sạch theo HUONG_DAN_REPO_SACH.md.

## Quyết định tự đưa ra
- Dùng Built-In Render Pipeline và một shader tự viết cho bản khối tạm; chuyển URP khi có asset thật.
- Không tạo `ProjectVersion.txt` để tránh ghi sai số phiên bản Unity.
- Lõi tự đọc JSON, không cần gói NuGet.
- Quân thường, trang bị, công thức kháng kế và các bản đồ đều là [HƯ CẤU].
- Hạ số quân địch dưới khung trong map_plan ở 2.2 (7) và 3.3 (9) vì quá khó.
- Rút lui chỉ xảy ra trước lượt 15 và khi còn đồng đội khỏe, để không kẹt lượt.
- File trùng ở thư mục gốc: không đụng.

## File trong gói
- `(gốc)`: .gitignore, ARCHITECTURE_CHARTER.md, README.md, comfyui_adapter.py, config.example.json, dcv_studio.py, pipeline_engine.py, qwen_bench.py, qwen_client.py, qwen_runner.py, render_workflows.py, requirements.txt, run.bat, run_factory.bat, validate.py
- `Data/acts`: act_01.json, act_02.json, act_03.json, act_04.json, act_05.json
- `Data/characters`: characters.json
- `Data/choices`: choice_registry.json
- `Data/endings`: endings.json
- `Data/maps`: map_a1_01.json, map_a1_02.json, map_a1_03.json, map_a2_01.json, map_a2_02.json, map_a2_03.json, map_a3_01.json, map_a3_02.json, map_a3_03.json, map_a4_01.json, map_a4_02.json, map_a4_03.json, map_a5_01.json, map_a5_02.json, map_a5_03.json
- `Data/meta`: chapter_plan.json, game_config.json, history_anchors.json, map_plan.json
- `Data/render`: asset_spec_templates.json, render_types.json, style_bible.json
- `Data/skills`: skill_definitions.json
- `Prompts`: SYS_COMMON.txt, prompt0a_lore_anchors.txt, prompt0b_lore_roster.txt, prompt0c_lore_character.txt, prompt1_chapter.txt, prompt2_thoai.txt, prompt3_map.txt, prompt4_code.txt, prompt5a_qa_lichsu.txt, prompt5b_qa_schema.txt, prompt6_fix.txt, prompt6b_fix_code.txt
- `UnityProject/Assets/DCV/Core`: Ai.cs, Battle.cs, DCV.Core.asmdef, Json.cs, Model.cs, Rules.cs, Save.cs
- `UnityProject/Assets/DCV/Game`: DCV.Game.asmdef, GameController.cs
- `UnityProject/Assets/DCV/Resources`: DCVToon.shader
- `UnityProject/Assets/DCV/Tests`: CoreCases.cs, DCV.Tests.asmdef, UnityTests.cs
- `UnityProject/Assets/Editor`: BuildScript.cs
- `UnityProject/Assets/StreamingAssets/Data/characters`: characters.json
- `UnityProject/Assets/StreamingAssets/Data/dialogue`: map_a1_01.txt
- `UnityProject/Assets/StreamingAssets/Data/maps`: index.txt, map_a1_01.json, map_a1_02.json, map_a1_03.json, map_a2_01.json, map_a2_02.json, map_a2_03.json, map_a3_01.json, map_a3_02.json, map_a3_03.json, map_a4_01.json, map_a4_02.json, map_a4_03.json, map_a5_01.json, map_a5_02.json, map_a5_03.json
- `UnityProject/Assets/StreamingAssets/Data/meta`: game_config.json
- `UnityProject/Assets/StreamingAssets/Data/skills`: skill_definitions.json
- `UnityProject/Packages`: manifest.json
- `agents`: __init__.py, art_agent.py, base_agent.py, code_agent.py, lore_agent.py, map_agent.py, narrative_agent.py, packager_agent.py, qa_agent.py
- `docs`: AM_THANH.md, ART_BIBLE.md, BACKLOG.md, BAO_CAO_CUOI.md, COMFYUI_RX6700XT.md, HIEN_CHUONG.md, HUONG_DAN_BUILD_APK.md, HUONG_DAN_REPO_SACH.md, SO_GIAY_PHEP.md, TRANG_THAI.md
- `dotnet`: nuget.config
- `dotnet/CoreTests`: CoreTests.csproj, Program.cs
- `studio_v2`: __init__.py, main_window.py, pipeline_bridge.py, theme.py
- `studio_v2/widgets`: __init__.py, panels.py
- `tools`: battle_sim.py, gen_maps.py, voice_gen.py
