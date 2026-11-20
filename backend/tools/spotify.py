import asyncio
import time

import spotipy
from spotipy.oauth2 import SpotifyOAuth

from config import get_settings

_REDIRECT_URI = "http://127.0.0.1:8888/callback"
_SCOPE = "user-read-playback-state user-modify-playback-state playlist-read-private playlist-read-collaborative"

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


def _spotify_status() -> dict:
    sp = _client()
    if sp is None:
        return {"configured": False, "error": _NOT_CONFIGURED}
    try:
        playback = sp.current_playback() or {}
        item = playback.get("item") or {}
        return {"configured": True, "playing": bool(playback.get("is_playing")), "volume": playback.get("device", {}).get("volume_percent"), "track": {"name": item.get("name", ""), "artists": ", ".join(a["name"] for a in item.get("artists", [])), "album": item.get("album", {}).get("name", ""), "artwork": next((image["url"] for image in item.get("album", {}).get("images", []) if image.get("url")), ""), "duration_ms": item.get("duration_ms", 0), "progress_ms": playback.get("progress_ms", 0)} if item else None}
    except spotipy.SpotifyException as exc:
        return {"configured": True, "error": _friendly_error(exc)}


def _spotify_queue() -> list[dict]:
    sp = _client()
    if sp is None: return []
    try:
        return [{"name": item["name"], "artists": ", ".join(a["name"] for a in item["artists"]), "artwork": next((image["url"] for image in item.get("album", {}).get("images", []) if image.get("url")), "")} for item in sp.queue().get("queue", [])[:8]]
    except spotipy.SpotifyException: return []


def _spotify_playlists() -> list[dict]:
    sp = _client()
    if sp is None: return []
    try:
        return [{"name": item["name"], "uri": item["uri"], "artwork": next((image["url"] for image in item.get("images", []) if image.get("url")), ""), "tracks": item.get("tracks", {}).get("total", 0)} for item in sp.current_user_playlists(limit=12).get("items", [])]
    except spotipy.SpotifyException: return []


def _spotify_play_playlist(uri: str) -> str:
    sp = _client()
    if sp is None: return _NOT_CONFIGURED
    try:
        sp.start_playback(context_uri=uri)
        return "Playlist started."
    except spotipy.SpotifyException as exc: return _friendly_error(exc)


async def spotify_status() -> dict: return await asyncio.to_thread(_spotify_status)
async def spotify_queue() -> list[dict]: return await asyncio.to_thread(_spotify_queue)
async def spotify_playlists() -> list[dict]: return await asyncio.to_thread(_spotify_playlists)
async def spotify_play_playlist(uri: str) -> str: return await asyncio.to_thread(_spotify_play_playlist, uri)
