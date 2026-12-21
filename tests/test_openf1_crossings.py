from datetime import datetime, timezone
import json

import pytest

from web_replay import build_browser_replay


START = datetime(2026, 3, 8, 4, tzinfo=timezone.utc).timestamp()


def date(seconds):
    return datetime.fromtimestamp(START + seconds, timezone.utc).isoformat()


def replay(laps, *, positions=(), stints=(), code='R', key=345):
    session = {'date_start': date(0), 'date_end': date(60), 'code': code, 'session_key': key}
    drivers = [{'driver_number': 1, 'name_acronym': 'AAA'}, {'driver_number': 2, 'name_acronym': 'BBB'}]
    samples = [{'date': date(t), 'x': t, 'y': t} for t in range(61)]
    return build_browser_replay(session, drivers, laps, {1: samples, 2: samples},
                                positions=positions, stints=stints, sample_seconds=5)


@pytest.mark.parametrize('code', ['R', 'S'])
def test_positions_at_actual_crossing_between_replay_frames_and_stint_boundaries(code):
    laps = [{'driver_number': 1, 'lap_number': 1, 'date_start': date(0), 'lap_duration': 20.25},
            {'driver_number': 1, 'lap_number': 2, 'date_start': date(20.25), 'lap_duration': 20},
            {'driver_number': 2, 'lap_number': 1, 'date_start': date(0), 'date_end': date(21)},
            {'driver_number': 2, 'lap_number': 2, 'date_start': date(21), 'date_end': date(39)}]
    positions = [{'driver_number': 1, 'date': date(20.24), 'position': 1},
                 {'driver_number': 1, 'date': date(20.251), 'position': 2},
                 {'driver_number': 2, 'date': date(20.25), 'position': 2},
                 {'driver_number': 2, 'date': date(39), 'position': 1}]
    stints = [{'driver_number': 1, 'stint_number': 1, 'lap_start': 1, 'lap_end': 1,
               'compound': 'SOFT', 'tyre_age_at_start': 3},
              {'driver_number': 1, 'stint_number': 2, 'lap_start': 2, 'lap_end': 3,
               'compound': 'HARD', 'tyre_age_at_start': 0}]
    data = replay(laps, positions=positions, stints=stints, code=code)
    analysis = data['race_analysis']
    assert 20.25 not in data['times']
    assert [(r['end'], r['code'], r['position']) for r in analysis['laps']] == [
        (20.25, 'AAA', 1), (21, 'BBB', 2), (39, 'BBB', 1), (40.25, 'AAA', 2)]
    assert [(r['compound'], r['stint'], r['age']) for r in analysis['laps'] if r['code'] == 'AAA'] == [
        ('SOFT', 1, 4), ('HARD', 2, 1)]
    assert all(r['pit_in'] is None and r['pit_out'] is None for r in analysis['laps'])
    assert not analysis['pass_coverage'] and not analysis['passes']
    json.dumps(data, allow_nan=False)


@pytest.mark.parametrize('positions', [
    [], [{'driver_number': 1, 'date': date(21), 'position': 1}],
    [{'driver_number': 1, 'date': date(10), 'position': 1, 'session_key': 678}],
    [{'driver_number': 1, 'date': date(10), 'position': 1}, {'driver_number': 1, 'date': date(10), 'position': 2}],
    [{'driver_number': 1, 'date': date(10), 'position': 0}],
    [{'driver_number': 1, 'date': date(10), 'position': 1.5}]])
def test_tyres_remain_available_without_a_reliable_position(positions):
    laps = [{'driver_number': 1, 'lap_number': 1, 'date_start': date(0), 'lap_duration': 20}]
    stints = [{'driver_number': 1, 'lap_start': 1, 'lap_end': 1, 'compound': 'MEDIUM'}]
    result = replay(laps, positions=positions, stints=stints)['race_analysis']['laps']
    assert len(result) == 1
    assert result[0]['position'] is None and result[0]['age'] is None
    assert result[0]['compound'] == 'MEDIUM'


def test_ambiguous_mismatched_and_incomplete_data_are_not_filled():
    first = {'driver_number': 1, 'lap_number': 1, 'date_start': date(0), 'lap_duration': 10}
    laps = [first, first, dict(first, lap_number=2, date_start=date(10), session_key=678),
            dict(first, lap_number=3, date_start=date(20), fastf1_generated=True),
            dict(first, lap_number=4, date_start=date(30), lap_duration=0),
            dict(first, lap_number=5, date_start=date(40)),
            dict(first, lap_number=6, date_start=date(51))]
    positions = [{'driver_number': 1, 'date': date(0), 'position': 2}]
    stints = [{'driver_number': 1, 'lap_start': 1, 'lap_end': 4, 'compound': 'SOFT'},
              {'driver_number': 1, 'lap_start': 5, 'lap_end': 6, 'compound': 'WET', 'session_key': 678}]
    result = replay(laps, positions=positions, stints=stints)['race_analysis']['laps']
    assert len(result) == 1 and result[0]['lap'] == 5
    assert result[0]['compound'] is None and result[0]['stint'] is None


@pytest.mark.parametrize('code,key', [('FP1', 345), ('Q', 345), ('SQ', 345), ('R', None), ('S', None)])
def test_non_races_and_archive_calls_do_not_load_openf1_analysis(code, key):
    assert 'race_analysis' not in replay([], code=code, key=key)
