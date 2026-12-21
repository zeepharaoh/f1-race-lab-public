"""Lap and strategy comparisons for the selected session."""

from itertools import combinations
from statistics import median

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


COMPOUNDS = {
    'SOFT': '#ff6573', 'MEDIUM': '#ffda54', 'HARD': '#edf1ff',
    'INTERMEDIATE': '#52d9a1', 'WET': '#67b7ff', 'UNKNOWN': '#a5b0c7',
}
MIN_LAPS = 5


def stint_spans(laps):
    rows = laps.sort_values(['Driver', 'LapNumber']).copy()
    rows['Compound'] = rows.Compound.fillna('UNKNOWN')
    # Leave unrecorded laps blank. A new set can use the same compound.
    new = (rows.Driver.ne(rows.Driver.shift()) | rows.LapNumber.diff().ne(1)
           | rows.Compound.ne(rows.Compound.shift()))
    if 'Stint' in rows:
        stint = rows.Stint.fillna(-1)
        new |= stint.ne(stint.shift())
    return rows.groupby(new.fillna(True).cumsum()).agg(
        driver=('Driver', 'first'), compound=('Compound', 'first'),
        first_lap=('LapNumber', 'min'), last_lap=('LapNumber', 'max'),
        laps=('LapNumber', 'size')).reset_index(drop=True)


def tyre_trends(clean):
    if not {'TyreLife', 'Stint'}.issubset(clean):
        return pd.DataFrame()
    results = []
    for (driver, stint), run in clean.groupby(['Driver', 'Stint']):
        run = run.dropna(subset=['TyreLife', 'lap_seconds']).sort_values('LapNumber')
        if len(run) < MIN_LAPS or run.Compound.nunique() != 1:
            continue
        # Reject age resets and duplicate laps rather than fitting across sets.
        if (run.LapNumber.duplicated().any() or (run.TyreLife < 0).any()
                or (run.TyreLife - run.LapNumber).nunique() != 1):
            continue
        samples = list(zip(run.TyreLife, run.lap_seconds))
        slopes = [(b - a) / (age_b - age_a)
                  for (age_a, a), (age_b, b) in combinations(samples, 2)]
        results.append(dict(driver=driver, stint=int(stint), compound=run.Compound.iloc[0],
                            clean_laps=len(run), first_age=run.TyreLife.min(), last_age=run.TyreLife.max(),
                            seconds_per_lap=round(median(slopes), 4)))
    return pd.DataFrame(results)


def consistency(clean):
    rows = clean.copy()
    keys = ['Driver', 'Compound']
    centre = rows.groupby(keys).lap_seconds.transform('median')
    rows['deviation'] = (rows.lap_seconds - centre).abs()
    summary = rows.groupby(keys, as_index=False).agg(
        clean_laps=('lap_seconds', 'count'), median_lap_seconds=('lap_seconds', 'median'),
        typical_deviation_s=('deviation', 'median'))
    summary = summary[summary.clean_laps >= MIN_LAPS].round(4)
    summary['rank'] = summary.groupby('Compound').typical_deviation_s.rank(method='min').astype(int)
    return summary.sort_values(['Compound', 'rank', 'Driver'])


def sector_comparison(clean):
    sectors = ['Sector1Time', 'Sector2Time', 'Sector3Time']
    if not set(sectors).issubset(clean):
        return pd.DataFrame()
    rows = clean.copy()
    splits = ['s1', 's2', 's3']
    for source, target in zip(sectors, splits):
        rows[target] = pd.to_timedelta(rows[source], errors='coerce').dt.total_seconds()
    matched = rows[splits].gt(0).all(axis=1) & (rows[splits].sum(axis=1) - rows.lap_seconds).abs().le(.05)
    # Compare one complete lap per driver. Independent sector bests can imply an impossible lap.
    fastest = rows[matched].sort_values(['lap_seconds', 'LapNumber']).drop_duplicates(['Driver', 'Compound'])
    result = fastest.melt(id_vars=['Driver', 'Compound', 'LapNumber', 'lap_seconds'],
                          value_vars=splits, var_name='sector', value_name='seconds')
    result['sector'] = result.sector.str.upper()
    best = result.groupby(['Compound', 'sector']).seconds.transform('min')
    result['gap_s'] = (result.seconds - best).round(3)
    return result


