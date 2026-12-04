def reserve_odds(state, now, *, results=False, activation=False):
    day=now.date().isoformat()
    month=day[:7]
    b=state.setdefault("odds_budget",{})
    if b.get("month")!=month:
        b.clear()
        b.update(month=month,monthly=0,blocked=False)
    if b.get("day")!=day:
        b.update(day=day,daily=0,results_daily=0)
    slot=int(now.timestamp())//5400
    slot_key = "results_slot" if results else "slot"
    first_activation = activation and not results and not state.get("hockey_europe_activation_polled")
    if (b.get("blocked") or (b.get(slot_key) == slot and not first_activation)
            or b["daily"] >= 16 or b["monthly"] >= 496):
        return False
    if results and b.get("results_daily", 0) >= 2:
        return False
    if first_activation:
        state["hockey_europe_activation_polled"] = True
    b[slot_key] = slot
    b.update(daily=b["daily"] + 1, monthly=b["monthly"] + 1)
    if results:
        b["results_daily"] = b.get("results_daily", 0) + 1
    return True
