from datetime import datetime, timezone
import gzip
import json

import pytest

from archive_replay import build_archive_replay, enrich_archive_replay, load_archive_replay
from race_crossings import race_crossings


ORIGIN = datetime(2026, 3, 8, 4, tzinfo=timezone.utc).timestamp()
ROSTER = {'AAA': 1, 'BBB': 2, 'CCC': 3}


def date(seconds):
    return datetime.fromtimestamp(ORIGIN + seconds, timezone.utc).isoformat()


def laps():
    result = {}
    for code, number in ROSTER.items():
        start = 0
        for lap in range(1, 5):
            position = number if lap == 1 else 4 - number
            finish = 20 * lap + position
            result[code, lap] = {
                'drv': code, 'dNum': str(number), 'lap': lap, 'pos': position,
                'lSD': date(start), 'lST': start + 100, 'sesT': finish + 100,
                'time': finish - start, 'status': '1', 'iacc': lap > 1, 'del': False,
                'ff1G': False, 'pin': 'None', 'pout': 'None', 'compound': 'SOFT',
                'life': lap, 'stint': 1,
            }
            start = finish
    return result


def analyse(rows):
    dated = [(r, ORIGIN + r['lST'] - 100, ORIGIN + r['sesT'] - 100) for r in rows.values()]
    return race_crossings(dated, ORIGIN - 100, ORIGIN, ROSTER)


def test_pair_changes_include_driver_with_no_net_gain_and_wait_for_both_crossings():
    data = analyse(laps())
    assert data['pass_coverage']
    assert data['coverage_start'] == {'AAA': 43, 'BBB': 42, 'CCC': 42}
    assert data['passes'] == [
        {'lap': 2, 'end': 42, 'driver': 'CCC', 'passed': 'BBB'},
        {'lap': 2, 'end': 43, 'driver': 'BBB', 'passed': 'AAA'},
        {'lap': 2, 'end': 43, 'driver': 'CCC', 'passed': 'AAA'}]
    assert [row['end'] for row in data['laps']] == sorted(row['end'] for row in data['laps'])
    assert data['laps'][0] == {'code': 'AAA', 'lap': 1, 'end': 21, 'position': 1,
                               'compound': 'SOFT', 'stint': 1, 'age': 1, 'pit_in': None, 'pit_out': None}


@pytest.mark.parametrize('bad', [
    {'status': '14'}, {'status': '5'}, {'status': '16'}, {'status': '71'}, {'status': '2'},
    {'status': 'None'}, {'time': 'None'}, {'time': 100}, {'iacc': False}, {'ff1G': True},
    {'del': True}, {'pin': 141}, {'pout': 123}, {'pout': 'invalid'}, {'pos': 2},
    {'pos': 'None'}, {'stint': 2}, {'compound': 'HARD'}, {'dNum': '3'}])
def test_unreliable_laps_do_not_create_passes(bad):
    rows = laps()
    rows['AAA', 2].update(bad)
    data = analyse(rows)
    # A tie for P2 excludes both tied drivers, leaving no comparable pair.
    assert data['pass_coverage'] == (bad != {'pos': 2})
    assert all('AAA' not in (p['driver'], p['passed']) for p in data['passes'])


def test_no_gap_filling_for_retirements_or_missing_laps():
    rows = laps()
    rows.pop(('AAA', 1))
    rows.pop(('BBB', 3))
    rows.pop(('BBB', 4))
    assert not analyse(rows)['passes']


def test_disputed_order_or_tied_crossing_is_not_a_pass():
    rows = laps()
    rows['AAA', 2].update(sesT=141, time=20)
    assert analyse(rows)['passes'] == [{'lap': 2, 'end': 42, 'driver': 'CCC', 'passed': 'BBB'}]


def test_missing_lap_time_preserves_positions_and_precise_pit_clock():
    rows = laps()
    rows['BBB', 2].update(time='None', pin=141.625)
    rows['BBB', 3].update(pout=143.125, stint=2, compound='MEDIUM', life=1)
    data = analyse(rows)
    b = [v for v in data['laps'] if v['code'] == 'BBB']
    assert b[1]['position'] == 2 and b[1]['pit_in'] == 41.625
    assert b[2]['compound'] == 'MEDIUM' and b[2]['pit_out'] == 43.125
    assert data['passes'] == [{'lap': 2, 'end': 43, 'driver': 'CCC', 'passed': 'AAA'}]


def test_missing_pit_column_disables_estimate_instead_of_reporting_zero():
    rows = laps()
    for row in rows.values():
        row.pop('pin')
    data = analyse(rows)
    assert not data['pass_coverage'] and not data['coverage_start']
    assert len(data['laps']) == 12 and not data['passes']


def archive(code):
    rows = list(laps().values())
    return {
        'year': 2026, 'scheduled': {'round': 1, 'race': 'Test', 'session_utc': date(0), 'code': code},
        'revision': '2026.1.1', 'source_url': 'https://example.invalid/', 'published_utc': date(99),
        'retrieved_utc': date(100), 'archive_event': 'Test', 'archive_session': code,
        'drivers': [{'driver': driver, 'dn': str(num), 'team': 'Test'} for driver, num in ROSTER.items()],
        'lap_columns': {key: [row[key] for row in rows] for key in rows[0]}}


def replay(info):
    def fetch(bundle, path):
        if not path.endswith('_tel.json'):
            return {}, date(101)
        code, lap = path.split('_')[0].split('/')
        return {'tel': {'dataKey': f"2026-Test-{bundle['archive_session']}-{code}-{lap}",
                        'time': [0, 1, 2], 'x': [10, 11, 12], 'y': [4, 5, 6]}}, date(101)
    return build_archive_replay(info, 2026, 1, info['scheduled']['code'], fetch_file=fetch)


@pytest.mark.parametrize('code', ['R', 'S'])
def test_new_and_legacy_replays_share_crossings_without_new_downloads(tmp_path, monkeypatch, code):
    info = archive(code)
    payload = replay(info)
    expected = payload.pop('race_analysis')
    assert expected == analyse(laps())
    path = tmp_path / f'2026_1_{code}_v1.json.gz'
    path.write_bytes(gzip.compress(json.dumps(payload).encode()))
    monkeypatch.setattr('archive_replay.CACHE', tmp_path)
    monkeypatch.setattr('archive_source.load_archive_session', lambda *args, **kwargs: info)
    monkeypatch.setattr('archive_replay.build_archive_replay', lambda *args: pytest.fail('must reuse telemetry'))
    result = load_archive_replay(2026, 1, code)
    assert result['race_analysis'] == expected
    assert json.loads(gzip.decompress(path.read_bytes()))['race_analysis'] == expected
    assert result['metadata']['retrieved_utc'] == payload['metadata']['retrieved_utc']
    assert result['cars'] == payload['cars']


def test_qualifying_is_not_a_race():
    assert 'race_analysis' not in replay(archive('Q'))


@pytest.mark.parametrize('mismatch', ['revision', 'year', 'clock', 'driver', 'round', 'session'])
def test_never_enrich_from_a_different_recording(mismatch):
    info = archive('R')
    payload = replay(info)
    if mismatch == 'revision':
        info['revision'] = '2026.2.1'
    elif mismatch == 'year':
        info['year'] = 2025
    elif mismatch == 'clock':
        payload['metadata']['start_utc'] = date(3)
    elif mismatch == 'driver':
        payload['drivers'][0]['number'] = 5
    elif mismatch == 'round':
        info['scheduled']['round'] = 2
    else:
        info['scheduled']['code'] = 'S'
    with pytest.raises(ValueError):
        enrich_archive_replay(payload, info)
