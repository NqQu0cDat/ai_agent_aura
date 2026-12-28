# Aura: hướng dẫn cài đặt

Aura là một chương trình nhỏ chạy nền trên máy Mac. Nó gọi Claude Code bằng đăng nhập gói Pro của bạn, chạy tác vụ theo lịch, và trò chuyện với bạn qua bot Telegram lẫn app trên máy Mac. Hai nơi dùng chung một cuộc hội thoại.

## Đã thử và chưa thử

| Phần | Tình trạng |
| --- | --- |
| Lịch chạy, chạy bù, hàng đợi, giới hạn lượt gọi | Đã thử tự động trên Linux, Python 3.9 và 3.13 |
| Lớp chặn tính phí API | Đã thử trên Linux với Claude Code giả |
| Bot Telegram | Đã nối và nhận tin thật; nút dừng `/huy` mới thử với máy chủ giả |
| Giao diện app | Đã thử trên Chromium, chưa thử trên Safari |
| Đăng nhập gói Pro, quyền đọc và ghi của Claude | Đã thử thật trên macOS 15.6 với Claude Code 2.1.357 |
| Chạy nền bằng launchd, Add to Dock | **Chưa thử trên máy Mac** |

## Giả định

- Bạn dùng macOS Sonoma (14) trở lên, cần cho Add to Dock của Safari.
- Máy có Python 3.9 trở lên và Claude Code 2.1.314 trở lên. Aura không cần thư viện Python nào khác.
- Thư mục cài là `~/Project/Aura`. Đừng đặt trong Desktop, Documents hay Downloads vì macOS chặn tiến trình nền đọc các nơi đó.

## Cài đặt

Chạy từng bước trong Terminal. Trước bước 6, Aura chỉ chạy khi bạn gõ lệnh.

**1. Tắt usage credits.** Mở <https://claude.ai/settings/usage> và tắt mục Usage credits. Khi đó hết hạn mức thì Claude dừng, không phát sinh tiền.

**2. Lấy mã nguồn và kiểm tra máy.** Bỏ qua hai dòng đầu nếu thư mục đã có sẵn.

```bash
mkdir -p ~/Project
git clone https://github.com/NqQu0cDat/ai_agent_aura.git ~/Project/Aura
cd ~/Project/Aura
./aura doctor
```

`doctor` chỉ đọc, không thay đổi gì. Nếu báo thiếu:

- Thiếu Claude Code hoặc bản cũ: cài theo <https://code.claude.com/docs/en/setup>, hoặc chạy `claude update`.
- Chưa đăng nhập: chạy `claude auth login`, chọn tài khoản claude.ai có gói Pro, **không** chọn Anthropic Console.
- Không có `python3`: chạy `xcode-select --install`.

**3. Thử gọi Claude.** Bước này tốn một chút hạn mức. Nó cũng kiểm tra rằng Claude không đọc được dữ liệu riêng và không sửa được cấu hình.

```bash
./aura test-claude
```

Cần đủ bốn dòng OK. Nếu có dòng LỖI, đừng làm tiếp và gửi kết quả cho mình.

