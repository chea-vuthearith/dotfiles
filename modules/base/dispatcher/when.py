"""Times as people write them, in the time zone of the machine."""

import calendar
import re
from datetime import timedelta

EXAMPLE = 'write it like "Mon 9:00", "tomorrow 14:00", "4 January 9:00" or "in 2 hours"'
ROUNDS = 'write it like "every Monday 9:00", "every day 8:00" or "every month on the 1st 9:00"'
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
        found = None  # such as 31 February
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


def repeats(text):
    return "every" in text.lower().split()


def every(text, now):
    """A time that repeats, in one way of writing that this also reads, and its next round after `now`."""
    found = split(" ".join(text.lower().replace(",", " ").split()), now)
    time, day = found or (now, "")
    if day == "every day":
        return f"every day {time:%H:%M}", time if time > now else time + timedelta(days=1)
    weekday = one_of(DAYS, day.removeprefix("every "))
    if weekday is not None:
        at = time + timedelta(days=(weekday - now.weekday()) % 7)
        return f"every {DAYS[weekday].capitalize()} {time:%H:%M}", at if at > now else at + timedelta(days=7)
    date = re.fullmatch(r"every month on(?: the)? (\d{1,2})(?:st|nd|rd|th)?", day)
    if not date or not 1 <= int(date[1]) <= 31:
        raise Unclear(f'"{text.strip()}" is not a clear time to repeat; {ROUNDS}')
    number = int(date[1])
    at = in_month(time, number)
    if at <= now:
        at = in_month(time.replace(day=1) + timedelta(days=31), number)
    return f"every month on the {number}{ending(number)} {time:%H:%M}", at


def in_month(time, number):
    """That day of the month, or the last one of a shorter month."""
    return time.replace(day=min(number, calendar.monthrange(time.year, time.month)[1]))


def ending(number):
    return "th" if number in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")


def split(words, now):
    """Today at the clock time in the words, and the other words; None without exactly one clock time."""
    clocks = [c for c in CLOCK.finditer(words) if c[2] or c[3]]
    if len(clocks) != 1:
        return None
    clock = clocks[0]
    hour, minute, half = int(clock[1]), int(clock[2] or 0), clock[3]
    if half and not 1 <= hour <= 12:
        return None
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    if hour > 23 or minute > 59:
        return None
    time = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return time, " ".join((words[: clock.start()] + " " + words[clock.end() :]).split()).removeprefix("on ")


def on_day(words, now):
    found = split(words, now)
    if found is None:
        return None
    time, day = found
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
