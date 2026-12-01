from io import BytesIO

import pytest
from PIL import Image

from app.tools.images.plate import CalendarCrop, crop_plate_image


@pytest.mark.parametrize(
    "bounds",
    [(True, 0, 1, 1), (float("nan"), 0, 1, 1), (0, 0, 0, 1), (0.8, 0, 0.3, 1)],
)
def test_crop_rejects_invalid_bounds(bounds):
    with pytest.raises(ValueError, match="Invalid normalized plate crop"):
        CalendarCrop(*bounds)


def test_calendar_photo_keeps_only_the_requested_region():
    image = Image.new("RGB", (200, 128), "red")
    image.paste("blue", (100, 0, 200, 128))
    content = BytesIO()
    image.save(content, format="JPEG")

    result = crop_plate_image(content.getvalue(), CalendarCrop(0.5, 0.125, 0.375, 0.75))

    with Image.open(BytesIO(result)) as calendar:
        assert calendar.size == (75, 96)
        red, green, blue = calendar.getpixel((40, 40))
        assert blue > 240 and red < 15 and green < 15
