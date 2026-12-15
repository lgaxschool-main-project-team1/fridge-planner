package com.oneeat.mobile

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodChannel

internal class RecipeVoiceRecognizer(
    private val activity: Activity,
    messenger: BinaryMessenger,
) {
    private val channel = MethodChannel(messenger, "com.oneeat.mobile/recipe_voice_commands")
    private val mainThread = Handler(Looper.getMainLooper())
    private var permissionResult: MethodChannel.Result? = null
    private var waitingForPermissionFocus = false
    private var recognitionResult: MethodChannel.Result? = null
    private var recognizer: SpeechRecognizer? = null
    private val timeout = Runnable { stop() }
    private val focusTimeout = Runnable { finishPermission("busy") }

    init {
        channel.setMethodCallHandler { call, result ->
            when (call.method) {
                "prepare" -> prepare(result)
                "listen" -> listen(result)
                "cancel" -> {
                    stop()
                    finishPermission("cancelled")
                    result.success(null)
                }
                else -> result.notImplemented()
            }
        }
    }

    private fun prepare(result: MethodChannel.Result) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
            !SpeechRecognizer.isOnDeviceRecognitionAvailable(activity)
        ) {
            result.error("unavailable", null, null)
        } else if (permissionResult != null) {
            result.error("busy", null, null)
        } else if (hasPermission()) {
            result.success(null)
        } else {
            permissionResult = result
            activity.requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_MICROPHONE)
        }
    }

    fun onPermissionResult(requestCode: Int, grants: IntArray) {
        if (requestCode != REQUEST_MICROPHONE || permissionResult == null) return
        if (grants.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
            waitingForPermissionFocus = true
            mainThread.postDelayed(focusTimeout, 2_000L)
            onWindowFocusRestored()
        } else {
            finishPermission("microphone_denied")
        }
    }

    fun onWindowFocusRestored() {
        if (!waitingForPermissionFocus) return
        // Let Flutter receive the activity's focus and lifecycle changes first.
        mainThread.post {
            if (waitingForPermissionFocus && activity.hasWindowFocus()) finishPermission()
        }
    }

    private fun finishPermission(error: String? = null) {
        val result = permissionResult ?: return
        permissionResult = null
        waitingForPermissionFocus = false
        mainThread.removeCallbacks(focusTimeout)
        if (error == null) result.success(null) else result.error(error, null, null)
    }

    private fun listen(result: MethodChannel.Result) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
            !SpeechRecognizer.isOnDeviceRecognitionAvailable(activity)
        ) {
            result.error("unavailable", null, null)
            return
        }
        if (!hasPermission()) {
            result.error("microphone_denied", null, null)
            return
        }
        if (!activity.hasWindowFocus() || recognitionResult != null) {
            result.error("busy", null, null)
            return
        }

        try {
            val service = SpeechRecognizer.createOnDeviceSpeechRecognizer(activity)
            recognizer = service
            recognitionResult = result
            service.setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: Bundle?) {
                    val command = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                    finish(result, command)
                }

                override fun onError(error: Int) {
                    when (error) {
                        SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> finish(result)
                        SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE,
                        SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED -> finish(result, error = "unavailable")
                        else -> finish(result, error = "recognition_failed")
                    }
                }

                override fun onReadyForSpeech(params: Bundle?) = Unit
                override fun onBeginningOfSpeech() = Unit
                override fun onRmsChanged(rmsdB: Float) = Unit
                override fun onBufferReceived(buffer: ByteArray?) = Unit
                override fun onEndOfSpeech() = Unit
                override fun onPartialResults(partialResults: Bundle?) = Unit
                override fun onEvent(eventType: Int, params: Bundle?) = Unit
            })
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR")
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            }
            mainThread.postDelayed(timeout, 8_000L)
            service.startListening(intent)
        } catch (_: RuntimeException) {
            if (recognitionResult === result) {
                finish(result, error = "unavailable")
            } else {
                result.error("unavailable", null, null)
            }
        }
    }

    private fun hasPermission() =
        activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    fun stop() {
        recognitionResult?.let { finish(it) }
    }

    private fun finish(result: MethodChannel.Result, command: String? = null, error: String? = null) {
        if (recognitionResult !== result) return
        recognitionResult = null
        mainThread.removeCallbacks(timeout)
        recognizer?.destroy()
        recognizer = null
        if (error == null) result.success(command) else result.error(error, null, null)
    }

    fun close() {
        stop()
        finishPermission("cancelled")
        channel.setMethodCallHandler(null)
    }

    private companion object {
        const val REQUEST_MICROPHONE = 7724
    }
}
