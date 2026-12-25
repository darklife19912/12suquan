# Hiến chương (thay ARCHITECTURE_CHARTER.md ở mọi chỗ mâu thuẫn)

## Sản phẩm
Tactical RPG **3D** theo lượt cho Android, phát hành miễn phí, máy chuẩn Samsung Galaxy S20 Ultra (bản bán ở Việt Nam dùng **Exynos 990**, kiểm số model trên máy). 5 hồi, 15 chương, mốc 944 / 965–967 / 968; tình tiết ngoài sử liệu gắn [HƯ CẤU].

## Lựa chọn đã chốt
- Unity 6 LTS mới nhất, đã vá CVE-2025-59489. Không dưới 30 FPS khi đánh; bật 60 nếu đo đạt.
- 6 phòng: Thiết kế · Kỹ thuật game · Mỹ thuật, hoạt hình · Âm thanh · QA, hiệu năng · Phát hành, hạ tầng.
- Tính năng M5b/M5c giữ đủ dưới dạng phiếu trong BACKLOG.md, không viết thêm agent. Chiến dịch lãnh thổ sau G4.

## Kiến trúc
- Lõi luật: C# thuần `UnityProject/Assets/DCV/Core` (không phụ thuộc UnityEngine), test bằng dotnet và Unity. Không để Qwen viết lõi.
- Lớp game: `Assets/DCV/Game`. Dữ liệu: `StreamingAssets/Data` (nguồn soạn ở `Data/`).
- Xưởng Python s1–s7 chạy trên máy dựng; Qwen chỉ nháp thoại, bảng dữ liệu, mã lặp và không tự chấm bài mình. Người chơi không cần mạng.

## Đồ họa 3D và ngân sách
Camera nghiêng trên lưới 12×10. Chỉ huy/Quân/Dân quân ≤ 15k/8k/3k tam giác, có LOD; khung hình ≤ 200k đỉnh, ≤ 150 draw call. Ba mức High/Medium/Low: hạ thiết lập thay vì bỏ hiệu ứng; không đánh đổi bằng crash hay mất file lưu. Chi tiết: ART_BIBLE.md.

## Quy tắc
Không xóa/đổi tên file hiện có. Không dùng `Data/Audio/fire` hay tài nguyên lấy từ game khác. Mỗi asset có một dòng trong SO_GIAY_PHEP.md. Khóa ký APK không nằm trong repo/zip. Gắn nhãn [ĐÃ CHẠY] / [CHƯA KIỂM CHỨNG] / [ĐỀ XUẤT]; số cân bằng là [HƯ CẤU].
