# Build APK và phiếu đo [CHƯA KIỂM CHỨNG với Unity thật]
1. Cài Unity Hub → Unity 6 LTS mới nhất kèm **Android Build Support** (SDK, NDK, OpenJDK).
2. Hub → Add → chọn thư mục `UnityProject`, mở bằng Unity 6 LTS. Nếu Hub không nhận: tạo project 3D (Built-In Render Pipeline) mới rồi chép `Assets/` và `Packages/manifest.json` vào.
3. Window → General → Test Runner → EditMode → Run All (phải xanh).
4. Bấm Play: hiện bản đồ chọn chương.
5. Menu **DCV → Build APK** (ra `UnityProject/Builds/DCV.apk`). Cài: `adb install -r Builds/DCV.apk`.
6. Bản phát hành: đặt biến môi trường `DCV_KEYSTORE`, `DCV_KEYSTORE_PASS`, `DCV_KEY_ALIAS`, `DCV_KEY_PASS`. Giữ khóa ngoài repo và sao lưu.
7. Chia sẻ APK ngoài cửa hàng: xem yêu cầu xác minh nhà phát triển Android của Google (áp dụng dần theo quốc gia từ 2026) trước khi phát.

## Phiếu đo
| Mục | Kết quả |
|---|---|
| Số model (`adb shell getprop ro.product.model`) | |
| Chip (`adb shell getprop ro.hardware`) | |
| Unity phiên bản | |
| FPS khi đánh (nút FPS góc phải) | |
| Bộ nhớ (`adb shell dumpsys meminfo vn.dcv.vanthangvuong`) | |
| Nhiệt độ sau 30 phút | |
| Crash / lỗi (`adb logcat -s Unity`) | |

## Vòng đời Android (đánh dấu đạt/lỗi)
- [ ] Ra màn hình chính rồi quay lại: trận còn nguyên
- [ ] Có cuộc gọi đến giữa lượt
- [ ] Vuốt tắt app (hệ thống đóng) rồi mở: "Tiếp tục trận đã lưu" đúng đầu lượt
- [ ] Đầy bộ nhớ máy: báo không lưu được, không crash, file cũ còn
- [ ] Xoay màn hình, khóa màn hình, chia đôi màn hình
