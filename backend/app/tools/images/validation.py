from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MIN_SHORT_SIDE = 480
QUALITY_IMAGE_LONG_SIDE = 1024
MIN_MEAN_BRIGHTNESS = 35
MAX_MEAN_BRIGHTNESS = 235
MIN_BRIGHT_DOCUMENT_CONTRAST = 30
MIN_SHARPNESS = 60.0
YUNET_MODEL = (
    Path(__file__).resolve().parent / "models" / "yunet" / "face_detection_yunet_2023mar.onnx"
)
FACE_IMAGE_LONG_SIDE = 1024
FACE_SCORE_THRESHOLD = 0.60
# Fridge photos: sliced meat and similar textures scored 0.64 on YuNet while a small,
# distant real face in the fixture scores 0.83. Plate photos keep 0.60 because a
# child's face there matters most.
FRIDGE_FACE_SCORE_THRESHOLD = 0.75


class ImageRejected(ValueError):
    """An image failed upload validation."""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class ImageInspectionUnavailable(RuntimeError):
    """The server could not complete the inspection."""


def _read_rgb(content: bytes) -> np.ndarray:
    if len(content) > MAX_IMAGE_BYTES:
        raise ImageRejected(413, "IMAGE_TOO_LARGE", "10MiB 이하 사진을 올려 주세요.")

    try:
        with Image.open(BytesIO(content)) as image:
            if image.format not in {"JPEG", "PNG"}:
                raise ImageRejected(
                    415, "UNSUPPORTED_IMAGE_FORMAT", "JPEG 또는 PNG 사진을 올려 주세요."
                )
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ImageRejected(413, "IMAGE_TOO_LARGE", "해상도를 낮춰 다시 올려 주세요.")
            if min(image.size) < MIN_SHORT_SIDE:
                raise ImageRejected(422, "IMAGE_TOO_SMALL", "더 선명한 사진을 올려 주세요.")
            if getattr(image, "is_animated", False):
                raise ImageRejected(415, "UNSUPPORTED_IMAGE_FORMAT", "정지 사진을 올려 주세요.")

            return np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    except ImageRejected:
        raise
    except Image.DecompressionBombError as error:
        raise ImageRejected(413, "IMAGE_TOO_LARGE", "해상도를 낮춰 다시 올려 주세요.") from error
    except UnidentifiedImageError as error:
        raise ImageRejected(
            415, "UNSUPPORTED_IMAGE_FORMAT", "JPEG 또는 PNG 사진을 올려 주세요."
        ) from error
    except (OSError, ValueError) as error:
        raise ImageRejected(422, "INVALID_IMAGE", "사진 파일을 다시 선택해 주세요.") from error


def _contains_face(bgr: np.ndarray, score_threshold: float = FACE_SCORE_THRESHOLD) -> bool:
    if not YUNET_MODEL.is_file():
        raise ImageInspectionUnavailable("YuNet model file is missing")

    height, width = bgr.shape[:2]
    scale = min(1.0, FACE_IMAGE_LONG_SIDE / max(width, height))
    size = (round(width * scale), round(height * scale))
    detector_input = cv2.resize(bgr, size, interpolation=cv2.INTER_AREA) if scale < 1.0 else bgr

    detector = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", size, score_threshold)
    _, faces = detector.detect(detector_input)
    return faces is not None and len(faces) > 0


def inspect_image(
    content: bytes,
    *,
    document: bool = False,
    check_faces_on_quality_failure: bool = False,
    face_score_threshold: float = FACE_SCORE_THRESHOLD,
) -> bytes:
    """Check an image and return a metadata-stripped JPEG for storage.

    Video sampling can detect faces on otherwise unusable frames to also
    exclude neighbouring frames from external requests.
    """
    rgb = _read_rgb(content)

    try:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        height, width = gray.shape
        scale = min(1.0, QUALITY_IMAGE_LONG_SIDE / max(width, height))
        quality_image = cv2.resize(
            gray,
            (round(width * scale), round(height * scale)),
            interpolation=cv2.INTER_AREA,
        )
        brightness = float(quality_image.mean())
        too_bright = brightness > MAX_MEAN_BRIGHTNESS
        if too_bright and document:
            # White pages can be bright across most pixels while their print remains clear.
            dark, light = np.percentile(quality_image, (1, 95))
            too_bright = light - dark < MIN_BRIGHT_DOCUMENT_CONTRAST
        quality_error = None
        if brightness < MIN_MEAN_BRIGHTNESS or too_bright:
            quality_error = ImageRejected(
                422, "IMAGE_LIGHTING", "밝은 곳에서 빛 반사를 피해 다시 찍어 주세요."
            )
        elif float(cv2.Laplacian(quality_image, cv2.CV_64F).var()) < MIN_SHARPNESS:
            quality_error = ImageRejected(422, "IMAGE_BLURRY", "초점을 맞춰 다시 찍어 주세요.")

        if quality_error is not None and not check_faces_on_quality_failure:
            raise quality_error

        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        if _contains_face(bgr, face_score_threshold):
            raise ImageRejected(422, "FACE_DETECTED", "얼굴이 나오지 않게 다시 찍어 주세요.")
        if quality_error is not None:
            raise quality_error
        encoded, jpeg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not encoded:
            raise ImageInspectionUnavailable("JPEG encoding failed")
        if jpeg.nbytes > MAX_IMAGE_BYTES:
            raise ImageRejected(413, "IMAGE_TOO_LARGE", "해상도를 낮춰 다시 올려 주세요.")
        return jpeg.tobytes()
    except cv2.error as error:
        raise ImageInspectionUnavailable("OpenCV inspection failed") from error
