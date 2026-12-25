# Đại Cồ Việt – Vạn Thắng Vương

Tactical RPG 3D theo lượt cho Android. Đọc trước: `docs/HIEN_CHUONG.md`, `docs/BAO_CAO_CUOI.md`.

## Xưởng nội dung (Python 3.9+)
    pip install -r requirements.txt
    run_factory.bat                 (giao diện; chạy tiếp được khi tắt giữa chừng)
    python validate.py              (mã 0 đạt, 1 có lỗi chặn, 2 chưa có dữ liệu)
    python tools/battle_sim.py --demo -n 500

Lần đầu: sao chép `config.example.json` thành `config.json` rồi sửa đường dẫn model và llama-server.

## Game
    dotnet run --project dotnet/CoreTests        (test lõi luật)
Mở `UnityProject/` bằng Unity 6 LTS; build APK theo `docs/HUONG_DAN_BUILD_APK.md`.
