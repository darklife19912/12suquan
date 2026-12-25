# ART BIBLE [ĐỀ XUẤT]
**Phong cách:** 3D stylized, tô bóng bậc (cel nhẹ), đầu 1/5–1/6 chiều cao trên bàn cờ để đọc rõ; chân dung 2D bán thực tế. Không sao chép nhân vật/thiết kế của game khác.
**Màu:** ta xanh `#2F6FDB`, địch đỏ `#C63B2F`, Chủ tướng vàng đồng; nền đất, lúa, đá vôi xám xanh, sông xanh thẫm. Phe phân biệt bằng cả màu lẫn đế chân.
**Trang phục:** thế kỷ X: khố/áo vải, giáp da, giáp mây, nón; cờ lau; không giáp bản châu Âu.

| Loại | Tam giác LOD0/1/2 | Texture | Xương |
|---|---|---|---|
| Chỉ huy | 15k / 7k / 3k | 1024, ASTC 4×4 | ≤ 60 |
| Quân | 8k / 4k / 2k | 512 (atlas) | ≤ 40 |
| Dân quân | 3k / 1.5k / 800 | 512 (atlas chung) | ≤ 30 |
| Voi, ngựa | rig riêng, tính theo hạng quân cưỡi | 1024 | ≤ 60 |

Khung hình: ≤ 200k đỉnh, ≤ 150 draw call (GPU instancing, atlas chung).
**Hoạt hình:** idle, run, attack, skill, hit, die, victory (30 FPS, root tại chân).
**Nguồn:** Quaternius và Kenney (CC0) cho bản đầu; Mixamo cho chuyển động người; voi và ngựa rig riêng trong Blender. Ghi từng file vào SO_GIAY_PHEP.md.
**Mức đồ họa:** High (bóng mềm, hậu kỳ nhẹ) · Medium (bóng cứng) · Low (bóng đế, 30 FPS).
