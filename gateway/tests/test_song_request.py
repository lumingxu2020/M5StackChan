import subprocess

import httpx
import pytest

from stackchan_gateway import mac, song_request, tools

MUSIC = "computer_butler_music_control"
SPOTIFY = "computer_butler_spotify_control"
URI = "spotify:track:" + "A" * 22


@pytest.mark.anyio
@pytest.mark.parametrize("title, artist", [
    ("晴天", ""), ("", "周杰伦"), ("晴天", "周杰伦"), ('A "quoted" song', "歌手"),
])
async def test_music_request(monkeypatch, title, artist):
    def fake(script, *, arguments, timeout):
        assert arguments == [title, artist]
        assert all(value not in script for value in arguments if value)
        return {"value": f"ok\t{title or '晴天'}\t{artist or '周杰伦'}"}

    monkeypatch.setattr(mac, "_applescript", fake)
    result = await tools.execute(MUSIC, {"action": "play", "title": title, "artist": artist})
    assert result == {"playing": True, "player": "music", "title": title or "晴天", "artist": artist or "周杰伦"}


@pytest.mark.anyio
@pytest.mark.parametrize("tool, method", [(MUSIC, "music_control"), (SPOTIFY, "spotify_control")])
async def test_transport_controls_unchanged(monkeypatch, tool, method):
    monkeypatch.setattr(mac, method, lambda action: {"action": action})
    monkeypatch.setattr(mac, "_applescript", lambda *a, **kw: pytest.fail("unexpected playback"))
    for action in ("play", "pause", "next", "previous"):
        assert await tools.execute(tool, {"action": action}) == {"action": action}
    assert "error" in await tools.execute(tool, {"action": "next", "artist": "甲"})
    for title in ("a\x00b", "ab\ncd", "a" * 151):
        assert "error" in await tools.execute(tool, {"action": "play", "title": title})
    assert tool not in {spec.name for spec in tools.autonomous_tools("safe")}
    assert tools.get(tool).json_schema()["required"] == ["action"]


@pytest.mark.parametrize("reply", [{"value": "missing"}, {"value": "unconfirmed"}, {"error": "private"}])
def test_no_false_success(monkeypatch, reply):
    monkeypatch.setattr(mac, "_applescript", lambda *a, **kw: reply)
    result = song_request.play("music", "歌名", "")
    assert "error" in result and "private" not in str(result)


def test_timeout(monkeypatch):
    def timeout(*a, **kw):
        raise subprocess.TimeoutExpired("private", 8)
    monkeypatch.setattr(mac, "_applescript", timeout)
    assert "超时" in song_request.play("music", "", "歌手")["error"]


def test_spotify_unconfigured(monkeypatch):
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setattr(httpx, "Client", lambda **kw: pytest.fail("unexpected network"))
    assert "配置" in song_request.play("spotify", "晴天", "")["error"]


def spotify_mock(monkeypatch, tracks, status=200):
    for key, value in [("CLIENT_ID", "example"), ("CLIENT_SECRET", "secret"), ("MARKET", "tw")]:
        monkeypatch.setenv("SPOTIFY_" + key, value)

    def handler(request):
        if request.url.host == "accounts.spotify.com":
            assert request.method == "POST" and request.headers["Authorization"].startswith("Basic ")
            return httpx.Response(200, json={"access_token": "test-token"})
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.params["market"] == "TW"
        assert request.url.params["q"] in {"track:晴天 artist:周杰伦", "artist:周杰伦", "track:晴天"}
        return httpx.Response(status, json={"tracks": {"items": tracks}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "Client", lambda **kw: client)


@pytest.mark.anyio
@pytest.mark.parametrize("title, artist", [("晴天", "周杰伦"), ("", "周杰伦"), ("晴天", "")])
async def test_spotify_matches_and_plays(monkeypatch, title, artist):
    match = {"uri": URI, "name": "晴天", "artists": [{"name": "周杰伦"}]}
    spotify_mock(monkeypatch, [
        dict(match, name="别的歌", artists=[{"name": "别人"}]),
        dict(match, uri="invalid"), dict(match, is_playable=False), match,
    ])

    def fake(script, *, arguments, timeout):
        assert arguments == [URI] and "play track" in script
        return {"value": "ok"}

    monkeypatch.setattr(mac, "_applescript", fake)
    result = await tools.execute(SPOTIFY, {"action": "play", "title": title, "artist": artist})
    assert result == {"playing": True, "player": "spotify", "title": "晴天", "artist": "周杰伦"}


@pytest.mark.parametrize("status", [200, 401, 429])
def test_spotify_does_not_play_wrong_artist_or_leak_credentials(monkeypatch, status):
    spotify_mock(monkeypatch, [{"name": "晴天", "artists": [{"name": "别人"}], "uri": URI}], status)
    monkeypatch.setattr(mac, "_applescript", lambda *a, **kw: pytest.fail("unexpected playback"))
    result = song_request.play("spotify", "晴天", "周杰伦")
    assert "error" in result and "secret" not in str(result) and "test-token" not in str(result)


def test_spotify_chinese_artist_english_result(monkeypatch):
    spotify_mock(monkeypatch, [{"name": "晴天", "artists": [{"name": "Jay Chou"}], "uri": URI}])
    assert song_request._search_spotify("晴天", "周杰伦")["artist"] == "Jay Chou"


def test_spotify_timeout_no_playback(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("private")

    monkeypatch.setattr(httpx.Client, "post", timeout)
    spotify_mock(monkeypatch, [])
    monkeypatch.setattr(mac, "_applescript", lambda *a, **kw: pytest.fail("unexpected playback"))
    result = song_request.play("spotify", "晴天", "周杰伦")
    assert "超时" in result["error"] and "private" not in result["error"]


def test_spotify_track_metadata_with_commas(monkeypatch):
    monkeypatch.setattr(mac, "_applescript", lambda *a, **kw: {
        "value": "Song, Part I\tA, B\tAlbum, Vol. 2\t3,5\tplaying"
    })
    assert mac.spotify_now_playing() == {
        "playing": True, "track": "Song, Part I", "artist": "A, B",
        "album": "Album, Vol. 2", "position_seconds": 3.5, "state": "playing",
    }
