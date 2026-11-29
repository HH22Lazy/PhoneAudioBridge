package com.phoneaudiobridge

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Màn hình đơn giản: xin quyền micro, bật/tắt dịch vụ, hiển thị trạng thái.
 * PC có thể tự mở màn hình này với extra "autostart" để bật dịch vụ rồi tự ẩn đi.
 */
class MainActivity : Activity() {

    private lateinit var statusView: TextView
    private var autostart = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        buildUi()
        handleIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        AudioBridgeService.onStateChanged = { refresh() }
        refresh()
    }

    override fun onPause() {
        AudioBridgeService.onStateChanged = null
        super.onPause()
    }

    private fun handleIntent(intent: Intent?) {
        autostart = intent?.getBooleanExtra("autostart", false) == true
        if (requestMissingPermissions() && autostart) startBridge()
    }

    // ---------------------------------------------------------------- quyền

    private fun requestMissingPermissions(): Boolean {
        val wanted = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= 33) wanted += Manifest.permission.POST_NOTIFICATIONS
        val missing = wanted.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) return true
        requestPermissions(missing.toTypedArray(), 1)
        return false
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, perms, results)
        if (hasMicPermission() && autostart) startBridge()
        refresh()
    }

    private fun hasMicPermission() =
        checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    // ---------------------------------------------------------------- điều khiển

    private fun startBridge() {
        if (!hasMicPermission()) {
            requestMissingPermissions()
            return
        }
        // Phải start khi Activity đang hiển thị: Android 11+ chỉ cho dịch vụ micro chạy nền
        // nếu được bật từ giao diện đang mở.
        startForegroundService(Intent(this, AudioBridgeService::class.java))
        if (autostart) {
            autostart = false
            moveTaskToBack(true)
        }
    }

    private fun stopBridge() {
        startService(Intent(this, AudioBridgeService::class.java).setAction(AudioBridgeService.ACTION_STOP))
    }

    private fun refresh() {
        if (!::statusView.isInitialized) return
        val s = StringBuilder()
        if (!hasMicPermission()) s.append("⚠ Chưa cấp quyền micro\n\n")
        s.append("Dịch vụ: ").append(if (AudioBridgeService.running) "ĐANG CHẠY" else "đã dừng").append('\n')
        s.append("Micro → PC: ").append(if (AudioBridgeService.micConnected) "đã kết nối" else "chờ PC").append('\n')
        s.append("PC → Loa: ").append(if (AudioBridgeService.speakerConnected) "đã kết nối" else "chờ PC").append('\n')
        AudioBridgeService.lastError?.let { s.append("\nLỗi: ").append(it) }
        statusView.text = s
    }

    // ---------------------------------------------------------------- giao diện (không cần file XML)

    private fun buildUi() {
        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        root.addView(TextView(this).apply {
            text = "Phone Audio Bridge"
            textSize = 22f
            setTypeface(typeface, Typeface.BOLD)
        })
        statusView = TextView(this).apply {
            textSize = 16f
            setPadding(0, pad, 0, pad)
        }
        root.addView(statusView)
        root.addView(Button(this).apply {
            text = "Bật"
            setOnClickListener { startBridge() }
        })
        root.addView(Button(this).apply {
            text = "Tắt"
            setOnClickListener { stopBridge() }
        })
        root.addView(TextView(this).apply {
            textSize = 14f
            gravity = Gravity.START
            setPadding(0, pad, 0, 0)
            text = "Cách dùng:\n" +
                "1. Bật Tùy chọn nhà phát triển → Gỡ lỗi USB.\n" +
                "2. Cắm cáp USB-C vào PC, chọn \"Cho phép\" gỡ lỗi.\n" +
                "3. Chạy phone_audio_bridge trên PC — app sẽ tự bật.\n\n" +
                "Không cần root, không cần Wi-Fi. Âm thanh chỉ đi qua cáp USB."
        })
        setContentView(root)
    }
}
