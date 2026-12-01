"""Generate the C001 catalog used by the isolated #125 Worker demo."""

import json
from pathlib import Path

DEMO_DIR = Path(__file__).resolve().parent
SOURCE = DEMO_DIR.parents[2] / "backend/app/planning/data/combos.json"
OUTPUT = DEMO_DIR / ".generated/combos.json"


def main() -> None:
    catalog = json.loads(SOURCE.read_text(encoding="utf-8"))
    candidates = (row for row in catalog if row["combo_id"] == "C001")
    menu = max(candidates, key=lambda row: row["version"])
    menu["status"] = "verified"
    menu["time"]["measured"] = True
    # Synthetic evidence for schema validation in this isolated catalog.
    menu["verification"] = {
        "cooked": True,
        "cooked_by": ["R3", "R5"],
        "cooked_on": "2026-12-01",
        "photo_keys": ["demo/c001-placeholder.jpg"],
        "checklist": {
            "split_point_works": True,
            "amounts_ok": True,
            "time_ok": True,
            "challenge_awareness_ok": True,
        },
        "notes": "Synthetic fixture for the isolated #125 demo",
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps([menu], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"C001 demo catalog: {OUTPUT}")


if __name__ == "__main__":
    main()
