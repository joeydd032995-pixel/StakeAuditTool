"""Provably-fair outcome mappings and payout replay.

Stream construction (Stake's published algorithm): HMAC-SHA256 with
key = server seed string, message "{clientSeed}:{nonce}:{round}",
round incrementing every 32 bytes. Each float consumes 4 bytes b and
equals int.from_bytes(b, 'big') / 2**32.

Every mapping below was validated by replaying recorded bets under
their revealed seeds and reproducing recorded payouts exactly
(tolerance 0.01 SC for cent rounding):

  dice     documented float; roll floored to 2dp; win above/below
           target; payout multiplier 0.99 / p_win.
  limbo    two eras: float (int3+1)/2**24 through 2026-11-23,
           (int4+1)/2**32 from 2026-12-08; result max(0.99/float, 1);
           multi-target bets split wager equally across targets.
  mines    mine positions = pop-draw minesCount from 0..24; recorded
           picks replayed; all safe -> 0.99*C(25,k)/C(25-m,k).
  Moles    per round pop-draw molesCount from 0..6; recorded picks
           replayed; all hit -> 0.98*(7/m)**k.
  plinko   one float per row (<0.5 left); bin = #right; paytable.
  keno     drawn = pop-draw 10 from 0..39; paytable by risk/picks/hits.
  Dragon Tower  per row pop-draw eggs from tiles; recorded tiles
           replayed; multiplier table by difficulty/rows survived.
  Chicken  death point = min of first m pop-draws from 20 (+1);
           multiplier 0.98*C(20,m)/C(20-r,m).
  Pump     pool 25, hard only validated (m=5); same form, 0.98.
  Flip     heads iff float >= 0.5; 0.98*2**k for k correct guesses.
  Rock Paper Scissors  house = [rock,paper,scissors][int(3f)];
           loss -> 0, ties pass, 0.98*2**wins.
  roulette result int(37f); recorded slip settled.
  Snakes   two dice per roll; per-roll factor tables by difficulty.
  blackjack cards int(52f) with replacement, rank = card//4
           (0..8 -> 2..10, 9/10/11 -> 10, 12 -> ace), deal order
           PPDD; recorded hit/double/split/insurance actions replayed
           blindly (sensitivity use; see fresh.py).

Replay convention for decision games: recorded decisions are replayed
onto the fresh outcome and the bet cashes out after the last recorded
decision if it survives that far (a recorded bust pick that is safe
under a fresh seed cashes out at that depth).

Games with no validated mapping (hilo, Bars, Tarot and
other third-party titles) raise NotCovered and are reported by count
only. Paytable cells not observed in validation data but needed
under fresh outcomes were filled by symmetry / published maxima /
RTP identity; they are part of the tables here.
"""

from __future__ import annotations

import datetime
import hashlib
from math import comb, floor


class NotCovered(Exception):
    """Bet cannot be replayed (no validated mapping / missing state)."""


COVERED_GAMES = (
    "dice", "limbo", "mines", "Moles", "plinko", "keno", "Dragon Tower",
    "Chicken", "Pump", "Flip", "Rock Paper Scissors", "roulette",
    "Snakes", "blackjack", "Drill",
)
# Outcome-verifiable (reel stops) but payout table not validated:
# counted as verified when stops reproduce; recorded payout is kept
# in the fresh-seed counterfactual.
OUTCOME_COVERED_GAMES = ("Tome of Life", "slots")

LIMBO_32BIT_FROM = datetime.date(2026, 12, 8)


# ------------------------------------------------------------------ stream
class SeedKey:
    """HMAC-SHA256 with precomputed pad states for a server seed."""

    __slots__ = ("_inner", "_outer")

    def __init__(self, seed: str):
        key = seed.encode()
        if len(key) > 64:
            key = hashlib.sha256(key).digest()
        key = key.ljust(64, b"\x00")
        self._inner = hashlib.sha256(bytes(b ^ 0x36 for b in key))
        self._outer = hashlib.sha256(bytes(b ^ 0x5C for b in key))

    def digest(self, msg: bytes) -> bytes:
        inner = self._inner.copy()
        inner.update(msg)
        outer = self._outer.copy()
        outer.update(inner.digest())
        return outer.digest()


