"""Validate the R1 meal-plan transcription contract without confirming any cells."""

from calendar import monthrange
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Period(_StrictModel):
    year: int | None = Field(ge=1, le=9999)
    month: int | None = Field(ge=1, le=12)


class _Menu(_StrictModel):
    name: str
    allergy_marking_raw: str | None

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Meal-plan menu names must not be blank")
        return value


class _Cell(_StrictModel):
    cell_id: str
    region: str
    day: int | None = Field(ge=1, le=31)
    meal_label: str | None
    menus: list[_Menu] | None
    status: Literal["read", "needs_review"]
    reason_codes: list[
        Literal[
            "small_text",
            "cropped",
            "blur",
            "glare",
            "date_unclear",
            "meal_unclear",
            "cell_unreadable",
        ]
    ]

    @model_validator(mode="after")
    def check_readability(self):
        if not self.cell_id.strip() or not self.region.strip():
            raise ValueError("Meal-plan cells require an identifier and a region")
        if self.status == "read":
            if (
                self.day is None
                or not self.meal_label
                or not self.meal_label.strip()
                or self.menus is None
                or self.reason_codes
            ):
                raise ValueError("Read cells require a date, meal label, menus and no issues")
        elif not self.reason_codes:
            raise ValueError("Cells that need review require a reason")
        return self


class _ImageIssue(_StrictModel):
    reason_code: Literal["period_unknown", "cropped", "small_text", "blur", "glare", "not_target"]
    region: str | None

    @model_validator(mode="after")
    def check_cropped_region(self):
        if self.reason_code == "cropped" and not (self.region and self.region.strip()):
            raise ValueError("Cropped image issues require a region")
        return self


class MealPlanVisionResult(_StrictModel):
    period: _Period
    cells: list[_Cell]
    image_issues: list[_ImageIssue]

    @model_validator(mode="after")
    def check_period_and_cells(self):
        reasons = [issue.reason_code for issue in self.image_issues]
        year, month = self.period.year, self.period.month
        if "not_target" in reasons:
            if reasons != ["not_target"] or self.cells or year is not None or month is not None:
                raise ValueError("A non-target image must have an empty meal plan")
            return self
        if (year is None or month is None) and "period_unknown" not in reasons:
            raise ValueError("An unknown period requires an image issue")
        ids = {cell.cell_id for cell in self.cells}
        if len(ids) != len(self.cells):
            raise ValueError("Meal-plan cell identifiers must be unique")
        if year is not None and month is not None:
            if "period_unknown" in reasons:
                raise ValueError("A known period cannot have a period_unknown issue")
            last_day = monthrange(year, month)[1]
            if any(cell.day is not None and cell.day > last_day for cell in self.cells):
                raise ValueError("Meal-plan cell day is outside the stated month")
            slots = set()
            for cell in self.cells:
                label = cell.meal_label.strip() if cell.meal_label else ""
                if cell.day is None or not label:
                    continue
                slot = (cell.day, label)
                if slot in slots:
                    raise ValueError("Meal-plan date and meal combinations must be unique")
                slots.add(slot)
        return self
