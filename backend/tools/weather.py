import asyncio

import requests

from config import get_settings

_TIMEOUT_SECONDS = 10
_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes (Open-Meteo's weather_code field).
_WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _condition(code) -> str:
    return _WEATHER_CODES.get(code, "Unknown conditions")


def _geocode(location: str):
    resp = requests.get(
        _GEOCODE_URL, params={"name": location, "count": 1}, timeout=_TIMEOUT_SECONDS
    )
    resp.raise_for_status()
    results = resp.json().get("results")
    if not results:
        return None
    hit = results[0]
    name = hit["name"]
    if hit.get("admin1"):
        name += f", {hit['admin1']}"
    if hit.get("country"):
        name += f", {hit['country']}"
    return hit["latitude"], hit["longitude"], name


def _fetch_forecast(lat: float, lon: float) -> dict:
    resp = requests.get(
        _FORECAST_URL,
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 7,
            "temperature_unit": "fahrenheit",
            "wind_speed_unit": "mph",
        },
        timeout=_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return resp.json()


def _day_line(daily: dict, i: int) -> str:
    return (
        f"{_condition(daily['weather_code'][i])}, "
        f"high {round(daily['temperature_2m_max'][i])}°F / low {round(daily['temperature_2m_min'][i])}°F, "
        f"{daily['precipitation_probability_max'][i]}% chance of precipitation"
    )


def _get_weather(location: str, when: str) -> str:
    if not location:
        location = get_settings().default_location
    if not location:
        return "No location given and no DEFAULT_LOCATION configured — please specify a location."

    try:
        geo = _geocode(location)
        if geo is None:
            return f"Could not find a location matching '{location}'."
        lat, lon, name = geo
        data = _fetch_forecast(lat, lon)
    except requests.RequestException as e:
        return f"Error fetching weather: {e}"

    daily = data["daily"]
    if when == "tomorrow":
        return f"Weather in {name} tomorrow ({daily['time'][1]}): {_day_line(daily, 1)}"
    if when == "today":
        return f"Weather in {name} today: {_day_line(daily, 0)}"
    if when == "this week":
        lines = [f"7-day forecast for {name}:"]
        for i in range(len(daily["time"])):
            lines.append(f"  {daily['time'][i]}: {_day_line(daily, i)}")
        return "\n".join(lines)
    # "now" (default)
    current = data["current"]
    return (
        f"Current weather in {name}: {_condition(current['weather_code'])}, "
        f"{round(current['temperature_2m'])}°F (feels like {round(current['apparent_temperature'])}°F), "
        f"wind {round(current['wind_speed_10m'])} mph, humidity {current['relative_humidity_2m']}%. "
        f"Today: {_day_line(daily, 0)}"
    )


async def get_weather(location: str = "", when: str = "now") -> str:
    return await asyncio.to_thread(_get_weather, location, when)
