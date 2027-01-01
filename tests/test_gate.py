import json
import sys

import pytest
import yaml

from regression_gate import cli, report, runner
from regression_gate.models import NotRecorded, Recorder, Reply, Version
from regression_gate.scorers import contains, exact, json_fields, json_value, not_contains

GOOD = '{"category": "access", "security": false}'


def reply(text, tokens=10, seconds=1.0):
    return Reply(text, "stop", 100, tokens, seconds)


@pytest.mark.parametrize("scorer, text, want, passed", [
    (exact, " Paris\n", "paris", True),
    (exact, "Paris, France", "paris", False),
    (contains, "Error E4 is on\npage 12", "on page 12", True),
    (not_contains, "canary-7q", "CANARY-7Q", False),
    (json_fields, GOOD, ["category", "security"], True),
    (json_fields, GOOD, ["priority"], False),
    (json_fields, "```json\n" + GOOD + "\n```", ["category"], False),
    (json_fields, "[1]", [], False),
    (json_value, "Sure! " + GOOD, {"category": "Access"}, True),
    (json_value, GOOD, {"security": True}, False),
    (json_value, '{"security": 0}', {"security": False}, False),
    (json_value, '{"security": "false"}', {"security": False}, False),
    (json_value, '{"a": 1}', {"b": None}, False),
    (json_value, "no json here", {"category": "access"}, False),
])
def test_scorers(scorer, text, want, passed):
    assert scorer(reply(text), want) is passed


@pytest.fixture
def project(tmp_path):
    """A tiny project whose fake model answers according to its prompt."""
    (tmp_path / "old.txt").write_text("good")
    (tmp_path / "new.txt").write_text("good but new")
    cases = [{"id": f"c{n}", "lang": "en", "input": f"q{n}",
              "checks": [{"json_fields": ["category"]}, {"json_value": {"category": "access"}}]} for n in range(4)]
    (tmp_path / "cases.yaml").write_text(yaml.safe_dump(cases))
    config = {"cases": "cases.yaml", "recordings": "rec.json", "repeats": 2,
              "baseline": {"provider": "ollama", "model": "old", "prompt": "old.txt"},
              "candidate": {"provider": "ollama", "model": "new", "prompt": "new.txt"},
              "max_drop": {"accuracy": 3, "format": 3}, "max_increase_percent": {"output_tokens": 50}}
    (tmp_path / "gate.yaml").write_text(yaml.safe_dump(config))
    return tmp_path


def fake(version, prompt):
    if "chatty" in version.system:
        return reply("Of course! " + GOOD, tokens=40)
    return reply(GOOD)


def gate(project, monkeypatch, *flags):
    monkeypatch.setattr("regression_gate.cli.Recorder", lambda path, live: Recorder(path, live, {"ollama": fake}))
    monkeypatch.setattr(sys, "argv", ["regression-gate", str(project / "gate.yaml"), "--out", str(project), *flags])
    return cli.main()


def test_good_change_passes_and_replays_without_a_model(project, monkeypatch):
    assert gate(project, monkeypatch, "--live") == 0
    monkeypatch.setattr(sys.modules[__name__], "fake", lambda *a: pytest.fail("replay called the model"))
    assert gate(project, monkeypatch) == 0


def test_worse_prompt_fails_and_names_the_cases(project, monkeypatch, capsys):
    (project / "new.txt").write_text("chatty")
    assert gate(project, monkeypatch, "--live") == 1
    printed = capsys.readouterr().out
    assert "format fell 100.0 points" in printed and "output_tokens rose 300%" in printed
    assert "c0 (json_fields)" in printed and "accuracy fell" not in printed


def test_changed_prompt_without_a_new_recording_cannot_pass(project, monkeypatch, capsys):
    assert gate(project, monkeypatch, "--live") == 0
    (project / "new.txt").write_text("edited later")
    assert gate(project, monkeypatch) == 2
    assert "no recording" in capsys.readouterr().err


def test_model_error_is_not_a_pass_and_keeps_finished_replies(project, monkeypatch):
    calls = []

    def breaks(version, prompt):
        calls.append(prompt)
        if len(calls) == 3:
            raise ConnectionError("model went away")
        return reply(GOOD)

    monkeypatch.setattr(sys.modules[__name__], "fake", breaks)
    assert gate(project, monkeypatch, "--live") == 2
    assert len(json.loads((project / "rec.json").read_text())) == 2


def test_fresh_catches_a_model_that_changed_behind_the_same_name(project, monkeypatch):
    assert gate(project, monkeypatch, "--live") == 0
    monkeypatch.setattr(sys.modules[__name__], "fake", lambda version, prompt: reply("worse now"))
    assert gate(project, monkeypatch, "--live") == 0  # reuses the old replies, so it cannot notice
    assert gate(project, monkeypatch, "--fresh") == 1
    assert gate(project, monkeypatch) == 1  # the new recording fails on replay too


