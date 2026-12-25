# ComfyUI trên RX 6700 XT, Windows [CHƯA KIỂM CHỨNG]
Dùng cho chân dung, UI, concept và texture; **không** sinh model 3D.
1. Hướng chính: ComfyUI (github.com/comfyanonymous/ComfyUI) với ZLUDA (github.com/vosen/ZLUDA). Cách ghép thay đổi theo phiên bản: theo README của hai dự án tại ngày cài và ghi lại phiên bản.
2. Dự phòng: `pip install torch-directml` rồi `python main.py --directml` (chậm hơn, ít VRAM khả dụng hơn).
3. Custom node: ComfyUI_IPAdapter_plus, comfyui_controlnet_aux, ComfyUI-Impact-Pack. Model SDXL, ControlNet OpenPose/Lineart, IP-Adapter: kiểm giấy phép từng checkpoint, ghi vào SO_GIAY_PHEP.md.
4. Kiểm node/model còn thiếu: chạy ComfyUI rồi `python render_workflows.py check http://127.0.0.1:8188`.
5. Ảnh mẫu do bạn tự vẽ hoặc có quyền dùng; không lấy ảnh từ game khác.