class FloatStream:
    """Sequential provably-fair floats for one (seed, clientSeed, nonce)."""

    __slots__ = ("_key", "_prefix", "_round", "_buf", "_i")

    def __init__(self, seed_key: SeedKey, client_seed, nonce):
        self._key = seed_key
        self._prefix = f"{client_seed}:{nonce}:".encode()
        self._round = 0
        self._buf = b""
        self._i = 0

    def next(self) -> float:
        if self._i + 4 > len(self._buf):
            self._buf = self._key.digest(
                self._prefix + str(self._round).encode())
            self._round += 1
            self._i = 0
        chunk = self._buf[self._i:self._i + 4]
        self._i += 4
        return int.from_bytes(chunk, "big") / 4294967296.0

    def first4(self) -> bytes:
        return self._key.digest(self._prefix + b"0")[:4]


def _pop_draw(stream, population, k):
    """k values from range(population) without replacement, draw order:
    repeatedly pop index int(float * len(remaining))."""
    remaining = list(range(population))
    out = []
    for _ in range(k):
        out.append(remaining.pop(int(stream.next() * len(remaining))))
    return out


# ---------------------------------------------------------------- paytables
PLINKO = {
    ("expert", 9): [100, 7.8, 1.5, 0.2, 0.1, 0.1, 0.2, 1.5, 7.8, 100],
    ("expert", 10): [201, 11, 2, 0.6, 0.1, 0.1, 0.1, 0.6, 2, 11, 201],
    ("expert", 11): [324, 16, 4, 1.1, 0.2, 0.1, 0.1, 0.2, 1.1, 4, 16, 324],
    ("expert", 12): [619, 30, 6, 1.5, 0.4, 0.1, 0.1, 0.1, 0.4, 1.5, 6, 30, 619],
    ("expert", 13): [1012, 52, 10, 3, 0.6, 0.1, 0.1, 0.1, 0.1, 0.6, 3, 10, 52, 1012],
    ("expert", 14): [2369, 80, 16, 3, 1.2, 0.2, 0.1, 0.1, 0.1, 0.2, 1.2, 3, 16, 80, 2369],
    ("expert", 15): [5000, 125, 23, 6, 1.8, 0.2, 0.1, 0.1, 0.1, 0.1, 0.2, 1.8, 6, 23, 125, 5000],
    ("expert", 16): [10000, 216, 26, 7, 2.5, 1.1, 0.1, 0.1, 0.1, 0.1, 0.1, 1.1, 2.5, 7, 26, 216, 10000],
    ("high", 9): [43, 7, 2, 0.6, 0.2, 0.2, 0.6, 2, 7, 43],
    ("high", 10): [76, 10, 3, 0.9, 0.3, 0.2, 0.3, 0.9, 3, 10, 76],
    ("high", 13): [260, 37, 11, 4, 1, 0.2, 0.2, 0.2, 0.2, 1, 4, 11, 37, 260],
    ("high", 14): [420, 56, 18, 5, 1.9, 0.3, 0.2, 0.2, 0.2, 0.3, 1.9, 5, 18, 56, 420],
    ("high", 15): [620, 83, 27, 8, 3, 0.5, 0.2, 0.2, 0.2, 0.2, 0.5, 3, 8, 27, 83, 620],
    ("high", 16): [1000, 130, 26, 9, 4, 2, 0.2, 0.2, 0.2, 0.2, 0.2, 2, 4, 9, 26, 130, 1000],
    ("low", 8): [5.6, 2.1, 1.1, 1, 0.5, 1, 1.1, 2.1, 5.6],
    ("low", 10): [8.9, 3, 1.4, 1.1, 1, 0.5, 1, 1.1, 1.4, 3, 8.9],
    ("low", 16): [16, 9, 2, 1.4, 1.4, 1.2, 1.1, 1, 0.5, 1, 1.1, 1.2, 1.4, 1.4, 2, 9, 16],
    ("medium", 9): [18, 4, 1.7, 0.9, 0.5, 0.5, 0.9, 1.7, 4, 18],
    ("medium", 12): [33, 11, 4, 2, 1.1, 0.6, 0.3, 0.6, 1.1, 2, 4, 11, 33],
    ("medium", 13): [43, 13, 6, 3, 1.3, 0.7, 0.4, 0.4, 0.7, 1.3, 3, 6, 13, 43],
    ("medium", 14): [58, 15, 7, 4, 1.9, 1, 0.5, 0.2, 0.5, 1, 1.9, 4, 7, 15, 58],
    ("medium", 15): [88, 18, 11, 5, 3, 1.3, 0.5, 0.3, 0.3, 0.5, 1.3, 3, 5, 11, 18, 88],
    ("medium", 16): [110, 41, 10, 5, 3, 1.5, 1, 0.5, 0.3, 0.5, 1, 1.5, 3, 5, 10, 41, 110],
}

