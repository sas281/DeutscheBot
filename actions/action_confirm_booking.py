
import os
import re
import sqlite3
import requests
from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

import dateparser

from rasa_sdk import Action, Tracker
from rasa_sdk.executor import CollectingDispatcher
from rasa_sdk.events import SlotSet


BERLIN_TZ = ZoneInfo("Europe/Berlin")


def get_database_path():
    configured_path = os.getenv("TRAINS_DB_PATH")

    if configured_path:
        return Path(configured_path)

    candidates = [
        Path(__file__).resolve().parent / "trains.db",
        Path(__file__).resolve().parent.parent / "trains.db",
        Path.cwd() / "trains.db",
    ]

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    return candidates[0]


def normalize_date(value):
    """Normalize dates to YYYY-MM-DD, including single-digit days."""
    if not value:
        raise ValueError("Please provide a travel date.")

    text = str(value).strip()
    parsed_date = None

    formats = (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
    )

    for fmt in formats:
        try:
            parsed_date = datetime.strptime(text, fmt).date()
            break
        except ValueError:
            continue

    if parsed_date is None:
        now = datetime.now(BERLIN_TZ).replace(tzinfo=None)

        parsed = dateparser.parse(
            text,
            languages=["en", "de"],
            settings={
                "RELATIVE_BASE": now,
                "PREFER_DATES_FROM": "future",
                "DATE_ORDER": "DMY",
                "STRICT_PARSING": True,
            },
        )

        if parsed is None:
            raise ValueError(
                f"Could not understand the date '{value}'. "
                "Try 2026-11-02 or 02.11.2026."
            )

        parsed_date = parsed.date()

    today = datetime.now(BERLIN_TZ).date()

    if parsed_date < today:
        raise ValueError(
            f"{parsed_date.isoformat()} is in the past. "
            "Please choose today or a future date."
        )

    return parsed_date.isoformat()


def normalize_time(value):
    """Normalize times to 24-hour HH:MM."""
    if value is None:
        raise ValueError("Please provide a time.")

    text = str(value).strip().lower()
    text = re.sub(r"\s+", " ", text)

    named_times = {
        "noon": "12:00",
        "midday": "12:00",
        "midnight": "00:00",
    }

    if text in named_times:
        return named_times[text]

    formats = (
        "%H:%M",
        "%H",
        "%I:%M %p",
        "%I %p",
        "%I:%M%p",
        "%I%p",
    )

    for fmt in formats:
        try:
            parsed = datetime.strptime(text.upper(), fmt)
            return parsed.strftime("%H:%M")
        except ValueError:
            continue

    raise ValueError(
        f"Could not understand the time '{value}'. "
        "Try 08:00, 8am, or 5:30 PM."
    )


def normalize_connections(value):
    """Normalize connection descriptions to integers."""
    if value is None:
        raise ValueError("Please provide the maximum connections.")

    text = str(value).strip().lower()

    aliases = {
        "direct": 0,
        "direct train": 0,
        "no changes": 0,
        "no connections": 0,
        "none": 0,
        "zero": 0,
        "one": 1,
        "two": 2,
        "three": 3,
    }

    if text in aliases:
        return aliases[text]

    match = re.fullmatch(
        r"(?:maximum\s+)?(\d+)(?:\s+connections?)?",
        text,
    )

    if match:
        number = int(match.group(1))
        if number in (0, 1, 2, 3):
            return number

    raise ValueError(
        "Maximum connections must be 0, 1, 2, or 3."
    )


def normalize_city(value):
    """Normalize and validate supported city names."""
    if not value:
        raise ValueError("Please provide a city.")

    cities = {
        "berlin": "Berlin",
        "hamburg": "Hamburg",
        "munich": "Munich",
        "münchen": "Munich",
        "frankfurt": "Frankfurt",
        "frankfurt am main": "Frankfurt",
        "cologne": "Cologne",
        "köln": "Cologne",
    }

    city = cities.get(str(value).strip().casefold())

    if city is None:
        raise ValueError(
            f"Unsupported city '{value}'. Choose Berlin, Hamburg, "
            "Munich, Frankfurt, or Cologne."
        )

    return city


def read_journey(journey_id):
    """Read one journey without modifying the database."""
    db_path = get_database_path()

    if not db_path.is_file():
        raise FileNotFoundError(
            f"Train database not found: {db_path}"
        )

    db_uri = db_path.resolve().as_uri() + "?mode=ro"

    with sqlite3.connect(db_uri, uri=True) as connection:
        return connection.execute(
            """
            SELECT id, travel_date, origin, destination,
                   departure_time, arrival_time,
                   connections, duration_minutes
            FROM train_journeys
            WHERE id = ?
            """,
            (journey_id,),
        ).fetchone()


def format_journey(journey):
    """Format a database journey for display."""
    (
        journey_id,
        travel_date,
        origin,
        destination,
        departure,
        arrival,
        connections,
        duration,
    ) = journey

    hours, minutes = divmod(duration, 60)

    return (
        f"Journey ID: {journey_id}\n"
        f"Date: {travel_date}\n"
        f"Route: {origin} -> {destination}\n"
        f"Departure: {departure}\n"
        f"Arrival: {arrival}\n"
        f"Connections: {connections}\n"
        f"Duration: {hours}h {minutes}m"
    )


def clear_search_slots():
    return [
        SlotSet("has_matching_trains", False),
        SlotSet("matching_train_ids", ""),
        SlotSet("selected_train_id", None),
        SlotSet("selection_valid", None),
        SlotSet("booking_confirmed", None),
    ]


