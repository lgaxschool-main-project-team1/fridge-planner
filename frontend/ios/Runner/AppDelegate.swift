import AVFoundation
import Flutter
import Speech
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "RecipeVoiceRecognizer") {
      RecipeVoiceRecognizer.register(with: registrar)
    }
  }
}

/// 레시피 음성 명령(#447): Android `RecipeVoiceRecognizer.kt`와 같은 채널·메서드·오류 코드를 쓴다.
/// - prepare: 음성 인식·마이크 권한을 처음 부를 때만 요청한다(앱이 안내를 보여 준 뒤 부른다).
/// - listen: 한 번 듣고 들은 말(없으면 nil)을 돌려준다. 인식은 기기 안에서만 하고(requiresOnDeviceRecognition),
///   기기 안 한국어 인식이 없으면 "unavailable"로 끝낸다. 녹음은 저장하지 않는다.
/// - cancel: 듣기를 멈춘다.
final class RecipeVoiceRecognizer: NSObject, FlutterPlugin {
  private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "ko-KR"))
  private let audioEngine = AVAudioEngine()
  private var request: SFSpeechAudioBufferRecognitionRequest?
  private var task: SFSpeechRecognitionTask?
  private var recognitionResult: FlutterResult?
  private var permissionPending = false
  private var heard: String?
  private var run = 0
  private var timeoutItem: DispatchWorkItem?
  private var silenceItem: DispatchWorkItem?
  private var navigateItem: DispatchWorkItem?
  private static let stop = "그만|멈춰|멈춤|정지|스톱"
  private static let navigate = "다음|이전|뒤로|다시|읽어|[0-9일이삼사오육칠팔구십]+\\s*단계"
  private var tapInstalled = false

  static func register(with registrar: FlutterPluginRegistrar) {
    let channel = FlutterMethodChannel(
      name: "com.oneeat.mobile/recipe_voice_commands",
      binaryMessenger: registrar.messenger()
    )
    registrar.addMethodCallDelegate(RecipeVoiceRecognizer(), channel: channel)
  }

  func handle(_ call: FlutterMethodCall, result: @escaping FlutterResult) {
    switch call.method {
    case "prepare":
      prepare(result)
    case "listen":
      listen(result)
    case "cancel":
      finish(command: nil, code: nil)
      restoreSession()
      result(nil)
    default:
      result(FlutterMethodNotImplemented)
    }
  }

  private func failure(_ code: String) -> FlutterError {
    return FlutterError(code: code, message: nil, details: nil)
  }

  private func onDeviceReady() -> Bool {
    guard let recognizer = recognizer else { return false }
    return recognizer.supportsOnDeviceRecognition
  }

  private func hasPermission() -> Bool {
    return SFSpeechRecognizer.authorizationStatus() == .authorized
      && AVAudioSession.sharedInstance().recordPermission == .granted
  }

  private func prepare(_ result: @escaping FlutterResult) {
    if !onDeviceReady() {
      result(failure("unavailable"))
      return
    }
    if permissionPending {
      result(failure("busy"))
      return
    }
    if hasPermission() {
      result(nil)
      return
    }
    permissionPending = true
    SFSpeechRecognizer.requestAuthorization { status in
      DispatchQueue.main.async {
        if status != .authorized {
          self.permissionPending = false
          result(self.failure("microphone_denied"))
          return
        }
        AVAudioSession.sharedInstance().requestRecordPermission { granted in
          DispatchQueue.main.async {
            self.permissionPending = false
            if granted {
              result(nil)
            } else {
              result(self.failure("microphone_denied"))
            }
          }
        }
      }
    }
  }

  private func listen(_ result: @escaping FlutterResult) {
    guard let recognizer = recognizer, recognizer.supportsOnDeviceRecognition, recognizer.isAvailable else {
      result(failure("unavailable"))
      return
    }
    if !hasPermission() {
      result(failure("microphone_denied"))
      return
    }
    if recognitionResult != nil || permissionPending || UIApplication.shared.applicationState != .active {
      result(failure("busy"))
      return
    }

    run += 1
    let current = run
    heard = nil
    recognitionResult = result
    do {
      // 읽어주기(스피커)와 듣기를 함께 쓴다. 수화기가 아니라 스피커로 읽게 defaultToSpeaker를 둔다.
      let session = AVAudioSession.sharedInstance()
      // 화면 미러링(AirPlay) 중이면 읽어주기 소리를 TV로 보낸다. voiceChat·에코 제거는 AirPlay로 소리를 못 보내므로 끈다.
      let mirroring = UIScreen.screens.count > 1
        || session.currentRoute.outputs.contains { $0.portType == .airPlay }
      let options: AVAudioSession.CategoryOptions = [.defaultToSpeaker, .allowBluetooth, .allowBluetoothA2DP, .allowAirPlay]
      try session.setCategory(.playAndRecord, mode: mirroring ? .default : .voiceChat, options: options)
      try session.setActive(true)

      let speech = SFSpeechAudioBufferRecognitionRequest()
      speech.requiresOnDeviceRecognition = true
      speech.shouldReportPartialResults = true
      speech.taskHint = .confirmation
      speech.contextualStrings = ["다음", "이전", "멈춰", "다시", "다시 읽어줘"]
        + (1...30).flatMap { ["\($0)단계", "\($0)단계 읽어줘"] }
      request = speech

      let input = audioEngine.inputNode
      // Voice processing supplies device echo cancellation and speech-focused input.
      if #available(iOS 13.0, *) {
        do {
          try input.setVoiceProcessingEnabled(!mirroring)
        } catch {
          // Keep recognition usable on audio routes without voice processing.
          try session.setCategory(.playAndRecord, mode: .default, options: options)
        }
      }
      let format = input.outputFormat(forBus: 0)
      if format.sampleRate <= 0 || format.channelCount == 0 {
        finish(command: nil, code: "unavailable")
        return
      }
      input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
        speech.append(buffer)
      }
      tapInstalled = true
      audioEngine.prepare()
      try audioEngine.start()

      task = recognizer.recognitionTask(with: speech) { [weak self] recognition, problem in
        DispatchQueue.main.async {
          guard let self = self, self.run == current, self.recognitionResult != nil else { return }
          if let recognition = recognition {
            let text = recognition.bestTranscription.formattedString
            let navigatedBefore = self.heard.map { self.matches($0, Self.navigate) } ?? false
            self.heard = text
            if recognition.isFinal {
              self.finish(command: self.heard, code: nil)
              return
            }
            // 앱이 읽는 동안에는 스피커 소리 때문에 말이 끝난 것을 늦게 알아챈다(Android와 같게).
            // 멈춤 말이 들리면 바로, 다음·이전이 들리면 1초 뒤(뒤따르는 '읽어줘'까지) 돌려준다.
            if self.matches(text, Self.stop) {
              self.finish(command: text, code: nil)
              return
            }
            if !navigatedBefore && self.matches(text, Self.navigate) {
              self.navigateItem = self.later(1.0, run: current) { self.finish(command: self.heard, code: nil) }
            }
            // Android처럼 말이 끝나면 한 번에 돌려준다: 새 글자가 0.9초 없으면 끝난 것으로 본다.
            self.silenceItem?.cancel()
            self.silenceItem = self.later(0.9, run: current) { self.finish(command: self.heard, code: nil) }
          } else if problem != nil {
            self.finish(command: self.heard, code: nil)
          }
        }
      }
      // Android와 같은 8초 제한: 아무 말이 없으면 nil을 돌려주고 앱이 다시 듣는다.
      timeoutItem = later(8, run: current) { self.finish(command: self.heard, code: nil) }
    } catch {
      finish(command: nil, code: "unavailable")
    }
  }

  private func later(_ seconds: Double, run expected: Int, _ action: @escaping () -> Void) -> DispatchWorkItem {
    let item = DispatchWorkItem { [weak self] in
      guard let self = self, self.run == expected else { return }
      action()
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: item)
    return item
  }

  /// 듣기를 끝내고 기다리는 listen 호출에 결과를 돌려준다. 이미 끝났으면 정리만 한다.
  private func finish(command: String?, code: String?) {
    timeoutItem?.cancel()
    timeoutItem = nil
    silenceItem?.cancel()
    silenceItem = nil
    navigateItem?.cancel()
    navigateItem = nil
    if audioEngine.isRunning {
      audioEngine.stop()
    }
    if tapInstalled {
      audioEngine.inputNode.removeTap(onBus: 0)
      tapInstalled = false
    }
    request?.endAudio()
    request = nil
    task?.cancel()
    task = nil
    guard let result = recognitionResult else { return }
    recognitionResult = nil
    run += 1
    if let code = code {
      result(failure(code))
      return
    }
    let text = command?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    result(text.isEmpty ? nil : text)
  }

  private func matches(_ text: String, _ pattern: String) -> Bool {
    text.range(of: pattern, options: .regularExpression) != nil
  }

  /// 음성 모드를 끄거나 화면을 떠나면 다른 화면의 소리 설정을 기본으로 되돌린다.
  private func restoreSession() {
    try? AVAudioSession.sharedInstance().setCategory(.soloAmbient)
  }
}