KENO = {
    "classic": {
        1: [0, 3.96], 2: [0, 1.90, 4.50], 3: [0, 1.00, 3.10, 10.40],
        4: [0, 0.80, 1.80, 5.00, 22.50],
        5: [0, 0.25, 1.40, 4.10, 16.50, 36.00],
        6: [0, 0, 1.00, 3.68, 7.00, 16.50, 40.00],
        7: [0, 0, 0.47, 3.00, 4.50, 14.00, 31.00, 60.00],
        8: [0, 0, 0, 2.20, 4.00, 13.00, 22.00, 55.00, 70.00],
        9: [0, 0, 0, 1.55, 3.00, 8.00, 15.00, 44.00, 60.00, 85.00],
        10: [0, 0, 0, 1.40, 2.25, 4.50, 8.00, 17.00, 50.00, 80.00, 100.00],
    },
    "low": {
        1: [0.70, 1.85], 2: [0, 2.00, 3.80], 3: [0, 1.10, 1.38, 26.00],
        4: [0, 0, 2.20, 7.90, 90.00], 5: [0, 0, 1.50, 4.20, 13.00, 300.00],
        6: [0, 0, 1.10, 2.00, 6.20, 100.00, 700.00],
        7: [0, 0, 1.10, 1.60, 3.50, 15.00, 225.00, 700.00],
        8: [0, 0, 1.10, 1.50, 2.00, 5.50, 39.00, 100.00, 800.00],
        9: [0, 0, 1.10, 1.30, 1.70, 2.50, 7.50, 50.00, 250.00, 1000.00],
        10: [0, 0, 1.10, 1.20, 1.30, 1.80, 3.50, 13.00, 50.00, 250.00, 1000.00],
    },
    "medium": {
        1: [0.40, 2.75], 2: [0, 1.80, 5.10], 3: [0, 0, 2.80, 50.00],
        4: [0, 0, 1.70, 10.00, 100.00],
        5: [0, 0, 1.40, 4.00, 14.00, 390.00],
        6: [0, 0, 0, 3.00, 9.00, 180.00, 710.00],
        7: [0, 0, 0, 2.00, 7.00, 30.00, 400.00, 800.00],
        8: [0, 0, 0, 2.00, 4.00, 11.00, 67.00, 400.00, 900.00],
        9: [0, 0, 0, 2.00, 2.50, 5.00, 15.00, 100.00, 500.00, 1000.00],
        10: [0, 0, 0, 1.60, 2.00, 4.00, 7.00, 26.00, 100.00, 500.00, 1000.00],
    },
    "high": {
        1: [0, 3.96], 2: [0, 0, 17.10], 3: [0, 0, 0, 81.50],
        4: [0, 0, 0, 10.00, 259.00], 5: [0, 0, 0, 4.50, 48.00, 450.00],
        6: [0, 0, 0, 0, 11.00, 350.00, 710.00],
        7: [0, 0, 0, 0, 7.00, 90.00, 400.00, 800.00],
        8: [0, 0, 0, 0, 5.00, 20.00, 270.00, 600.00, 900.00],
        9: [0, 0, 0, 0, 4.00, 11.00, 56.00, 500.00, 800.00, 1000.00],
        10: [0, 0, 0, 0, 3.50, 8.00, 13.00, 63.00, 500.00, 800.00, 1000.00],
    },
}

