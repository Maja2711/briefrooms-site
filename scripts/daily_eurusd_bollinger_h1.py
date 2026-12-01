"""EUR/USD Daily-only H1 Bollinger admission; Belief remains direction owner.

Build closed H1 candles only from pairs of completed 30-minute candles.
A marginal crossing of a flat middle band is NOT confirmation of a trend.
This module only vetoes new EUR/USD Daily entries; it never manufactures or
reverses a Belief decision and never has execution or exit authority.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import isfinite, sqrt

import eurusd_h1_bollinger_snapback as snapback

PERIOD = 30
MULTIPLIER = 2.5
MAX_AGE_MINUTES = 90
PIP = 0.0001
# Predeclared admission thresholds; sensitivity should be evaluated on actual
# forward records and never retrofitted to one losing transaction.
MIDDLE_NOISE_PIPS = 1.5
FLAT_MIDDLE_SLOPE_PIPS = 1.2
FLAT_THREE_HOUR_SLOPE_PIPS = 4.5
NEAR_MIDDLE_WIDTH_FRACTION = 0.12
OSCILLATION_LOOKBACK_HOURS = 7
MIN_MIDDLE_CROSSINGS = 2



def _range_edge_reversal(bars, direction, now, lower, upper):
    """Closed 1m bounce at the *frozen* completed-H1 outer band."""
    deny = {"allowed": False, "reason": "unverified_outer_band_bounce"}
    if not bars:
        return deny
    completed = []
    for bar in bars:
        if bar.timestamp.astimezone(timezone.utc) + timedelta(minutes=1) > now:
            continue
        if None in (bar.open, bar.high, bar.low, bar.close):
            continue
        prices = [float(x) for x in (bar.open,bar.high,bar.low,bar.close)]
        if not all(isfinite(x) and x > 0 for x in prices):
            continue
        if prices[2] > min(prices[0],prices[3]) or prices[1] < max(prices[0],prices[3]):
            continue
        completed.append(bar)
    completed.sort(key=lambda b:b.timestamp)
    if len(completed) < 6:
        return deny
    sample=completed[-6:]
    if any((b.timestamp-a.timestamp).total_seconds()!=60 for a,b in zip(sample,sample[1:])):
        return deny
    last,previous=sample[-1],sample[-2]
    age=(now-last.timestamp-timedelta(minutes=1)).total_seconds()
    if age < 0 or age > 180 or upper<=lower:
        return deny
    width=upper-lower
    if direction=="LONG":
        touch=any(float(b.low)<=lower+.05*width for b in sample)
        zone=lower-PIP<=float(last.close)<=lower+.12*width
        reversal=(float(last.close)-float(previous.close))/PIP
    else:
        touch=any(float(b.high)>=upper-.05*width for b in sample)
        zone=upper-.12*width<=float(last.close)<=upper+PIP
        reversal=(float(previous.close)-float(last.close))/PIP
    allowed=bool(touch and zone and reversal>=.5)
    return {
        "allowed":allowed, "reason":"verified_range_edge_bounce" if allowed else "waiting_for_edge_bounce",
        "direction":direction, "lower":lower, "upper":upper,
        "last_completed_1m":last.timestamp.isoformat(),
        "proof_price":float(last.close), "touch":touch, "near_outer_band":zone,
        "reversal_pips":round(reversal,3),
        "direction_mutation_allowed":False, "opens_trade":False,
    }


def evaluate(bars, direction, observed_at, *, minute_bars=None):
    if direction not in ("LONG", "SHORT"):
        return {"available": False, "allowed": False, "reason": "belief_not_directional",
                "weight": "PRIMARY_TECHNICAL"}
    observed_at = observed_at.astimezone(timezone.utc)
    buckets = {}
    for bar in bars:
        t = bar.timestamp.astimezone(timezone.utc)
        # The adapter timestamps bars at OPEN, not at candle close.
        if t + timedelta(minutes=30) > observed_at:
            continue
        hour = t.replace(minute=0, second=0, microsecond=0)
        if t.minute not in (0, 30) or t.second or t.microsecond:
            continue
        buckets.setdefault(hour, {})[t.minute] = bar
    candles = []
    for hour, halves in sorted(buckets.items()):
        if set(halves) != {0, 30} or hour + timedelta(hours=1) > observed_at:
            continue
        first, last = halves[0], halves[30]
        candles.append((hour + timedelta(hours=1), float(first.open),
                        float(max(first.high, last.high)),
                        float(min(first.low, last.low)), float(last.close)))
    if len(candles) < PERIOD + 3:
        return {"available": False, "allowed": False,
                "reason": "insufficient_closed_h1_bars", "closed_h1": len(candles)}
    age_minutes = (observed_at - candles[-1][0]).total_seconds() / 60
    if age_minutes < 0 or age_minutes > MAX_AGE_MINUTES:
        return {"available": False, "allowed": False,
                "reason": "stale_h1_bollinger",
                "closed_h1": len(candles),
                "last_closed_h1": candles[-1][0].isoformat(),
                "age_minutes": round(age_minutes, 2)}
    # Same as-of completed H1 OHLC already used for Daily admission.
    # A strong outer-band pierce followed by a closed-hour return is separate
    # from one-candle "exhaustion"; neither is a new Belief direction.
    snap = snapback.assess_closed_h1(candles, observed_at,
                                    source="DAILY_EURUSD_VERIFIED_30M_PAIRS")
    closes = [row[4] for row in candles]

    def band(index):
        values = closes[index - PERIOD + 1:index + 1]
        mean = sum(values) / PERIOD
        sd = sqrt(sum((v - mean) ** 2 for v in values) / PERIOD)
        return mean, mean + MULTIPLIER * sd, mean - MULTIPLIER * sd

    mid, upper, lower = band(len(closes) - 1)
    prev_mid, _, _ = band(len(closes) - 2)
    prev2_mid, _, _ = band(len(closes) - 3)
    prev3_mid, prev3_upper, prev3_lower = band(len(closes) - 4)
    price, previous = closes[-1], closes[-2]
    # Separate *raw completed close* momentum from Bollinger-midline slope.
    # These returns are used by the multifactor review, not as another
    # Bollinger vote; they can contradict a band-aligned trend.
    sign = 1 if direction == "LONG" else -1
    raw_h1_price_action = {
        "directional_1h_pips": round(sign * (closes[-1] - closes[-2]) / PIP, 3),
        "directional_3h_pips": round(sign * (closes[-1] - closes[-4]) / PIP, 3),
        "aligned_intervals_3h": sum(
            sign * (closes[i] - closes[i-1]) > 0
            for i in range(len(closes) - 3, len(closes))
        ),
        "window": "LAST_3_COMPLETED_H1_CLOSE_INTERVALS",
        "source": "COMPLETED_H1_RAW_CLOSES",
        "direction": direction,
    }
    width = upper - lower
    if width <= 1e-10 or not all(isfinite(x) for x in
                                (mid, upper, lower, price, previous, prev_mid, prev3_mid)):
        return {"available": False, "allowed": False,
                "reason": "invalid_bollinger_geometry"}
    percent_b = (price - lower) / width
    slope = mid - prev_mid
    slope_prior = prev_mid - prev2_mid

    # Only CLOSED hourly evidence participates. Count sign changes relative to
    # that hour's own historical middle band, not the latest middle in hindsight.
    start = max(PERIOD - 1, len(closes) - OSCILLATION_LOOKBACK_HOURS)
    side = []
    for index in range(start, len(closes)):
        historical_mid, _, _ = band(index)
        distance = closes[index] - historical_mid
        side.append(1 if distance > 1e-10 else -1 if distance < -1e-10 else 0)
    crossings = sum(a != b for a, b in zip(side, side[1:]) if a and b)
    middle_gap_pips = (price - mid) / PIP
    width_pips = width / PIP
    slope_pips = slope / PIP
    slope_3h_pips = (mid - prev3_mid) / PIP
    near_middle = abs(middle_gap_pips) <= max(
        MIDDLE_NOISE_PIPS, width_pips * NEAR_MIDDLE_WIDTH_FRACTION)
    flat_middle = (abs(slope_pips) <= FLAT_MIDDLE_SLOPE_PIPS
                   and abs(slope_3h_pips) <= FLAT_THREE_HOUR_SLOPE_PIPS)
    oscillating = crossings >= MIN_MIDDLE_CROSSINGS
    range_structure = bool(flat_middle and 12 <= width_pips <= 70
                           and (width-(prev3_upper-prev3_lower))/PIP <= 6.0
                           and (oscillating or abs(slope_3h_pips) <= 2.0))
    range_edge = (_range_edge_reversal(minute_bars, direction, observed_at, lower, upper)
                  if range_structure else {"allowed":False, "reason":"h1_not_flat_range"})
    range_regime = range_structure or bool(
        (near_middle and flat_middle)
        or (oscillating and abs(middle_gap_pips) <= 0.20 * width_pips
            and abs(slope_3h_pips) <= max(FLAT_THREE_HOUR_SLOPE_PIPS,
                                         0.12 * width_pips))
    )
    # A crossing smaller than 1.5 pip is microstructure noise even before a
    # regime is confidently classified. This prevents today's ~0.135-pip case.
    marginal_crossing = (abs(middle_gap_pips) <= MIDDLE_NOISE_PIPS
                         and abs(slope_pips) <= 2.0)

    trend_long = price > mid and previous > prev_mid and slope > 0 and slope_prior > 0
    trend_short = price < mid and previous < prev_mid and slope < 0 and slope_prior < 0
    upper_rejection = previous >= upper and price < previous
    lower_rejection = previous <= lower and price > previous
    aligned = trend_long if direction == "LONG" else trend_short
    exhaustion = upper_rejection if direction == "LONG" else lower_rejection
    dynamics = snap.get("bollinger_dynamics") or {}
    dynamics_conflicts = snapback.dynamics_entry_conflict(dynamics, direction)
    snapback_conflicts = snapback.blocks_direction(snap, direction)
    allowed = bool(((aligned and not exhaustion and not range_regime and not marginal_crossing)
                    or (range_structure and range_edge["allowed"]))
                   and not snapback_conflicts and not dynamics_conflicts)
    strong_trend_confirmed = bool(
        allowed and not range_structure and abs(middle_gap_pips) >= 5.0
        and abs(slope_pips) >= 1.0 and abs(slope_3h_pips) >= 2.0
    )
    reason = ("bollinger_dynamics_exhaustion_no_chase" if dynamics_conflicts
              else "outer_band_fast_reentry_against_entry" if snapback_conflicts
              else "h1_range_outer_band_bounce" if range_structure and range_edge["allowed"]
              else "h1_range_middle_whipsaw" if range_structure
              else "h1_range_middle_whipsaw" if range_regime
              else "h1_middle_break_unconfirmed" if marginal_crossing
              else "outer_band_exhaustion" if exhaustion
              else "aligned_h1_trend" if aligned
              else "h1_trend_not_confirmed")

    # Recent pullback excursion is measured against each hour's own
    # already-known prior band, never a later band retrofitted to a wick.
    prior_excursion=None
    for index in range(len(candles)-3,len(candles)):
        if index<PERIOD or candles[index][0]-candles[index-1][0]!=timedelta(hours=1):
            continue
        _,old_upper,old_lower=band(index-1)
        old_width=old_upper-old_lower
        if not isfinite(old_width) or old_width<=0: continue
        extreme=candles[index][2] if direction=="SHORT" else candles[index][3]
        reached=(extreme>=old_upper-.20*old_width if direction=="SHORT" else
                 extreme<=old_lower+.20*old_width)
        if reached:
            prior_excursion={"completed_at":candles[index][0].isoformat(),
                "band_asof":candles[index-1][0].isoformat(),"extreme":extreme,
                "lower":old_lower,"upper":old_upper,"direction":direction}
    return {
        "available": True, "allowed": allowed, "reason": reason,
        "recent_completed_pullback_excursion":prior_excursion,
        "outer_band_snapback": snap,
        "bollinger_dynamics": dynamics,
        "role": "PRIMARY_TECHNICAL_ADMISSION",
        "direction_mutation_allowed": False, "weight": "HIGH_VETO_NEW_ENTRY",
        "period": PERIOD, "deviations": MULTIPLIER,
        "last_closed_h1": candles[-1][0].isoformat(), "closed_h1": len(candles),
        "age_minutes": round(age_minutes, 2), "close": price,
        "middle": mid, "upper": upper, "lower": lower, "percent_b": percent_b,
        "middle_slope": slope, "aligned": aligned, "exhaustion": exhaustion,
        "regime": "RANGE" if range_regime else "TREND" if allowed else "TRANSITION",
        "range_regime": range_regime, "range_structure": range_structure,
        "range_edge_entry": range_edge, "near_middle": near_middle,
        "flat_middle": flat_middle, "marginal_crossing": marginal_crossing,
        "middle_crossings_6h": crossings,
        "middle_gap_pips": round(middle_gap_pips, 3),
        "middle_slope_pips_per_h": round(slope_pips, 3),
        "middle_slope_3h_pips": round(slope_3h_pips, 3),
        "width_pips": round(width_pips, 2),
        "strong_trend_confirmed": strong_trend_confirmed,
        "raw_h1_price_action": raw_h1_price_action,
    }


def trend_pullback_proof(h1, mtf, final, direction, observed_at, minute_bars, *, research_only=False):
    """Owner lesson 2026-12-01: native trend, favorable countertrend entry price.
    Pure timing evidence; neither a direction nor an executable fill.
    """
    base = {"policy":"DAILY_TREND_PULLBACK_V1","available":False,"allowed":False,
            "direction":direction,"direction_authority":False,"execution_authority":False,
            "mode":"RESEARCH_ONLY" if research_only else "PAPER_TIMING",
            "signal_confirmed":False}
    try:
        if observed_at.tzinfo is None or direction not in ("LONG","SHORT"):
            return {**base,"reason":"invalid_direction_or_clock"}
        now=observed_at.astimezone(timezone.utc)
        boundary=now.replace(minute=0,second=0,microsecond=0)
        expected="DOWN" if direction=="SHORT" else "UP"
        if (h1.get("available") is not True or mtf.get("available") is not True
                or (not research_only and mtf.get("strategy") not in {"WAIT_TRANSITION","TREND_CONTINUATION","STRONG_TREND","RANGE_EDGE","WAIT_RANGE_EDGE"})
                or (mtf.get("d1") or {}).get("trend")!=expected
                or (mtf.get("d1") or {}).get("strong") is not True
                or (mtf.get("w1") or {}).get("available") is not True
                or (mtf.get("w1") or {}).get("trend")!=expected):
            return {**base,"reason":"higher_timeframe_not_aligned"}
        d1_at=datetime.fromisoformat(str((mtf.get("d1") or {})["last_completed_d1"]).replace("Z","+00:00"))
        w1_at=datetime.fromisoformat(str((mtf.get("w1") or {})["last_closed_w1"]).replace("Z","+00:00"))
        if (d1_at.tzinfo is None or w1_at.tzinfo is None
                or not timedelta(0)<=now-(d1_at+timedelta(days=1))<=timedelta(days=3)
                or not timedelta(0)<=now-w1_at<=timedelta(days=8)):
            return {**base,"reason":"stale_higher_timeframe"}
        if not research_only:
            score,confidence,coverage=(float(final.get(k,0)) for k in ("score","confidence","coverage_weight"))
            signed=(50-score) if direction=="SHORT" else (score-50)
            if (final.get("direction")!=direction or final.get("decision_source")!="NATIVE_BELIEF_FIRST"
                    or not all(isfinite(x) for x in (score,confidence,coverage))
                    or not 0<=score<=100 or not .25<=confidence<=1 or not .55<=coverage<=1
                    or signed<3 or (signed<6 and (final.get("aggressive_participation") or {}).get(direction.lower()+"_ready") is not True)):
                return {**base,"reason":"native_view_not_qualified"}
        if datetime.fromisoformat(str(h1["last_closed_h1"]).replace("Z","+00:00"))!=boundary:
            return {**base,"reason":"missing_current_hour_reference"}
        lower,upper,mid=(float(h1[k]) for k in ("lower","upper","middle"))
        if not all(isfinite(x) and x>0 for x in (lower,upper,mid)) or not lower<mid<upper:
            return {**base,"reason":"invalid_band"}
        rows={}
        for b in minute_bars or []:
            t=b.timestamp
            if t.tzinfo is None: continue
            t=t.astimezone(timezone.utc)
            if t<boundary or t+timedelta(minutes=1)>now or t.second or t.microsecond: continue
            o,hi,lo,c=(float(getattr(b,k)) for k in ("open","high","low","close"))
            if not all(isfinite(x) and x>0 for x in (o,hi,lo,c)) or not lo<=min(o,c)<=max(o,c)<=hi:
                continue
            if t in rows: return {**base,"reason":"duplicate_minute"}
            rows[t]=(o,hi,lo,c)
        keys=sorted(rows)[-6:]
        if len(keys)<6 or any((b-a).total_seconds()!=60 for a,b in zip(keys,keys[1:])):
            return {**base,"reason":"missing_contiguous_minutes"}
        end=keys[-1]+timedelta(minutes=1)
        if now-end>timedelta(seconds=120):
            return {**base,"reason":"stale_minute"}
        width=upper-lower
        last=rows[keys[-1]][3]
        prev=rows[keys[-2]][3]
        if direction=="SHORT":
            extreme=max(rows[t][1] for t in keys)
            touch=extreme>=upper-.20*width
            zone_lo,zone_hi=upper-.25*width,upper+PIP
            turn=(prev-last)/PIP
        else:
            extreme=min(rows[t][2] for t in keys)
            touch=extreme<=lower+.20*width
            zone_lo,zone_hi=lower-PIP,lower+.25*width
            turn=(last-prev)/PIP
        allowed=bool(touch and zone_lo<=last<=zone_hi and turn>=.5)
        setup="OUTER_ZONE_REJECTION" if allowed else None
        # A missed best price is not a reason to miss the whole session:
        # second route uses a verified recent H1 excursion plus a fresh
        # return across MA30 in the trend direction. Never chase lower/upper.
        excursion=h1.get("recent_completed_pullback_excursion") or {}
        if not allowed and excursion.get("direction")==direction:
            try:
                excursion_at=datetime.fromisoformat(str(excursion["completed_at"]).replace("Z","+00:00"))
                known_at=datetime.fromisoformat(str(excursion["band_asof"]).replace("Z","+00:00"))
                recent=timedelta(0)<=boundary-excursion_at<=timedelta(hours=2) and excursion_at-known_at==timedelta(hours=1)
            except (KeyError,ValueError,TypeError):
                recent=False
            if direction=="SHORT":
                return_zone=(mid-.15*width,mid-.5*PIP)
                crossed=any(rows[a][3]>=mid>rows[b][3] for a,b in zip(keys,keys[1:]))
            else:
                return_zone=(mid+.5*PIP,mid+.15*width)
                crossed=any(rows[a][3]<=mid<rows[b][3] for a,b in zip(keys,keys[1:]))
            if recent and crossed and return_zone[0]<=last<=return_zone[1] and turn>=.5:
                allowed=True
                setup="MA30_CONTINUATION_AFTER_PULLBACK"
                zone_lo,zone_hi=return_zone
        return {**base,"available":True,"allowed":allowed and not research_only,
                "signal_confirmed":allowed,"setup":setup,
                "recent_completed_pullback_excursion":excursion or None,
                "reason":"verified_trend_pullback_rejection" if allowed else "waiting_for_pullback_rejection",
                "band_asof":boundary.isoformat(),"mark_completed_at":end.isoformat(),
                "proof_price":last,"extreme":extreme,"lower":lower,"upper":upper,"middle":mid,
                "zone_low":zone_lo,"zone_high":zone_hi,"turn_pips":round(turn,3),
                "near_outer_band":touch}
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):
        return {**base,"reason":"invalid_pullback_evidence"}
