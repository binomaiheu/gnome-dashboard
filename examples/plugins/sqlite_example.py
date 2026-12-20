"""Example plugin: a habit tracker read from a database.

Simple queries need no plugin: the built-in `sqlite` source runs one and
publishes the result. A plugin is the place for anything that takes more than
one query, or some arithmetic, like the streak computed here.

    sources:
      habit: {type: sqlite_example.habit, interval: 5m, params: {habit: exercise}}
    widgets:
      - {type: heatmap, title: Exercise, source: habit.days}
      - {type: value, title: Streak, source: habit.streak, unit: days}

The table is  log(day TEXT, habit TEXT, amount REAL).  So that the example
runs out of the box, a database with MADE-UP entries is created in the
temporary directory when `path` does not exist.
"""

import datetime as dt
import random
import sqlite3
import tempfile
from pathlib import Path

from gnome_dashboard import source

DEMO_DB = Path(tempfile.gettempdir()) / "gnome-dashboard-demo-habits.db"


def _create_demo(path: Path, habit: str) -> None:
    rng = random.Random(7)
    today = dt.date.today()
    rows = [
        ((today - dt.timedelta(days=age)).isoformat(), habit, rng.choice([20, 30, 45, 60]))
        for age in range(140)
        if rng.random() < 0.6
    ]
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("CREATE TABLE log (day TEXT, habit TEXT, amount REAL)")
        connection.executemany("INSERT INTO log VALUES (?, ?, ?)", rows)
    connection.close()


@source(interval=300)
def habit(habit="exercise", path=str(DEMO_DB)):
    """Daily totals for one habit, plus the current streak in days."""
    database = Path(path).expanduser()
    if not database.exists() and database == DEMO_DB:
        _create_demo(database, habit)

    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT day, SUM(amount) FROM log WHERE habit = ? GROUP BY day", (habit,)
        ).fetchall()
    finally:
        connection.close()
    days = {day: amount for day, amount in rows}

    # The streak may still be alive if today has no entry yet.
    day = dt.date.today()
    if day.isoformat() not in days:
        day -= dt.timedelta(days=1)
    streak = 0
    while day.isoformat() in days:
        streak += 1
        day -= dt.timedelta(days=1)

    week_start = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
    this_week = sum(1 for d in days if d >= week_start.isoformat())
    return {"days": days, "streak": streak, "this_week": this_week}
