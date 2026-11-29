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
 * Foreground service that opens 2 TCP ports on the phone's localhost:
 *  - MIC_PORT : the phone sends microphone audio (16-bit PCM, 48 kHz, mono) to the PC.
 *  - SPK_PORT : the PC sends audio (16-bit PCM, 48 kHz, stereo) to play on the phone speaker.
 *
 * The PC reaches these ports over the USB cable with `adb forward`. No root, no Wi-Fi.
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

        // 10 ms of audio per packet
        private const val MIC_CHUNK_BYTES = SAMPLE_RATE / 100 * 2       // mono 16-bit
        private const val SPK_CHUNK_BYTES = SAMPLE_RATE / 100 * 4       // stereo 16-bit
        // If more than 150 ms of speaker data queues up (PC/phone clock drift), drop some to keep latency low
        private const val SPK_MAX_BACKLOG = SAMPLE_RATE * 4 * 150 / 1000

        @Volatile var running = false
            private set
        @Volatile var micConnected = false
            private set
        @Volatile var speakerConnected = false
            private set
        @Volatile var lastError: String? = null
            private set

        /** Set by the Activity to refresh the UI when the state changes. */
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
            lastError = "Could not open port: ${e.message}"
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

    // ---------------------------------------------------------------- network

    private fun openServer(port: Int): ServerSocket = ServerSocket().apply {
        reuseAddress = true
        // Listen on 127.0.0.1 only: only adb (over USB) can connect, the Wi-Fi network cannot.
        bind(InetSocketAddress(InetAddress.getByName("127.0.0.1"), port), 1)
    }

    private fun serveLoop(server: ServerSocket, isMic: Boolean) {
        while (running) {
            val sock = try {
                server.accept()
            } catch (e: IOException) {
                break // server was closed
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

    // ---------------------------------------------------------------- mic -> PC

    @SuppressLint("MissingPermission") // permission is checked in MainActivity before the service starts
    private fun streamMic(sock: Socket) {
        // First byte sent by the PC: 0 = voice mode (echo/noise cancellation), 1 = raw mic (high quality)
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
            lastError = "Could not open the microphone (in use by another app or permission missing)"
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
                else if (n < 0) throw IOException("AudioRecord.read error $n")
            }
        } finally {
            runCatching { rec.stop() }
            rec.release()
            effects.forEach { runCatching { it.release() } }
        }
    }

    // ---------------------------------------------------------------- PC -> speaker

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
                input.readFully(buf) // throws EOFException when the PC disconnects
                val backlog = input.available()
                if (backlog > SPK_MAX_BACKLOG) {
                    // drop the excess (on frame boundaries) so latency does not keep growing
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

    // ---------------------------------------------------------------- notification / state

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
            .setContentTitle("Acting as mic + speaker for the PC")
            .setContentText("Connected over USB cable (ADB)")
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(Notification.Action.Builder(null, "Stop", stopIntent).build())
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
