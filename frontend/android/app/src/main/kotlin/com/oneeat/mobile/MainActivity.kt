package com.oneeat.mobile

import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine

class MainActivity : FlutterActivity() {
    private var recipeVoice: RecipeVoiceRecognizer? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        recipeVoice = RecipeVoiceRecognizer(this, flutterEngine.dartExecutor.binaryMessenger)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        recipeVoice?.onPermissionResult(requestCode, grantResults)
    }

    override fun onPause() {
        recipeVoice?.stop()
        super.onPause()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) recipeVoice?.onWindowFocusRestored()
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        recipeVoice?.close()
        recipeVoice = null
        super.cleanUpFlutterEngine(flutterEngine)
    }
}