**4. Nối Telegram.** Trong Telegram, nhắn `/newbot` cho [@BotFather](https://t.me/BotFather) để lấy token, rồi chạy:

```bash
./aura setup-telegram
```

Dán token vào Terminal (đừng gửi token vào chat này), rồi gửi mã hiện ra cho bot. Từ đó bot chỉ nghe đúng tài khoản của bạn. Tin nhắn với bot đi qua máy chủ Telegram và không được mã hóa đầu cuối, nên đừng gửi mật khẩu hay số thẻ.

**5. Chạy thử.**

```bash
./aura test-notify
./aura serve
```

Mở <http://127.0.0.1:8765> bằng Safari và nhắn thử, rồi nhắn thử cho bot. Nếu không thấy thông báo macOS, vào System Settings > Notifications và cho phép Script Editor. Nhấn Ctrl+C để dừng.

**6. Cho chạy nền.** Lệnh này hỏi lại trước khi tạo tệp `~/Library/LaunchAgents/com.aura.agent.plist`.

```bash
./aura install
```

Sau đó mở lại địa chỉ trên bằng Safari, chọn File > Add to Dock. Aura thành một app riêng trên Dock.

**Gỡ bỏ:** `./aura uninstall`, rồi xóa thư mục `~/Project/Aura` và `~/.config/aura`.

## Dùng hằng ngày

Nhắn bình thường để trò chuyện. Các lệnh dùng được ở cả hai nơi: `/moi` (hội thoại mới), `/huy` (dừng việc Claude đang làm), `/viec` (xem tác vụ), `/chay <id>`, `/dung`, `/tieptuc`, `/trangthai`.

Trong app, câu trả lời hiện dần kèm việc Claude đang làm, và nút Dừng nằm cạnh nút Gửi. Phần đã viết được giữ lại; hạn mức đã dùng thì không lấy lại được. Trò chuyện và tác vụ nền chạy ở hai làn riêng, nên một tác vụ dài không chặn trò chuyện. Mỗi tin nhắn dài tối đa 100.000 ký tự.

Trong trò chuyện, Claude tìm được trên cả web nhưng chỉ mở được trang có link do bạn gửi. Lý do: Claude đọc được `notes/`, nên nếu mở được mọi trang thì một trang độc hại có thể dụ nó gửi ghi chú của bạn ra ngoài.

App trên Mac có thanh lịch sử bên trái: mở lại hội thoại cũ, tìm (gõ không dấu cũng được) và chat tiếp; đổi tên hay xóa nằm trong nút "…" của từng hội thoại. Cột biểu tượng ngoài cùng mở Việc làm, Ứng tuyển, CV, Săn sale, tác vụ và trạng thái, hoạt động, và đổi giao diện sáng, tối hoặc theo máy. Tin nhắn từ Telegram cũng nằm ở đó. Tin nhắn tiếp theo trên Telegram nối vào hội thoại bạn vừa dùng gần nhất. Lịch sử lưu trên máy bạn, trong `data/aura.db`, và được sao lưu vào `data/backup/` mỗi khi bản mới đổi cấu trúc dữ liệu; xóa hội thoại trong app không xóa bản ghi mà Claude Code tự giữ ở `~/.claude/projects` hay tin nhắn trong Telegram.

Đổi model cho trò chuyện ở menu trong ô nhập, hoặc gõ `/model opus 5.5`. Mỗi câu trả lời trong app ghi rõ model đã dùng. Danh sách phiên bản nằm ở `MODELS` trong `aura_core/claude.py`, cần cập nhật khi Anthropic ra bản mới. Aura không cho dùng Fable vì với gói Pro model này [tính tiền qua usage credits](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan).

Nút nhỏ bên trái ô nhập cho biết hạn mức gần cạn nhất của gói Pro, tính cả claude.ai; bấm vào để xem đủ. Từ 80% thì nút đổi màu. Trên Telegram, gõ `/trangthai`. Aura đọc số này bằng lệnh `/usage` của Claude Code, không tốn hạn mức; số có thể trễ vài phút.

Khi máy ngủ hoặc tắt, Aura không chạy và bot không trả lời. Máy thức dậy thì Aura trả lời tin đang chờ, và mỗi tác vụ chạy bù tối đa một lần nếu còn trong hạn `catch_up_hours`.

## Gửi ảnh

Trong app, bấm nút ảnh ở ô nhập, dán bằng Cmd+V hoặc kéo thả vào cửa sổ, tối đa 5 ảnh mỗi tin. Trên Telegram, gửi ảnh kèm chú thích; một album chỉ tính một lượt.

Ảnh được gửi tới Anthropic để Claude đọc và **tốn hạn mức hơn chữ**, nên app thu ảnh về tối đa 2000 điểm ảnh trước khi gửi. Bản lưu nằm ở `data/anh/` trên máy bạn và bị xóa khi bạn xóa hội thoại; bản ghi của Claude Code ở `~/.claude/projects` và tin trong Telegram thì không. Đừng gửi ảnh có mật khẩu, thẻ hay giấy tờ.

## Việc làm và Săn sale

Hai mục này mở thành cửa sổ nổi trong app; bấm Esc hoặc bấm ra ngoài để đóng. Mở xem và lọc không tốn hạn mức.

- **Việc làm**: các tin của lần tìm gần nhất, cộng những tin bạn đã lưu hay đánh dấu đã nộp. "Tìm việc mới" (hay `/chay tim-viec`) **tốn hạn mức gói Pro** và có thể mất tới 25 phút. Trước khi tìm, bạn tích các trang muốn tìm; Aura nhớ lựa chọn này, kể cả khi chạy theo lịch. Ô "Tìm rộng trên mạng" tắt sẵn: khi bật, Aura tìm thêm ngoài danh sách nhưng chỉ đọc kết quả tìm kiếm, không mở trang lạ, nên tin luôn ghi "Chưa xác minh". Bỏ tích một trang không làm mất tin cũ của trang đó. Với Joywork, Aura đọc sơ đồ trang công khai để tìm tin có chức danh hợp, rồi chỉ mở tối đa 10 tin. Tiêu chí nằm ở `.claude/skills/tim-viec/ho-so.json`. TopCV và ITviec chặn công cụ tự động, nên tin ở đó lấy từ kết quả tìm kiếm và ghi "Chưa xác minh còn tuyển"; bạn mở tin gốc để kiểm tra. Tin của các lần tìm trước được giữ hai tuần. Aura không nộp đơn thay bạn.
- **Ứng tuyển**: các tin bạn đã nộp. Bấm "Đánh dấu đã nộp" ở một tin trong Việc làm, hoặc "Thêm tin" nếu bạn nộp ở nơi khác. Mỗi tin có trạng thái (đã nộp, bài kiểm tra, phỏng vấn, có offer, kết thúc), ngày nộp, lịch hẹn và ghi chú. Tin nộp quá 14 ngày chưa có phản hồi được nhắc trong cửa sổ này; con số trên biểu tượng là lịch hẹn hôm nay và ngày mai. Aura nhắc lịch hẹn trước 1 ngày và trước 1 giờ, qua Telegram và thông báo trên Mac, kể cả khi lịch tác vụ đang tạm dừng. Máy đang ngủ thì Aura nhắc khi máy thức lại, nếu chưa tới giờ hẹn; ghi chú của bạn không được gửi kèm. Dữ liệu nằm trong `data/aura.db`, không tốn hạn mức.
- **CV**: kho project, kinh nghiệm và thông tin chung của bạn, cùng các bản CV tiếng Anh cho từng tin. Bấm "Tạo CV" ở một tin rồi dán JD. "Phân tích JD" tốn một lượt hạn mức: Aura chọn 2 đến 4 project hợp nhất, nêu lý do và phần còn thiếu; "Tự chọn project" thì không tốn. Aura chỉ chọn trong kho, không viết thêm chữ nào vào CV, và không gửi tên hay cách liên hệ của bạn cho Claude. "In hoặc lưu PDF" mở hộp thoại in, chọn lưu thành PDF; nếu không hiện, bấm "Mở riêng" rồi Cmd+P. Bản CV đã tạo giữ nguyên nội dung khi bạn sửa kho, cho tới khi bạn sửa chính bản đó. Mọi thứ nằm trong `data/aura.db`, không lên GitHub. Mọi bản CV xuất theo cùng một mẫu: chữ Times 11pt, thứ tự Summary, Skills, Projects, Work Experience, Education, Certifications, Activities. Trong gạch đầu dòng, đặt `**chữ**` để in đậm. "Thu nhỏ chữ cho gọn" giảm mọi cỡ chữ 10% cho riêng bản đó.
- **Săn sale**: giá hiện tại, giá mong muốn và lịch sử giá. "Kiểm tra giá" (hay `/chay san-sale`) không tốn hạn mức. "Tìm và so giá" nhờ Claude tìm sản phẩm, vé xe hay vé máy bay trên web (tốn một lượt hạn mức), rồi đọc giá hiện tại ở FPT Shop, Tiki, Hoàng Hà Mobile, Điện Máy Xanh và Hasaki; nơi khác chỉ có giá theo kết quả tìm và link để bạn tự xem. Tích món nào thì Aura theo dõi món đó. Với vé, Aura chỉ tự đọc được giá thấp nhất của cả tuyến trên Vexere, và giá máy bay đúng ngày nếu có khóa Travelpayouts; giá khác là để tham khảo. Vé xe Vexere tự xem được giá; Shopee thì bạn tự ghi giá; máy bay cần khóa Travelpayouts. Ba mục có sẵn là mẫu.

Kết quả và danh sách theo dõi chỉ lưu trên máy bạn, không vào git. Muốn chạy theo lịch thì đổi `enabled` của `tim-viec` hay `san-sale` thành `true` trong `config/tasks.json`.

## Thêm tác vụ theo lịch

Sửa `config/tasks.json`, lưu lại là có hiệu lực, không cần khởi động lại. Tác vụ "Bản tin sáng" đang tắt; đổi `enabled` thành `true` để bật.

- `type: "command"` chạy một script và **không tốn hạn mức**. Script in gì thì Aura báo cái đó, không in gì thì im lặng, mã thoát khác 0 là lỗi.
- `type: "claude"` gửi nội dung `prompt_file` cho Claude với danh sách `tools` được phép. Claude trả lời đúng `KHONG_CO_GI_MOI` thì Aura im lặng.
- `schedule` là `{"times": ["07:30"], "days": ["mon", "fri"]}` hoặc `{"every_minutes": 60, "between": ["08:00", "22:00"]}`.

Công cụ mới đặt ở `.claude/skills/<tên>/`. Script nào cần Claude thì gọi `python3 -m aura_core ask --stdin --tools WebSearch` từ thư mục gốc để dùng chung giới hạn và lớp chặn tính phí.

Tác vụ `command` chạy với toàn quyền của tài khoản máy bạn, và `tools` có `Bash` thì Claude cũng vậy. Chỉ thêm thứ bạn đã đọc và tin.

## Giữ hạn mức gói Pro

Hạn mức dùng chung với claude.ai và Claude Code bạn dùng hằng ngày. Trong `config/aura.json`:

- `max_claude_runs_per_day` (40) và `max_scheduled_claude_runs_per_day` (8) là số mình đặt tạm, không phải con số của Anthropic.
- `model` (`sonnet`) dùng cho tác vụ theo lịch, và cho trò chuyện khi bạn chưa chọn model.
- `session_idle_hours` (6): im lặng quá lâu thì tự mở hội thoại mới, vì hội thoại dài tốn hạn mức hơn.

Sửa tệp này xong cần chạy lại `./aura install`.

## Xử lý lỗi

| Thấy gì | Làm gì |
| --- | --- |
| "Đã dừng để tránh tính phí API" | Chạy `claude auth logout` rồi `claude auth login`. Nếu vẫn báo, xem `~/.claude/settings.json` có `apiKeyHelper` hay `ANTHROPIC_API_KEY` không |
| `doctor` báo OK nhưng chạy nền báo chưa đăng nhập | Có thể Keychain đang khóa. Mở `claude` một lần trong Terminal, chọn Always Allow nếu macOS hỏi |
| App báo mất kết nối | `./aura status`, rồi xem `data/aura.log` |
| Đổi phiên bản Python hoặc chuyển thư mục | Chạy lại `./aura install` |