_DT_SPEC = {"easy": (4, 3), "medium": (3, 2), "hard": (2, 1),
            "expert": (3, 1), "master": (4, 1)}
_DT_MULT = {
    "easy": [1.31, 1.74, 2.32, 3.10, 4.13, 5.51, 7.34, 9.79, 13.05],
    "medium": [1.47, 2.21, 3.31, 4.96, 7.44, 11.16, 16.74, 25.11, 37.66],
    "hard": [0.98 * 2 ** k for k in range(1, 10)],
    "expert": [0.98 * 3 ** k for k in range(1, 10)],
    "master": [0.98 * 4 ** k for k in range(1, 10)],
}
_CHICKEN_M = {"easy": 1, "medium": 3, "hard": 5, "expert": 10}
_RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
_SNAKES = {
    "easy": ({2: 2.0, 3: 1.3, 4: 1.2, 5: 1.1, 6: 1.01, 7: 0.0, 8: 1.01,
              9: 1.1, 10: 1.2, 11: 1.3, 12: 2.0},
             {2: 2.0, 3: 1.3, 4: 1.2, 5: 1.1, 6: 1.08, 7: 0.0, 8: 1.08,
              9: 1.1, 10: 1.2, 11: 1.3, 12: 2.0}),
    "medium": ({2: 4.0, 3: 2.5, 4: 1.4, 5: 1.11, 6: 0.0, 7: 0.0, 8: 0.0,
                9: 1.11, 10: 1.4, 11: 2.5, 12: 4.0},
               {2: 4.0, 3: 2.5, 4: 1.4, 5: 1.2, 6: 0.0, 7: 0.0, 8: 0.0,
                9: 1.2, 10: 1.4, 11: 2.5, 12: 4.0}),
    "hard": ({2: 7.5, 3: 3.0, 4: 1.38, 5: 0.0, 6: 0.0, 7: 0.0, 8: 0.0,
              9: 0.0, 10: 1.38, 11: 3.0, 12: 7.5},
             {2: 7.5, 3: 3.0, 4: 1.5, 5: 0.0, 6: 0.0, 7: 0.0, 8: 0.0,
              9: 0.0, 10: 1.5, 11: 3.0, 12: 7.5}),
    "expert": ({2: 10.0, 3: 3.82, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0, 8: 0.0,
                9: 0.0, 10: 0.0, 11: 3.82, 12: 10.0},
               {2: 10.0, 3: 4.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.0, 8: 0.0,
                9: 0.0, 10: 0.0, 11: 4.0, 12: 10.0}),
}


