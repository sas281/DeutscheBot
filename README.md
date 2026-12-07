
# DeutscheBot — Simulated Deutsche Bahn Train Booking Assistant

DeutscheBot is a conversational train-search assistant built with **Rasa Pro**, Python, SQLite, and the Open-Meteo weather API.

It allows users to search a simulated train database, select a suitable journey, confirm a simulated booking, and receive weather information and clothing recommendations for their destination.

> **Disclaimer:** This project uses synthetic train journeys. It does not access live Deutsche Bahn schedules, issue real tickets, or save confirmed bookings.

## Features

- Conversational collection of journey preferences.
- Support for five German cities: Berlin, Hamburg, Munich, Frankfurt, and Cologne.
- Natural-language date parsing and time normalization.
- SQLite database searches using journey date, origin, destination, departure time, arrival time, and maximum connections.
- Display of all matching train journeys.
- Train selection and validation against the search results.
- Simulated booking confirmation without modifying the database.
- Destination weather forecasts from the Open-Meteo API.
- Clothing recommendations based on forecast temperatures, precipitation, wind, and weather conditions.
- Error handling for invalid inputs, missing databases, failed searches, and unavailable weather forecasts.

## Requirements

- Python 3.10 or newer recommended.
- Rasa Pro and its compatible Rasa SDK.
- An SQLite database named `trains.db`.
- Internet access for weather forecasts.
- The Python packages `dateparser` and `requests`.

## Project structure

A typical project layout is:

```text
deutschebot/
├── actions.py
├── domain.yml
├── flows.yml
├── endpoints.yml
├── config.yml
├── credentials.yml
└── trains.db
```

Your Rasa Pro project may contain additional configuration files.

## Installation

### 1. Activate your Python environment

If you use a virtual environment, activate it before installing dependencies.

Linux or macOS:

```bash
source .venv/bin/activate
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Adjust the environment path if your virtual environment is named `venv` instead of `.venv`.

### 2. Install the Python dependencies

```bash
python -m pip install dateparser requests
```

Install Rasa Pro and its compatible action SDK according to your existing project setup.

Verify the dependencies:

```bash
python -c "import dateparser, requests; print('Dependencies installed')"
```

### 3. Configure the action endpoint

Ensure that `endpoints.yml` contains:

```yaml
action_endpoint:
  url: "http://localhost:5055/webhook"
