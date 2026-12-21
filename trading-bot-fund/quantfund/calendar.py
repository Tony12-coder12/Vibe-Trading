"""NYSE trading calendar: full-day holidays only (early closes still count as trading days).

Used to decide, on the newest row of the data, whether it ends a week or month, and which session a
live run should have data for. Rules follow NYSE practice: a holiday on Sunday moves to Monday, one on
Saturday moves to Friday, except New Year's Day, which is then not made up.
"""
from __future__ import annotations

import pandas as pd
from pandas.tseries.holiday import (AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay,
                                    USMartinLutherKingJr, USMemorialDay, USPresidentsDay, USThanksgivingDay,
                                    nearest_workday, sunday_to_monday)
from pandas.tseries.offsets import CustomBusinessDay


class NYSECalendar(AbstractHolidayCalendar):
    rules = [
        Holiday("New Year's Day", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
        Holiday("Independence Day", month=7, day=4, observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


TRADING_DAY = CustomBusinessDay(calendar=NYSECalendar())
CLOSE_MINUTES = 16 * 60 + 15  # treat a session as finished 15 minutes after the 4 pm close


def is_trading_day(day) -> bool:
    day = pd.Timestamp(day).normalize()
    return TRADING_DAY.is_on_offset(day)


def next_trading_day(day) -> pd.Timestamp:
    return pd.Timestamp(day).normalize() + TRADING_DAY


def last_finished_session(now: pd.Timestamp | None = None) -> pd.Timestamp:
    """The latest NYSE session whose close (plus 15 minutes) has passed, as a naive date."""
    now = now if now is not None else pd.Timestamp.now(tz="America/New_York")
    if now.tzinfo is not None:
        now = now.tz_convert("America/New_York").tz_localize(None)
    day = now.normalize()
    if now.hour * 60 + now.minute < CLOSE_MINUTES or not is_trading_day(day):
        day = day - TRADING_DAY
    return day