# ------------------------------------------------------------------- plans
def make_plan(bet):
    """Precompute a replay plan for a bet, or raise NotCovered.

    Plan = (kind, amount, params). Plans carry no seed material and can
    be replayed under any server seed.
    """
    game, state, amount = bet["game"], bet["state"], bet["amount"]
    if game not in COVERED_GAMES + OUTCOME_COVERED_GAMES:
        raise NotCovered(f"no validated mapping for game {game!r}")
    if not state:
        raise NotCovered(f"missing state for {game} bet")
    if bet["client_seed"] is None or bet["nonce"] is None:
        raise NotCovered("missing clientSeed/nonce")
    try:
        if game == "dice":
            target, cond = state["target"], state["condition"]
            p_win = (100 - target) / 100 if cond == "above" else target / 100
            if p_win <= 0:
                raise NotCovered("dice target gives p_win <= 0")
            return ("dice", amount, (target, cond, 0.99 / p_win))
        if game == "limbo":
            targets = tuple(state.get("multiplierTargets")
                            or [state["multiplierTarget"]])
            era32 = _bet_date(bet) >= LIMBO_32BIT_FROM
            return ("limbo", amount, (targets, era32))
        if game == "mines":
            picks = tuple(r["field"] for r in state["rounds"])
            if not picks:
                raise NotCovered("mines bet with no recorded picks")
            return ("mines", amount, (state["minesCount"], picks))
        if game == "Moles":
            picks = tuple(r["pick"] for r in state["rounds"] if "pick" in r)
            if not picks:
                raise NotCovered("Moles bet with no recorded picks")
            return ("moles", amount, (state["molesCount"], picks))
        if game == "plinko":
            key = (state["risk"], state["rows"])
            if key not in PLINKO:
                raise NotCovered(f"no plinko paytable for {key}")
            return ("plinko", amount, (state["rows"], PLINKO[key]))
        if game == "keno":
            selected = tuple(state["selectedNumbers"])
            table = KENO[state["risk"]][len(selected)]
            return ("keno", amount, (frozenset(selected), table))
        if game == "Dragon Tower":
            diff = state["difficulty"]
            if diff not in _DT_SPEC:
                raise NotCovered(f"Dragon Tower difficulty {diff!r}")
            return ("tower", amount,
                    (diff, tuple(state["tilesSelected"])))
        if game == "Chicken":
            m = _CHICKEN_M[state["difficulty"]]
            steps = state["round"] if bet["payout"] > 0 else state["round"] + 1
            return ("chicken", amount, (m, steps))
        if game == "Pump":
            if state["difficulty"] != "hard":
                raise NotCovered("Pump difficulty not validated "
                                 "(only 'hard', pool 25, m=5)")
            steps = state["round"] if bet["payout"] > 0 else state["round"] + 1
            return ("pump", amount, (steps,))
        if game == "Flip":
            return ("flip", amount, (tuple(state["playedRounds"]),))
        if game == "Rock Paper Scissors":
            return ("rps", amount, (tuple(state["playerRounds"]),))
        if game == "roulette":
            slip = []
            for cat in ("numbers", "colors", "parities", "ranges", "rows"):
                for entry in state.get(cat) or []:
                    slip.append((entry["value"], float(entry["amount"])))
            if not slip:
                raise NotCovered("roulette bet with empty slip")
            return ("roulette", amount, (tuple(slip),))
        if game == "Snakes":
            if state["difficulty"] not in _SNAKES:
                raise NotCovered(f"Snakes difficulty {state['difficulty']!r}")
            return ("snakes", amount,
                    (state["difficulty"], len(state["rounds"])))
        if game == "blackjack":
            hands = []
            for hand in state["player"]:
                actions = hand.get("actions") or []
                hands.append((len(hand["cards"]), "double" in actions))
            insurance = bool(state.get("insurance"))
            stake_units = sum(2 if dbl else 1 for _, dbl in hands)
            base = amount / (stake_units + (0.5 if insurance else 0.0))
            return ("blackjack", amount,
                    (tuple(hands), insurance, base))
        if game == "Drill":
            return ("drill", amount, (state["pick"], state["target"]))
        if game in OUTCOME_COVERED_GAMES:
            offsets = tuple(tuple(r["offsets"]) for r in state["rounds"])
            if not offsets:
                raise NotCovered(f"{game} bet with no rounds")
            return ("reel_stops", amount, (offsets,))
    except (KeyError, TypeError, IndexError, ZeroDivisionError) as exc:
        raise NotCovered(f"malformed {game} state: {exc}") from exc
    raise NotCovered(f"unhandled game {game!r}")


def _bet_date(bet):
    ts = bet.get("ts")
    if ts is None:
        return datetime.date.min
    return datetime.datetime.fromtimestamp(
        ts, datetime.timezone.utc).date()


