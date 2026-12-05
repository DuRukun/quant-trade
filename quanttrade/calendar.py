"""US cash equity sessions, timezone and DST supplied by exchange_calendars."""
from functools import lru_cache
from datetime import date, timedelta
import exchange_calendars as xcals


@lru_cache(maxsize=16)
def calendar(start, end):
    # Explicit range avoids the library's rolling default bounds.
    return xcals.get_calendar("XNYS", start=(date.fromisoformat(start) - timedelta(days=7)).isoformat(),
                             end=(date.fromisoformat(end) + timedelta(days=7)).isoformat())


def sessions(start, end):
    cal = calendar(start, end)
    return [str(x.date()) for x in cal.sessions_in_range(start, end)]


def timestamps(start, end):
    cal = calendar(start, end)
    return {str(day.date()): {"open": cal.session_open(day).isoformat(),
                              "close": cal.session_close(day).isoformat()}
            for day in cal.sessions_in_range(start, end)}