def pit_comparison(laps, clean):
    rows = laps.copy()
    for event in ('In', 'Out'):
        flag = f'IsPit{event}Lap'
        time = f'Pit{event}Time'
        if flag not in rows:
            rows[flag] = rows[time].notna() if time in rows else False
        rows[flag] = rows[flag].fillna(False)
    if 'Position' not in rows:
        rows['Position'] = float('nan')
    rows['Position'] = rows.Position.where(rows.Position.gt(0))
    result = []
    for driver, group in rows.groupby('Driver'):
        group = group.sort_values('LapNumber').set_index('LapNumber')
        times = clean[clean.Driver.eq(driver)].set_index('LapNumber').lap_seconds
        pit_laps = group.index[group.IsPitInLap | group.IsPitOutLap]
        for lap, entry in group[group.IsPitInLap].iterrows():
            # A visit can be on one lap if the timing line is outside the pit lane.
            same = (entry.IsPitOutLap and pd.notna(entry.get('PitInTime'))
                    and pd.notna(entry.get('PitOutTime')) and entry.PitOutTime > entry.PitInTime)
            exit_lap = lap if same else lap + 1
            if exit_lap not in group.index or not group.at[exit_lap, 'IsPitOutLap']:
                continue
            leave = group.loc[exit_lap]
            if (pd.notna(entry.get('PitInTime')) and pd.notna(leave.get('PitOutTime'))
                    and leave.PitOutTime <= entry.PitInTime):
                continue
            # The window ends at the next pit visit, even if timing is sparse.
            start = max(lap - 3, max(pit_laps[pit_laps < lap], default=lap - 4) + 1)
            end = min(exit_lap + 3, min(pit_laps[pit_laps > exit_lap], default=exit_lap + 4) - 1)
            before = times[(times.index >= start) & (times.index < lap)]
            after = times[(times.index > exit_lap) & (times.index <= end)]
            old = before.median() if len(before) >= 2 else float('nan')
            new = after.median() if len(after) >= 2 else float('nan')
            position = group.Position.get(lap - 1, float('nan'))
            result.append(dict(driver=driver, in_lap=int(lap), out_lap=int(exit_lap),
                               tyre_in=entry.Compound, tyre_out=leave.Compound,
                               position_before=position, position_after=leave.Position,
                               places_gained=position - leave.Position,
                               before_laps=len(before), after_laps=len(after),
                               before_s=old, after_s=new, change_s=new - old))
    return pd.DataFrame(result).round(3)


def tyre_chart(spans):
    fig = go.Figure()
    for compound, group in spans.groupby('compound', sort=False):
        fig.add_bar(
            name=compound.title(), y=group.driver, x=group.laps, base=group.first_lap - .5,
            orientation='h', marker_color=COMPOUNDS.get(compound, COMPOUNDS['UNKNOWN']),
            marker_line=dict(color='#5f6780', width=1), text=group.laps,
            textposition='inside', insidetextanchor='middle', textfont_color='#0a0c15',
            customdata=group[['first_lap', 'last_lap', 'laps']],
            hovertemplate='%{y} · %{fullData.name}<br>Laps %{customdata[0]} to %{customdata[1]} · %{customdata[2]} laps<extra></extra>')
    fig.update_layout(barmode='overlay', height=max(270, 155 + 40 * spans.driver.nunique()),
                      uniformtext=dict(minsize=11, mode='hide'))
    fig.update_xaxes(title_text='Lap number', range=[.5, spans.last_lap.max() + .5], tick0=1)
    fig.update_yaxes(autorange='reversed', categoryorder='category ascending')
    return fig


