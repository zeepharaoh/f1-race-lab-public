"""Recorded race crossings and conservative lap-end pass estimates."""
from collections import Counter, defaultdict
from itertools import combinations

from replay_strategy import COMPOUNDS
from replay_timing import number


def _integer(value, minimum=1):
    value = number(value)
    if value is not None and value.is_integer() and value >= minimum:
        return int(value)
    return None


def _pit_time(value, offset, start, end):
    stamp = number(value)
    if stamp is None:
        return None
    seconds = round(stamp - offset, 3)
    return seconds if start <= seconds <= end else None


def _green_lap(row, lap, duration):
    # Lap one can establish order. Its recorded duration starts at lights out.
    elapsed = number(row.get('time'))
    return (str(row.get('status')) == '1' and row.get('ff1G') is False
            and row.get('del') is False and elapsed is not None and elapsed > 0
            and all(key in row and row[key] in ('None', None, '') for key in ('pin', 'pout'))
            and (lap == 1 or (row.get('iacc') is True and abs(elapsed - duration) <= .05)))


def _passes(records, clean_starts):
    positions = Counter((r['lap'], r['position']) for r in records.values())
    comparisons = defaultdict(list)
    for (code, lap), current in records.items():
        previous = records.get((code, lap - 1))
        following = records.get((code, lap + 1))
        # A terminal checkpoint can mark a retirement rather than a pass.
        if not previous or not following or not previous['end'] < current['end'] < following['end']:
            continue
        if (code, lap) not in clean_starts or (code, lap - 1) not in clean_starts:
            continue
        if positions[lap, current['position']] != 1 or positions[lap - 1, previous['position']] != 1:
            continue
        if (previous['stint'] != current['stint'] or previous['compound'] != current['compound']
                or abs(previous['end'] - clean_starts[code, lap]) > .05):
            continue
        comparisons[lap].append((previous, current))

    passes, coverage = [], {}
    for lap in sorted(comparisons):
        order = sorted(comparisons[lap], key=lambda pair: pair[1]['position'])
        for (old_a, a), (old_b, b) in combinations(order, 2):
            # Compare the same lap on overlapping clocks. Recorded order
            # must agree with the timing line on both sides of the change.
            if max(old_a['end'], old_b['end']) >= a['end'] or a['end'] >= b['end']:
                continue
            was_behind = old_a['position'] > old_b['position']
            if old_a['end'] == old_b['end'] or was_behind != (old_a['end'] > old_b['end']):
                continue
            end = b['end']
            for driver in (a['code'], b['code']):
                coverage[driver] = min(coverage.get(driver, end), end)
            if was_behind:
                passes.append({'lap': lap, 'end': end, 'driver': a['code'], 'passed': b['code']})
    passes.sort(key=lambda row: (row['end'], row['driver'], row['passed']))
    return passes, coverage


def race_crossings(dated, t0, origin, roster):
    records, clean_starts = {}, {}
    for row, start, finish in dated:
        code = row['drv']
        lap, position = _integer(row['lap']), _integer(row.get('pos'))
        if (lap is None or position is None or position > len(roster) or row.get('ff1G') is True
                or code not in roster or _integer(row.get('dNum')) != roster[code]):
            continue
        start, end = round(start - origin, 3), round(finish - origin, 3)
        if not 0 <= start < end:
            continue
        compound = str(row.get('compound')).upper()
        records[code, lap] = {
            'code': code, 'lap': lap, 'end': end, 'position': position,
            'compound': compound if compound in COMPOUNDS else None,
            'stint': _integer(row.get('stint')), 'age': _integer(row.get('life'), 0),
            'pit_in': _pit_time(row.get('pin'), origin - t0, start, end),
            'pit_out': _pit_time(row.get('pout'), origin - t0, start, end),
        }
        if _green_lap(row, lap, end - start):
            clean_starts[code, lap] = start
    passes, coverage = _passes(records, clean_starts)
    laps = sorted(records.values(), key=lambda row: (row['end'], row['code']))
    return {'laps': laps, 'passes': passes, 'pass_coverage': bool(coverage), 'coverage_start': coverage}
