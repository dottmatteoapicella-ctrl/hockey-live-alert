import os,json,urllib.request,urllib.error
from datetime import datetime,timezone,timedelta
from pathlib import Path
from hockey_state import load,save
from hockey_strategy import reserve
from hockey_engine import cycle
from hockey_delivery import deliver_h2, deliver_h2_variants
from hockey_telegram import Telegram
from hockey_odds import del_odds_coverage
from hockey_europe import MAX_LIVE_AGE, observe as observe_europe, pending_results, settle as settle_europe
from hockey_odds import stamp
from hockey_odds_budget import reserve_odds
from hockey_nhl import observe_h2_variants, observe_period_strategies, scoreboard_dates

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def monitor_periods(state, rows, now):
    games = []
    comeback_dates = [
        record["date"] for record in state.get("nhl_h2_shadow", {}).values()
        if record["hockey2a"] is None or record["hockey2b"] is None
    ]
    for day in scoreboard_dates(rows, state.get("nhl_period_shadow", {}), now, comeback_dates):
        url = f"https://api-web.nhle.com/v1/score/{day}"
        try:
            request = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=10) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            print("HOCKEY_NHL_HTTP", day, error.code)
            continue
        except (OSError, ValueError):
            print("HOCKEY_NHL_UNAVAILABLE", day)
            continue
        batch = data.get("games") if isinstance(data, dict) else None
        if isinstance(batch, list):
            games.extend(game for game in batch if isinstance(game, dict) and game.get("gameDate") == day)
            print("HOCKEY_NHL_HTTP", day, 200, "games", len(batch))
        else:
            print("HOCKEY_NHL_INVALID", day)
    print("HOCKEY_PERIOD_SHADOW", json.dumps(observe_period_strategies(state, games, now)))
    previous = set(state.get("nhl_h2_shadow", {}))
    print("HOCKEY_H2_VARIANTS", json.dumps(observe_h2_variants(state, games, now)))
    return state["nhl_h2_shadow"].keys() - previous


def open_moviodds(opener, request, kind, timeout=25):
    """Record the HTTP outcome without logging request URLs or headers."""
    status = "transport"
    try:
        response = opener.open(request, timeout=timeout)
        status = response.status
        return response
    except urllib.error.HTTPError as error:
        status = error.code
        raise
    finally:
        print("MOVIODDS_USAGE", datetime.now(timezone.utc).isoformat(), kind, status, flush=True)


