# Aura

Trợ lý cá nhân chạy trên máy Mac của bạn, dùng Claude Code với gói Pro có sẵn. Aura không gọi API trả phí. Bạn dùng Aura qua app trên máy Mac hoặc bot Telegram; hai nơi chung một cuộc hội thoại.

## Aura làm được gì

| Mục | Việc |
| --- | --- |
| **Chat** | Trò chuyện, gửi ảnh, chọn model, xem hạn mức gói Pro, mở lại hội thoại cũ |
| **Việc làm** | Tìm tin tuyển dụng ở các trang bạn chọn, chấm điểm theo tiêu chí, lọc tin cũ và tin trùng |
| **Ứng tuyển** | Theo dõi tin đã nộp, ghi chú, nhắc lịch hẹn trước 1 ngày và 1 giờ |
| **CV** | Lưu kho project, chọn project hợp với JD, xuất PDF theo một mẫu chung |
| **Săn sale** | Tìm và so giá sản phẩm, vé xe, vé máy bay; theo dõi giá và báo khi giá xuống |
| **Tác vụ** | Chạy việc theo lịch, báo qua Telegram và thông báo Mac |

Aura chỉ đề xuất và đưa link. Nó không tự mua hàng, đặt vé hay nộp đơn.

## Cài đặt

Cần macOS 14 trở lên, Python 3.9 trở lên và Claude Code đã đăng nhập gói Pro. Aura không cần thư viện Python nào khác.

```bash
git clone https://github.com/NqQu0cDat/ai_agent_aura.git ~/Project/Aura
cd ~/Project/Aura
./aura doctor          # kiểm tra máy, không thay đổi gì
./aura setup-telegram  # nối bot Telegram
./aura install         # cho Aura chạy nền
```

Sau đó mở <http://127.0.0.1:8765> bằng Safari và chọn File > Add to Dock. Các bước đầy đủ, cách dùng từng mục và cách xử lý lỗi nằm trong [HUONG-DAN.md](HUONG-DAN.md).

## Cấu trúc

| Đường dẫn | Nội dung |
| --- | --- |
| `aura_core/` | Lõi: lịch chạy, Telegram, máy chủ web cục bộ, gọi Claude, giao diện app (`app.html`) |
| `.claude/skills/tim-viec/` | Công cụ tìm việc |
| `.claude/skills/san-sale/` | Công cụ xem giá và theo dõi giá |
| `config/` | Model, giới hạn lượt gọi, lịch tác vụ |
| `prompts/` | Nội dung giao cho Claude ở các tác vụ theo lịch |
| `tests/` | Kiểm thử lõi, dùng Claude giả nên không tốn hạn mức |
| [CHINH-SACH.md](CHINH-SACH.md) | Ghi chú về chính sách của Anthropic và nguồn |

## Dữ liệu và chi phí

- Hội thoại, CV, tin đã nộp, danh sách săn giá và ghi chú nằm trên máy bạn, không vào git.
- Khóa và token không nằm trong repo.
- Trước mỗi lượt gọi, Aura kiểm tra Claude Code đang dùng gói Pro và dừng nếu thấy khóa API. Bạn nên tắt Usage credits trong cài đặt Claude để không phát sinh tiền.

## Chạy kiểm thử

```bash
python3 -m unittest discover -s tests
python3 -m unittest discover -s .claude/skills/tim-viec/tests
python3 -m unittest discover -s .claude/skills/san-sale/tests
```

## Nhánh

- `main`: bản đang chạy trên máy. Cập nhật nhỏ vào thẳng đây.
- `update/add-edit-delete`: cập nhật lớn, gộp vào `main` qua pull request.

## Nhật ký cập nhật

Mỗi lần chỉnh sửa thêm một dòng, mới nhất ở trên.

### 2026-12-28
- Săn sale: khi tìm vé xe, ưu tiên trang Vexere của cả thành phố.
- Thêm README.
- Săn sale: tìm vé xe và vé máy bay theo tuyến và ngày.
- Săn sale: tìm sản phẩm ở nhiều nơi bán, tự đọc giá ở FPT Shop, Tiki, Hoàng Hà Mobile, Điện Máy Xanh và Hasaki.
- Bật lịch tự xem lại giá.

### 2026-12-26
- CV: xuất theo một mẫu chung, hỗ trợ chữ đậm, dài tới 3 trang.
