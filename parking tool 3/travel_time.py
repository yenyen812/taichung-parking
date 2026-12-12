"""Travel times from one browser-provided origin to displayed destinations."""
import math
import os
from pathlib import Path

import requests

from places import google_places_key

ROUTE_MATRIX = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"


def routes_key():
    key = os.getenv("GOOGLE_ROUTES_API_KEY", "").strip()
    if key:
        return key
    config = Path(__file__).with_name(".env.routes")
    if config.is_file():
        for line in config.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.strip().removeprefix("export ").partition("=")
            if name.strip() == "GOOGLE_ROUTES_API_KEY":
                return value.strip().strip('"').strip("'")
    return google_places_key()


def travel_minutes(origin, destinations, walking=False, departure_time=None):
    key = routes_key()
    if not key:
        raise ValueError("未設定 Google Maps API 金鑰")

    def waypoint(coords):
        lat, lon = coords
        return {"waypoint": {"location": {"latLng": {"latitude": lat, "longitude": lon}}}}

    estimates = {}
    for offset in range(0, len(destinations), 25):
        chunk = destinations[offset:offset + 25]
        payload = {
            "origins": [waypoint(origin)],
            "destinations": [waypoint(point) for point in chunk],
            "travelMode": "WALK" if walking else "DRIVE",
        }
        if not walking:
            payload["routingPreference"] = "TRAFFIC_AWARE"
            if departure_time:
                payload["departureTime"] = departure_time
        response = requests.post(ROUTE_MATRIX, json=payload, headers={
            "X-Goog-Api-Key": key,
            "X-Goog-FieldMask": "destinationIndex,status,condition,duration",
        }, timeout=15)
        response.raise_for_status()
        for item in response.json():
            if item.get("condition") == "ROUTE_EXISTS" and item.get("duration"):
                index = item.get("destinationIndex", 0)
                estimates[chunk[index]] = max(1, math.ceil(float(item["duration"].removesuffix("s")) / 60))
    return estimates
