# Phone Audio Bridge

> Let's say: you just bought a PC but don't have money left for speakers and a microphone. Then this would be a temporary solution. I did this with Claude.

Turn your Android phone into a **microphone** and **speaker** for your Windows PC over a **USB cable**. **No root** and no Wi-Fi required.

- Phone microphone -> PC microphone (works in Discord, Zoom, Google Meet, OBS, and so on)
- PC audio -> plays on the phone speaker
- Plug and play: installs the app, grants permissions, and reconnects automatically when you unplug and replug the cable
- Audio only travels over the USB cable and is never sent over the network

> Requirements: Windows 10/11 64-bit, Android 8.0 or newer, and a USB cable that **supports data transfer** (not a charge-only cable).

---

## Quick start

### Step 1: Install two things on your PC (one time)

1. **Python 3.11+**: download from [python.org/downloads](https://www.python.org/downloads/).
   During setup, check **"Add python.exe to PATH"**.
2. **VB-CABLE** (free virtual microphone): download from [vb-audio.com/Cable](https://vb-audio.com/Cable/).
   - Extract the zip file first (do **not** run the installer from inside the zip).
   - Right-click `VBCABLE_Setup_x64.exe` > **Run as administrator** > **Install Driver**.
   - **Restart your PC.**

### Step 2: Download Phone Audio Bridge

Go to the [**Releases**](../../releases/latest) page, download **`PhoneAudioBridge-PC.zip`**, and extract it to any folder.
The Android app (`PhoneAudioBridge.apk`) is already included.

### Step 3: Enable USB debugging on your phone (one time)

1. **Settings > About phone**: tap **Build number** 7 times (on Xiaomi, tap **HyperOS / MIUI version**).
2. **Settings > Developer options**: turn on **USB debugging**.
   - Xiaomi / Redmi / POCO: also turn on **Install via USB**.
3. Plug the cable into your PC and tap **Allow** on the phone (check *Always allow from this computer*).
   If asked for a USB mode, choose **File transfer**.

### Step 4: Run

Double-click **`run.bat`**.

- The first run takes 1-2 minutes to install libraries, and asks to download **adb** (about 8 MB). Type `Y` and press Enter.
- The program installs the app on your phone and connects. When you see `Mic: CONNECTED` and `Speaker: CONNECTED`, you are done.

### Step 5: Select the microphone in your apps

In Discord / Zoom / Meet and other apps, set **Microphone = `CABLE Output (VB-Audio Virtual Cable)`**.
PC audio plays on the phone speaker automatically.

The `run.bat` window must stay open while you use the phone as mic/speaker. Minimize it, do not close it.
To stop: close the `run.bat` window (or press Ctrl+C), or tap **Stop** in the notification on your phone.

### Optional: start automatically with Windows

Double-click **`autostart.bat`** once. From then on, Phone Audio Bridge starts minimized every time you
sign in to Windows; just plug in the phone and it connects by itself. To turn it off, run `autostart.bat off`
from a command prompt (or delete "Phone Audio Bridge" from the folder opened by `Win+R` -> `shell:startup`).

---

## Options

Run from a command prompt: `run.bat <options>`

| Option | Description |
|---|---|
| `--no-mic` / `--no-speaker` | Use only the speaker / only the microphone |
| `--raw-mic` | Raw, high-quality microphone (echo cancellation and noise suppression off). Good for recording or singing |
| `--speaker-source "Name"` | Capture audio from a different device instead of the default speaker |
| `--speaker-gain 1.5` | Raise or lower the phone speaker volume |
| `--buffer-ms 80` | Larger microphone buffer if audio crackles or stutters (adds latency) |
| `--serial ABC123` | Choose a phone when several are connected |
| `--list-devices` | List audio devices |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Stuck at `Waiting for phone...` | Try another cable (many are charge-only), use a USB port on the back of the PC, choose **File transfer** mode, check that USB debugging is on |
| `unauthorized` | Unlock the phone and tap **Allow** in the USB debugging prompt |
| `No output device matching 'CABLE Input'` | VB-CABLE is not installed, or the PC has not been restarted since installing it |
| App install fails on Xiaomi | Turn on **Install via USB** in Developer options |
| Disconnects after a while | Settings > Apps > Phone Audio Bridge > Battery saver > **No restrictions** |
| No sound on the PC after installing VB-CABLE | Windows set CABLE as the default speaker. Go to **Settings > Sound** and pick your real speaker again |
| Microphone is silent | Another app on the phone (a call, a voice recorder) is using the microphone |

**Want sound only on the phone, not on the PC speakers?** Set the default output to an unused device (for example, the HDMI
output of a monitor without speakers), or install VB-CABLE A+B and use `--speaker-source "CABLE-A Input"`.
Do **not** set `CABLE Input` as the default speaker.

Latency is about 50-120 ms: fine for calls, meetings, and games, but not for monitoring a musical instrument.

---

## How it works

```
 Phone                                      USB (adb forward)                PC
 Mic     -> AudioRecord -> 127.0.0.1:28200 ------------------------> phone_audio_bridge.py -> CABLE Input
 Speaker <- AudioTrack  <- 127.0.0.1:28201 <------------------------ loopback of the Windows default speaker
```

The Android app only uses public APIs (`AudioRecord`, `AudioTrack`, a foreground service) and only listens on the phone's
`127.0.0.1`. The PC connects through `adb forward` (USB debugging), so no root is needed and the ports are not reachable over Wi-Fi.

Format: 16-bit PCM at 48 kHz. Microphone is mono, speaker is stereo, 10 ms packets.

## Building from source

| Folder | Contents |
|---|---|
| `android/` | Android app (Kotlin, minSdk 26, no third-party libraries) |
| `pc/` | PC program (Python: `numpy`, `sounddevice`, `soundcard`) |
| `.github/workflows/release.yml` | Builds the APK and PC package when a `v*` tag is pushed |

**Android app**: open `android/` in Android Studio, or build from the command line (requires JDK 17 and Android SDK 34):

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

**Releasing a new version:** run `git tag v1.2.0` and then `git push origin v1.2.0`. GitHub Actions creates a Release with
`PhoneAudioBridge.apk` and `PhoneAudioBridge-PC.zip`.

## License

Project source code: [MIT](LICENSE).
VB-CABLE and Android Platform-Tools are third-party software and are **not** included in this repository. Download them from their official websites.
