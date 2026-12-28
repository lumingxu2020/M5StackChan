from unittest.mock import patch

from stackchan_gateway import mac


def test_reminder_list_name_is_passed_as_osascript_argument():
    hostile = 'x"\nend tell\ndo shell script "false"'
    with patch("stackchan_gateway.mac._command_exists", return_value=True), patch(
        "stackchan_gateway.mac._run"
    ) as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""

        result = mac.reminders_pending(hostile)

    command = run.call_args.args[0]
    script = command[2]
    assert result == {"list": hostile, "items": []}
    assert hostile not in script
    assert command[-1] == hostile
    assert command[-2] == "--"


def test_weather_url_encodes_location():
    with patch("stackchan_gateway.mac._command_exists", return_value=True), patch(
        "stackchan_gateway.mac._run"
    ) as run:
        run.return_value.returncode = 0
        run.return_value.stdout = '{"current_condition": [{"temp_C": "22"}], "nearest_area": [{"areaName": [{"value": "New York"}]}]}'
        run.return_value.stderr = ""

        result = mac.weather("New York?foo=bar")

    command = run.call_args.args[0]
    assert command[-1] == "https://wttr.in/New%20York%3Ffoo%3Dbar?format=j1&lang=zh"
    assert result["temp_c"] == "22"


def test_speak_uses_extended_timeout():
    with patch("stackchan_gateway.mac._command_exists", return_value=True), patch(
        "stackchan_gateway.mac._run"
    ) as run:
        run.return_value.returncode = 0
        run.return_value.stdout = ""
        run.return_value.stderr = ""

        result = mac.speak("这是一段比较长的测试语音。")

    assert result == {"said": "这是一段比较长的测试语音。"}
    assert run.call_args.kwargs["timeout"] == mac.SPEAK_TIMEOUT_SECONDS
    assert mac.SPEAK_TIMEOUT_SECONDS >= 20.0
