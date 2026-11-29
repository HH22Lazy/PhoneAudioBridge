# Phone Audio Bridge

> Let's say: you just bought a PC but don't have money left for speakers and a microphone. Then this would be a temporary solution. I did this with Claude.

Biến điện thoại Android thành **micro** và **loa** cho PC Windows qua cáp **USB** — **không cần root**, không cần Wi-Fi.

- 🎙️ Micro điện thoại → micro trên PC (dùng được trong Discord, Zalo, Zoom, Google Meet, OBS…)
- 🔊 Âm thanh PC → phát ra loa điện thoại
- 🔌 Cắm là chạy: tự cài app, tự cấp quyền, tự kết nối lại khi rút/cắm cáp
- 🔒 Âm thanh chỉ đi qua cáp USB, không gửi lên mạng

> Yêu cầu: Windows 10/11 64-bit · Android 8.0 trở lên · cáp USB **có truyền dữ liệu** (không phải cáp chỉ sạc)

---

## 🚀 Hướng dẫn nhanh (cho người dùng)

### Bước 1 — Cài 2 thứ trên PC (một lần)

1. **Python 3.11+**: tải tại [python.org/downloads](https://www.python.org/downloads/).
   Khi cài nhớ tick **“Add python.exe to PATH”**.
2. **VB-CABLE** (micro ảo, miễn phí): tải tại [vb-audio.com/Cable](https://vb-audio.com/Cable/).
   - Giải nén file zip (**không** chạy trực tiếp trong zip).
   - Chuột phải `VBCABLE_Setup_x64.exe` → **Run as administrator** → **Install Driver**.
   - **Khởi động lại máy.**

### Bước 2 — Tải Phone Audio Bridge

Vào trang [**Releases**](../../releases/latest) và tải **`PhoneAudioBridge-PC.zip`**, rồi giải nén ra một thư mục bất kỳ.
(Trong đó đã có sẵn file app Android `PhoneAudioBridge.apk`.)

### Bước 3 — Bật Gỡ lỗi USB trên điện thoại (một lần)

1. **Cài đặt ▸ Thông tin điện thoại** → bấm 7 lần vào **Số hiệu bản tạo** (Build number) / **Phiên bản HyperOS / MIUI** trên Xiaomi.
2. **Cài đặt ▸ Tùy chọn nhà phát triển** → bật **Gỡ lỗi USB**.
   - Xiaomi / Redmi / POCO: bật thêm **Cài đặt qua USB**.
3. Cắm cáp vào PC → trên điện thoại bấm **Cho phép** (tick *Luôn cho phép từ máy tính này*).
   Nếu được hỏi chế độ USB, chọn **Truyền tệp**.

### Bước 4 — Chạy

Bấm đúp **`run.bat`**.

- Lần đầu sẽ mất 1–2 phút để cài thư viện, và hỏi tải **adb** (~8 MB) — gõ `Y` rồi Enter.
- Chương trình tự cài app lên điện thoại và kết nối. Khi thấy `Micro: ĐÃ KẾT NỐI` và `Loa: ĐÃ KẾT NỐI` là xong.

### Bước 5 — Chọn micro trong ứng dụng

Trong Discord / Zalo / Zoom / Meet… chọn **Microphone = `CABLE Output (VB-Audio Virtual Cable)`**.
Âm thanh PC sẽ tự phát ra loa điện thoại.

Tắt: đóng cửa sổ `run.bat` (hoặc Ctrl+C), hoặc bấm **Dừng** trong thông báo trên điện thoại.

---

## ⚙️ Tùy chọn

Chạy trong cửa sổ dòng lệnh: `run.bat <tùy chọn>`

| Tùy chọn | Ý nghĩa |
|---|---|
| `--no-mic` / `--no-speaker` | Chỉ dùng loa / chỉ dùng micro |
| `--raw-mic` | Micro thô chất lượng cao (tắt khử vọng, khử ồn) — dùng khi thu âm, hát |
| `--speaker-source "Tên"` | Lấy âm thanh từ thiết bị khác thay vì loa mặc định |
| `--speaker-gain 1.5` | Tăng/giảm âm lượng loa điện thoại |
| `--buffer-ms 80` | Tăng bộ đệm nếu micro bị rè/giật (đổi lại trễ hơn) |
| `--serial ABC123` | Chọn máy khi cắm nhiều điện thoại |
| `--list-devices` | Liệt kê thiết bị âm thanh |

---

## ❓ Xử lý sự cố

| Hiện tượng | Cách khắc phục |
|---|---|
| `Đang chờ điện thoại...` mãi | Đổi cáp (nhiều cáp chỉ sạc), cắm cổng USB sau thùng máy, chọn chế độ **Truyền tệp**, kiểm tra Gỡ lỗi USB |
| `unauthorized` | Mở khóa điện thoại, bấm **Cho phép** trong hộp thoại gỡ lỗi USB |
| `Không tìm thấy thiết bị phát 'CABLE Input'` | Chưa cài VB-CABLE hoặc chưa khởi động lại máy |
| Cài app thất bại trên Xiaomi | Bật **Cài đặt qua USB** trong Tùy chọn nhà phát triển |
| Bị ngắt sau một lúc | Cài đặt ▸ Ứng dụng ▸ Phone Audio Bridge ▸ Tiết kiệm pin ▸ **Không hạn chế** |
| Không nghe được gì trên PC sau khi cài VB-CABLE | Windows tự chọn CABLE làm loa mặc định — vào **Settings ▸ Sound** chọn lại loa thật |
| Micro im lặng | App khác trên điện thoại (gọi điện, ghi âm) đang giữ micro |

**Chỉ muốn nghe ở điện thoại, không ra loa PC?** Đặt loa mặc định là một đầu ra không dùng (VD: HDMI màn hình không loa),
hoặc cài thêm VB-CABLE A+B và dùng `--speaker-source "CABLE-A Input"`. **Đừng** đặt `CABLE Input` làm loa mặc định.

Độ trễ khoảng 50–120 ms — đủ cho gọi điện, họp, chơi game; không phù hợp để monitor nhạc cụ.

---

## 🛠️ Cách hoạt động

```
 Điện thoại                                USB (adb forward)                 PC
 Micro ─▶ AudioRecord ─▶ 127.0.0.1:28200 ───────────────────────▶ phone_audio_bridge.py ─▶ CABLE Input
 Loa   ◀─ AudioTrack  ◀─ 127.0.0.1:28201 ◀─────────────────────── loopback loa mặc định Windows
```

App Android chỉ dùng API công khai (`AudioRecord`, `AudioTrack`, foreground service) và chỉ nghe trên `127.0.0.1`
của điện thoại. PC kết nối qua `adb forward` (Gỡ lỗi USB) — vì vậy không cần root và mạng Wi-Fi không truy cập được.

Định dạng: PCM 16-bit 48 kHz — micro mono, loa stereo, gói 10 ms.

## 👩‍💻 Build từ mã nguồn

| Thư mục | Nội dung |
|---|---|
| `android/` | App Android (Kotlin, minSdk 26, không thư viện ngoài) |
| `pc/` | Chương trình PC (Python: `numpy`, `sounddevice`, `soundcard`) |
| `.github/workflows/release.yml` | Tự build APK + gói PC khi đẩy tag `v*` |

**App Android** — mở `android/` bằng Android Studio, hoặc dòng lệnh (cần JDK 17 + Android SDK 34):

```powershell
cd android
.\gradlew.bat assembleDebug
```

**PC:**

```powershell
cd pc
py -3 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python phone_audio_bridge.py --apk ..\android\app\build\outputs\apk\debug\app-debug.apk
```

**Phát hành bản mới:** `git tag v1.0.0` rồi `git push origin v1.0.0` → GitHub Actions tự tạo Release có
`PhoneAudioBridge.apk` và `PhoneAudioBridge-PC.zip`.

## 📄 Giấy phép

Mã nguồn dự án: [MIT](LICENSE).
VB-CABLE và Android Platform-Tools là phần mềm của bên thứ ba, **không** đi kèm repo — người dùng tự tải từ trang chính thức.
