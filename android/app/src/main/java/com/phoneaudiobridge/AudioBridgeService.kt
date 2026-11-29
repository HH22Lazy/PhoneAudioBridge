package com.phoneaudiobridge

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AudioEffect
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.NoiseSuppressor
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import java.io.DataInputStream
import java.io.IOException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import kotlin.concurrent.thread
import kotlin.math.max

/**
 * Dịch vụ chạy nền (foreground) mở 2 cổng TCP trên localhost của điện thoại:
 *  - MIC_PORT : điện thoại gửi âm thanh micro (PCM 16-bit, 48 kHz, mono) lên PC.
 *  - SPK_PORT : PC gửi âm thanh (PCM 16-bit, 48 kHz, stereo) xuống để phát ra loa điện thoại.
 *
 * PC truy cập 2 cổng này qua cáp USB bằng `adb forward` — không cần root, không cần Wi-Fi.
 */
class AudioBridgeService : Service() {

    companion object {
        private const val TAG = "AudioBridge"
        const val MIC_PORT = 28200
        const val SPK_PORT = 28201
        const val SAMPLE_RATE = 48000
        const val ACTION_STOP = "com.phoneaudiobridge.STOP"

        private const val CHANNEL_ID = "bridge"
        private const val NOTIF_ID = 1

        // 10 ms âm thanh mỗi gói
        private const val MIC_CHUNK_BYTES = SAMPLE_RATE / 100 * 2       // mono 16-bit
        private const val SPK_CHUNK_BYTES = SAMPLE_RATE / 100 * 4       // stereo 16-bit
        // Nếu dữ liệu loa dồn quá 150 ms (do lệch xung nhịp PC/điện thoại) thì bỏ bớt để giữ độ trễ thấp
        private const val SPK_MAX_BACKLOG = SAMPLE_RATE * 4 * 150 / 1000

        @Volatile var running = false
            private set
        @Volatile var micConnected = false
            private set
        @Volatile var speakerConnected = false
            private set
        @Volatile var lastError: String? = null
            private set

        /** Activity đăng ký để cập nhật giao diện khi trạng thái đổi. */
        @Volatile var onStateChanged: (() -> Unit)? = null
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var micServer: ServerSocket? = null
    private var spkServer: ServerSocket? = null
    @Volatile private var micSocket: Socket? = null
    @Volatile private var spkSocket: Socket? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (running) return START_NOT_STICKY

        startInForeground()
        running = true
        lastError = null

        wakeLock = (getSystemService(POWER_SERVICE) as PowerManager)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PhoneAudioBridge::audio")
            .apply { setReferenceCounted(false); acquire() }

        try {
            micServer = openServer(MIC_PORT)
            spkServer = openServer(SPK_PORT)
        } catch (e: IOException) {
            lastError = "Không mở được cổng: ${e.message}"
            Log.e(TAG, "bind failed", e)
            notifyState()
            stopSelf()
            return START_NOT_STICKY
        }

        thread(name = "mic-server", isDaemon = true) { serveLoop(micServer!!, isMic = true) }
        thread(name = "spk-server", isDaemon = true) { serveLoop(spkServer!!, isMic = false) }
        notifyState()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        running = false
        runCatching { micServer?.close() }
        runCatching { spkServer?.close() }
        runCatching { micSocket?.close() }
        runCatching { spkSocket?.close() }
        wakeLock?.let { if (it.isHeld) it.release() }
        notifyState()
        super.onDestroy()
    }

    // ---------------------------------------------------------------- mạng

    private fun openServer(port: Int): ServerSocket = ServerSocket().apply {
        reuseAddress = true
        // Chỉ nghe trên 127.0.0.1: chỉ adb (qua USB) mới kết nối được, mạng Wi-Fi không truy cập được.
        bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"), port), 1)
    }

    private fun serveLoop(server: ServerSocket, isMic: Boolean) {
        while (running) {
            val sock = try {
                server.accept()
            } catch (e: IOException) {
                break // server đã đóng
            }
            try {
                sock.tcpNoDelay = true
                if (isMic) {
                    micSocket = sock; micConnected = true; notifyState()
                    streamMic(sock)
                } else {
                    spkSocket = sock; speakerConnected = true; notifyState()
                    streamSpeaker(sock)
                }
            } catch (e: Exception) {
                Log.i(TAG, "${if (isMic) "mic" else "speaker"} client ended: ${e.message}")
            } finally {
                runCatching { sock.close() }
                if (isMic) micConnected = false else speakerConnected = false
                notifyState()
            }
        }
    }

