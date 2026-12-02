"""Build the Deliveroo opening-hours payload for one local calendar week."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


PARIS = ZoneInfo("Europe/Paris")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday",
        "saturday", "sunday")


def local_datetime(value):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Le calendrier doit fournir le fuseau horaire.")
    return parsed.astimezone(PARIS)


def at(day, value):
    return datetime.combine(day, time.fromisoformat(value), PARIS)


def subtract(slots, start, end):
    remaining = []
    for opens, closes in slots:
        if closes <= start or opens >= end:
            remaining.append((opens, closes))
            continue
        if opens < start:
            remaining.append((opens, start))
        if end < closes:
            remaining.append((end, closes))
    return remaining


def weekly_opening_hours(monday, regular_days, periods=(), closures=()):
    if monday.weekday() != 0:
        raise ValueError("La semaine doit commencer un lundi.")
    dates = [monday + timedelta(days=index) for index in range(len(DAYS))]
    schedule = {}
    for day, date in zip(DAYS, dates):
        entry = regular_days[day]
        schedule[date] = [
            (at(date, start), at(date, end))
            for start, end in entry["slots"]
        ] if entry["enabled"] else []

    blocks = []
    for period in periods:
        entry = local_datetime(period["entry_at"])
        exit_at = local_datetime(period["exit_at"])
        hours = period["deliveroo_hours"]
        stop = at(entry.date(), hours["last_order"])
        resume = local_datetime(hours["resume_at"])
        if not stop <= entry < exit_at <= resume:
            raise ValueError("Les bornes de fermeture de Chabbat ou fête sont incohérentes.")
        blocks.append((stop, resume))
        if period["type"] == "shabbat" and resume.date() in schedule:
            end = at(resume.date(), hours["service_end_time"])
            if end <= resume:
                raise ValueError("Fin de service antérieure à la reprise.")
            schedule[resume.date()] = subtract(
                schedule[resume.date()], resume, at(resume.date(), "23:59:59")
            ) + [(resume, end)]

    blocks.extend(
        (local_datetime(closure["starts_at"]), local_datetime(closure["ends_at"]))
        for closure in closures if closure["active"] and closure["deliveroo_enabled"]
    )
    for start, end in blocks:
        if end <= start:
            raise ValueError("Plage de fermeture incohérente.")
        for date in dates:
            schedule[date] = subtract(schedule[date], start, end)

    return {
        day: [
            {"local_start_time": start.strftime("%H:%M"),
             "local_end_time": end.strftime("%H:%M")}
            for start, end in sorted(schedule[date])
        ]
        for day, date in zip(DAYS, dates)
    }
