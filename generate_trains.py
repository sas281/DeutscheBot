
import random
import sqlite3
from datetime import date, timedelta

DB_FILE = "trains.db"
NUM_JOURNEYS = 75_000
SEED = 42

CITIES = [
    "Berlin",
    "Hamburg",
    "Munich",
    "Frankfurt",
    "Cologne",
]

# Approximate direct journey durations in minutes.
# These are simulation estimates, not verified timetables.
BASE_DURATIONS = {
    ("Berlin", "Hamburg"): 110,
    ("Berlin", "Munich"): 240,
    ("Berlin", "Frankfurt"): 240,
    ("Berlin", "Cologne"): 270,
    ("Hamburg", "Munich"): 360,
    ("Hamburg", "Frankfurt"): 240,
    ("Hamburg", "Cologne"): 240,
    ("Munich", "Frankfurt"): 210,
    ("Munich", "Cologne"): 300,
    ("Frankfurt", "Cologne"): 75,
}


def get_base_duration(origin, destination):
    key = (origin, destination)
    reverse_key = (destination, origin)

    if key in BASE_DURATIONS:
        return BASE_DURATIONS[key]

    return BASE_DURATIONS[reverse_key]


def format_time(total_minutes):
    hours = total_minutes // 60
    minutes = total_minutes % 60
    return f"{hours:02d}:{minutes:02d}"


def main():
    rng = random.Random(SEED)

    today = date.today()
    last_date = today + timedelta(days=365)
    date_range_days = (last_date - today).days

    connection = sqlite3.connect(DB_FILE)
    cursor = connection.cursor()

    cursor.execute("DROP TABLE IF EXISTS train_journeys")

    cursor.execute("""
        CREATE TABLE train_journeys (
            id INTEGER PRIMARY KEY,
            travel_date TEXT NOT NULL,
            origin TEXT NOT NULL,
            destination TEXT NOT NULL,
            departure_time TEXT NOT NULL,
            arrival_time TEXT NOT NULL,
            connections INTEGER NOT NULL
                CHECK (connections BETWEEN 0 AND 3),
            duration_minutes INTEGER NOT NULL
                CHECK (duration_minutes > 0),
            CHECK (origin != destination)
        )
    """)

    # Indexes make searches by date and cities faster.
    cursor.execute("""
        CREATE INDEX idx_journeys_search
        ON train_journeys (
            travel_date,
            origin,
            destination,
            departure_time
        )
    """)

    cursor.execute("""
        CREATE INDEX idx_journeys_arrival
        ON train_journeys (arrival_time)
    """)

    rows = []

    for journey_id in range(1, NUM_JOURNEYS + 1):
        # Dates include today and the date 365 days from today.
        travel_date = today + timedelta(
            days=rng.randint(0, date_range_days)
        )

        origin, destination = rng.sample(CITIES, 2)

        # Direct services are more common than journeys
        # with several connections.
        connections = rng.choices(
            [0, 1, 2, 3],
            weights=[45, 35, 15, 5],
            k=1,
        )[0]

        base_duration = get_base_duration(
            origin, destination
        )

        # Add realistic-looking variation to journey duration.
        duration = (
            base_duration
            + rng.randint(-15, 25)
            + sum(
                rng.randint(20, 35)
                for _ in range(connections)
            )
        )

        duration = max(duration, 30)

        # Departures between 05:00 and 14:30.
        # This keeps simulated arrivals before midnight,
        # even for the longest journeys.
        departure_minutes = rng.randrange(
            5 * 60,
            14 * 60 + 31,
            5,
        )

        arrival_minutes = departure_minutes + duration

        rows.append((
            journey_id,
            travel_date.isoformat(),
            origin,
            destination,
            format_time(departure_minutes),
            format_time(arrival_minutes),
            connections,
            duration,
        ))

    cursor.executemany("""
        INSERT INTO train_journeys (
            id,
            travel_date,
            origin,
            destination,
            departure_time,
            arrival_time,
            connections,
            duration_minutes
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, rows)

    connection.commit()

    count = cursor.execute(
        "SELECT COUNT(*) FROM train_journeys"
    ).fetchone()[0]

    date_bounds = cursor.execute("""
        SELECT MIN(travel_date), MAX(travel_date)
        FROM train_journeys
    """).fetchone()

    connection.close()

    print(f"Database created: {DB_FILE}")
    print(f"Journeys inserted: {count:,}")
    print(f"First possible travel date: {today}")
    print(f"Last possible travel date: {last_date}")
    print(f"Dates present in database: {date_bounds[0]} to {date_bounds[1]}")
    print("Ready for Rasa Pro to query.")


if __name__ == "__main__":
    main()