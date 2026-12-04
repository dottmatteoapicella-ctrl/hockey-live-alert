"""European ice hockey coverage from the existing MoviOdds board."""
import re
from datetime import timedelta

from hockey_odds import DEL_LEAGUES, favorite, name, prematch, stamp

LEAGUES = {
    "DEL": DEL_LEAGUES | {"germany del 1", "deutsche eishockey liga"},
    "SHL": {"shl", "sweden shl", "sweden shl hockey", "swedish hockey league"},
    "Liiga": {"liiga", "finland liiga", "finland sm-liiga", "finland sm liiga"},
    "National League": {"swiss national league", "switzerland national league", "switzerland nla",
                        "switzerland national league a", "switzerland nl"},
    "Czech Extraliga": {"czechia extraliga", "czech republic extraliga", "czech extraliga",
                        "czechia tipsport extraliga"},
    "ICE Hockey League": {"austria ehl", "austria ebel", "austria ice hockey league",
                          "ice hockey league", "icehl"},
    "Slovak Extraliga": {"slovakia extraliga", "slovak extraliga", "slovakia tipsport liga"},
    "Ligue Magnus": {"ligue magnus", "france ligue magnus", "france magnus league"},
    "CHL": {"champions hockey league", "europe champions hockey league",
            "international champions hockey league", "chl champions hockey league"},
}
LEAGUE_BY_ALIAS = {alias: league for league, aliases in LEAGUES.items() for alias in aliases}
MAX_LIVE_AGE = timedelta(seconds=90)


def league_of(row):
    return LEAGUE_BY_ALIAS.get(" ".join(str(row.get("league", "")).casefold().split()))


def score_pair(value):
    match = re.fullmatch(r"([0-9]{1,2})-([0-9]{1,2})", value) if isinstance(value, str) else None
    return [int(goal) for goal in match.groups()] if match else None


def live_score_and_clock(row, now):
    score = score_pair(row.get("score"))
    stats = row.get("stats")
    if row.get("stale") is True or score is None or not isinstance(stats, dict):
        return None
    clock = stats.get("clock")
    observed = stamp(stats.get("updated_at"))
    if not isinstance(clock, dict) or not observed or not timedelta(0) <= now - observed <= MAX_LIVE_AGE:
        return None
    period = clock.get("period")
    minute, second = clock.get("minute"), clock.get("second")
    if (type(period) is not int or period not in (1, 2, 3) or clock.get("counts_down") is not True
            or clock.get("ticking") is not True or type(minute) is not int or type(second) is not int
            or not 0 <= minute <= 20 or not 0 <= second < 60):
        return None
    remaining = 60 * minute + second - int((now - observed).total_seconds())
    if not 0 < remaining <= 1200:
        return None
    return dict(score=score, period=period, seconds_remaining=remaining,
                observed_at=observed.isoformat())


def observe(state, rows, now):
    """Archive verified prices and register eligible H2 alerts once per fixture."""
    europe = state.setdefault("european_hockey", {})
    archives = europe.setdefault("prematch", {})
    records = state.setdefault("europe_h2", {})
    report = {}
    mapped = {league: [] for league in LEAGUES}
    for row in rows:
        if not isinstance(row, dict):
            continue
        league = league_of(row)
        if league:
            mapped[league].append(row)

    for league, board in mapped.items():
        cache = archives.setdefault(league, {})
        for key, record in list(cache.items()):
            start = stamp(record.get("start"))
            if not start or start < now - timedelta(days=3):
                del cache[key]
        fresh = set()
        live = []
        for row in board:
            if row.get("in_play") is True:
                live.append(row)
                continue
            record = prematch({**row, "league": " ".join(row["league"].casefold().split())},
                              now, leagues=LEAGUES[league])
            if record:
                key = "|".join(sorted(record["teams"])) + "|" + record["start"]
                fresh.add(key)
                cache.setdefault(key, record)

        coverage = dict(rows=len(board), valid_prematch_fixtures=len(fresh), live=len(live),
                        live_with_score_and_clock=0, live_with_favorite=0, h2_candidates=0)
        for row in live:
            reading = live_score_and_clock(row, now)
            if reading is None:
                continue
            coverage["live_with_score_and_clock"] += 1
            fixture_id = str(row.get("id") or "").strip()
            teams = [row.get("home"), row.get("away")]
            record = records.get(fixture_id)
            if record and record["league"] == league and teams == record["teams"] and not record.get("closed"):
                previous = stamp(record["observed_at"])
                if (reading["period"] >= record["period"] and stamp(reading["observed_at"]) > previous
                        and all(current >= prior for current, prior in zip(reading["score"], record["score"]))
                        and reading["score"][record["favorite"]] >= reading["score"][1 - record["favorite"]]):
                    record["hockey2a"] = True
            info = favorite(row, cache.values())
            if info is None:
                continue
            coverage["live_with_favorite"] += 1
            side, prices = info
            score = reading["score"]
            if reading["period"] in (1, 2) and 1.30 <= prices[side] <= 1.80 and score[1 - side] - score[side] == 1:
                coverage["h2_candidates"] += 1
                if fixture_id and fixture_id not in records and all(isinstance(team, str) for team in teams):
                    records[fixture_id] = dict(
                        reading, league=league, teams=teams, favorite=side, prematch=prices[side],
                        hockey2a=None, hockey2b=None,
                    )
        report[league] = coverage

    europe["last_snapshot"] = {"at": now.isoformat(), "leagues": report}
    return report



def settle(records, results, now):
    """Update only results verified by the provider for the alerted fixture."""
    for row in results:
        if not isinstance(row, dict) or row.get("status") != "finished":
            continue
        record = records.get(str(row.get("fixture_id") or ""))
        if not record or record.get("closed") or league_of(row) != record["league"]:
            continue
        teams = [name(row.get(side)) for side in ("home", "away")]
        expected = [name(team) for team in record["teams"]]
        final = score_pair(row.get("final_score"))
        finished = stamp(row.get("finished_at"))
        if (not final or not finished or not stamp(record["observed_at"]) < finished <= now
                or teams not in (expected, expected[::-1])):
            continue
        if teams != expected:
            final.reverse()
        if any(end < start for end, start in zip(final, record["score"])):
            continue

        side = record["favorite"]
        if final[0] != final[1]:
            record["hockey2b"] = final[side] > final[1 - side]
        if record["hockey2a"] is None and not (record["league"] == "CHL" and row.get("overtime") is True):
            if row.get("overtime") is True or final[side] >= final[1 - side]:
                record["hockey2a"] = True
            elif final[side] == record["score"][side]:
                record["hockey2a"] = False
        record["closed"] = True


def pending_results(records, now):
    pending = False
    for record in records.values():
        if record.get("closed") or not record.get("telegram", {}).get("message_id"):
            continue
        age = now - stamp(record["observed_at"])
        if age >= timedelta(days=2):
            record["closed"] = True
        elif age >= timedelta(minutes=45):
            pending = True
    return pending
