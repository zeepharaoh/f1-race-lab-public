import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

import archive_source
from minisectors import _compare, _map, _session, _trace


def recording(identity='NOR', duration=100, radius=1000, variation=0):
    part = np.linspace(0, 1, 501)
    angle = part * 2 * np.pi
    return {'tel': {'dataKey': identity, 'time': (part * duration).tolist(),
                    'x': (np.cos(angle) * radius * (1 + variation * np.sin(angle))).tolist(),
                    'y': (np.sin(angle) * radius * (1 + variation * np.sin(angle))).tolist()}}


def test_common_gates_and_exact_lap_sums():
    a = _trace(recording(), 'NOR', 100)
    b = _trace(recording('PIA', 101.387, variation=.01), 'PIA', 101.387)
    path, splits = _compare(a, b)
    assert splits.shape == (2, 25)
    assert splits.sum(axis=1).tolist() == [100000, 101387]
    assert np.all(splits[0] == 4000)
    # Lateral movement changes distance along the second lap but not its gate times.
    assert np.ptp(splits[1]) <= 1
    reversed_path, reversed_splits = _compare(b, a)
    assert np.array_equal(reversed_path, path)
    assert np.array_equal(reversed_splits, splits[::-1])


def test_track_mismatch():
    a = _trace(recording(), 'NOR', 100)
    b = _trace(recording('PIA', radius=800), 'PIA', 100)
    with pytest.raises(ValueError):
        _compare(a, b)


@pytest.mark.parametrize('bad', ['identity', 'duration', 'clock', 'missing', 'gap', 'jump', 'stationary'])
def test_bad_traces_never_create_splits(bad):
    payload = recording()
    tel = payload['tel']
    if bad == 'identity':
        tel['dataKey'] = 'another lap'
    if bad == 'duration':
        tel['time'][-1] += .2
    if bad == 'clock':
        tel['time'][5] = tel['time'][4]
    if bad == 'missing':
        tel['x'][120] = None
    if bad == 'gap':
        for field in ('time', 'x', 'y'):
            del tel[field][195:214]
    if bad == 'jump':
        tel['x'][100] += 5000
    if bad == 'stationary':
        tel['x'] = tel['y'] = [0] * len(tel['time'])
    with pytest.raises(ValueError):
        _trace(payload, 'NOR', 100)


def test_lap_selection_keeps_archive_revision_and_event_name():
    data = _session(dict(session_code='Q', session_utc='2026-06-11T13:00Z', year=2026,
                         event='Spanish Grand Prix', location='Barcelona', archive_revision='2026.297.2'))
    assert data['archive_event'] == 'Barcelona Grand Prix'
    assert data['archive_session'] == 'Qualifying'
    assert data['revision'] == '2026.297.2'


@pytest.mark.parametrize('theme,colour', [('light', '#244aff'), ('dark', '#8cafff')])
def test_map_accessible_in_both_modes(theme, colour):
    a = _trace(recording(), 'NOR', 100)
    b = _trace(recording('PIA', 101.0), 'PIA', 101.0)
    path, splits = _compare(a, b)
    frame = _map(path, splits, ('NOR', 'PIA'), theme)
    assert frame.count('<button ') == 25
    assert colour in frame
    assert 'Section 25 · NOR by 40 ms' in frame
    assert 'NOR faster in 25 / 25' in frame
    assert 'https://' not in frame


def _app():
    import pandas as pd
    from minisectors import render_minisectors
    view = pd.DataFrame({'Driver': ['NOR', 'PIA', 'NOR'], 'LapNumber': [2, 4, 5],
                         'lap_seconds': [101., 100., 99.], 'Compound': ['SOFT'] * 3})
    metadata = dict(archived=True, archive_revision='2026.297.2', round=17, year=2026,
                    session_utc='2026-10-11T12:00Z', session_code='R', event='Singapore Grand Prix')
    render_minisectors(view, metadata, 'race')


def test_loads_two_laps_only_on_request(monkeypatch):
    seen = []

    def fetch(session, path):
        seen.append((session['revision'], path))
        code = path[:3]
        lap = path[4]
        return recording(f'2026-Singapore Grand Prix-Race-{code}-{lap}', {'5': 99, '4': 100}[lap]), None

    monkeypatch.setattr(archive_source, 'fetch_archive_file', fetch)
    app = AppTest.from_function(_app).run()
    assert not app.exception
    assert not seen
    app.button[0].click().run()
    assert not app.exception
    assert len(app.get('iframe')) == 1
    assert sorted(seen) == [('2026.297.2', 'NOR/5_tel.json'), ('2026.297.2', 'PIA/4_tel.json')]
    app.selectbox(key='race-ms-lap-NOR').set_value(2).run()
    assert not app.exception
    assert not app.get('iframe')
    assert len(seen) == 2
