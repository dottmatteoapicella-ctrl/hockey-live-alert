"""NHL period and goal evidence for shadow monitoring."""
import re
from datetime import timedelta
from zoneinfo import ZoneInfo

from hockey_odds import favorite, stamp
from hockey_strategy import outcome, pair, signals

EASTERN = ZoneInfo("America/New_York")
PERIOD_STRATEGIES = ("hockey4", "hockey5")


def recent_nhl_dates(now):
    today = now.astimezone(EASTERN).date()
    return today.isoformat(), (today - timedelta(days=1)).isoformat()


def scoreboard_dates(matches, shadow, now, comeback_dates=()):
    today, yesterday = recent_nhl_dates(now)
    needed = {record["date"] for record in shadow.values() if record["result"] is None}
    needed.update(comeback_dates)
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


def regulation_timeline(game, teams, regulation_total):
    """Reconstruct verified post-goal scores in regulation from the NHL scoreboard."""
    events = {}
    for goal in game.get("goals", []):
        descriptor = goal["periodDescriptor"]
        if descriptor["periodType"] != "REG":
            continue
        time = re.fullmatch(r"(?:[01][0-9]:[0-5][0-9]|20:00)", str(goal.get("timeInPeriod") or ""))
        if not time:
            return None
        minutes, seconds = map(int, time[0].split(":"))
        instant = (descriptor["number"], 60 * minutes + seconds)
        if instant in events:
            return None
        events[instant] = teams.index(goal["teamAbbrev"])

    score = [0, 0]
    timeline = []
    for instant, side in sorted(events.items()):
        score[side] += 1
        timeline.append((instant, score.copy()))
    return timeline if score == regulation_total else None


def settle_comeback(record, game, teams, period, kind, final_score):
    side, other = record["favorite"], 1 - record["favorite"]
    score_at_signal = record["score"]
    if any(final < start for final, start in zip(final_score, score_at_signal)):
        return
    if final_score[side] != final_score[other]:
        record["hockey2b"] = final_score[side] > final_score[other]
    if record["hockey2a"] is not None:
        return
    if kind in {"OT", "SO"} and record["hockey2b"] is not None:
        # A verified overtime or shootout result proves regulation ended tied.
        record["hockey2a"] = True
        return
    periods = period_scores(game, period, kind)
    if periods is None:
        return
    regulation_total = [sum(goals) for goals in zip(*periods)]
    if any(final < start for final, start in zip(regulation_total, score_at_signal)):
        return
    if regulation_total[side] >= regulation_total[other]:
        record["hockey2a"] = True
        return
    timeline = regulation_timeline(game, teams, regulation_total)
    anchor = sum(score_at_signal)
    if timeline is None or anchor > len(timeline) or timeline[anchor - 1][1] != score_at_signal:
        return
    signal_time = (record["period"], 1200 - record["seconds_remaining"])
    if timeline[anchor - 1][0] > signal_time or (anchor < len(timeline) and timeline[anchor][0] < signal_time):
        return
    record["hockey2a"] = any(a == b for _, (a, b) in timeline[anchor:])


def observe_h2_variants(state, games, now):
    shadow = state.setdefault("nhl_h2_shadow", {})
    available_dates = recent_nhl_dates(now)
    new = 0
    for game in games:
        if not isinstance(game, dict) or type(game.get("id")) is not int:
            continue
        status = game.get("gameState")
        descriptor = game.get("periodDescriptor")
        if not isinstance(descriptor, dict) or type(descriptor.get("number")) is not int:
            continue
        period, kind = descriptor["number"], descriptor.get("periodType")
        sides = [game.get("homeTeam"), game.get("awayTeam")]
        if not all(isinstance(team, dict) for team in sides):
            continue
        teams = [team.get("abbrev") for team in sides]
        score = [team.get("score") for team in sides]
        if not all(isinstance(team, str) and team for team in teams) or teams[0] == teams[1] or not pair(score):
            continue

        key = str(game["id"])
        record = shadow.get(key)
        if record:
            final_period = (kind == "REG" and period == 3) or (kind in {"OT", "SO"} and period > 3)
            if status in {"FINAL", "OFF"} and final_period and teams == record["teams"]:
                settle_comeback(record, game, teams, period, kind, score)
            continue
        if status not in {"LIVE", "CRIT"} or kind != "REG" or period not in (1, 2):
            continue
        date = game.get("gameDate")
        clock = game.get("clock")
        seconds = clock.get("secondsRemaining") if isinstance(clock, dict) else None
        if (date not in available_dates or type(seconds) is not int or not 0 < seconds <= 1200
                or clock.get("inIntermission") is not False):
            continue
        info = favorite(
            {"home": teams[0], "away": teams[1], "kickoff_utc": game.get("startTimeUTC")},
            state.get("prematch", {}).values(),
        )
        if info is None:
            continue
        side, prices = info
        if (not 1.30 <= prices[side] <= 1.80 or score[1 - side] - score[side] != 1
                or period_scores(game, period, kind) is None):
            continue
        # With an active clock in period 1 or 2, at least 20 minutes of regulation remain.
        shadow[key] = dict(
            date=date, observed_at=now.isoformat(), teams=teams, favorite=side,
            prematch=prices[side], period=period, seconds_remaining=seconds, score=score,
            hockey2a=None, hockey2b=None,
        )
        new += 1
    report = {"new": new}
    for strategy in ("hockey2a", "hockey2b"):
        results = [r[strategy] for r in shadow.values()]
        wins, losses = results.count(True), results.count(False)
        pending = sum(r[strategy] is None and r["date"] in available_dates for r in shadow.values())
        report[strategy] = dict(
            observed=len(results), wins=wins, losses=losses, pending=pending,
            unverified=len(results) - wins - losses - pending,
            success_pct=round(100 * wins / (wins + losses), 2) if wins + losses else None,
        )
    return report
