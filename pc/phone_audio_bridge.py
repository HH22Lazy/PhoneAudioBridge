"""
Phone Audio Bridge - PC side (Windows).

Use an Android phone's microphone and speaker for your PC over a USB cable. No root required.

  Phone mic --USB/adb--> PC --> "CABLE Input" (VB-CABLE) -> apps on the PC select "CABLE Output" as the mic
  PC audio (loopback) --> PC --USB/adb--> phone speaker

Usage:  python phone_audio_bridge.py            (mic and speaker are both enabled by default)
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
INSTANCE_LOCK_PORT = 28299  # held while running so a second copy can detect the first
_instance_lock = None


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
        ans = input("adb not found. Download 'SDK Platform-Tools' (~8 MB) from dl.google.com next to this program? [Y/n] ")
        if ans.strip().lower() in ("", "y", "yes"):
            return download_platform_tools(here)
    sys.exit(
        "adb not found.\n"
        "Download 'SDK Platform-Tools for Windows' from the Android Developers site and extract the\n"
        "'platform-tools' folder next to this file (pc\\platform-tools\\adb.exe), then run again."
    )


def download_platform_tools(dest_dir: str) -> str:
    import io
    import urllib.request
    import zipfile
    url = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
    log("Downloading platform-tools...")
    with urllib.request.urlopen(url, timeout=60) as r:
        data = r.read()
    target = os.path.join(dest_dir, "platform-tools")
    # A leftover platform-tools entry without adb (broken link/junction or half-extracted folder) blocks extraction
    if os.path.lexists(target):
        if os.path.islink(target) or getattr(os.path, "isjunction", lambda p: False)(target):
            os.unlink(target) if os.path.islink(target) else os.rmdir(target)
        elif os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        else:
            os.remove(target)
        if os.path.lexists(target):
            try:
                os.rmdir(target)  # Windows junctions on older Python versions
            except OSError:
                pass
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(dest_dir)  # creates the platform-tools/ folder
    exe = os.path.join(target, "adb.exe")
    if not os.path.isfile(exe):
        sys.exit("Download finished but adb.exe was not found. Please download it manually.")
    log("adb downloaded.")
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
                log("The phone has not allowed USB debugging yet. Unlock the screen and tap 'Allow'.")
            elif st == "multiple":
                log("Several devices are connected. Run again with --serial <id> (see the ids with: adb devices)")
            else:
                log("Waiting for phone (plug in the USB cable and enable USB debugging)...")
            last = st
        time.sleep(1)


def setup_phone(adb: Adb, apk: str | None) -> bool:
    r = adb.run("shell", "pm", "path", PKG)
    if "package:" not in r.stdout:
        if apk and os.path.isfile(apk):
            log(f"Installing the app on the phone: {apk}")
            r = adb.run("install", "-r", "-g", apk, timeout=120)
            if r.returncode != 0:
                log("App install failed: " + (r.stderr or r.stdout).strip())
                log("On Xiaomi/Redmi, also enable 'Install via USB' in Developer options.")
                return False
        else:
            log("The Phone Audio Bridge app is not installed. Use --apk <path to app-debug.apk> to install it.")
            return False

    # Grant the microphone permission through adb (allowed with shell rights, no root needed)
    adb.run("shell", "pm", "grant", PKG, "android.permission.RECORD_AUDIO")
    adb.run("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS")

    for port in (MIC_PORT, SPK_PORT):
        r = adb.run("forward", f"tcp:{port}", f"tcp:{port}")
        if r.returncode != 0:
            log(f"adb forward for port {port} failed: {r.stderr.strip()}")
            return False

    # Open the app in autostart mode: it starts the service and then moves to the background.
    adb.run("shell", "am", "start", "-n", f"{PKG}/.MainActivity", "--ez", "autostart", "true")
    log("Phone connected, app started on the phone.")
    return True


def device_monitor(adb: Adb, apk: str | None) -> None:
    """Runs in the background: sets everything up again whenever the cable is replugged."""
    while True:
        wait_for_device(adb)
        if not setup_phone(adb, apk):
            time.sleep(5)
            continue
        while adb.state() == "device":
            time.sleep(2)
        log("Lost connection to the phone (cable unplugged?).")


# --------------------------------------------------------------------------- jitter buffer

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
            if len(self.buf) > self.max:  # too much queued up -> drop some to keep latency low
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
            k = len(self.buf) // self.frame * self.frame  # underrun: play what we have, pad with silence
            out = bytes(self.buf[:k]) + b"\0" * (n - k)
            del self.buf[:k]
            self.primed = False
            return out

    def clear(self) -> None:
        with self.lock:
            self.buf.clear()
            self.primed = False


# --------------------------------------------------------------------------- phone mic -> PC

def find_output_devices(name_part: str) -> list[int]:
    """Output devices whose name contains name_part, preferring WASAPI (low latency) -> DirectSound -> MME."""
    hostapis = sd.query_hostapis()
    order = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2}
    matches = []
    for i, d in enumerate(sd.query_devices()):
        api = hostapis[d["hostapi"]]["name"]
        if d["max_output_channels"] > 0 and api in order and name_part.lower() in d["name"].lower():
            matches.append((order[api], i))
    return [i for _, i in sorted(matches)]


def open_output_stream(name_part: str, callback) -> sd.RawOutputStream:
    """Open and start the stream, trying each host API in turn; refresh the device list if devices changed."""
    errors = []
    for attempt in range(2):
        if attempt:
            sd._terminate()  # refresh the device list (indexes change when headphones are plugged in, etc.)
            sd._initialize()
        for i in find_output_devices(name_part):
            try:
                s = sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", device=i,
                                       blocksize=CHUNK_FRAMES, latency="low", callback=callback)
                s.start()
                d = sd.query_devices(i)
                log(f"Phone mic will play into: {d['name']} ({sd.query_hostapis(d['hostapi'])['name']})")
                return s
            except Exception as e:
                errors.append(f"[{i}] {e}")
    if not errors:
        raise RuntimeError(f"No output device matching '{name_part}'. Is VB-CABLE installed? "
                           "See the list with --list-devices")
    raise RuntimeError("Could not open the output device: " + " | ".join(errors[-3:]))


def open_mic_output(args, jb: JitterBuffer) -> sd.RawOutputStream:
    """Call on the MAIN THREAD: PortAudio's WASAPI cannot start streams from worker threads on Windows."""
    def callback(outdata, frames, time_info, status):
        data = jb.pull(len(outdata))
        outdata[:] = data if data is not None else b"\0" * len(outdata)

    while True:
        try:
            return open_output_stream(args.mic_device, callback)
        except Exception as e:
            log(f"Mic: {e}. Retrying in 3 seconds")
            time.sleep(3)


