"""
Phone Audio Bridge — phần chạy trên PC (Windows).

Dùng micro và loa của điện thoại Android cho PC qua cáp USB-C, KHÔNG cần root.

  Micro điện thoại ──USB/adb──▶ PC ──▶ "CABLE Input" (VB-CABLE)  → app trên PC chọn "CABLE Output" làm micro
  Âm thanh PC (loopback) ──▶ PC ──USB/adb──▶ loa điện thoại

Chạy:  python phone_audio_bridge.py            (mặc định bật cả micro và loa)
       python phone_audio_bridge.py --list-devices
       python phone_audio_bridge.py --help
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import warnings

import numpy as np
import sounddevice as sd

PKG = "com.phoneaudiobridge"
MIC_PORT = 28200
SPK_PORT = 28201
RATE = 48000
CHUNK_FRAMES = 480  # 10 ms


def log(msg: str) -> None:
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


# --------------------------------------------------------------------------- ADB

def find_adb() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "platform-tools", "adb.exe"),
        os.path.join(here, "platform-tools", "adb"),
    ]
    on_path = shutil.which("adb")
    if on_path:
        candidates.append(on_path)
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(env):
            candidates.append(os.path.join(os.environ[env], "platform-tools", "adb.exe"))
    candidates.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk", "platform-tools", "adb.exe"))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    if os.name == "nt" and sys.stdin.isatty():
        ans = input("Chưa có adb. Tải 'SDK Platform-Tools' (~8 MB) từ dl.google.com về cạnh chương trình? [Y/n] ")
        if ans.strip().lower() in ("", "y", "yes", "c", "co", "có"):
            return download_platform_tools(here)
    sys.exit(
        "Không tìm thấy adb.\n"
        "Tải 'SDK Platform-Tools for Windows' từ trang Android Developers, giải nén thư mục\n"
        "'platform-tools' vào cạnh file này (pc\\platform-tools\\adb.exe) rồi chạy lại."
    )


def download_platform_tools(dest_dir: str) -> str:
    import io
    import urllib.request
    import zipfile
    url = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
    log("Đang tải platform-tools...")
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(dest_dir)  # tạo thư mục platform-tools/
    exe = os.path.join(dest_dir, "platform-tools", "adb.exe")
    if not os.path.isfile(exe):
        sys.exit("Tải xong nhưng không thấy adb.exe — hãy tải thủ công.")
    log("Đã tải adb.")
    return exe


class Adb:
    def __init__(self, exe: str, serial: str | None):
        self.exe = exe
        self.serial = serial

    def run(self, *args: str, timeout: float = 20) -> subprocess.CompletedProcess:
        cmd = [self.exe] + (["-s", self.serial] if self.serial else []) + list(args)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              creationflags=flags, encoding="utf-8", errors="replace")

    def state(self) -> str:
        try:
            r = self.run("get-state", timeout=5)
        except subprocess.TimeoutExpired:
            return "timeout"
        if r.returncode == 0:
            return r.stdout.strip()
        err = r.stderr.lower()
        if "unauthorized" in err:
            return "unauthorized"
        if "more than one" in err:
            return "multiple"
        return "none"


def wait_for_device(adb: Adb) -> None:
    last = None
    while True:
        st = adb.state()
        if st == "device":
            return
        if st != last:
            if st == "unauthorized":
                log("Điện thoại chưa cho phép gỡ lỗi USB — mở khóa màn hình và bấm 'Cho phép'.")
            elif st == "multiple":
                log("Có nhiều thiết bị. Chạy lại với --serial <mã>, xem mã bằng: adb devices")
            else:
                log("Đang chờ điện thoại (cắm cáp USB-C và bật Gỡ lỗi USB)...")
            last = st
        time.sleep(1)


def setup_phone(adb: Adb, apk: str | None) -> bool:
    r = adb.run("shell", "pm", "path", PKG)
    if "package:" not in r.stdout:
        if apk and os.path.isfile(apk):
            log(f"Đang cài app lên điện thoại: {apk}")
            r = adb.run("install", "-r", "-g", apk, timeout=120)
            if r.returncode != 0:
                log("Cài app thất bại: " + (r.stderr or r.stdout).strip())
                log("Trên Xiaomi/Redmi cần bật thêm 'Cài đặt qua USB' trong Tùy chọn nhà phát triển.")
                return False
        else:
            log("Điện thoại chưa cài app Phone Audio Bridge. Dùng --apk <đường dẫn app-debug.apk> để tự cài.")
            return False

    # Cấp quyền micro qua adb (được phép với quyền shell, không cần root)
    adb.run("shell", "pm", "grant", PKG, "android.permission.RECORD_AUDIO")
    adb.run("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")

    for port in (MIC_PORT, SPK_PORT):
        r = adb.run("forward", f"tcp:{port}", f"tcp:{port}")
        if r.returncode != 0:
            log(f"adb forward cổng {port} lỗi: {r.stderr.strip()}")
            return False

    # Mở app ở chế độ autostart: app bật dịch vụ rồi tự thu nhỏ.
    adb.run("shell", "am", "start", "-n", f"{PKG}/.MainActivity", "--ez", "autostart", "true")
    log("Đã kết nối điện thoại, đã bật app trên điện thoại.")
    return True


def device_monitor(adb: Adb, apk: str | None) -> None:
    """Luôn chạy nền: thiết lập lại mỗi khi rút/cắm lại cáp."""
    while True:
        wait_for_device(adb)
        if not setup_phone(adb, apk):
            time.sleep(5)
            continue
        while adb.state() == "device":
            time.sleep(2)
        log("Mất kết nối điện thoại (đã rút cáp?).")


# --------------------------------------------------------------------------- bộ đệm chống giật

class JitterBuffer:
    def __init__(self, frame_bytes: int, target_ms: int, max_ms: int):
        bps = RATE * frame_bytes // 1000
        self.frame = frame_bytes
        self.target = bps * target_ms // frame_bytes * frame_bytes
        self.max = bps * max_ms // frame_bytes * frame_bytes
        self.buf = bytearray()
        self.lock = threading.Lock()
        self.primed = False

    def push(self, data: bytes) -> None:
        with self.lock:
            self.buf += data
            if len(self.buf) > self.max:  # dồn quá nhiều -> bỏ bớt để giảm trễ
                drop = (len(self.buf) - self.target) // self.frame * self.frame
                del self.buf[:drop]

    def pull(self, n: int) -> bytes | None:
        with self.lock:
            if not self.primed:
                if len(self.buf) < self.target:
                    return None
                self.primed = True
            if len(self.buf) >= n:
                out = bytes(self.buf[:n])
                del self.buf[:n]
                return out
            k = len(self.buf) // self.frame * self.frame  # thiếu dữ liệu: phát phần có, đệm im lặng
            out = bytes(self.buf[:k]) + b"\0" * (n - k)
            del self.buf[:k]
            self.primed = False
            return out

    def clear(self) -> None:
        with self.lock:
            self.buf.clear()
            self.primed = False


# --------------------------------------------------------------------------- micro điện thoại -> PC

def find_output_devices(name_part: str) -> list[int]:
    """Các thiết bị phát có tên chứa name_part, xếp ưu tiên WASAPI (trễ thấp) -> DirectSound -> MME."""
    hostapis = sd.query_hostapis()
    order = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2}
    matches = []
    for i, d in enumerate(sd.query_devices()):
        api = hostapis[d["hostapi"]]["name"]
        if d["max_output_channels"] > 0 and api in order and name_part.lower() in d["name"].lower():
            matches.append((order[api], i))
    return [i for _, i in sorted(matches)]


def open_output_stream(name_part: str, callback) -> sd.RawOutputStream:
    """Mở và start stream; thử lần lượt từng host API, tự làm mới danh sách nếu thiết bị vừa thay đổi."""
    errors = []
    for attempt in range(2):
        if attempt:
            sd._terminate()  # làm mới danh sách thiết bị (chỉ số đổi khi cắm/rút tai nghe…)
            sd._initialize()
        for i in find_output_devices(name_part):
            try:
                s = sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", device=i,
                                       blocksize=CHUNK_FRAMES, latency="low", callback=callback)
                s.start()
                d = sd.query_devices(i)
                log(f"Micro điện thoại sẽ phát vào: {d['name']} ({sd.query_hostapis(d['hostapi'])['name']})")
                return s
            except Exception as e:
                errors.append(f"[{i}] {e}")
    if not errors:
        raise RuntimeError(f"Không tìm thấy thiết bị phát '{name_part}'. Đã cài VB-CABLE chưa? "
                           "Xem danh sách bằng --list-devices")
    raise RuntimeError("Không mở được thiết bị phát: " + " | ".join(errors[-3:]))


def open_mic_output(args, jb: JitterBuffer) -> sd.RawOutputStream:
    """Gọi ở LUỒNG CHÍNH: WASAPI của PortAudio không start được từ luồng phụ trên Windows."""
    def callback(outdata, frames, time_info, status):
        data = jb.pull(len(outdata))
        outdata[:] = data if data is not None else b"\0" * len(outdata)

    while True:
        try:
            return open_output_stream(args.mic_device, callback)
        except Exception as e:
            log(f"Micro: {e} — thử lại sau 3 giây")
            time.sleep(3)


def mic_worker(args, jb: JitterBuffer) -> None:
    """Luồng phụ: nhận PCM từ điện thoại và đẩy vào bộ đệm (stream đã mở sẵn ở luồng chính)."""
    mode = 1 if args.raw_mic else 0
    if True:
        connected = False
        while True:
            try:
                with socket.create_connection(("127.0.0.1", MIC_PORT), timeout=3) as s:
                    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    s.sendall(bytes([mode]))
                    s.settimeout(3)
                    while True:
                        data = s.recv(4096)
                        if not data:
                            raise ConnectionError("điện thoại đóng kết nối")
                        if not connected:
                            log("Micro: ĐÃ KẾT NỐI")
                            connected = True
                        jb.push(data)
            except (OSError, ConnectionError):
                jb.clear()
                if connected:
                    log("Micro: mất kết nối, đang thử lại...")
                    connected = False
                time.sleep(1)


# --------------------------------------------------------------------------- âm thanh PC -> loa điện thoại

def speaker_worker(args) -> None:
    # soundcard dùng COM trên Windows -> chạy ở luồng chính cho an toàn.
    import soundcard as sc
    warnings.filterwarnings("ignore", message=".*data discontinuity.*")

    def pick_source():
        if args.speaker_source:
            for m in sc.all_microphones(include_loopback=True):
                if m.isloopback and args.speaker_source.lower() in m.name.lower():
                    return m
            raise RuntimeError(f"Không tìm thấy nguồn loopback '{args.speaker_source}' (xem --list-devices)")
        spk = sc.default_speaker()
        if "cable" in spk.name.lower():
            log("CẢNH BÁO: loa mặc định của Windows đang là CABLE — đừng đặt CABLE làm loa mặc định, "
                "nếu không tiếng micro sẽ bị phát ngược lại.")
        return sc.get_microphone(id=str(spk.name), include_loopback=True)

    connected = False
    while True:
        try:
            src = pick_source()
            with socket.create_connection(("127.0.0.1", SPK_PORT), timeout=3) as s:
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                s.settimeout(3)
                with src.recorder(samplerate=RATE, channels=2, blocksize=CHUNK_FRAMES) as rec:
                    while True:
                        data = rec.record(numframes=CHUNK_FRAMES)  # float32 (N, 2)
                        if data.ndim == 1:
                            data = np.column_stack([data, data])
                        pcm = np.clip(data[:, :2] * args.speaker_gain, -1.0, 1.0)
                        s.sendall((pcm * 32767).astype("<i2").tobytes())
                        if not connected:
                            log(f"Loa: ĐÃ KẾT NỐI (đang phát lại '{src.name}')")
                            connected = True
        except (OSError, ConnectionError):
            if connected:
                log("Loa: mất kết nối, đang thử lại...")
                connected = False
            time.sleep(1)
        except RuntimeError as e:
            log(f"Loa: {e}")
            time.sleep(5)


# --------------------------------------------------------------------------- main

def list_devices() -> None:
    print("== Thiết bị phát (dùng cho --mic-device) ==")
    hostapis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0:
            print(f"  [{i}] {d['name']}  ({hostapis[d['hostapi']]['name']})")
    try:
        import soundcard as sc
        print("\n== Nguồn loopback (dùng cho --speaker-source) ==")
        for m in sc.all_microphones(include_loopback=True):
            if m.isloopback:
                print(f"  {m.name}")
    except Exception as e:
        print(f"(không liệt kê được loopback: {e})")


def main() -> None:
    p = argparse.ArgumentParser(description="Dùng micro + loa điện thoại Android cho PC qua USB (không cần root).")
    p.add_argument("--serial", help="mã thiết bị adb nếu cắm nhiều điện thoại")
    p.add_argument("--apk", help="đường dẫn APK để tự cài nếu điện thoại chưa có app")
    p.add_argument("--no-mic", action="store_true", help="không dùng micro điện thoại")
    p.add_argument("--no-speaker", action="store_true", help="không phát âm thanh PC ra loa điện thoại")
    p.add_argument("--mic-device", default="CABLE Input",
                   help="thiết bị phát nhận tiếng micro (mặc định: 'CABLE Input' của VB-CABLE)")
    p.add_argument("--raw-mic", action="store_true",
                   help="micro thô chất lượng cao (tắt khử vọng/khử ồn của điện thoại)")
    p.add_argument("--speaker-source", help="thiết bị PC cần thu lại (mặc định: loa mặc định của Windows)")
    p.add_argument("--speaker-gain", type=float, default=1.0, help="hệ số âm lượng loa (mặc định 1.0)")
    p.add_argument("--buffer-ms", type=int, default=40, help="bộ đệm micro (ms), tăng nếu bị rè/giật")
    p.add_argument("--list-devices", action="store_true", help="liệt kê thiết bị âm thanh rồi thoát")
    args = p.parse_args()

    if args.list_devices:
        list_devices()
        return
    if args.no_mic and args.no_speaker:
        sys.exit("Đã tắt cả micro và loa — không có gì để làm.")

    if not args.apk:  # bản phát hành để sẵn APK cạnh chương trình
        bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PhoneAudioBridge.apk")
        if os.path.isfile(bundled):
            args.apk = bundled

    adb = Adb(find_adb(), args.serial)
    log(f"adb: {adb.exe}")
    threading.Thread(target=device_monitor, args=(adb, args.apk), daemon=True).start()

    mic_stream = None
    if not args.no_mic:
        jb = JitterBuffer(2, args.buffer_ms, args.buffer_ms * 4)
        mic_stream = open_mic_output(args, jb)
        threading.Thread(target=mic_worker, args=(args, jb), daemon=True).start()

    log("Đang chạy. Nhấn Ctrl+C để thoát.")
    try:
        if args.no_speaker:
            while True:
                time.sleep(1)
        else:
            speaker_worker(args)
    except KeyboardInterrupt:
        pass
    finally:
        if mic_stream is not None:
            mic_stream.close()
        try:
            for port in (MIC_PORT, SPK_PORT):
                adb.run("forward", "--remove", f"tcp:{port}", timeout=5)
        except Exception:
            pass
        log("Đã thoát.")


if __name__ == "__main__":
    main()