def get_weather_advice(destination, travel_date):
    """Fetch destination weather and recommend suitable clothing."""

    # Coordinates for the supported destination cities.
    coordinates = {
        "Berlin": (52.5200, 13.4050),
        "Hamburg": (53.5511, 9.9937),
        "Munich": (48.1351, 11.5820),
        "Frankfurt": (50.1109, 8.6821),
        "Cologne": (50.9375, 6.9603),
    }

    if destination not in coordinates:
        return "I couldn't determine the destination weather."

    try:
        requested_date = date.fromisoformat(travel_date)
    except (ValueError, TypeError):
        return "I couldn't determine the travel date for the weather forecast."

    today = date.today()

    # Open-Meteo provides forecasts only for a limited future window.
    if requested_date < today or requested_date > today + timedelta(days=15):
        return (
            f"A reliable weather forecast for {destination} on "
            f"{travel_date} isn't available yet. Check the forecast "
            "closer to your departure date."
        )

    latitude, longitude = coordinates[destination]

    try:
        response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "daily": (
                    "weather_code,temperature_2m_max,"
                    "temperature_2m_min,precipitation_probability_max,"
                    "wind_speed_10m_max"
                ),
                "start_date": travel_date,
                "end_date": travel_date,
                "timezone": "Europe/Berlin",
            },
            timeout=10,
        )
        response.raise_for_status()
        data = response.json()

        daily = data.get("daily", {})

        if not daily.get("time"):
            return (
                f"I couldn't retrieve the weather forecast for "
                f"{destination}. Please check the weather before travelling."
            )

        code = daily["weather_code"][0]
        high = daily["temperature_2m_max"][0]
        low = daily["temperature_2m_min"][0]
        rain_chance = daily.get("precipitation_probability_max", [None])[0]
        wind = daily.get("wind_speed_10m_max", [None])[0]

    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return (
            f"I couldn't retrieve the weather forecast for {destination}. "
            "Please check the weather before travelling."
        )

    # WMO weather interpretation codes.
    if code == 0:
        conditions = "clear skies"
    elif code in (1, 2, 3):
        conditions = "mainly clear to cloudy skies"
    elif code in (45, 48):
        conditions = "foggy conditions"
    elif code in (51, 53, 55, 56, 57):
        conditions = "drizzle"
    elif code in (61, 63, 65, 66, 67, 80, 81, 82):
        conditions = "rain"
    elif code in (71, 73, 75, 77, 85, 86):
        conditions = "snow"
    elif code in (95, 96, 99):
        conditions = "thunderstorms"
    else:
        conditions = "changeable conditions"

    advice = []

    # Temperature-based clothing advice.
    if low <= 0:
        advice.append("bring a warm winter coat, gloves, and a hat")
    elif low <= 8:
        advice.append("bring a warm coat and a scarf")
    elif low <= 15:
        advice.append("bring a light jacket")
    elif high >= 28:
        advice.append("wear lightweight clothing and bring a sun hat")
    elif high >= 22:
        advice.append("wear lightweight clothing")

    # Weather-condition advice.
    if code in (71, 73, 75, 77, 85, 86):
        advice.append("wear warm, waterproof boots for possible snow")
    elif code in (45, 48):
        advice.append("wear a visible outer layer in the fog")

    if rain_chance is not None and rain_chance >= 40:
        advice.append("pack an umbrella or waterproof jacket")

    if wind is not None and wind >= 35:
        advice.append("bring a windproof outer layer")

    if high >= 25 and code in (0, 1, 2, 3):
        advice.append("bring sunscreen and sunglasses")

    if not advice:
        advice.append("check the local forecast before you leave")

    advice_text = "; ".join(dict.fromkeys(advice))

    result = (
        f"Weather in {destination} on {travel_date}: {conditions}. "
        f"Expected temperature: {low}°C to {high}°C."
    )

    if rain_chance is not None:
        result += f" Maximum precipitation probability: {rain_chance}%."

    result += f"\nTravel tip: Make sure to {advice_text}."

    return result


class ActionConfirmBooking(Action):

    def name(self) -> str:
        return "action_confirm_booking"

    def run(self, dispatcher, tracker, domain):

        selected_id = tracker.get_slot("selected_train_id")
        matching_ids = tracker.get_slot("matching_train_ids")

        allowed_ids = {
            item.strip()
            for item in (matching_ids or "").split(",")
            if item.strip()
        }

        if not selected_id or str(selected_id) not in allowed_ids:
            dispatcher.utter_message(
                text="Please select a valid train before confirming."
            )
            return [
                SlotSet("booking_confirmed", None),
                SlotSet("selected_train_id", None),
                SlotSet("selection_valid", False),
            ]

        try:
            journey = read_journey(int(selected_id))
        except (sqlite3.Error, OSError, ValueError):
            journey = None

        if journey is None:
            dispatcher.utter_message(
                text="I couldn't retrieve that train. Please choose another."
            )
            return [
                SlotSet("booking_confirmed", None),
                SlotSet("selected_train_id", None),
                SlotSet("selection_valid", False),
            ]

        # Confirm the simulated booking. No database writes.
        dispatcher.utter_message(
            text=(
                "Booking confirmed! 🎉\n\n"
                "Your simulated train booking is confirmed:\n\n"
                + format_journey(journey)
                + "\n\nNo booking has been saved."
            )
        )

        # The selected journey's date and destination determine
        # which weather forecast to request.
        destination = journey[3]
        travel_date = journey[1]

        weather_message = get_weather_advice(
            destination,
            travel_date,
        )

        dispatcher.utter_message(text=weather_message)

        return []