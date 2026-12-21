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
    // 듣는 시간이 다 되어도 이미 들은 말이 있으면 버리지 않고 돌려준다.
    private val timeout = Runnable { recognitionResult?.let { finish(it, heard) } }
    private var heard: String? = null
    private val navigate = Runnable { recognitionResult?.let { finish(it, heard) } }
    // iOS와 같게: 새 글자가 0.9초 동안 없으면 말이 끝난 것으로 보고 바로 돌려준다.
    private val silence = Runnable { recognitionResult?.let { finish(it, heard) } }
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
            // 인식기를 매번 새로 만들면 준비하는 동안 한 말이 빠진다. 한 번 만든 인식기를 다시 쓴다.
            val service = recognizer ?: SpeechRecognizer.createOnDeviceSpeechRecognizer(activity).also { recognizer = it }
            recognitionResult = result
            heard = null
            service.setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: Bundle?) {
                    val command = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                    finish(result, command ?: heard)
                }

                override fun onError(error: Int) {
                    when (error) {
                        SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> finish(result, heard)
                        SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE,
                        SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED -> finish(result, error = "unavailable", reset = true)
                        else -> finish(result, error = "recognition_failed", reset = true)
                    }
                }

                override fun onReadyForSpeech(params: Bundle?) = Unit
                override fun onBeginningOfSpeech() = Unit
                override fun onRmsChanged(rmsdB: Float) = Unit
                override fun onBufferReceived(buffer: ByteArray?) = Unit
                override fun onEndOfSpeech() = Unit
                // 앱이 읽는 동안에는 스피커 소리 때문에 말이 끝난 것을 늦게 알아챈다.
                // 중간 결과에 멈춤 말이 들리면 바로, 다음·이전이 들리면 0.6초 뒤(뒤따르는 '읽어줘'까지) 돌려준다.
                override fun onPartialResults(partialResults: Bundle?) {
                    val text = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: return
                    if (recognitionResult !== result) return
                    val first = heard == null || !NAVIGATE.containsMatchIn(heard!!)
                    heard = text
                    if (STOP.containsMatchIn(text)) {
                        finish(result, text)
                        return
                    } else if (first && NAVIGATE.containsMatchIn(text)) {
                        mainThread.postDelayed(navigate, 600L)
                    }
                    mainThread.removeCallbacks(silence)
                    mainThread.postDelayed(silence, 900L)
                }
                override fun onEvent(eventType: Int, params: Bundle?) = Unit
            })
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ko-KR")
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                // 짧은 명령이므로 말이 끝난 뒤 기다리는 시간을 줄인다(기기가 지원하지 않으면 무시된다).
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 700L)
                putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 500L)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    putStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS,
                        arrayListOf("다음", "이전", "멈춰", "다시", "다시 읽어줘").apply {
                            for (step in 1..30) { add("${step}단계"); add("${step}단계 읽어줘") }
                        })
                }
            }
            mainThread.postDelayed(timeout, 10_000L)
            service.startListening(intent)
        } catch (_: RuntimeException) {
            if (recognitionResult === result) {
                finish(result, error = "unavailable", reset = true)
            } else {
                recognizer?.destroy()
                recognizer = null
                result.error("unavailable", null, null)
            }
        }
    }

    private fun hasPermission() =
        activity.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    fun stop() {
        recognitionResult?.let { finish(it) }
    }

    private fun finish(
        result: MethodChannel.Result,
        command: String? = null,
        error: String? = null,
        reset: Boolean = false,
    ) {
        if (recognitionResult !== result) return
        recognitionResult = null
        mainThread.removeCallbacks(timeout)
        mainThread.removeCallbacks(navigate)
        mainThread.removeCallbacks(silence)
        // 정상 종료는 듣기만 멈추고 인식기는 남겨 다음 듣기를 바로 시작한다. 오류가 나면 새로 만든다.
        if (reset) {
            recognizer?.destroy()
            recognizer = null
        } else {
            recognizer?.cancel()
        }
        if (error == null) result.success(command) else result.error(error, null, null)
    }

    fun close() {
        stop()
        recognizer?.destroy()
        recognizer = null
        finishPermission("cancelled")
        channel.setMethodCallHandler(null)
    }

    private companion object {
        const val REQUEST_MICROPHONE = 7724
        val STOP = Regex("그만|멈춰|멈춤|정지|스톱")
        val NAVIGATE = Regex("다음|이전|뒤로|다시|읽어|[0-9일이삼사오육칠팔구십]+\\s*단계")
    }
}
