---
name: san-sale
description: Theo dõi giá vé xe, vé máy bay, sản phẩm Shopee và báo khi giá giảm. Dùng khi người dùng muốn thêm, xem, đổi hay bỏ mục săn sale, gửi một mức giá vừa thấy, hoặc hỏi lịch sử giá.
---

# Săn sale

Trong khung chat của Aura bạn không chạy được lệnh: hướng dẫn người dùng mở Săn sale trong app để tìm món trên các sàn, thêm mục, ghi giá hay bỏ theo dõi.

Ở nơi chạy được lệnh, chạy từ thư mục gốc của Aura: `python3 .claude/skills/san-sale/scripts/sansale.py <lệnh>`

| Việc | Lệnh |
|---|---|
| Xem danh sách | `ds` |
| Lưu giá người dùng vừa xem | `ghi <mã> 280k` |
| Lịch sử giá | `lich-su <mã>` |
| Đổi mục tiêu | `muc-tieu <mã> 250k` |
| Thêm vé máy bay | `them may_bay sgn-han --ten "SGN đi HAN" --muc-tieu 900k --di SGN --den HAN --ngay 2027-01-20` |
| Thêm tuyến Vexere | `them trang sg-dalat --ten "Sài Gòn đi Đà Lạt" --muc-tieu 200k --link <link tuyến>` |
| Thêm Shopee | `them shopee tai-nghe --ten "Tai nghe" --muc-tieu 300k --link <link đầy đủ>` |
| Thêm mục xem bằng mắt | `them thu_cong futa-dalat --ten "Phương Trang đi Đà Lạt" --muc-tieu 280k` |
| Thêm trang sản phẩm của FPT Shop, Tiki, Hoàng Hà, Điện Máy Xanh, Hasaki | `them trang tai-nghe-fpt --ten "Tai nghe" --muc-tieu 6tr --link <link sản phẩm>` |
| Bỏ theo dõi | `xoa <mã>` |

## Quy tắc
- Người dùng gửi giá kèm tên: chạy `ds` để tìm mã, rồi `ghi`. Nhiều mục cùng khớp thì hỏi lại.
- Thiếu giá mục tiêu, ngày đi hay link thì hỏi, không tự đoán.
- Không tự chạy `kiem-tra`: lịch chạy lo việc này mà không tốn hạn mức Claude.
- Không mở shopee.vn hay futabus.vn bằng công cụ để lấy giá. Không vượt CAPTCHA. Không mua, đặt chỗ hay thanh toán.
- Khi báo giá vé máy bay, nhắc rằng đó là giá lưu sẵn và cần mở link kiểm tra lại.
