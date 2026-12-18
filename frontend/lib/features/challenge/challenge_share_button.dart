import 'package:flutter/material.dart';
import 'package:kakao_flutter_sdk_share/kakao_flutter_sdk_share.dart';

import '../../app/kakao_login.dart' show isKakaoCancel;
import '../../app/session.dart';
import '../../core/api.dart';
import '../../core/widgets.dart';
import 'challenge_store.dart';

class ChallengeShareButton extends StatefulWidget {
  const ChallengeShareButton({
    super.key,
    required this.store,
    this.kakaoReady,
    this.openShare,
  });

  final ChallengeStore store;
  final bool Function()? kakaoReady;
  final Future<void> Function(String text, Uri link)? openShare;

  @override
  State<ChallengeShareButton> createState() => _ChallengeShareButtonState();
}

class _ChallengeShareButtonState extends State<ChallengeShareButton> {
  bool _busy = false;

  @override
  Widget build(BuildContext context) {
    final store = widget.store;
    if (!store.live ||
        !store.isParent ||
        !store.active ||
        store.challengeId == null) {
      return const SizedBox.shrink();
    }
    return Btn('카카오톡 공유 카드', sec: true, busy: _busy, onTap: _preview);
  }

  Future<void> _preview() async {
    final store = widget.store;
    final id = store.challengeId;
    if (_busy ||
        !store.live ||
        !store.isParent ||
        !store.active ||
        id == null) {
      return;
    }
    if (!(widget.kakaoReady?.call() ?? AppConfig.kakaoReady)) {
      showToast('카카오 앱 키를 설정한 개발 빌드에서 공유할 수 있어요.');
      return;
    }
    setState(() => _busy = true);
    try {
      final card = await store.api!.challengeShareCard(store.hid!, id);
      if (!mounted || !await _stillCurrent(store, id)) return;
      if (!mounted) return;
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(card.title),
          content: Text(card.progress),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('취소'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('카카오톡 공유 열기'),
            ),
          ],
        ),
      );
      if (!mounted || confirmed != true || !await _stillCurrent(store, id)) {
        return;
      }
      if (!mounted) return;
      await (widget.openShare ?? _openKakaoShare)(
        card.message,
        card.shareLink,
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.code == 'CHALLENGE_NOT_FOUND') {
        showToast('현재 도전이 바뀌었어요. 설정을 다시 불러올게요.');
        await store.load();
      } else {
        showToast(e.userMessage);
      }
    } catch (e) {
      if (mounted && !isKakaoCancel(e)) {
        showToast('카카오톡 공유 화면을 열지 못했어요. 잠시 뒤 다시 시도해 주세요.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<bool> _stillCurrent(ChallengeStore store, String id) async {
    if (widget.store != store) return false;
    if (store.active && store.challengeId == id) return true;
    showToast('현재 도전이 바뀌었어요. 설정을 다시 불러올게요.');
    await store.load();
    return false;
  }
}

Future<void> _openKakaoShare(String text, Uri link) async {
  final template = TextTemplate(
    text: text,
    link: Link(webUrl: link, mobileWebUrl: link),
  );
  if (await ShareClient.instance.isKakaoTalkSharingAvailable()) {
    await ShareClient.instance.shareDefault(template: template);
  } else {
    final shareUrl = await WebSharerClient.instance.makeDefaultUrl(
      template: template,
    );
    await launchBrowser(shareUrl);
  }
}
