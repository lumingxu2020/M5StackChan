from __future__ import annotations

import json
import subprocess

import pytest

from stackchan_gateway import mac, tools


NEW_TOOLS = [
    "computer_butler_close_app",
    "computer_butler_music_control",
    "computer_butler_dark_mode",
    "computer_butler_screenshot",
    "computer_butler_sleep_display",
    "computer_butler_search_files",
    "computer_butler_list_shortcuts",
    "computer_butler_run_shortcut",
]


def test_new_desktop_tools_registered():
    names = {spec.name for spec in tools.all_tools()}
    for name in NEW_TOOLS:
        assert name in names


def test_weather_parses_nearest_area_dict(monkeypatch):
    payload = {
        "current_condition": [
            {
                "temp_C": "18",
                "FeelsLikeC": "17",
                "humidity": "60",
                "lang_zh": [{"value": "晴"}],
                "windspeedKmph": "12",
                "observation_time": "10:00 AM",
            }
        ],
        "nearest_area": [{"areaName": [{"value": "Shanghai"}]}],
    }

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(mac, "_command_exists", lambda name: True)
    monkeypatch.setattr(mac, "_run", fake_run)

    result = mac.weather("Shanghai")
    assert result["location"] == "Shanghai"
    assert result["temp_c"] == "18"
    assert result["description"] == "晴"


def test_dark_mode_rejects_invalid_action():
    assert "error" in mac.dark_mode("invalid")


def test_screenshot_rejects_invalid_target():
    assert "error" in mac.screenshot("invalid")


def test_search_files_rejects_empty_and_control_chars():
    assert "error" in mac.search_files("")
    assert "error" in mac.search_files("bad\x00name")


def test_run_shortcut_rejects_missing_shortcut(monkeypatch):
    monkeypatch.setattr(mac, "list_shortcuts", lambda: {"count": 1, "shortcuts": ["早安模式"]})
    result = mac.run_shortcut("不存在的指令")
    assert "error" in result


def test_run_shortcut_executes_exact_case_insensitive_match(monkeypatch):
    seen = {}

    def fake_run(args, *, timeout=4.0, input_text=None):
        seen["args"] = args
        seen["input_text"] = input_text
        return subprocess.CompletedProcess(args, 0, stdout="完成", stderr="")

    monkeypatch.setattr(mac, "list_shortcuts", lambda: {"count": 1, "shortcuts": ["Daily Briefing"]})
    monkeypatch.setattr(mac, "_run", fake_run)

    result = mac.run_shortcut("daily briefing", "hi")
    assert result == {"ran": "Daily Briefing", "output": "完成"}
    assert seen["args"] == ["/usr/bin/shortcuts", "run", "Daily Briefing"]
    assert seen["input_text"] == "hi"


def test_music_control_rejects_invalid_action():
    assert "error" in mac.music_control("shuffle")


@pytest.mark.anyio
async def test_tools_execute_sleep_display(monkeypatch):
    monkeypatch.setattr(mac, "sleep_display", lambda: {"display_slept": True})
    assert await tools.execute("computer_butler_sleep_display", {}) == {"display_slept": True}


def test_close_app_refuses_finder_and_invalid_bundle_id():
    assert "error" in mac.close_app("com.apple.finder", "访达")
    assert "error" in mac.close_app("not valid!", "BadApp")


def test_close_app_not_running(monkeypatch):
    monkeypatch.setattr(mac, "_applescript", lambda *args, **kwargs: {"value": "false"})
    assert mac.close_app("com.apple.Safari", "Safari") == {"closed": "Safari", "was_running": False}


def test_close_app_quits_when_running(monkeypatch):
    calls = []

    def fake_applescript(script, *, timeout=4.0, arguments=None):
        calls.append((script, arguments))
        if len(calls) == 1:
            return {"value": "true"}
        return {"value": ""}

    monkeypatch.setattr(mac, "_applescript", fake_applescript)
    assert mac.close_app("com.apple.Safari", "Safari") == {"closed": "Safari", "was_running": True}
    assert len(calls) == 2
    assert "quit" in calls[1][0]
    assert calls[1][1] == ["com.apple.Safari"]


@pytest.mark.anyio
async def test_close_app_enforces_allowlist(monkeypatch):
    from stackchan_gateway import tool_access

    monkeypatch.setattr(tool_access, "find_app", lambda name: None)
    result = await tools.execute("computer_butler_close_app", {"name": "UnknownApp"})
    assert result.get("blocked") is True

