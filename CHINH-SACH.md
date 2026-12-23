# Dùng gói Pro cho agent: điều được phép và không được phép

Kiểm tra ngày 23/12/2026 từ trang chính thức của Anthropic. Đây là cách mình đọc tài liệu, không phải tư vấn pháp lý. Anthropic có thể đổi chính sách, nên xem lại các link này vài tháng một lần.

## Được phép

- **Chạy `claude -p` bằng đăng nhập gói Pro.** Lượt chạy tính vào hạn mức của gói. Thay đổi cách tính từng công bố đã bị tạm dừng từ 15/6/2026, và thông báo 7/10/2026 nhắc lại là vẫn tính vào hạn mức gói. [Nguồn](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- **Chạy theo lịch trên máy mình.** Anthropic có sẵn tính năng này trong app Claude Desktop. [Nguồn](https://code.claude.com/docs/en/desktop-scheduled-tasks)
- **Dùng trong script.** Tài liệu có lệnh `claude setup-token` cho script và CI, dành cho cả gói Pro. [Nguồn](https://code.claude.com/docs/en/authentication)

## Không được phép

- Cho người khác dùng Aura qua gói Pro của bạn, hoặc làm sản phẩm chuyển yêu cầu của người khác qua gói này. Làm sản phẩm thì phải dùng API key. [Nguồn](https://code.claude.com/docs/en/legal-and-compliance)
- Lấy token đăng nhập ra khỏi Claude Code để công cụ khác dùng. [Nguồn](https://code.claude.com/docs/en/legal-and-compliance)
- Truy cập dịch vụ bằng bot hay script, trừ khi dùng API key hoặc được Anthropic cho phép rõ ràng. [Nguồn](https://www.anthropic.com/legal/consumer-terms)

## Chỗ chưa rõ

Điều khoản chung cấm truy cập tự động "trừ khi được cho phép rõ ràng", còn tài liệu Claude Code thì hướng dẫn cách chạy tự động bằng gói Pro. Mình hiểu các trang đó là sự cho phép, với điều kiện chỉ mình bạn dùng ở mức cá nhân bình thường. Hạn mức gói Pro cũng được tính cho mức "ordinary, individual usage".

Không có trang nào nói riêng về bot Telegram tự viết gọi `claude -p`. Anthropic có plugin Telegram chính thức ([Channels](https://code.claude.com/docs/en/channels), đang là bản thử nghiệm). Nếu muốn chắc nhất về điều khoản, bạn dùng plugin đó thay cho bot của Aura. Đổi lại phải cài thêm Bun và luôn mở một phiên Claude Code, và không dùng chung hội thoại với app Mac.

## Hạn mức

- Gói Pro có hạn mức theo phiên 5 giờ và theo tuần, dùng chung giữa claude.ai và Claude Code. [Nguồn](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-max-or-ultra-plan)
- Trang đó không nêu con số lượt cụ thể. Gõ `/usage` trong Claude Code để xem còn bao nhiêu.
- Khi hết hạn mức, tiền chỉ phát sinh nếu bạn bật usage credits hoặc nhận lời mời chuyển sang API credits.

## Aura tránh tính phí API thế nào

Khi chạy `claude -p`, nếu có `ANTHROPIC_API_KEY` thì khóa đó luôn được dùng thay cho gói Pro. [Nguồn](https://code.claude.com/docs/en/authentication#authentication-precedence) Vì vậy Aura:

1. Chỉ truyền cho Claude Code một danh sách biến môi trường cho phép, không có khóa API nào.
2. Kiểm tra `claude auth status` trước khi gọi (nhớ kết quả 10 phút), không phải đăng nhập claude.ai thì từ chối chạy.
3. Dừng ngay nếu Claude Code báo đang dùng API key khi bắt đầu lượt chạy.
4. Khi hết hạn mức thì nghỉ tới giờ đặt lại.
5. Không dùng `--bare`, vì chế độ đó đòi API key. Tài liệu nói `--bare` sẽ thành mặc định của `-p` trong tương lai; khi đó Aura sẽ báo lỗi đăng nhập chứ không tính tiền, và cần cập nhật.

Aura **không** tắt được usage credits thay bạn. Đây là lớp chặn quan trọng nhất, hãy tự tắt ở bước 1 của HUONG-DAN.md.
