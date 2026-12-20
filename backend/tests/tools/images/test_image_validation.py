from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageFilter

from app.tools.images import validation as image_validation

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"
SCHEDULE = (
    Path(__file__).resolve().parents[4] / "docs" / "vision" / "t-m02" / "images" / "T-M02.png"
)


def test_document_accepts_schedule_jpeg_at_original_brightness():
    with Image.open(SCHEDULE) as original, BytesIO() as file:
        original.convert("RGB").save(file, format="JPEG", quality=90)
        result = image_validation.inspect_image(file.getvalue(), document=True)
    with Image.open(BytesIO(result)) as image:
        assert image.format == "JPEG"
        assert image.size == (3200, 4528)


@pytest.mark.parametrize(
    ("problem", "code"),
    [
        ("blank", "IMAGE_LIGHTING"),
        ("dark", "IMAGE_LIGHTING"),
        ("washed", "IMAGE_LIGHTING"),
        ("blurred", "IMAGE_BLURRY"),
    ],
)
def test_document_rejects_unreadable_brightness_or_focus(problem, code):
    with Image.open(SCHEDULE) as original:
        sample = original.convert("RGB")
        sample.thumbnail((1024, 1024))
    if problem == "blurred":
        sample = sample.filter(ImageFilter.GaussianBlur(radius=4))
    else:
        color, amount = {
            "blank": ("white", 1.0),
            "dark": ("black", 0.92),
            "washed": ("white", 0.9),
        }[problem]
        sample = Image.blend(sample, Image.new("RGB", sample.size, color), amount)
    with BytesIO() as buffer:
        sample.save(buffer, format="PNG")
        with pytest.raises(image_validation.ImageRejected) as error:
            image_validation.inspect_image(buffer.getvalue(), document=True)
    assert (error.value.status_code, error.value.code) == (422, code)


def test_yunet_accepts_plate_without_face():
    sample = (FIXTURES / "plate_without_face.jpg").read_bytes()

    result = image_validation.inspect_image(sample)

    with Image.open(BytesIO(result)) as image:
        assert image.format == "JPEG"
        assert not image.getexif()


@pytest.mark.parametrize("document", [False, True])
def test_yunet_rejects_distant_face(document):
    sample = (FIXTURES / "plate_with_distant_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageRejected) as error:
        image_validation.inspect_image(sample, document=document)

    assert (error.value.status_code, error.value.code) == (422, "FACE_DETECTED")


def test_fridge_threshold_accepts_meat_that_looks_like_a_face_to_yunet():
    # 12-20 test photo: sliced pork scored 0.66, above the plate threshold.
    sample = (FIXTURES / "fridge_meat_without_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageRejected):
        image_validation.inspect_image(sample)
    result = image_validation.inspect_image(
        sample, face_score_threshold=image_validation.FRIDGE_FACE_SCORE_THRESHOLD
    )
    with Image.open(BytesIO(result)) as image:
        assert image.format == "JPEG"


def test_fridge_threshold_still_rejects_a_distant_face():
    sample = (FIXTURES / "plate_with_distant_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageRejected) as error:
        image_validation.inspect_image(
            sample, face_score_threshold=image_validation.FRIDGE_FACE_SCORE_THRESHOLD
        )

    assert error.value.code == "FACE_DETECTED"


def test_inspection_stops_if_yunet_model_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(image_validation, "YUNET_MODEL", tmp_path / "missing.onnx")
    sample = (FIXTURES / "plate_without_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageInspectionUnavailable):
        image_validation.inspect_image(sample)