# ------------------------------------------------------------------ replay
def payout_from_plan(plan, seed_key, client_seed, nonce):
    kind, amount, params = plan
    stream = FloatStream(seed_key, client_seed, nonce)

    if kind == "dice":
        target, cond, mult = params
        b4 = stream.first4()
        roll = floor(int.from_bytes(b4, "big") / 4294967296.0
                     * 10001 / 100 * 100) / 100
        win = roll > target if cond == "above" else roll < target
        return amount * mult if win else 0.0

    if kind == "limbo":
        targets, era32 = params
        b4 = stream.first4()
        if era32:
            frac = (int.from_bytes(b4, "big") + 1) / 4294967296.0
        else:
            frac = (int.from_bytes(b4[:3], "big") + 1) / 16777216.0
        result = max(0.99 / frac, 1.0)
        share = amount / len(targets)
        return sum(share * t for t in targets if result >= t)

    if kind == "mines":
        m, picks = params
        mines = set(_pop_draw(stream, 25, m))
        if any(p in mines for p in picks):
            return 0.0
        k = len(picks)
        return amount * 0.99 * comb(25, k) / comb(25 - m, k)

    if kind == "moles":
        m, picks = params
        for pick in picks:
            if pick not in _pop_draw(stream, 7, m):
                return 0.0
        return amount * 0.98 * (7 / m) ** len(picks)

    if kind == "plinko":
        rows, table = params
        bin_ = sum(1 for _ in range(rows) if stream.next() >= 0.5)
        return amount * table[bin_]

    if kind == "keno":
        selected, table = params
        drawn = set(_pop_draw(stream, 40, 10))
        return amount * table[len(selected & drawn)]

    if kind == "tower":
        diff, selected = params
        tiles, eggs = _DT_SPEC[diff]
        for row in range(9):
            egg_positions = _pop_draw(stream, tiles, eggs)
            if row < len(selected) and selected[row] not in egg_positions:
                return 0.0
        if not selected:
            return 0.0
        return amount * _DT_MULT[diff][len(selected) - 1]

    if kind == "chicken":
        m, steps = params
        death = min(_pop_draw(stream, 20, m)) + 1
        if death <= steps:
            return 0.0
        return amount * 0.98 * comb(20, m) / comb(20 - steps, m)

    if kind == "pump":
        (steps,) = params
        pop_point = min(_pop_draw(stream, 25, 5)) + 1
        if pop_point <= steps:
            return 0.0
        return amount * 0.98 * comb(25, 5) / comb(25 - steps, 5)

    if kind == "flip":
        (played,) = params
        for guess in played:
            if ("heads" if stream.next() >= 0.5 else "tails") != guess:
                return 0.0
        return amount * 0.98 * 2 ** len(played)

    if kind == "rps":
        (played,) = params
        choices = ("rock", "paper", "scissors")
        beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
        wins = 0
        for player in played:
            house = choices[int(stream.next() * 3)]
            if house == player:
                continue
            if beats[player] != house:
                return 0.0
            wins += 1
        return amount * 0.98 * 2 ** wins

    if kind == "roulette":
        (slip,) = params
        result = int(stream.next() * 37)
        return sum(stake * _roulette_return(value, result)
                   for value, stake in slip)

    if kind == "snakes":
        diff, n_rolls = params
        first, later = _SNAKES[diff]
        mult = 1.0
        for i in range(n_rolls):
            total = int(stream.next() * 6) + 1 + int(stream.next() * 6) + 1
            factor = (first if i == 0 else later)[total]
            if factor == 0.0:
                return 0.0
            mult *= factor
        return amount * mult

    if kind == "blackjack":
        return _blackjack_payout(params, stream)

    if kind == "drill":
        pick, target = params
        mults = []
        for _ in range(3):
            u = stream.next()
            mults.append(1.0 if u < 0.02 else min(0.98 / (1 - u), 2000000))
        return amount * target if mults[pick - 1] >= target else 0.0

    if kind == "reel_stops":
        raise NotCovered("reel-stop games are outcome-verified only; "
                         "payout table not validated")

    raise NotCovered(f"unknown plan kind {kind!r}")


