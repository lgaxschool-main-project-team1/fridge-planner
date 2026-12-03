import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../core/theme.dart';
import '../../core/widgets.dart';

/// 카메라·앨범 선택 시트. 사진은 서버 업로드 전 기기 안에만 있다.
Future<File?> pickPhoto(BuildContext context, {String? note}) async {
  final src = await showAppSheet<ImageSource>(context, builder: (ctx) {
    return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('사진 고르기', style: T.t22),
      if (note != null) ...[const SizedBox(height: 4), Text(note, style: T.c13m)],
      const SizedBox(height: 16),
      Row(children: [
        Expanded(child: OptBtn('카메라로 찍기', onTap: () => Navigator.pop(ctx, ImageSource.camera))),
        const SizedBox(width: 8),
        Expanded(child: OptBtn('앨범에서 고르기', onTap: () => Navigator.pop(ctx, ImageSource.gallery))),
      ]),
    ]);
  });
  if (src == null) return null;
  try {
    final x = await ImagePicker().pickImage(source: src, maxWidth: 2400, imageQuality: 88);
    return x == null ? null : File(x.path);
  } catch (_) {
    showToast('사진을 불러오지 못했어요. 권한을 확인해 주세요.');
    return null;
  }
}
