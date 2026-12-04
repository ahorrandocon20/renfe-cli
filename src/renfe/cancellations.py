"""Cancellations from Renfe's GTFS-RT trip updates (config.TRIP_UPDATES_URL): public JSON, no key or session, long-
and medium-distance trains. `renfe search` reads them for today, alongside the live map.

A cancelled trip is an entity whose `tripUpdate.trip.scheduleRelationship` is "CANCELED", with a `tripId` made of
the train's five-digit number, a variant digit and a date: "0310012027-01-28". The date isn't the service day (it
was 0 to 2 days before it), so only the number is read. What Renfe's feed showed, recorded every 6 minutes from
20 Nov to 4 Dec 2026, and the code keeps in mind:
- The number matched the timetable's `trip_short_name` in all 60,654 cancelled listings.
- The day before's cancellations stay listed after midnight, until 02:00 at the latest on every night. From 03:00
  on, every cancelled trip listed ran that day. So before 03:00 the feed isn't read.
- A trip can be listed twice in one answer: an update with a delay, then the cancellation. Every entity is read.
- "CANCELED" often means part of the route, and some trains listed still run. Of 280 cancelled trips on 22-27 Nov,
  107 never moved on the live map during their scheduled run, 63 ran a shortened route, 63 stopped mid-run and 47
  ran their whole route. Of the 144 listed before they left, 52 never moved. So a search says what the feed lists,
  in words, and never `cancelled: true`.
"""

import re
from datetime import datetime, time
from typing import Any

import httpx

from . import config, live, retry
from .client import _checked_json
from .errors import ApiShapeError, AuthError, UpstreamError, UsageError

LABEL = "trip updates"
# Before this, Madrid time, the feed may still list the day before's cancellations under the same numbers.
READ_FROM = time(3, 0)
_TRIP_ID = re.compile(r"([0-9]{5})[0-9][0-9]{4}-[0-9]{2}-[0-9]{2}")


class FeedChanged(ApiShapeError):
    """The feed's URL or answer isn't what this module reads (exit 7)."""

    def to_dict(self) -> dict:
        return {**super().to_dict(), "hint": "Renfe's trip-updates feed may have moved or changed; check "
                                             "config.TRIP_UPDATES_URL and update renfe/cancellations.py."}


def readable(now: datetime) -> bool:
    """Whether the feed lists only today's cancellations at `now`, a Madrid time."""
    return now.astimezone(live.MADRID).time() >= READ_FROM


def fetch(*, transport: httpx.BaseTransport | None = None, timeout: float = config.LIVE_TIMEOUT,
          retries: list[dict] | None = None, deadline: float | None = None) -> frozenset[str]:
    """The numbers (without leading zeros) of the trains the feed lists as cancelled now. Fails and retries like
    live.fetch()."""
    return retry.call(LABEL, lambda: _fetch_once(transport, timeout), retries, deadline=deadline)


def _fetch_once(transport: httpx.BaseTransport | None, timeout: float) -> frozenset[str]:
    with httpx.Client(transport=transport, timeout=timeout, follow_redirects=False,
                      headers={"user-agent": config.USER_AGENT, "accept-language": config.ACCEPT_LANGUAGE}) as http:
        try:
            response = http.get(config.TRIP_UPDATES_URL, headers={"accept": "application/json"})
        except httpx.TimeoutException:  # never retried: it already cost the whole timeout
            raise UpstreamError(f"{LABEL}: Renfe did not answer in time") from None
        except httpx.RequestError as exc:
            raise UpstreamError(f"{LABEL}: request failed ({type(exc).__name__})",
                                transient=retry.connection_failure(exc)) from None
    try:
        doc = _checked_json(response, LABEL)
    except (UsageError, AuthError) as err:  # a 401 or 404 here means the feed moved, not a bad argument
        raise FeedChanged(f"{LABEL}: unexpected HTTP status {err.status}", status=err.status) from None
    except ApiShapeError as err:
        raise FeedChanged(err.message, status=err.status) from None
    return parse(doc)


def parse(doc: Any) -> frozenset[str]:
    """The numbers of the trips listed as cancelled. An entity that doesn't read as one is skipped."""
    if not isinstance(doc, dict) or not isinstance(doc.get("entity"), list):
        raise FeedChanged(f"{LABEL}: no list of entities")
    numbers = set()
    for entity in doc["entity"]:
        update = entity.get("tripUpdate") if isinstance(entity, dict) else None
        trip = update.get("trip") if isinstance(update, dict) else None
        if isinstance(trip, dict) and trip.get("scheduleRelationship") == "CANCELED":
            match = _TRIP_ID.fullmatch(trip.get("tripId") or "") if isinstance(trip.get("tripId"), str) else None
            if match:
                numbers.add(live.key(match.group(1)))
    return frozenset(numbers)


def note(number: str) -> str:
    return (f"Renfe's real-time feed lists train {number} as cancelled. That often means only part of its route, and "
            "some trains it lists run anyway: check with Renfe before you travel.")


def annotate(trains: list[dict], cancelled: frozenset[str] | None) -> None:
    """Set `cancellation_note` on every train of a search and each leg of a change: a sentence when the feed lists
    that train as cancelled, else None (also when the feed wasn't read: `cancellations_included` says which). The
    train's is its first listed leg's: a cancelled leg anywhere breaks the journey."""
    for train in trains:
        parts = train.get("legs") or [train]
        notes = [note(part["service"]) if cancelled and live.key(part["service"]) in cancelled else None
                 for part in parts]
        if "legs" in train:
            for part, text in zip(parts, notes):
                part["cancellation_note"] = text
        train["cancellation_note"] = next((text for text in notes if text), None)
