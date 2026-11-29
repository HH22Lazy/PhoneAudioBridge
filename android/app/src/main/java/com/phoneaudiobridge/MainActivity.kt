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
 * Simple screen: requests the microphone permission, starts/stops the service, and shows its status.
 * The PC can open this screen with the "autostart" extra to start the service and then hide it.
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

    // ---------------------------------------------------------------- permissions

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

    // ---------------------------------------------------------------- controls

    private fun startBridge() {
        if (!hasMicPermission()) {
            requestMissingPermissions()
            return
        }
        // Must start while the Activity is visible: Android 11+ only lets a microphone service
        // run in the background if it was started from a visible screen.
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
        if (!hasMicPermission()) s.append("Microphone permission not granted\n\n")
        s.append("Service: ").append(if (AudioBridgeService.running) "RUNNING" else "stopped").append('\n')
        s.append("Mic -> PC: ").append(if (AudioBridgeService.micConnected) "connected" else "waiting for PC").append('\n')
        s.append("PC -> Speaker: ").append(if (AudioBridgeService.speakerConnected) "connected" else "waiting for PC").append('\n')
        AudioBridgeService.lastError?.let { s.append("\nError: ").append(it) }
        statusView.text = s
    }

    // ---------------------------------------------------------------- UI (no XML layout needed)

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
            text = "Start"
            setOnClickListener { startBridge() }
        })
        root.addView(Button(this).apply {
            text = "Stop"
            setOnClickListener { stopBridge() }
        })
        root.addView(TextView(this).apply {
            textSize = 14f
            gravity = Gravity.START
            setPadding(0, pad, 0, 0)
            text = "How to use:\n" +
                "1. Enable Developer options, then USB debugging.\n" +
                "2. Plug the USB cable into the PC and tap \"Allow\" for USB debugging.\n" +
                "3. Run phone_audio_bridge on the PC. The app starts automatically.\n\n" +
                "No root and no Wi-Fi needed. Audio only travels over the USB cable."
        })
        setContentView(root)
    }
}
