
from difflib import get_close_matches

from rasa_sdk import Action
from rasa_sdk.events import SlotSet
from rasa_sdk.executor import CollectingDispatcher


class ActionValidateCities(Action):

    VALID_CITIES = [
        "Berlin",
        "Hamburg",
        "Munich",
        "Frankfurt",
        "Cologne"
    ]

    def name(self):
        return "action_validate_cities"

    def validate_city(self, city):

        if not city:
            return None, False

        city = city.strip()

        # Exact match (case-insensitive)
        for valid_city in self.VALID_CITIES:
            if city.lower() == valid_city.lower():
                return valid_city, True

        # Find a similar city
        matches = get_close_matches(
            city.lower(),
            [c.lower() for c in self.VALID_CITIES],
            n=1,
            cutoff=0.65
        )

        if matches:
            corrected_city = next(
                c for c in self.VALID_CITIES
                if c.lower() == matches[0]
            )
            return corrected_city, False

        return None, False

    def run(self, dispatcher, tracker, domain):

        origin = tracker.get_slot("origin")
        destination = tracker.get_slot("destination")

        events = []

        # Validate origin
        corrected_origin, origin_valid = self.validate_city(origin)

        if corrected_origin and not origin_valid:
            dispatcher.utter_message(
                text=f"Did you mean {corrected_origin} "
                     f"instead of {origin}?"
            )
            events.append(SlotSet("origin", corrected_origin))

        elif not origin_valid:
            dispatcher.utter_message(
                text="I couldn't recognise your origin city. "
                     "Please choose Berlin, Hamburg, Munich, "
                     "Frankfurt, or Cologne."
            )
            events.append(SlotSet("origin", None))

        # Validate destination
        corrected_destination, destination_valid = (
            self.validate_city(destination)
        )

        if corrected_destination and not destination_valid:
            dispatcher.utter_message(
                text=f"Did you mean {corrected_destination} "
                     f"instead of {destination}?"
            )
            events.append(
                SlotSet("destination", corrected_destination)
            )

        elif not destination_valid:
            dispatcher.utter_message(
                text="I couldn't recognise your destination city. "
                     "Please choose Berlin, Hamburg, Munich, "
                     "Frankfurt, or Cologne."
            )
            events.append(SlotSet("destination", None))

        return events