def _roulette_return(value, result):
    if value.startswith("number"):
        return 36.0 if int(value[6:]) == result else 0.0
    if value == "colorRed":
        return 2.0 if result in _RED else 0.0
    if value == "colorBlack":
        return 2.0 if result != 0 and result not in _RED else 0.0
    if value == "parityOdd":
        return 2.0 if result % 2 == 1 else 0.0
    if value == "parityEven":
        return 2.0 if result != 0 and result % 2 == 0 else 0.0
    if value == "range0112":
        return 3.0 if 1 <= result <= 12 else 0.0
    if value == "range1324":
        return 3.0 if 13 <= result <= 24 else 0.0
    if value == "range2536":
        return 3.0 if 25 <= result <= 36 else 0.0
    if value == "range0118":
        return 2.0 if 1 <= result <= 18 else 0.0
    if value == "range1936":
        return 2.0 if 19 <= result <= 36 else 0.0
    if value == "row1":
        return 3.0 if result != 0 and result % 3 == 0 else 0.0
    if value == "row2":
        return 3.0 if result % 3 == 2 else 0.0
    if value == "row3":
        return 3.0 if result % 3 == 1 else 0.0
    raise NotCovered(f"unknown roulette bet value {value!r}")


# --------------------------------------------------------------- blackjack
def _card_value(card):
    rank = card // 4
    return 11 if rank == 12 else min(rank + 2, 10)


def _hand_total(cards):
    total = sum(_card_value(c) for c in cards)
    aces = sum(1 for c in cards if c // 4 == 12)
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total


def _blackjack_payout(params, stream):
    """Blind replay of recorded actions onto fresh cards.

    Dealer stands on soft 17. Original 2-card 21 pays 2.5x total
    (push vs dealer blackjack); split-hand 21 is a plain 21. Double
    stakes 2x and takes exactly the recorded cards. Insurance stakes
    0.5x base, pays 1.5x base iff dealer has blackjack.
    """
    hands_spec, insurance, base = params
    draw = lambda: int(stream.next() * 52)  # noqa: E731
    split = len(hands_spec) == 2

    if split:
        first = [draw(), draw()]
        dealer = [draw(), draw()]
        hands = [[first[0], draw()], [first[1], draw()]]
        for h in (0, 1):
            while len(hands[h]) < hands_spec[h][0]:
                hands[h].append(draw())
    else:
        hands = [[draw(), draw()]]
        dealer = [draw(), draw()]
        while len(hands[0]) < hands_spec[0][0]:
            hands[0].append(draw())

    dealer_bj = _hand_total(dealer) == 21
    player_bj = (not split and len(hands[0]) == 2
                 and _hand_total(hands[0]) == 21)
    live = [h for h in hands if _hand_total(h) <= 21]
    if live and not player_bj and not dealer_bj:
        while _hand_total(dealer) < 17:
            dealer.append(draw())
    dealer_total = _hand_total(dealer)

    payout = 0.0
    if insurance and dealer_bj and dealer[0] // 4 == 12:
        payout += 1.5 * base
    for cards, (_, doubled) in zip(hands, hands_spec):
        stake = base * (2 if doubled else 1)
        total = _hand_total(cards)
        if total > 21:
            continue
        if player_bj:
            payout += stake * (1.0 if dealer_bj else 2.5)
        elif dealer_bj:
            continue
        elif dealer_total > 21 or total > dealer_total:
            payout += stake * 2.0
        elif total == dealer_total:
            payout += stake
    return payout


def check_outcome(plan, seed_key, client_seed, nonce):
    """Outcome check for reel-stop games: derived offsets vs recorded.

    Per round, stops are floor(f*30) for reels 1-4 and floor(f*41)
    for reel 5, five consecutive floats per round, sequential across
    rounds including bonus rounds.
    """
    kind, _amount, params = plan
    if kind != "reel_stops":
        raise NotCovered(f"no outcome check for plan kind {kind!r}")
    (recorded_rounds,) = params
    stream = FloatStream(seed_key, client_seed, nonce)
    for recorded in recorded_rounds:
        derived = tuple(
            int(stream.next() * (41 if reel == 4 else 30))
            for reel in range(5))
        if derived != tuple(recorded):
            return False
    return True
