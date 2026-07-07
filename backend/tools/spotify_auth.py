"""One-time helper: runs the Spotify OAuth browser flow and prints the refresh
token to paste into .env as SPOTIFY_REFRESH_TOKEN.

The Settings tab now runs this same flow in-app (POST /setup/spotify/connect)
and writes the token to .env itself — this script is kept as a fallback.

Prerequisites:
1. Create an app at https://developer.spotify.com/dashboard (free).
2. In the app's settings, add http://127.0.0.1:8888/callback as a Redirect URI.
3. Put SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET in the project root .env.

Run from backend/:  .venv\\Scripts\\python.exe tools\\spotify_auth.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spotipy.cache_handler import MemoryCacheHandler
from spotipy.oauth2 import SpotifyOAuth

from config import get_settings
from tools.spotify import _REDIRECT_URI, _SCOPE


def main() -> None:
    settings = get_settings()
    if not (settings.spotify_client_id and settings.spotify_client_secret):
        print("Set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET in .env first.")
        sys.exit(1)
    oauth = SpotifyOAuth(
        client_id=settings.spotify_client_id,
        client_secret=settings.spotify_client_secret,
        redirect_uri=_REDIRECT_URI,
        scope=_SCOPE,
        cache_handler=MemoryCacheHandler(),
        open_browser=True,
    )
    code = oauth.get_auth_response()  # opens the browser, catches the redirect locally
    token_info = oauth.get_access_token(code, as_dict=True, check_cache=False)
    print("\nAdd this line to your .env:\n")
    print(f"SPOTIFY_REFRESH_TOKEN={token_info['refresh_token']}")


if __name__ == "__main__":
    main()