def main():
    now=datetime.now(timezone.utc)
    path=Path("hockey_state.enc")
    secret=os.environ["HOCKEY_STATE_SECRET"]
    state=load(path,secret,initialize=False)
    key=os.environ["BIGBALLS_API_KEY"]
    budget=state.setdefault("budget",{})
    slot=int(now.timestamp())//300
    if state.get("last_slot")==slot or not reserve(budget,now.date().isoformat(),"live"):
        print("HOCKEY_REQUEST skipped")
        return
    state["last_slot"]=slot
    save(path,secret,state)
    rows_by_id={}
    for index,day in enumerate((now.date(),now.date()-timedelta(days=1))):
        if index:
            if not reserve(budget,now.date().isoformat(),"extra"):
                break
            save(path,secret,state)
        url="https://api.bigballsdata.com/v1/matches?sport=ice_hockey&league=nhl&date="+day.isoformat()+"&limit=50"
        try:
            req=urllib.request.Request(url,headers={"x-api-key":key,"Accept":"application/json"})
            with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as response:
                data=json.load(response)
        except urllib.error.HTTPError as e:
            if e.code in (401,403,429):
                budget["blocked"]=True
            save(path,secret,state)
            print("HOCKEY_HTTP",e.code)
            break
        except (OSError,ValueError):
            print("HOCKEY_REQUEST unavailable")
            continue
        print("HOCKEY_HTTP",200)
        batch=data.get("data") if isinstance(data,dict) else None
        if not isinstance(batch,list):
            print("HOCKEY_RESPONSE invalid")
            continue
        for row in batch:
            if isinstance(row,dict) and row.get("id") is not None:
                rows_by_id.setdefault(str(row["id"]),row)
    rows=list(rows_by_id.values())
    # Log only non-sensitive schema evidence, never infer periods from arrays.
    for row in rows:
        if not isinstance(row,dict) or row.get("status") not in ("live","finished"):
            continue
        evidence={k:row[k] for k in ("status","round","period","current_period","period_number","clock","score","linescore") if k in row}
        print("HOCKEY_PERIOD_EVIDENCE",json.dumps(evidence)[:2000])
    odds=[]
    previous_europe = set(state.get("europe_h2", {}))
    odds_key=os.getenv("MOVIODDS_API_KEY")
    if odds_key and os.getenv("HOCKEY_REFRESH_ODDS", "1") == "1" and reserve_odds(state, now, activation=os.getenv("HOCKEY_DEPLOY_REFRESH") == "1"):
        save(path,secret,state)
        try:
            req=urllib.request.Request("https://moviodds.com/odds?sport=ice_hockey&stats=1",headers={"X-API-Key":odds_key,"Accept":"application/json"})
            with open_moviodds(urllib.request.build_opener(NoRedirect()), req, "odds") as response:
                payload=json.load(response)
            batch=payload.get("matches") if isinstance(payload,dict) else None
            if isinstance(batch,list):
                odds=batch
                print("HOCKEY_DEL_ODDS", json.dumps(del_odds_coverage(odds, now)))
                print("HOCKEY_EUROPE", json.dumps(observe_europe(state, odds, datetime.now(timezone.utc)), sort_keys=True))
            print("HOCKEY_ODDS_HTTP",200,"rows",len(odds))
        except urllib.error.HTTPError as e:
            if e.code in (401,403,429):
                state["odds_budget"]["blocked"]=True
            print("HOCKEY_ODDS_HTTP",e.code)
        except (OSError,ValueError):
            print("HOCKEY_ODDS unavailable")
        save(path,secret,state)
    europe_records = state.get("europe_h2", {})
    results_due = pending_results(europe_records, now)
    if odds_key and results_due and os.getenv("HOCKEY_REFRESH_ODDS", "1") == "1" and reserve_odds(state, now, results=True):
        save(path, secret, state)
        try:
            request = urllib.request.Request(
                "https://moviodds.com/results?sport=ice_hockey",
                headers={"X-API-Key": odds_key, "Accept": "application/json"},
            )
            with open_moviodds(urllib.request.build_opener(NoRedirect()), request, "results") as response:
                payload = json.load(response)
            results = payload.get("results") if isinstance(payload, dict) else None
            if isinstance(results, list):
                settle_europe(europe_records, results, datetime.now(timezone.utc))
                print("HOCKEY_EUROPE_RESULTS rows", len(results))
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 429):
                state["odds_budget"]["blocked"] = True
            print("HOCKEY_EUROPE_RESULTS HTTP", error.code)
        except (OSError, ValueError):
            print("HOCKEY_EUROPE_RESULTS unavailable")
    print("HOCKEY_ODDS_BUDGET",json.dumps(state.get("odds_budget",{})))
    report=cycle(state,rows,odds,now)
    token,chat=os.getenv("TELEGRAM_BOT_TOKEN"),os.getenv("TELEGRAM_CHAT_ID")
    channel_id = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    telegram = Telegram(token, chat) if token and chat else None
    channel = Telegram(token, channel_id) if token and channel_id and channel_id != (chat or "").strip() else None

    def persist():
        save(path, secret, state)

    if telegram:
        deliver_h2(state,rows,telegram,persist,
                   enabled=True,final_winner_verified=False,channel=channel)
    europe_target = channel or (telegram if channel_id and channel_id == (chat or "").strip() else None)
    if europe_target:
        sent_at = datetime.now(timezone.utc)
        fresh_europe = {
            key for key in europe_records.keys() - previous_europe
            if sent_at - stamp(europe_records[key]["observed_at"]) <= MAX_LIVE_AGE
            and not europe_records[key].get("closed")
        }
        deliver_h2_variants(state, fresh_europe, europe_target, persist, state_key="europe_h2")
    new_variants = monitor_periods(state, rows, now)
    if channel or telegram:
        deliver_h2_variants(state, new_variants, channel or telegram, persist)
    from hockey_tracking import statistics
    report["statistics"]=statistics(state)
    print("HOCKEY_REPORT",json.dumps(report))
    print("HOCKEY_BUDGET",json.dumps(budget))
    save(path,secret,state)

if __name__=="__main__":
    main()