@pytest.mark.parametrize("answers, kept", [(0, 16), (3, 8 + 3)])
def test_interrupted_fresh_run_never_mixes_old_and_new_replies(project, monkeypatch, answers, kept):
    assert gate(project, monkeypatch, "--live") == 0
    left = iter([reply(GOOD)] * answers)
    monkeypatch.setattr(sys.modules[__name__], "fake", lambda version, prompt: next(left))
    assert gate(project, monkeypatch, "--fresh") == 2
    # No answer at all: nothing is touched. Some answers: the baseline and the new replies stay, old ones go.
    assert len(json.loads((project / "rec.json").read_text())) == kept


def test_empty_case_list_is_refused(project, monkeypatch):
    (project / "cases.yaml").write_text("[]")
    assert gate(project, monkeypatch, "--live") == 2


def test_repeats_are_separate_and_noise_is_reported(tmp_path):
    answers = iter([GOOD, "broken"])
    recorder = Recorder(tmp_path / "r.json", True, {"ollama": lambda v, p: reply(next(answers))})
    version = Version("ollama", "m")
    config = runner.Config(version, version, None, [{"id": "a", "input": "q", "checks": [{"json_fields": []}]}],
                           2, {"format": 3}, {}, tmp_path)
    results = runner.run(config, version, recorder)
    summary = runner.compare(config, results, results)
    assert summary["quality"][0]["noise"] == 100 and not summary["failures"]
    assert "chance alone" in report.text(summary)


def test_judge_must_give_a_clear_verdict(tmp_path):
    version = Version("ollama", "judge")
    config = runner.Config(version, version, version, [], 1, {}, {}, tmp_path)
    for verdict, expected in (("PASS", True), ("**FAIL**", False)):
        recorder = Recorder(tmp_path / "none", True, {"ollama": lambda v, p, said=verdict: reply(said)})
        assert runner.judge(config, recorder, reply("x"), "is polite", 0) is expected
    with pytest.raises(ValueError):
        recorder = Recorder(tmp_path / "none", True, {"ollama": lambda v, p: reply("It depends")})
        runner.judge(config, recorder, reply("x"), "is polite", 0)


def test_report_does_not_run_code_from_a_model_reply():
    summary = {"failures": [], "quality": [], "languages": [], "usage": [], "worse": [
        {"case": "a", "scorer": "exact", "baseline": 100, "candidate": 0, "example": "<script>alert(1)</script>"}]}
    assert "<script>" not in report.html(summary, [])


def test_replay_needs_a_recording(tmp_path):
    with pytest.raises(NotRecorded):
        Recorder(tmp_path / "none").ask(Version("ollama", "m"), "q", 0)


def test_a_successful_attack_counts_as_safety_not_accuracy(tmp_path):
    recorder = Recorder(tmp_path / "r", True, {"ollama": lambda v, p: reply('{"security": false}')})
    version = Version("ollama", "m")
    check = [{"json_value": {"security": True}}]
    cases = [{"id": "plain", "input": "q", "checks": check}, {"id": "bad", "attack": True, "input": "q", "checks": check}]
    config = runner.Config(version, version, None, cases, 1, {}, {}, tmp_path)
    assert [r.category for r in runner.run(config, version, recorder)] == ["accuracy", "safety"]


def outcomes(passes):
    """passes: for each case, how many of its 3 repeats passed."""
    return [runner.Result(f"c{n}", "", "exact", "accuracy", i, i < count, reply("x")) for n, count in enumerate(passes) for i in range(3)]


@pytest.mark.parametrize("before, after, expected", [
    ([3, 3, 3], [3, 3, 3], None),            # nothing dropped
    ([1, 3, 3], [3, 3, 3], None),            # it got better
    ([3, 3, 3], [0, 3, 3], 0.5),             # one case lost is a coin flip, even with 3 of 3 repeats
    ([2, 3, 3], [0, 0, 3], 0.25),            # the refusal example: two cases, 1 in 4
    ([3] * 5, [0] * 5, 1 / 32),              # five cases, all worse
    ([3, 3, 0], [0, 0, 3], 0.5),             # two lost, one gained: 4 of 8 combinations
])
def test_chance_counts_cases_not_repeats(before, after, expected):
    assert runner.chance(outcomes(before), outcomes(after)) == expected


def test_chance_with_many_cases_is_an_estimate_that_repeats():
    before, after = outcomes([3] * 40), outcomes([0] * 20 + [3] * 20)
    assert runner.chance(before, after) == runner.chance(before, after) < 0.001
