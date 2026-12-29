"""Times as people write them, in the time zone of the machine."""

import re
from datetime import timedelta

EXAMPLE = 'write it like "Mon 9:00", "tomorrow 14:00", "4 January 9:00" or "in 2 hours"'
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
AMOUNT = r"(\d+ ?|an? )(m|mins?|minutes?|h|hrs?|hours?|d|days?|w|weeks?)(?![a-z])"
CLOCK = re.compile(r"(?:\bat )?\b(\d{1,2})(?::(\d\d))? ?(am|pm)?\b(?!:)")


class Unclear(ValueError):
    pass


def parse(text, now):
    """The time in the text. Raises Unclear, with an example, for one that is past or can mean more than one thing."""
    words = " ".join(re.sub(r"(\d{4}-\d\d-\d\d)t", r"\1 ", text.lower()).replace(",", " ").split())
    try:
        found = after(words, now) if words.startswith("in ") else on_day(words, now)
    except (ValueError, OverflowError) as error:
        if isinstance(error, Unclear):
            raise
        found = None  # such as 31 February or 25:00
    if found is None:
        raise Unclear(f'"{text.strip()}" is not a clear time; {EXAMPLE}')
    if found <= now:
        raise Unclear(f"{full(found)} is past; {EXAMPLE}")
    return found


def after(words, now):
    if not re.fullmatch(rf"in {AMOUNT}(?:(?: and)? ?{AMOUNT})*", words):
        return None
    length = timedelta()
    for number, unit in re.findall(AMOUNT, words):
        length += timedelta(**{UNITS[unit[0]]: 1 if number.startswith("a") else int(number)})
    return (now + length).replace(second=0, microsecond=0)


def on_day(words, now):
    clocks = [c for c in CLOCK.finditer(words) if c[2] or c[3]]
    if len(clocks) != 1:
        return None
    clock = clocks[0]
    hour, minute, half = int(clock[1]), int(clock[2] or 0), clock[3]
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    day = " ".join((words[: clock.start()] + " " + words[clock.end() :]).split()).removeprefix("on ")
    if day in ("", "today"):
        return time
    if day == "tomorrow":
        return time + timedelta(days=1)
    first, _, rest = day.partition(" ")
    weekday = one_of(DAYS, first)
    if weekday is None:
        return on_date(day, time, now)
    if not rest:
        found = time + timedelta(days=(weekday - now.weekday()) % 7)
        return found if found > now else found + timedelta(days=7)
    found = on_date(rest, time, now)
    if found and found.weekday() != weekday:
        raise Unclear(f"{full(found)} is not a {DAYS[weekday].capitalize()}; {EXAMPLE}")
    return found


def on_date(day, time, now):
    if iso := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", day):
        return time.replace(year=int(iso[1]), month=int(iso[2]), day=int(iso[3]))
    date = re.fullmatch(r"(?P<d>\d{1,2})(?:st|nd|rd|th)? (?P<m>[a-z]+)(?: (?P<y>\d{4}))?", day) or re.fullmatch(
        r"(?P<m>[a-z]+) (?P<d>\d{1,2})(?:st|nd|rd|th)?(?: (?P<y>\d{4}))?", day
    )
    month = date and one_of(MONTHS, date["m"])
    if month is None:
        return None
    if date["y"]:
        return time.replace(year=int(date["y"]), month=month + 1, day=int(date["d"]))
    # without a year: in December "4 January" is the next one, but the day before yesterday is a mistake
    year = now.year + (1 if now.month - (month + 1) >= 6 else 0)
    return time.replace(year=year, month=month + 1, day=int(date["d"]))


def one_of(names, word):
    """The place of the name that the word is, or is short for."""
    return next((i for i, name in enumerate(names) if len(word) >= 3 and name.startswith(word)), None)


def full(at):
    return f"{at:%a} {at.day} {at:%B %Y %H:%M}"


def short(at, now):
    """`Mon 09:00` in the next six days, else with the date."""
    if 0 <= (at.date() - now.date()).days < 7:
        return f"{at:%a %H:%M}"
    return f"{at.day} {at:%B} {f'{at.year} ' if at.year != now.year else ''}{at:%H:%M}"
