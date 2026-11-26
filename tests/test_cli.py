import json

from mirrorbot.cli import main


def test_plan_command_prints_plan(capsys):
    assert main(["plan"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["task"] == "red_cube_to_zone_B"
    assert "not executed" in report["note"]
    assert len(report["steps"]) == 8


def test_doctor_command(capsys):
    assert main(["doctor"]) == 0
    assert "pybullet:" in capsys.readouterr().out
