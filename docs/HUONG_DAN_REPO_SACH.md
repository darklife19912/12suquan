# Tạo repo sạch không còn Data/Audio/fire trong lịch sử (bằng GitHub Desktop)
1. Sao lưu toàn bộ thư mục dự án cũ.
2. Tạo thư mục mới, ví dụ `12suquan_sach`. Chép mọi thứ từ dự án cũ **trừ** `.git`, `Data/Audio/fire`, `config.json`, `Workspace`.
3. Kiểm: `.gitignore` đã có dòng `Data/Audio/fire/`; tìm trong thư mục mới không còn file nào từ game khác.
4. GitHub Desktop → File → Add local repository → chọn thư mục → Create a repository → Commit → Publish repository (tên mới).
5. Trên GitHub, chuyển repo cũ sang Private hoặc xóa (Settings → Danger Zone). Bản fork hoặc bản đã tải của người khác không thu hồi được.
