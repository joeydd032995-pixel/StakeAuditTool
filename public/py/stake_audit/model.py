"""Bet record model and config derivation.

A Bet is a plain dict with normalized fields:

    id              record id (str) or None
    created_at      ISO-8601 UTC timestamp string
    ts              epoch seconds (float)
    game            archive gameName, verbatim (case preserved)
    currency        'sweeps' (SC) or 'gold' (GC); other values kept verbatim
    amount          wager (float)
    payout          payout (float)
    client_seed     str or None
    nonce           int or None
    server_seed_hash  64-hex str or None (None = no-seed group)
    cfg             exact config/target stratum string or None
    state           per-game state dict (e.g. stateDice contents) or None

Currencies are never mixed anywhere in the pipeline: seed-distribution
analysis runs on 'sweeps' only; 'gold' is summarized separately.
"""

from __future__ import annotations

import datetime

SC = "sweeps"
GC = "gold"

# Games whose exact config/target defines a shuffle stratum. Bets of any
# other game (or with missing state) are stratified by game alone. This
# matches the headline method used throughout this pipeline.
CFG_GAMES = ("dice", "limbo", "mines", "Moles", "plinko", "keno")

STATE_FIELD = {
    "dice": "stateDice",
    "limbo": "stateLimbo",
    "mines": "stateMines",
    "Moles": "stateMoles",
    "plinko": "statePlinko",
    "keno": "stateKeno",
    "Dragon Tower": "stateDragonTower",
    "Chicken": "stateChicken",
    "Pump": "statePump",
    "Flip": "stateFlip",
    "Rock Paper Scissors": "stateRockPaperScissors",
    "roulette": "stateRoulette",
    "Snakes": "stateSnakes",
    "blackjack": "stateBlackjack",
    "hilo": "stateHilo",
    "Drill": "stateDrill",
    "Tome of Life": "stateSlotsTomeOfLife",
    "slots": "stateSlots",
}


def parse_ts(created_at):
    """ISO-8601 string -> epoch seconds. Returns None if unparseable."""
    if not created_at:
        return None
    s = str(created_at).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def iso_from_ms(ms):
    dt = datetime.datetime.fromtimestamp(ms / 1000.0, datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(ms) % 1000:03d}Z"


def derive_cfg(game, state):
    """Exact config/target stratum for the stratified shuffle, or None."""
    if not state:
        return None
    try:
        if game == "dice":
            t, c = state.get("target"), state.get("condition")
            if t is None or c is None:
                return None
            return f"dice:{c}:{t}"
        if game == "limbo":
            t = state.get("multiplierTarget")
            return None if t is None else f"limbo:{t}"
        if game == "mines":
            mc = state.get("minesCount")
            return None if mc is None else f"mines:{mc}"
        if game == "Moles":
            mc = state.get("molesCount")
            return None if mc is None else f"Moles:{mc}"
        if game == "plinko":
            if state.get("risk") is None or state.get("rows") is None:
                return None
            return f"plinko:{state['risk']}:{state['rows']}"
        if game == "keno":
            sel = state.get("selectedNumbers") or []
            if state.get("risk") is None:
                return None
            return f"keno:{state['risk']}:{len(sel)}"
    except AttributeError:
        return None
    return None


def stratum_of(bet):
    """Shuffle stratum: exact cfg when known, else game alone."""
    if bet.get("cfg"):
        return bet["cfg"]
    return "game:" + str(bet.get("game"))


def group_key(bet):
    """Seed-group key: server seed hash, or '' for the no-seed group."""
    return bet.get("server_seed_hash") or ""