def mic_worker(args, jb: JitterBuffer) -> None:
    """Worker thread: receives PCM from the phone and pushes it into the buffer (the stream is opened on the main thread)."""
    mode = 1 if args.raw_mic else 0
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
                        raise ConnectionError("phone closed the connection")
                    if not connected:
                        log("Mic: CONNECTED")
                        connected = True
                    jb.push(data)
        except (OSError, ConnectionError):
            jb.clear()
            if connected:
                log("Mic: disconnected, retrying...")
                connected = False
            time.sleep(1)


# --------------------------------------------------------------------------- PC audio -> phone speaker

def speaker_worker(args) -> None:
    # soundcard uses COM on Windows -> run it on the main thread to be safe.
    import soundcard as sc
    warnings.filterwarnings("ignore", message=".*data discontinuity.*")

    def pick_source():
        if args.speaker_source:
            for m in sc.all_microphones(include_loopback=True):
                if m.isloopback and args.speaker_source.lower() in m.name.lower():
                    return m
            raise RuntimeError(f"Loopback source '{args.speaker_source}' not found (see --list-devices)")
        spk = sc.default_speaker()
        if "cable" in spk.name.lower():
            log("WARNING: the Windows default speaker is CABLE. Do not set CABLE as the default speaker, "
                "or the microphone audio will be played back into it.")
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
                            log(f"Speaker: CONNECTED (playing back '{src.name}')")
                            connected = True
        except (OSError, ConnectionError):
            if connected:
                log("Speaker: disconnected, retrying...")
                connected = False
            time.sleep(1)
        except RuntimeError as e:
            log(f"Speaker: {e}")
            time.sleep(5)


# --------------------------------------------------------------------------- main

def list_devices() -> None:
    print("== Output devices (for --mic-device) ==")
    hostapis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d["max_output_channels"] > 0:
            print(f"  [{i}] {d['name']}  ({hostapis[d['hostapi']]['name']})")
    try:
        import soundcard as sc
        print("\n== Loopback sources (for --speaker-source) ==")
        for m in sc.all_microphones(include_loopback=True):
            if m.isloopback:
                print(f"  {m.name}")
    except Exception as e:
        print(f"(could not list loopback sources: {e})")


def main() -> None:
    p = argparse.ArgumentParser(description="Use an Android phone's mic and speaker for your PC over USB (no root).")
    p.add_argument("--serial", help="adb device id when several phones are connected")
    p.add_argument("--apk", help="path to the APK to install if the phone does not have the app yet")
    p.add_argument("--no-mic", action="store_true", help="do not use the phone microphone")
    p.add_argument("--no-speaker", action="store_true", help="do not play PC audio on the phone speaker")
    p.add_argument("--mic-device", default="CABLE Input",
                   help="output device that receives the mic audio (default: VB-CABLE's 'CABLE Input')")
    p.add_argument("--raw-mic", action="store_true",
                   help="raw high-quality mic (turns off the phone's echo cancellation and noise suppression)")
    p.add_argument("--speaker-source", help="PC device to capture (default: the Windows default speaker)")
    p.add_argument("--speaker-gain", type=float, default=1.0, help="speaker volume multiplier (default 1.0)")
    p.add_argument("--buffer-ms", type=int, default=40, help="mic buffer in ms; increase if audio crackles or stutters")
    p.add_argument("--list-devices", action="store_true", help="list audio devices and exit")
    args = p.parse_args()

    if args.list_devices:
        list_devices()
        return
    if args.no_mic and args.no_speaker:
        sys.exit("Both mic and speaker are disabled. Nothing to do.")

    if not args.apk:  # release packages ship the APK next to the program
        bundled = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PhoneAudioBridge.apk")
        if os.path.isfile(bundled):
            args.apk = bundled

    # Only one copy may run (e.g. autostart is on and run.bat is opened again by hand)
    global _instance_lock
    _instance_lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _instance_lock.bind(("127.0.0.1", INSTANCE_LOCK_PORT))
    except OSError:
        sys.exit("Phone Audio Bridge is already running (look for its window on the taskbar).")

    adb = Adb(find_adb(), args.serial)
    log(f"adb: {adb.exe}")
    threading.Thread(target=device_monitor, args=(adb, args.apk), daemon=True).start()

    mic_stream = None
    if not args.no_mic:
        jb = JitterBuffer(2, args.buffer_ms, args.buffer_ms * 4)
        mic_stream = open_mic_output(args, jb)
        threading.Thread(target=mic_worker, args=(args, jb), daemon=True).start()

    log("Running. Press Ctrl+C to quit.")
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
        log("Exited.")


if __name__ == "__main__":
    main()
