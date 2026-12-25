# Kế hoạch âm thanh [ĐỀ XUẤT]
**Trần trong APK:** tổng ≤ 80 MB (nhạc 40, giọng 30, SFX 10). Nhạc và giọng nén Vorbis; SFX ngắn nén ADPCM.
**Giọng:** chỉ VieNeu-TTS: `pip install vieneu` rồi `python tools/voice_gen.py` (model tự tải lần đầu từ Hugging Face; nếu lỗi mạng, chạy lại trên mạng không chặn). Ra WAV 48 kHz ở `StreamingAssets/Data/voice`. Không dùng VieNeu v4 (API đóng, trả phí). Nghe duyệt từng câu.
**Tối thiểu cho Hồi 1 (nguồn CC0, ghi vào SO_GIAY_PHEP.md):** 3 bản nhạc (menu, chuẩn bị, giao chiến); SFX: chọn, bước chân, chém, đâm, bắn nỏ, trúng, trượt, hồi máu, gọi quân, thắng, thua; môi trường: ruộng, suối.
Nguồn gợi ý: kenney.nl (CC0), freesound.org (lọc CC0), opengameart.org (kiểm từng file).
