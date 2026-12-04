"""H2 delivery for verified favorites; no provider calls."""
from datetime import datetime, timezone

from hockey_odds import favorite,name
from hockey_strategy import H2_MIN_DEFICIT, pair
from hockey_tracking import register,settle

def deliver_h2(state,rows,telegram,persist,enabled=False,final_winner_verified=False,channel=None):
    if not enabled:
        return
    records=state.get("prematch",{}).values()
    for row in rows:
        if not isinstance(row,dict) or row.get("id") is None:
            continue
        teams=[name(row.get(k)) for k in ("home","away")]
        if not all(teams) or teams[0]==teams[1]:
            continue
        score=row.get("score")
        total=[score.get("home"),score.get("away")] if isinstance(score,dict) else None
        if not pair(total):
            continue
        mid=str(row["id"])
        key=mid+":hockey2"
        alerts=state.setdefault("alerts",{})
        if row.get("status")=="live":
            fav=favorite(row,records)
            if fav is None or total[1-fav[0]]-total[fav[0]] < H2_MIN_DEFICIT or key in alerts:
                continue
            idx,prices=fav
            register(state,mid,"hockey2",idx,teams,prices[idx])
            r=alerts[key]
            r["text"]="HOCKEY2 | SPERIMENTALE\n"+" - ".join(teams)+"\nFavorita: "+teams[idx]+"\nPunteggio: "+str(total[0])+"-"+str(total[1])+"\nQuota pre-match: "+str(prices[idx])+"\nQuota live: non disponibile"
            # Persist intent before sending; ambiguous delivery is never retried blindly.
            persist()
            message=telegram.send(r["text"])
            if type(message) is int and message>0:
                r["message_id"]=message
            persist()
            if channel is not None and r.get("message_id"):
                message_id = channel.send(r["text"])
                if type(message_id) is int and message_id > 0:
                    r.update(channel_chat_id=channel.chat, channel_message_id=message_id,
                             channel_sent_at=datetime.now(timezone.utc).isoformat())
                    persist()
                    print("Invio canale Telegram hockey confermato")
                else:
                    print("Invio canale Telegram hockey non confermato")
        elif row.get("status")=="finished" and final_winner_verified and total[0]!=total[1]:
            r=alerts.get(key)
            if not r or r.get("teams")!=teams or not r.get("message_id"):
                continue
            settle(state,mid,teams,[],0 if total[0]>total[1] else 1)
            persist()
            if type(r.get("result")) is not bool:
                continue
            body = r["text"]+"\nEsito: "+("VINCENTE" if r["result"] else "PERDENTE")
            if not r.get("edited"):
                r["edited"]=telegram.edit(r["message_id"],body)
                persist()
            if (channel is not None and r.get("channel_chat_id") == channel.chat
                    and r.get("channel_message_id") and not r.get("channel_edited")):
                r["channel_edited"] = channel.edit(r["channel_message_id"], body)
                persist()


def h2_variants_text(record):
    a, b = record["score"]
    home, away = record["teams"]
    minutes, seconds = divmod(record["seconds_remaining"], 60)
    labels = {True: "✅ Sì", False: "❌ No", None: "⏳ In attesa"}
    tie = record["hockey2a"]
    win = record["hockey2b"]
    closed = record.get("closed", False)
    tie_label = "⚪ Non verificabile" if tie is None and (closed or win is not None) else labels[tie]
    win_label = "⚪ Non verificabile" if win is None and closed else labels[win]
    return "\n".join((
        f"🏒 H2A / H2B · {record.get('league', 'NHL')}",
        f"{home} – {away} · {a}–{b} al segnale",
        f"Favorita {record['teams'][record['favorite']]} · Quota pre-match {record['prematch']:.2f}",
        f"Periodo {record['period']} · {minutes:02d}:{seconds:02d} alla fine del periodo",
        "",
        f"H2A · Pareggio nei regolamentari · {tie_label}",
        f"H2B · Vittoria finale · {win_label}",
    ))


def h2_results(record):
    return ["unverified" if record.get("closed") and record[key] is None else record[key]
            for key in ("hockey2a", "hockey2b")]


def deliver_h2_variants(state, new_keys, target, persist, *, state_key="nhl_h2_shadow"):
    records = state.get(state_key, {})
    sent = edited = unconfirmed = 0
    for key in sorted(new_keys):
        record = records[key]
        if "telegram" in record:
            continue
        # Reserve the delivery so an ambiguous timeout cannot produce a duplicate.
        delivery = {"chat_id": target.chat}
        record["telegram"] = delivery
        persist()
        message_id = target.send(h2_variants_text(record))
        if type(message_id) is int and message_id > 0:
            delivery.update(message_id=message_id, results=h2_results(record))
            persist()
            sent += 1
        else:
            unconfirmed += 1

    for record in records.values():
        delivery = record.get("telegram", {})
        results = h2_results(record)
        if (delivery.get("chat_id") != target.chat or not delivery.get("message_id")
                or delivery.get("results") == results):
            continue
        if target.edit(delivery["message_id"], h2_variants_text(record)):
            delivery["results"] = results
            persist()
            edited += 1
    print(f"HOCKEY_H2_VARIANTS_TELEGRAM sent={sent} edited={edited} unconfirmed={unconfirmed} scope={state_key}")
