
import os
import re
import sqlite3
from pathlib import Path
from datetime import datetime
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


class ActionSearchTrains(Action):

    def name(self) -> str:
        return "action_search_trains"

    def run(self, dispatcher, tracker, domain):

        values = {
            "travel date": tracker.get_slot("travel_date"),
            "origin": tracker.get_slot("origin"),
            "destination": tracker.get_slot("destination"),
            "earliest departure": tracker.get_slot(
                "earliest_departure"
            ),
            "latest arrival": tracker.get_slot("latest_arrival"),
            "maximum connections": tracker.get_slot(
                "max_connections"
            ),
        }

        missing = [
            name
            for name, value in values.items()
            if value is None or not str(value).strip()
        ]

        if missing:
            error = (
                "Missing journey details: "
                + ", ".join(missing)
                + ". Please provide them before searching."
            )
            dispatcher.utter_message(text=error)

            return clear_search_slots() + [
                SlotSet("search_error", error)
            ]

        try:
            travel_date = normalize_date(values["travel date"])
            origin = normalize_city(values["origin"])
            destination = normalize_city(values["destination"])
            earliest = normalize_time(values["earliest departure"])
            latest = normalize_time(values["latest arrival"])
            connections = normalize_connections(
                values["maximum connections"]
            )

            if origin == destination:
                raise ValueError(
                    "Origin and destination must be different cities."
                )

            if earliest > latest:
                raise ValueError(
                    "Earliest departure cannot be later than latest arrival."
                )

        except ValueError as error:
            message = str(error)
            dispatcher.utter_message(text=message)

            return clear_search_slots() + [
                SlotSet("search_error", message)
            ]

        db_path = get_database_path()

        if not db_path.is_file():
            message = f"Train database not found: {db_path}"
            dispatcher.utter_message(text=message)

            return clear_search_slots() + [
                SlotSet("search_error", message)
            ]

        try:
            db_uri = db_path.resolve().as_uri() + "?mode=ro"

            with sqlite3.connect(db_uri, uri=True) as connection:
                journeys = connection.execute(
                    """
                    SELECT id, travel_date, origin, destination,
                           departure_time, arrival_time,
                           connections, duration_minutes
                    FROM train_journeys
                    WHERE travel_date = ?
                      AND origin = ?
                      AND destination = ?
                      AND departure_time >= ?
                      AND arrival_time <= ?
                      AND connections <= ?
                    ORDER BY departure_time, arrival_time, id
                    """,
                    (
                        travel_date,
                        origin,
                        destination,
                        earliest,
                        latest,
                        connections,
                    ),
                ).fetchall()

        except sqlite3.Error as error:
            message = f"Train database search failed: {error}"
            dispatcher.utter_message(text=message)

            return clear_search_slots() + [
                SlotSet("search_error", message)
            ]

        if not journeys:
            dispatcher.utter_message(
                text="No trains found matching your journey preferences."
            )

            return [
                SlotSet("search_error", None),
                SlotSet("has_matching_trains", False),
                SlotSet("matching_train_ids", ""),
                SlotSet("selected_train_id", None),
                SlotSet("selection_valid", None),
                SlotSet("booking_confirmed", None),
            ]

        train_ids = [str(journey[0]) for journey in journeys]

        dispatcher.utter_message(
            text=f"Found the following trains! ({len(journeys):,} matches)"
        )

        batch_size = 25

        for start in range(0, len(journeys), batch_size):
            batch = journeys[start:start + batch_size]

            dispatcher.utter_message(
                text="\n\n".join(
                    format_journey(journey)
                    for journey in batch
                )
            )

        return [
            SlotSet("search_error", None),
            SlotSet("has_matching_trains", True),
            SlotSet("matching_train_ids", ",".join(train_ids)),
            SlotSet("selected_train_id", None),
            SlotSet("selection_valid", None),
            SlotSet("booking_confirmed", None),
        ]