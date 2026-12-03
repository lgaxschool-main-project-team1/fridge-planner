import importlib.util
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest

DEMO_DIR = Path(__file__).resolve().parents[3] / "infra/worker/demo"


def load_demo_module(name):
    spec = importlib.util.spec_from_file_location(name, DEMO_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_seed_requires_demo_factory_before_opening_database(monkeypatch):
    seed = load_demo_module("seed_challenge")
    monkeypatch.delenv("ONEEAT_DINNER_TOOLS_FACTORY", raising=False)
    connect = Mock()
    monkeypatch.setattr(seed, "open_mysql", connect)

    with pytest.raises(ValueError, match="isolated demo Worker"):
        seed.seed_challenge(
            household_id=uuid4(), parent_id=uuid4(), vegetable="브로콜리", demo_server_uuid=uuid4()
        )
    connect.assert_not_called()


def test_demo_seed_checks_database_and_passes_real_c001_rules(monkeypatch, tmp_path):
    seed = load_demo_module("seed_challenge")
    prepare = load_demo_module("prepare_c001")
    catalog_file = tmp_path / "combos.json"
    monkeypatch.setattr(prepare, "OUTPUT", catalog_file)
    prepare.main()
    catalog = seed.load_catalog(catalog_file)
    monkeypatch.setattr(seed, "load_catalog", lambda: catalog)
    monkeypatch.setenv("ONEEAT_DINNER_TOOLS_FACTORY", seed.DEMO_FACTORY)

    database_id = uuid4()
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (str(database_id),)
    monkeypatch.setattr(seed, "open_mysql", lambda: nullcontext(connection))
    write = Mock(return_value={"version": 1})
    monkeypatch.setattr(seed, "save_challenge", write)
    args = {"household_id": uuid4(), "parent_id": uuid4(), "vegetable": "브로콜리"}

    with pytest.raises(ValueError, match="server UUID"):
        seed.seed_challenge(**args, demo_server_uuid=uuid4())
    write.assert_not_called()

    seed.seed_challenge(**args, demo_server_uuid=database_id)
    options = {"allergy_status": "known", "allergies": [], "servings": {"adults": 2, "children": 1}}
    call = write.call_args.kwargs
    assert call["expected_version"] == 0
    for vegetable in seed.DEMO_VEGETABLES:
        assert call["tools"].check_challenge_vegetable(options, vegetable)["status"] == "ok"
    assert (
        call["tools"].check_challenge_vegetable(
            {**options, "allergy_status": "unknown"}, "브로콜리"
        )["status"]
        != "ok"
    )


@pytest.mark.parametrize(
    ("error_name", "message"),
    [
        ("ProfileNotFound", "시연 가구의 가족 프로필을 먼저 설정해 주세요."),
        (
            "ChallengeVersionConflict",
            "이미 도전이 설정된 가구입니다. 최초 설정은 새 시연 가구에서 실행해 주세요.",
        ),
    ],
)
def test_demo_seed_cli_explains_setup_errors(monkeypatch, capsys, error_name, message):
    import sys

    seed = load_demo_module("seed_challenge")
    monkeypatch.setattr(seed, "seed_challenge", Mock(side_effect=getattr(seed, error_name)))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "seed_challenge.py",
            "--household-id",
            str(uuid4()),
            "--parent-id",
            str(uuid4()),
            "--vegetable",
            "브로콜리",
            "--demo-mysql-server-uuid",
            str(uuid4()),
        ],
    )

    with pytest.raises(SystemExit) as error:
        seed.main()

    assert error.value.code == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err.splitlines() == [message]
