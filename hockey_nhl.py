"""NHL period evidence for H4/H5 shadow monitoring."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from hockey_odds import stamp
from hockey_strategy import outcome, pair, signals

EASTERN = ZoneInfo("America/New_York")
PERIOD_STRATEGIES = ("hockey4", "hockey5")


def recent_nhl_dates(now):
    today = now.astimezone(EASTERN).date()
    return today.isoformat(), (today - timedelta(days=1)).isoformat()


def scoreboard_dates(matches, shadow, now):
    today, yesterday = recent_nhl_dates(now)
    needed = {record["date"] for record in shadow.values() if record["result"] is None}
    for row in matches:
        if row.get("status") == "live":
            start = stamp(row.get("kickoff_utc"))
            # The NHL date follows the Eastern calendar, not UTC.
            needed.add(start.astimezone(EASTERN).date().isoformat() if start else today)
    return sorted(needed & {today, yesterday})


def period_scores(game, period, period_type):
    teams = [game.get("homeTeam"), game.get("awayTeam")]
    if not all(isinstance(team, dict) for team in teams):
        return None
    abbreviations = [team.get("abbrev") for team in teams]
    total = [team.get("score") for team in teams]
    if not pair(total) or not all(isinstance(t, str) and t for t in abbreviations) or abbreviations[0] == abbreviations[1]:
        return None
    goals = game.get("goals", [] if total == [0, 0] else None)
    if not isinstance(goals, list):
        return None
    periods = [[0, 0] for _ in range(3)]
    counted = [0, 0]
    for goal in goals:
        descriptor = goal.get("periodDescriptor") if isinstance(goal, dict) else None
        if not isinstance(descriptor, dict):
            return None
        number, kind = descriptor.get("number"), descriptor.get("periodType")
        team = goal.get("teamAbbrev")
        if type(number) is not int or not 1 <= number <= period or team not in abbreviations:
            return None
        side = abbreviations.index(team)
        if kind == "REG" and number <= 3:
            periods[number - 1][side] += 1
        elif kind != "OT" or number <= 3:
            return None
        counted[side] += 1
    # The final NHL score awards one goal to the shootout winner.
    shootout = (period_type == "SO" and counted[0] == counted[1]
                and sorted(total) == [counted[0], counted[0] + 1])
    return periods if counted == total or shootout else None


def observe_period_strategies(state, games, now):
    shadow = state.setdefault("nhl_period_shadow", {})
    cutoff = (now - timedelta(days=7)).isoformat()
    for key in list(shadow):
        if shadow[key]["observed_at"] < cutoff:
            del shadow[key]

    report = {"live_verified": 0, "new": {strategy: 0 for strategy in PERIOD_STRATEGIES}}
    dates = recent_nhl_dates(now)
    for game in games:
        if not isinstance(game, dict) or type(game.get("id")) is not int:
            continue
        status = game.get("gameState")
        if status not in {"LIVE", "CRIT", "FINAL", "OFF"}:
            continue
        descriptor = game.get("periodDescriptor")
        if not isinstance(descriptor, dict) or type(descriptor.get("number")) is not int:
            continue
        period, kind = descriptor["number"], descriptor.get("periodType")
        if not (kind == "REG" and period in (1, 2, 3) or kind in ("OT", "SO") and period > 3):
            continue
        scores = period_scores(game, period, kind)
        if scores is None:
            continue

        match_id = game["id"]
        if status in {"FINAL", "OFF"}:
            for strategy in PERIOD_STRATEGIES:
                record = shadow.get(f"{match_id}:{strategy}")
                if record and record["result"] is None and period >= 3:
                    record["result"] = outcome(strategy, scores)
            continue
        if kind != "REG" or period not in (2, 3):
            continue
        clock = game.get("clock")
        seconds = clock.get("secondsRemaining") if isinstance(clock, dict) else None
        if type(seconds) is not int or not 0 < seconds < 1200 or clock.get("inIntermission") is not False:
            continue
        date = game.get("gameDate")
        if date not in dates:
            continue
        report["live_verified"] += 1
        for strategy in signals(scores[:period - 1], scores[period - 1]):
            key = f"{match_id}:{strategy}"
            if strategy in PERIOD_STRATEGIES and key not in shadow:
                shadow[key] = {"date": date, "observed_at": now.isoformat(), "result": None}
                report["new"][strategy] += 1
    for strategy in PERIOD_STRATEGIES:
        results = [r["result"] for key, r in shadow.items() if key.endswith(":" + strategy)]
        report[strategy] = {"observed": len(results), "wins": results.count(True),
                            "losses": results.count(False), "pending": results.count(None)}
    return report
