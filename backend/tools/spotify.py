import asyncio
import time

import spotipy
from spotipy.oauth2 import SpotifyOAuth

from config import get_settings

_REDIRECT_URI = "http://127.0.0.1:8888/callback"
_SCOPE = "user-read-playback-state user-modify-playback-state"

_NOT_CONFIGURED = (
    "Spotify is not configured. Set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET in .env "
    "(from https://developer.spotify.com/dashboard), then run tools/spotify_auth.py once "
    "to get SPOTIFY_REFRESH_TOKEN."
)

# Cached access token — refreshed from the long-lived refresh token when near expiry.
_token_cache: dict = {}


def _client() -> spotipy.Spotify | None:
    settings = get_settings()
    if not (settings.spotify_client_id and settings.spotify_client_secret and settings.spotify_refresh_token):
        return None
    if not _token_cache or _token_cache["expires_at"] - 60 < time.time():
        oauth = SpotifyOAuth(
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
            redirect_uri=_REDIRECT_URI,
            scope=_SCOPE,
            open_browser=False,
        )
        info = oauth.refresh_access_token(settings.spotify_refresh_token)
        _token_cache.update({"access_token": info["access_token"], "expires_at": info["expires_at"]})
    return spotipy.Spotify(auth=_token_cache["access_token"])


def _friendly_error(e: spotipy.SpotifyException) -> str:
    if e.reason == "NO_ACTIVE_DEVICE" or e.http_status == 404:
        return "No active Spotify device — open Spotify on a device and start playback once, then try again."
    if e.http_status == 403 and "PREMIUM_REQUIRED" in str(e):
        return "Playback control requires Spotify Premium."
    return f"Spotify error: {e.msg}"


def _spotify_play(query: str) -> str:
    sp = _client()
    if sp is None:
        return _NOT_CONFIGURED
    try:
        if not query:
            sp.start_playback()
            return "Playback resumed."
        results = sp.search(q=query, type="track", limit=1)
        tracks = results["tracks"]["items"]
        if not tracks:
            return f"No track found matching '{query}'."
        track = tracks[0]
        sp.start_playback(uris=[track["uri"]])
        artists = ", ".join(a["name"] for a in track["artists"])
        return f"Playing: {track['name']} by {artists}"
    except spotipy.SpotifyException as e:
        return _friendly_error(e)


def _spotify_pause() -> str:
    sp = _client()
    if sp is None:
        return _NOT_CONFIGURED
    try:
        sp.pause_playback()
        return "Playback paused."
    except spotipy.SpotifyException as e:
        return _friendly_error(e)


def _spotify_next() -> str:
    sp = _client()
    if sp is None:
        return _NOT_CONFIGURED
    try:
        sp.next_track()
        return "Skipped to the next track."
    except spotipy.SpotifyException as e:
        return _friendly_error(e)


def _spotify_volume(level: int) -> str:
    sp = _client()
    if sp is None:
        return _NOT_CONFIGURED
    level = max(0, min(100, int(level)))
    try:
        sp.volume(level)
        return f"Volume set to {level}%."
    except spotipy.SpotifyException as e:
        return _friendly_error(e)


def _spotify_now_playing() -> str:
    sp = _client()
    if sp is None:
        return _NOT_CONFIGURED
    try:
        playback = sp.current_playback()
    except spotipy.SpotifyException as e:
        return _friendly_error(e)
    if not playback or not playback.get("item"):
        return "Nothing is currently playing."
    track = playback["item"]
    artists = ", ".join(a["name"] for a in track["artists"])
    state = "Playing" if playback.get("is_playing") else "Paused"
    return f"{state}: {track['name']} by {artists} — album: {track['album']['name']}"


async def spotify_play(query: str = "") -> str:
    return await asyncio.to_thread(_spotify_play, query)


async def spotify_pause() -> str:
    return await asyncio.to_thread(_spotify_pause)


async def spotify_next() -> str:
    return await asyncio.to_thread(_spotify_next)


async def spotify_volume(level: int) -> str:
    return await asyncio.to_thread(_spotify_volume, level)


async def spotify_now_playing() -> str:
    return await asyncio.to_thread(_spotify_now_playing)
