from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.tools.images import validation as image_validation

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"


def test_yunet_accepts_plate_without_face():
    sample = (FIXTURES / "plate_without_face.jpg").read_bytes()

    result = image_validation.inspect_image(sample)

    with Image.open(BytesIO(result)) as image:
        assert image.format == "JPEG"
        assert not image.getexif()


def test_yunet_rejects_distant_face():
    sample = (FIXTURES / "plate_with_distant_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageRejected) as error:
        image_validation.inspect_image(sample)

    assert (error.value.status_code, error.value.code) == (422, "FACE_DETECTED")


def test_inspection_stops_if_yunet_model_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(image_validation, "YUNET_MODEL", tmp_path / "missing.onnx")
    sample = (FIXTURES / "plate_without_face.jpg").read_bytes()

    with pytest.raises(image_validation.ImageInspectionUnavailable):
        image_validation.inspect_image(sample)