def render_analytics(view, laps, session_code, chart, table, export, key):
    if view.empty:
        return
    clean = pd.DataFrame(view)
    race = session_code in ('R', 'S')
    choices = ['Sectors', 'Consistency']
    if race:
        choices = ['Tyre strategy', 'Degradation', 'Pit comparison', *choices]
    elif session_code.startswith('FP'):
        choices.append('Degradation')
    st.subheader('Strategy and pace' if race else 'Pace comparisons')
    mode = st.pills('Analysis', choices, default=choices[0], key=f'{key}-analysis',
                    label_visibility='collapsed') or choices[0]
    name = f"{key}-{mode.lower().replace(' ', '-')}"
    if mode in ('Tyre strategy', 'Pit comparison'):
        if laps is None or laps.empty:
            st.info('The full lap history is unavailable for this session.')
            return
        raw = pd.DataFrame(laps[laps.Driver.isin(clean.Driver.unique())])
        raw = raw.dropna(subset=['LapNumber']).drop_duplicates(['Driver', 'LapNumber'], keep=False)
        if raw.empty:
            st.info('No recorded laps match these drivers.')
            return
    if mode == 'Tyre strategy':
        summary = stint_spans(raw)
        st.caption('All compounds for the selected drivers. Bars show recorded laps per stint. Gaps mark missing laps.')
        chart(tyre_chart(summary), name + '-tyre-map')
    elif mode == 'Degradation':
        summary = tyre_trends(clean)
        st.caption('Positive values mean slower laps as the tyres aged. Each bar shows the median pace change per lap across all clean lap pairs in a stint. Fuel, traffic and weather can also affect the trend.')
        if summary.empty:
            st.info('A stint needs at least five clean laps with consistent tyre ages.')
            return
        runs = summary.assign(run=summary.driver + ' · ' + summary.stint.astype(str))
        fig = px.bar(runs, x='run', y='seconds_per_lap', color='compound', color_discrete_map=COMPOUNDS,
                     hover_data=['clean_laps', 'first_age', 'last_age'],
                     labels={'run': 'Driver and stint', 'seconds_per_lap': 'Pace change (s/lap)',
                             'compound': 'Tyre', 'clean_laps': 'Clean laps', 'first_age': 'First tyre age',
                             'last_age': 'Last tyre age'})
        fig.update_traces(marker_line=dict(color='#5f6780', width=1))
        fig.update_xaxes(categoryorder='array', categoryarray=runs.run.tolist())
        chart(fig, name + '-tyre-map')
    elif mode == 'Pit comparison':
        summary = pit_comparison(raw, clean)
        st.caption('Completed pit visits include drive-throughs. Position compares the lap before entry with the end of the exit lap. Other cars can gain or lose places in that time.')
        if summary.empty:
            st.info('No matching pit entries and exits were recorded for these drivers.')
            return
        st.caption('Negative means faster after the visit. We compare median times over three laps on each side, excluding entry and exit. Each side needs two clean laps on the selected tyres.')
        measured = summary.dropna(subset=['change_s'])
        if not measured.empty:
            visits = measured.assign(visit=measured.driver + ' · L' + measured.in_lap.astype(str))
            chart(px.bar(visits, x='visit', y='change_s', color='driver',
                         hover_data=['tyre_in', 'tyre_out', 'before_s', 'after_s'],
                         labels={'visit': 'Driver and pit entry lap', 'change_s': 'Pace change (s)',
                                 'driver': 'Driver', 'tyre_in': 'Tyre in', 'tyre_out': 'Tyre out',
                                 'before_s': 'Before (s)', 'after_s': 'After (s)'}), name)
        else:
            st.info('Too few clean laps around these visits to compare pace.')
    else:
        if mode == 'Consistency':
            summary = consistency(clean)
            st.caption('Lower means steadier lap times. Drivers need five clean laps on one compound. We rank them by the median absolute difference between each lap and their own median.')
            if summary.empty:
                st.info('No driver has five clean laps on one selected compound.')
                return
        else:
            summary = sector_comparison(clean)
            st.caption('Compare the fastest complete clean lap for each driver on one compound. Gaps are measured against the fastest time in each sector among those laps.')
            if summary.empty:
                st.info('Complete sector times are unavailable for the selected laps.')
                return
        compounds = summary.groupby('Compound').Driver.nunique().sort_values(ascending=False).index.tolist()
        choice = st.selectbox('Comparison compound', compounds, key=name + '-compound')
        summary = summary[summary.Compound.eq(choice)]
        if mode == 'Consistency':
            fig = px.bar(summary, x='Driver', y='typical_deviation_s', hover_data=['clean_laps', 'median_lap_seconds'],
                         labels={'typical_deviation_s': 'Median absolute deviation (s)',
                                 'clean_laps': 'Clean laps', 'median_lap_seconds': 'Median lap (s)'})
            fig.update_traces(showlegend=False)
            summary = summary[['rank', 'Driver', 'Compound', 'clean_laps', 'median_lap_seconds', 'typical_deviation_s']]
        else:
            metric = 'gap_s' if summary.Driver.nunique() > 1 else 'seconds'
            fig = px.bar(summary, x='sector', y=metric, color='Driver', barmode='group',
                         hover_data=['LapNumber', 'seconds', 'lap_seconds'],
                         labels={'sector': 'Sector', 'gap_s': 'Gap to fastest (s)', 'seconds': 'Sector time (s)',
                                 'LapNumber': 'Lap', 'lap_seconds': 'Lap time (s)'})
            summary = summary.rename(columns={'LapNumber': 'lap'})
        chart(fig, name)
    if mode == 'Pit comparison':
        table(summary)
    else:
        with st.expander('View comparison data'):
            table(summary)
    export(summary, name)