```

This allows the Rasa assistant to call the custom Python actions.

## SQLite train database

DeutscheBot reads simulated journeys from `trains.db`.

The expected table is named `train_journeys`, with these columns:

| Column | Description |
|---|---|
| `id` | Unique journey ID |
| `travel_date` | Travel date in `YYYY-MM-DD` format |
| `origin` | Departure city |
| `destination` | Arrival city |
| `departure_time` | Departure time in `HH:MM` format |
| `arrival_time` | Arrival time in `HH:MM` format |
| `connections` | Number of connections, stored as an integer |
| `duration_minutes` | Total journey duration in minutes |

The database schema and stored values must match the query in `actions.py`.

For example, a journey might look like this:

| id | travel_date | origin | destination | departure_time | arrival_time | connections | duration_minutes |
|---:|---|---|---|---|---|---:|---:|
| 101 | 2026-11-02 | Berlin | Munich | 08:00 | 12:30 | 1 | 270 |

This row is illustrative. It does not represent a verified real train service.

### Database location

By default, the action searches for `trains.db` in these locations:

1. The directory containing `actions.py`.
2. The parent directory of `actions.py`.
3. The current working directory.

You can specify an explicit database path using the `TRAINS_DB_PATH` environment variable.

Linux or macOS:

```bash
export TRAINS_DB_PATH="/path/to/trains.db"
```

Windows PowerShell:

```powershell
$env:TRAINS_DB_PATH = "C:\path\to\trains.db"
```

The action opens the database in read-only mode. It does not insert, update, or delete train records.

## Running DeutscheBot

Start the custom action server:

```bash
rasa run actions
```

Then start your Rasa Pro assistant in a separate terminal using your project's normal development command.

For example, if your setup uses the standard Rasa shell:

```bash
rasa shell
```

Use the command appropriate for your installed Rasa Pro version and project configuration.

## How train searching works

### 1. Collect journey preferences

The assistant asks for:

- Origin city.
- Destination city.
- Travel date.
- Earliest departure time.
- Latest arrival time.
- Maximum number of connections.

The user is then asked to confirm these search preferences.

### 2. Normalize the input

The Python action converts date and time inputs into consistent formats before querying SQLite.

Examples:

| User input | Normalized value |
|---|---|
| `2026-11-2` | `2026-11-02` |
| `02.11.2026` | `2026-11-02` |
| `8am` | `08:00` |
| `5pm` | `17:00` |
| `direct` | `0` connections |
| `Munich` | `Munich` |

Dates in the past are rejected. Invalid inputs and database errors are reported separately from a successful search that returns zero results.

### 3. Search the SQLite database

The action runs a parameterized SQL query that filters journeys using:

- The normalized travel date.
- The origin and destination.
- Departure time greater than or equal to the earliest departure.
- Arrival time less than or equal to the latest arrival.
- Connections less than or equal to the requested maximum.

Matching journeys are ordered by departure time, arrival time, and journey ID.

The assistant reports **"Found the following trains!"** when results are available, or **"No trains found"** when the search returns no matches.

Every matching journey is displayed in batches of 25 records. Large searches may therefore generate many messages.

### 4. Select a journey

The assistant asks the user to enter a journey ID from the search results.

The Python action validates that ID against the stored list of matching IDs and retrieves the journey from SQLite. An ID that was not in the search results is rejected.

### 5. Confirm the simulated booking

The assistant displays the selected journey and asks the user to confirm.

- **Yes:** The assistant announces `Booking confirmed!` and requests destination weather.
- **No:** The assistant returns to train selection using the existing search results.

No booking record is created, and no ticket is issued.

## Weather API integration

After a successful simulated booking confirmation, `action_confirm_booking` calls `get_weather_advice()`.

The helper uses the selected journey's destination and travel date to query the Open-Meteo forecast API.

API documentation:

https://open-meteo.com/en/docs

### API request

The action sends a request to:

```text
https://api.open-meteo.com/v1/forecast
```

It supplies the destination's latitude and longitude, the requested travel date, the daily forecast variables, and the `Europe/Berlin` timezone.

The requested weather fields include:

- Daily maximum and minimum temperature.
- Weather condition code.
- Maximum precipitation probability.
- Maximum wind speed.

The supported destination coordinates are:

| City | Latitude | Longitude |
|---|---:|---:|
| Berlin | 52.5200 | 13.4050 |
| Hamburg | 53.5511 | 9.9937 |
| Munich | 48.1351 | 11.5820 |
| Frankfurt | 50.1109 | 8.6821 |
| Cologne | 50.9375 | 6.9603 |

### Clothing recommendations

The assistant uses forecast conditions to generate practical advice.

| Forecast condition | Example recommendation |
|---|---|
| Freezing temperatures | Winter coat, gloves, and hat |
| Cold weather | Warm coat and scarf |
| Mild weather | Light jacket |
| Hot weather | Lightweight clothing and sun protection |
| Rain likely | Umbrella or waterproof jacket |
| Snow | Warm, waterproof boots |
| Strong winds | Windproof outer layer |

Recommendations are based on simple rules in Python, not a separate AI weather model.

### Forecast availability

The API provides forecasts for a limited future period, typically up to around 16 days depending on the endpoint and available data.

For travel dates beyond the available forecast horizon, the assistant explains that a reliable forecast is not available yet. It does not invent a forecast.

Weather API failures also do not cancel an otherwise successful simulated booking.

## Example conversation: search, booking, and weather API

The following is an illustrative conversation. The train results and weather conditions are examples, not live Deutsche Bahn or weather data.

**User:**

I'd like to find a train.

**DeutscheBot:**

Willkommen! I'm DeutscheBot, your cheerful train-search assistant!

What is your origin city?

**User:**

Berlin.

**DeutscheBot:**

What is your destination city?

**User:**

Munich.

**DeutscheBot:**

On which date would you like to travel?

**User:**

2026-11-2.

**DeutscheBot:**

What is the earliest departure time?

**User:**

8am.

**DeutscheBot:**

What is the latest arrival time?

**User:**

5pm.

**DeutscheBot:**

What is the maximum number of connections?

**User:**

One.

**DeutscheBot:**

Please confirm your search: from Berlin to Munich on 2026-11-02, departing no earlier than 08:00 and arriving no later than 17:00, with at most 1 connection. Is this correct?

**User:**

Yes.

**DeutscheBot:**

Choo choo! I'm searching my simulated Deutsche Bahn database...

Found the following trains!

```text
Journey ID: 101
Date: 2026-11-02
Route: Berlin -> Munich
Departure: 08:00
Arrival: 12:30
Connections: 1
Duration: 4h 30m