    // ---------------------------------------------------------------- micro -> PC

    @SuppressLint("MissingPermission") // quyền đã được kiểm tra ở MainActivity trước khi start service
    private fun streamMic(sock: Socket) {
        // Byte đầu tiên PC gửi: 0 = chế độ đàm thoại (khử vọng/ồn), 1 = micro thô (chất lượng cao)
        sock.soTimeout = 3000
        val mode = try { sock.getInputStream().read() } catch (e: IOException) { 0 }
        sock.soTimeout = 0
        val source = if (mode == 1) MediaRecorder.AudioSource.MIC
                     else MediaRecorder.AudioSource.VOICE_COMMUNICATION

        val minBuf = AudioRecord.getMinBufferSize(
            SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT
        )
        val rec = AudioRecord(
            source, SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, max(minBuf, MIC_CHUNK_BYTES * 8)
        )
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            lastError = "Không mở được micro (app khác đang dùng hoặc thiếu quyền)"
            notifyState()
            throw IOException(lastError)
        }

        val effects = mutableListOf<AudioEffect>()
        if (mode != 1) {
            val sid = rec.audioSessionId
            if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(sid)?.let { it.enabled = true; effects += it }
            if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(sid)?.let { it.enabled = true; effects += it }
            if (AutomaticGainControl.isAvailable()) AutomaticGainControl.create(sid)?.let { it.enabled = true; effects += it }
        }

        val out = sock.getOutputStream()
        val buf = ByteArray(MIC_CHUNK_BYTES)
        try {
            rec.startRecording()
            lastError = null
            while (running) {
                val n = rec.read(buf, 0, buf.size)
                if (n > 0) out.write(buf, 0, n)
                else if (n < 0) throw IOException("AudioRecord.read lỗi $n")
            }
        } finally {
            runCatching { rec.stop() }
            rec.release()
            effects.forEach { runCatching { it.release() } }
        }
    }

    // ---------------------------------------------------------------- PC -> loa

    private fun streamSpeaker(sock: Socket) {
        val minBuf = AudioTrack.getMinBufferSize(
            SAMPLE_RATE, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT
        )
        val track = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setSampleRate(SAMPLE_RATE)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                    .build()
            )
            .setBufferSizeInBytes(max(minBuf, SPK_CHUNK_BYTES * 6))
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
            .build()

        val input = DataInputStream(sock.getInputStream().buffered(SPK_CHUNK_BYTES * 4))
        val buf = ByteArray(SPK_CHUNK_BYTES)
        try {
            track.play()
            while (running) {
                input.readFully(buf) // ném EOFException khi PC ngắt kết nối
                val backlog = input.available()
                if (backlog > SPK_MAX_BACKLOG) {
                    // bỏ phần dư (giữ đúng biên frame) để độ trễ không tăng dần
                    val drop = (backlog - SPK_CHUNK_BYTES * 2) / SPK_CHUNK_BYTES * SPK_CHUNK_BYTES
                    input.skipBytes(drop)
                }
                track.write(buf, 0, buf.size)
            }
        } finally {
            runCatching { track.stop() }
            track.release()
        }
    }

    // ---------------------------------------------------------------- thông báo / trạng thái

    private fun startInForeground() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Phone Audio Bridge", NotificationManager.IMPORTANCE_LOW)
        )
        val stopIntent = PendingIntent.getService(
            this, 0,
            Intent(this, AudioBridgeService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        val openIntent = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Đang làm micro + loa cho PC")
            .setContentText("Kết nối qua cáp USB (ADB)")
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(Notification.Action.Builder(null, "Dừng", stopIntent).build())
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIF_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE or
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
            )
        } else {
            startForeground(NOTIF_ID, notification)
        }
    }

    private fun notifyState() {
        mainHandler.post { onStateChanged?.invoke() }
    }
}
