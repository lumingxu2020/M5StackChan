"""Play one requested track via Music's library or Spotify's desktop player."""
from __future__ import annotations

import os
import random
import re
import subprocess
from typing import Any

import httpx

from . import mac

# Spotify can return an English display name for a Chinese artist query.
_ARTIST_NAMES = (
    {"周杰伦", "周杰倫", "jay chou"},
    {"陈奕迅", "陳奕迅", "eason chan"},
)

# Keep all user input in argv. A failed search must never resume the old queue.
_MUSIC = """
on run argv
    set wantedTitle to item 1 of argv
    set wantedArtist to item 2 of argv
    tell application "Music"
        set lib to library playlist 1
        if wantedTitle is "" then
            set hits to (every track of lib whose artist is wantedArtist)
        else if wantedArtist is "" then
            set hits to (every track of lib whose name is wantedTitle)
        else
            set hits to (every track of lib whose name is wantedTitle and artist is wantedArtist)
        end if
        if hits is {} then return "missing"
        if wantedTitle is "" then
            set chosenTrack to some item of hits
        else
            set chosenTrack to item 1 of hits
        end if
        set wantedID to persistent ID of chosenTrack
        play chosenTrack
        repeat 15 times
            delay 0.2
            try
                if player state is playing and persistent ID of current track is wantedID then
                    return "ok" & tab & (name of current track) & tab & (artist of current track)
                end if
            end try
        end repeat
        return "unconfirmed"
    end tell
end run
"""

_SPOTIFY = """
on run argv
    set wantedURI to item 1 of argv
    if application "Spotify" is not running then
        do shell script "/usr/bin/open -g -a Spotify"
        repeat 25 times
            delay 0.2
            if application "Spotify" is running then exit repeat
        end repeat
    end if
    tell application "Spotify"
        play track wantedURI
        set lastPosition to missing value
        set stalledSamples to 0
        set retried to false
        repeat 65 times
            delay 0.2
            try
                if player state is playing and id of current track is wantedURI then
                    set currentPosition to player position
                    if lastPosition is not missing value and currentPosition > lastPosition then return "ok"
                    set lastPosition to currentPosition
                    if currentPosition is 0 and not retried then
                        set stalledSamples to stalledSamples + 1
                        if stalledSamples is 25 then
                            set retried to true
                            pause
                            delay 0.4
                            if id of current track is wantedURI and player state is paused then play
                        end if
                    else
                        set stalledSamples to 0
                    end if
                else
                    set stalledSamples to 0
                    set lastPosition to missing value
                end if
            end try
        end repeat
        return "unconfirmed"
    end tell
end run
"""


def _search_spotify(title: str, artist: str) -> dict[str, str]:
    client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    market = os.getenv("SPOTIFY_MARKET", "").strip().upper()
    if not client_id or not secret or not re.fullmatch("[A-Z]{2}", market):
        return {"error": "Spotify 点歌需要在网关配置应用凭据和两位地区代码。"}
    query = " ".join(f"{key}:{value}" for key, value in (("track", title), ("artist", artist)) if value)
    requested = artist.casefold()
    artist_names = next((group for group in _ARTIST_NAMES if requested in group), {requested})
    try:
        with httpx.Client(timeout=12) as client:
            auth = client.post(
                "https://accounts.spotify.com/api/token",
                auth=(client_id, secret), data={"grant_type": "client_credentials"},
            )
            token = auth.raise_for_status().json()["access_token"]
            response = client.get(
                "https://api.spotify.com/v1/search",
                headers={"Authorization": f"Bearer {token}"},
                params={"q": query, "type": "track", "market": market, "limit": 10},
            )
            items = response.raise_for_status().json()["tracks"]["items"]
        matches = []
        for track in items:
            if not track or track.get("is_playable") is False:
                continue
            if not re.fullmatch(r"spotify:track:[a-zA-Z0-9]{22}", track.get("uri", "")):
                continue
            names = [person["name"] for person in track["artists"]]
            if title and title.casefold() != track["name"].casefold():
                continue
            if artist and not any(name.casefold() in artist_names for name in names):
                continue
            matches.append({"uri": track["uri"], "title": track["name"], "artist": ", ".join(names)})
    except httpx.TimeoutException:
        return {"error": "Spotify 授权或搜索超时，尚未发送播放指令，请稍后重试。"}
    except httpx.HTTPStatusError as exc:
        return {"error": f"Spotify 请求失败（HTTP {exc.response.status_code}），请检查授权或稍后重试。"}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return {"error": "无法获取 Spotify 搜索结果，请检查网络和配置。"}
    if not matches:
        return {"error": "Spotify 没找到匹配的歌曲，请核对歌名、歌手和地区。"}
    return matches[0] if title else random.choice(matches)


def play(player: str, title: str, artist: str) -> dict[str, Any]:
    if not title and not artist:
        return {"error": "请提供歌名或歌手。"}
    if any(len(value) > 150 or not value.isprintable() for value in (title, artist)):
        return {"error": "歌名和歌手各限 150 个字符，不能包含控制字符。"}
    if player == "spotify":
        match = _search_spotify(title, artist)
        if "error" in match:
            return match
        script, args = _SPOTIFY, [match["uri"]]
        title, artist = match["title"], match["artist"]
    elif player == "music":
        script, args = _MUSIC, [title, artist]
    else:
        return {"error": "不支持该播放器。"}
    try:
        timeout = 28 if player == "spotify" else mac.LONG_TIMEOUT_SECONDS
        result = mac._applescript(script, arguments=args, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"error": "播放器响应超时，未确认播放。"}
    if "error" in result:
        return {"error": "点歌失败，请检查播放器、登录状态及 macOS 自动化权限。"}
    status, _, details = result["value"].partition("\t")
    if status == "missing":
        return {"error": "Mac 音乐资料库中没有匹配项，请先添加歌曲或核对歌名和歌手。"}
    if status != "ok":
        return {"error": "已发送点歌请求，但播放器尚未确认播放指定歌曲。"}
    if player == "music":
        title, _, artist = details.partition("\t")
    return {"playing": True, "player": player, "title": title, "artist": artist}
