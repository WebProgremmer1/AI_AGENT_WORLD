from civilization.cli import format_event, main
from civilization.events import Event


def test_format_events():
    ok = Event(tick=3, agent_id="ada", kind="action", action="rest", detail="energy +20")
    rejected = Event(
        tick=4,
        agent_id="bram",
        kind="action",
        action="move to moon",
        success=False,
        detail="'moon' is not adjacent",
    )
    status = Event(tick=5, agent_id="cleo", kind="status", detail="is starving")
    assert format_event(ok) == "t003  ada    ok rest             energy +20"
    assert "NO move to moon" in format_event(rejected)
    assert "rejected: 'moon' is not adjacent" in format_event(rejected)
    assert format_event(status) == "t005  cleo   !! is starving"


def test_run_prints_timeline_and_daily_summary(capsys):
    assert main(["run", "--ticks", "24", "--seed", "1"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("t000")
    assert "--- day 1, tick 24 ---" in output
    assert output.count("--- day") == 1  # no duplicate summary at a day boundary


def test_run_can_hide_waits(capsys):
    main(["run", "--ticks", "30", "--hide-waits"])
    assert " wait " not in capsys.readouterr().out