Journey ID: 205
Date: 2026-11-02
Route: Berlin -> Munich
Departure: 09:15
Arrival: 14:00
Connections: 0
Duration: 4h 45m
```

**DeutscheBot:**

Which train would you like to choose? Enter the journey ID displayed in the results.

**User:**

205.

**DeutscheBot:**

You've selected this train:

```text
Journey ID: 205
Date: 2026-11-02
Route: Berlin -> Munich
Departure: 09:15
Arrival: 14:00
Connections: 0
Duration: 4h 45m
```

Would you like to confirm this simulated booking? Please answer yes or no.

**User:**

Yes.

**DeutscheBot:**

Booking confirmed! Your simulated train booking is confirmed.

No booking has been saved.

Weather in Munich on 2026-11-02: mainly clear to cloudy skies. Expected temperature: 6°C to 13°C.

Travel tip: Make sure to bring a warm coat and a scarf.

*In an actual conversation, the weather message is generated from the Open-Meteo API response. The conditions and temperatures above are illustrative.*

## Error handling and troubleshooting

### `ModuleNotFoundError: No module named 'dateparser'`

Install the package in the same Python environment as your action server:

```bash
python -m pip install dateparser
```

### `ModuleNotFoundError: No module named 'requests'`

Install the HTTP dependency:

```bash
python -m pip install requests
```

### The database cannot be found

Check that `trains.db` exists in one of the supported locations or configure `TRAINS_DB_PATH`.

### SQLite reports `no such table: train_journeys`

The database schema does not match the action's SQL query. Verify the table name and column names.

### No trains found

A zero-result search does not necessarily mean the code is broken. The synthetic database may contain no journey matching the selected route, date, and time constraints.

Try a different travel date or less restrictive time preferences.

### A date is incorrectly rejected

Numeric dates are parsed explicitly before `dateparser` is used. For example, `2026-11-2` becomes `2026-11-02`.

The action uses the current date in the `Europe/Berlin` timezone when checking whether a date is in the past.

### The weather forecast is unavailable

The destination weather lookup requires internet access. Forecasts may not be available for dates too far in the future, and API requests can fail due to network errors or service limits.

The assistant reports this limitation instead of fabricating weather conditions.

### The flow repeats a search

The flow distinguishes search errors from successful searches with zero results and clears the old journey slots before asking for new preferences.

If the flow still loops, inspect the action-server logs and verify that `search_error` and `has_matching_trains` are returned as expected.

## Project limitations

- Train data is synthetic and not sourced from live Deutsche Bahn schedules.
- Bookings are simulated and never persisted.
- The weather API is external and requires an internet connection.
- Weather forecasts cannot reliably cover the entire one-year range of the train database.
- Clothing advice is rule-based and intended as general travel guidance.
- The current implementation supports only the five configured German cities.
- Very large result sets can create lengthy conversations.

## Summary

DeutscheBot combines Rasa Pro flows with custom Python actions to search a read-only SQLite database, validate user selections, simulate booking confirmation, and retrieve destination weather from Open-Meteo.

The result is a conversational prototype demonstrating train discovery, journey selection, confirmation, and context-aware travel advice without making real reservations or modifying the train database.