"""Shadow engine: no network or Telegram delivery."""
from hockey_feed import decode
from hockey_odds import prematch, favorite_diagnostic, stamp, name
from hockey_tracking import statistics
from hockey_strategy import H2_MIN_DEFICIT, pair
from datetime import timedelta

def cycle(state, matches, odds, now):
    cache=state.setdefault("prematch",{})
    # Keep the earliest verified snapshot, including legacy alias keys.
    accepted=0
    preserved=0
    nhl_rows=0
    for row in odds:
        if not isinstance(row,dict):
            continue
        if str(row.get("league","")).strip().casefold()=="nhl":
            nhl_rows+=1
        record=prematch(row,now)
        if record:
            accepted+=1
            key="|".join(sorted(record["teams"]))+"|"+record["start"]
            equivalent=[(k,v) for k,v in cache.items() if isinstance(v,dict) and set(name(t) for t in v.get("teams",[]))==set(record["teams"]) and stamp(v.get("start"))==stamp(record["start"])]
            earlier=[(k,v) for k,v in equivalent if stamp(v.get("captured")) and stamp(v["captured"])<=stamp(record["captured"])]
            if earlier:
                preserved+=1
            else:
                cache[key]=record
    for key,record in list(cache.items()):
        start=stamp(record.get("start"))
        if not start or start<now-timedelta(days=3):
            del cache[key]
    report=dict(live=0,valid_scores=0,favorites=0,unconfirmed_periods=0,alerts=0,h2_candidates=0,total_scores=0)
    matching={}
    evidence=[]
    for row in matches:
        if not isinstance(row,dict) or row.get("status")!="live":
            continue
        report["live"]+=1
        score=row.get("score")
        total=[score.get("home"),score.get("away")] if isinstance(score,dict) else None
        fav,reason=favorite_diagnostic(row,cache.values())
        matching[reason]=matching.get(reason,0)+1
        if fav is None and len(evidence)<20:
            evidence.append(dict(teams=[name(row.get(k)) for k in ("home","away")],kickoff=str(row.get("kickoff_utc"))[:40],reason=reason))
        if pair(total) and row.get("id") is not None:
            report["total_scores"]+=1
            if fav is not None and total[1-fav[0]]-total[fav[0]] >= H2_MIN_DEFICIT:
                report["h2_candidates"]+=1
        decoded=decode(row)
        if not decoded:
            continue
        report["valid_scores"]+=1
        if fav is not None:
            report["favorites"]+=1
        if not decoded["confirmed_periods"]:
            report["unconfirmed_periods"]+=1
    return dict(cycle=report,cached=len(cache),odds_rows=len(odds),nhl_odds_rows=nhl_rows,prematch_accepted=accepted,prematch_preserved=preserved,matching=matching,unmatched=evidence,cached_fixtures=[dict(teams=r["teams"],start=r["start"],captured=r.get("captured")) for r in list(cache.values())[:40]],statistics=statistics(state))
