import pandas as pd
import pytest

import race_analytics as analytics


@pytest.fixture
def driver_laps():
    laps = pd.DataFrame({
        'Driver': 'NOR', 'LapNumber': range(1, 13),
        'Compound': ['SOFT'] * 6 + ['MEDIUM'] * 6,
        'Stint': [1] * 6 + [2] * 6, 'TyreLife': [*range(3, 9), *range(1, 7)],
        'Position': [4] * 5 + [5] + [7] * 6,
        'lap_seconds': [90, 90.1, 90.2, 90.3, 90.4, 110, 108, 89.2, 89.1, 89, 88.9, 88.8],
    })
    laps['IsPitInLap'] = laps.LapNumber.eq(6)
    laps['IsPitOutLap'] = laps.LapNumber.eq(7)
    laps['Sector1Time'] = pd.to_timedelta(laps.lap_seconds - 60, unit='s')
    laps['Sector2Time'] = laps['Sector3Time'] = pd.to_timedelta([30] * 12, unit='s')
    return laps


@pytest.fixture
def clean(driver_laps):
    return driver_laps[~driver_laps.IsPitInLap & ~driver_laps.IsPitOutLap].copy()


def test_stint_spans_separate_same_compound_sets_and_leave_gaps(driver_laps):
    rows = driver_laps.drop(index=2).assign(Compound='HARD')
    spans = analytics.stint_spans(rows)
    assert spans.laps.tolist() == [2, 3, 6]
    assert spans.first_lap.tolist() == [1, 4, 7]
    assert spans.last_lap.tolist() == [2, 6, 12]
    fig = analytics.tyre_chart(spans)
    assert tuple(fig.data[0].base) == (.5, 3.5, 6.5)
    assert tuple(fig.data[0].x) == (2, 3, 6)


def test_within_set_slope_uses_tyre_age_and_limits_one_extreme_lap(clean):
    clean.loc[clean.LapNumber == 3, 'lap_seconds'] = 122
    trends = analytics.tyre_trends(clean)
    assert trends.clean_laps.tolist() == [5, 5]
    assert trends.seconds_per_lap.tolist() == [.1, -.1]
    assert analytics.tyre_trends(clean.drop(columns='TyreLife')).empty
    clean.loc[clean.LapNumber == 2, 'TyreLife'] = 1
    assert analytics.tyre_trends(clean).stint.tolist() == [2]
    assert analytics.tyre_trends(clean.iloc[:4]).empty


def test_consistency_ranks_same_compound_and_excludes_small_samples(clean):
    other = clean.assign(Driver='PIA', lap_seconds=91)
    short = clean.iloc[:4].assign(Driver='LEC')
    result = analytics.consistency(pd.concat([clean, other, short], ignore_index=True))
    assert result.Driver.tolist() == ['PIA', 'NOR', 'PIA', 'NOR']
    assert result['rank'].tolist() == [1, 2, 1, 2]
    assert result.typical_deviation_s.tolist() == [0, .1, 0, .1]


def test_sector_comparison_uses_one_real_lap_per_driver_and_compound(clean):
    other = clean.assign(Driver='PIA')
    split = pd.to_timedelta(other.LapNumber.eq(1).astype(int), unit='s')
    other['Sector1Time'] -= split
    other['Sector2Time'] += split
    splits = analytics.sector_comparison(pd.concat([clean, other], ignore_index=True))
    assert splits[splits.Compound == 'SOFT'].LapNumber.unique().tolist() == [1]
    assert splits[(splits.Driver == 'NOR') & (splits.Compound == 'SOFT')].gap_s.tolist() == [1, 0, 0]
    assert splits[(splits.Driver == 'PIA') & (splits.Compound == 'SOFT')].gap_s.tolist() == [0, 1, 0]
    clean['Sector2Time'] += split
    assert set(analytics.sector_comparison(clean).LapNumber) == {2, 12}
    assert analytics.sector_comparison(clean.drop(columns='Sector1Time')).empty


def test_pit_comparison_excludes_pit_laps_and_uses_actual_positions(driver_laps, clean):
    visit = analytics.pit_comparison(driver_laps, clean).iloc[0]
    assert (visit.in_lap, visit.out_lap) == (6, 7)
    assert (visit.tyre_in, visit.tyre_out) == ('SOFT', 'MEDIUM')
    assert (visit.position_before, visit.position_after, visit.places_gained) == (4, 7, -3)
    assert (visit.before_laps, visit.after_laps) == (3, 3)
    assert (visit.before_s, visit.after_s, visit.change_s) == (90.3, 89.1, -1.2)
    assert analytics.pit_comparison(driver_laps[driver_laps.LapNumber != 7], clean).empty


def test_sparse_pit_window_does_not_borrow_earlier_laps_or_invent_positions(driver_laps, clean):
    sparse = clean[~clean.LapNumber.isin([3, 4])]
    raw = driver_laps.drop(columns='Position')
    visit = analytics.pit_comparison(raw, sparse).iloc[0]
    assert visit.before_laps == 1
    assert pd.isna(visit.before_s) and pd.isna(visit.change_s) and pd.isna(visit.places_gained)
    assert visit.after_s == 89.1


def test_fastf1_timestamps_support_same_lap_pit_visits(driver_laps, clean):
    raw = driver_laps.drop(columns=['IsPitInLap', 'IsPitOutLap'])
    raw['PitInTime'] = raw['PitOutTime'] = pd.NaT
    raw.loc[5, 'PitInTime'] = pd.Timestamp('2026-01-01 10:00:00')
    raw.loc[5, 'PitOutTime'] = pd.Timestamp('2026-01-01 10:00:22')
    visit = analytics.pit_comparison(raw, clean).iloc[0]
    assert (visit.in_lap, visit.out_lap) == (6, 6)
    raw.loc[5, 'PitOutTime'] = pd.Timestamp('2026-01-01 09:59:54')
    assert analytics.pit_comparison(raw, clean).empty


@pytest.mark.parametrize('mode', ['Tyre strategy', 'Degradation', 'Pit comparison', 'Consistency', 'Sectors'])
def test_chart_and_export_respect_selected_driver(monkeypatch, mode, driver_laps, clean):
    raw = pd.concat([driver_laps, driver_laps.assign(Driver='PIA')], ignore_index=True)
    charts, exports = [], []
    monkeypatch.setattr(analytics.st, 'pills', lambda *args, **kwargs: mode)
    monkeypatch.setattr(analytics.st, 'selectbox', lambda title, options, **kwargs: options[0])
    analytics.render_analytics(clean, raw, 'R', lambda fig, key: charts.append(fig),
                               lambda frame: None, lambda frame, key: exports.append(frame), 'test')
    assert len(charts) == len(exports) == 1
    assert 'PIA' not in charts[0].to_json()
    assert 'PIA' not in exports[0].to_csv()
