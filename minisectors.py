"""Compare two complete telemetry traces at the same 25 circuit sections."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
import re

import numpy as np
import pandas as pd
import streamlit as st

import archive_source
import portfolio_studio as studio
from weekend import SESSION_LABELS


def _session(metadata):
    code = metadata['session_code']
    schedule = dict(race=metadata['event'], location=metadata.get('location'),
                    session_utc=metadata['session_utc'], code=code)
    return dict(year=metadata['year'], revision=metadata['archive_revision'], scheduled=schedule,
                archive_event=archive_source._event_folder(schedule), archive_session=SESSION_LABELS[code])


def _trace(payload, identity, duration):
    tel = payload.get('tel') if isinstance(payload, dict) else None
    if not isinstance(tel, dict) or tel.get('dataKey') != identity:
        raise ValueError('Telemetry identity mismatch')
    columns = [tel.get(field) for field in ('time', 'x', 'y')]
    if not all(isinstance(col, list) and 75 <= len(col) <= 20000 for col in columns):
        raise ValueError('Missing telemetry')
    if any(type(n) not in (int, float) for col in columns for n in col):
        raise ValueError('Invalid telemetry')
    t, x, y = np.asarray(columns, dtype=float)
    if not (np.isfinite([t, x, y]).all() and np.isfinite(duration) and duration > 0
            and abs(t[0]) <= .01 and abs(t[-1] - duration) <= .05
            and np.max(np.abs([x, y])) < 1e7):
        raise ValueError('Incomplete lap')
    t[0], t[-1] = 0, duration
    steps = np.diff(t)
    if np.any(steps <= 0) or steps.max() > 1.5:
        raise ValueError('Irregular lap clock')
    xy = np.column_stack((x, y))
    lengths = np.hypot(np.diff(x), np.diff(y))
    distance = np.r_[0, np.cumsum(lengths)]
    total = distance[-1]
    if (total <= 0 or np.ptp(x) == 0 or np.ptp(y) == 0 or lengths.max() > total * .03
            or np.linalg.norm(xy[0] - xy[-1]) > total * .015):
        raise ValueError('Discontinuous track')
    return t, xy, distance / total, total


@st.cache_data(show_spinner=False, ttl=3600, max_entries=48)
def _load_trace(session, code, number, duration):
    if not re.fullmatch('[A-Z]{3}', code) or not 1 <= number <= 2000:
        raise ValueError('Invalid driver lap')
    payload, _ = archive_source.fetch_archive_file(session, f'{code}/{number}_tel.json')
    identity = f"{session['year']}-{session['archive_event']}-{session['archive_session']}-{code}-{number}"
    return _trace(payload, identity, duration)


def _compare(first, second):
    # Define gates on one line, independent of which driver is selected first.
    swap = (second[0][-1], second[3]) < (first[0][-1], first[3])
    ref, other = (second, first) if swap else (first, second)
    times, path, distance, length = ref
    clock, points, progress, other_length = other
    if abs(length - other_length) > .06 * length or np.linalg.norm(points[0] - path[0]) > .012 * length:
        raise ValueError('Track mismatch')

    def at(fractions):
        return np.column_stack([np.interp(fractions, distance, axis) for axis in path.T])

    cuts = np.linspace(0, 1, 26)
    locations = at(cuts[1:-1])
    tangents = at(cuts[1:-1] + .0015) - at(cuts[1:-1] - .0015)
    crossings = [0]
    for fraction, centre, direction in zip(cuts[1:-1], locations, tangents):
        # Cross the same perpendicular gate. Restrict the search near bridges and hairpins.
        side = (points - centre) @ direction
        indices = np.flatnonzero((side[:-1] <= 0) & (side[1:] > 0)
                                 & (np.abs(progress[:-1] - fraction) < .035))
        if len(indices) != 1:
            raise ValueError('Ambiguous crossing')
        i = indices[0]
        weight = -side[i] / (side[i+1] - side[i])
        cross = points[i] + weight * (points[i+1] - points[i])
        if np.linalg.norm(cross - centre) > length * .006:
            raise ValueError('Crossing too far from the reference lap')
        crossings.append(clock[i] + weight * (clock[i+1] - clock[i]))
    crossings.append(clock[-1])
    reference = np.interp(cuts, distance, times)
    # Round cumulative times once so all 25 splits still add up to the timed lap.
    splits = np.diff(np.rint(np.array([reference, crossings]) * 1000).astype(int))
    if (splits <= 0).any():
        raise ValueError('Missing section')
    return at(np.linspace(0, 1, 801)), splits[::-1] if swap else splits


def _map(path, splits, drivers, theme):
    dark = theme == 'dark'
    ink, muted, line, panel = (('#f6f7ff', '#acb4c9', '#30384e', '#101423') if dark else
                               ('#0a0c15', '#52596a', '#cdd5e9', '#f2f5fc'))
    blue, orange = ('#8cafff', '#ff9055') if dark else ('#244aff', '#c84409')
    font = b64encode((studio.STUDIO / 'dm-sans.woff2').read_bytes()).decode('ascii')
    points = path - (path.max(axis=0) + path.min(axis=0)) / 2
    if np.ptp(points[:, 0]) < np.ptp(points[:, 1]):
        points = np.column_stack((points[:, 1], -points[:, 0]))
    points = [420, 207] + points * [1, -1] * min(760 / np.ptp(points[:, 0]), 342 / np.ptp(points[:, 1]))
    xy = [f'{x:.1f},{y:.1f}' for x, y in points]
    track = ' '.join(xy)
    a, b = drivers
    gaps = splits[1] - splits[0]
    limit = max(1, abs(gaps).max())
    segments, bars = [], []
    for i, gap in enumerate(gaps):
        colour = blue if gap > 0 else orange if gap < 0 else muted
        winner = (a if gap > 0 else b) + f' by {abs(gap)} ms' if gap else 'Tied'
        title = f'Section {i+1} · {winner} · {a} {splits[0, i]/1000:.3f}s · {b} {splits[1, i]/1000:.3f}s'
        section = ' '.join(xy[i*32:(i+1)*32+1])
        segments.append(f'<polyline points="{section}" stroke="{colour}"><title>{title}</title></polyline>')
        side = 'bottom' if gap >= 0 else 'top'
        bars.append(f'<button title="{title}" aria-label="{title}"><i style="background:{colour};'
                    f'{side}:50%;height:{max(2, 45*abs(gap)/limit):.1f}%"></i><span>{i+1}</span></button>')
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><style>
    @font-face{{font-family:DM;src:url(data:font/woff2;base64,{font});font-weight:100 1000}}
    body{{font:500 14px DM,sans-serif;margin:0;background:{panel};color:{ink};border-radius:16px;padding:16px}}
    .legend{{display:flex;justify-content:center;flex-wrap:wrap;gap:6px 24px}}
    strong{{font-size:16px;letter-spacing:-.02em}}
    svg{{display:block;width:100%;max-height:380px;margin:6px auto;overflow:visible}}
    .section polyline{{cursor:pointer;stroke-width:12}}
    .section .on{{stroke-width:20}}
    #detail{{text-align:center;line-height:1.55;font-variant-numeric:tabular-nums}}
    .bars{{display:flex;position:relative;margin:8px 0 24px}}
    .bars::before{{content:"";position:absolute;top:50%;width:100%;border-top:1px solid {line}}}
    button{{position:relative;cursor:pointer;border:none;background:none;flex:1;padding:0;height:100px}}
    button i{{position:absolute;width:76%;left:12%;border-radius:3px}}
    button span{{position:absolute;left:50%;transform:translateX(-50%);top:100%;font:500 12px DM;color:{muted}}}
    button.on{{background:color-mix(in srgb,{ink} 8%,transparent);border-radius:4px}}
    button.on span{{color:{ink};font-weight:800}}
    @media(max-width:500px){{body{{padding:10px}}strong{{font-size:14px}}button:nth-child(even) span{{display:none}}}}
    </style><body>
    <div class="legend"><strong style="color:{blue}">{a} faster in {sum(gaps>0)} / 25</strong>
    <strong style="color:{orange}">{b} faster in {sum(gaps<0)} / 25</strong></div>
    <svg viewBox="0 0 840 430" role="img" aria-label="Circuit coloured by the quicker driver in each minisector"
      fill="none" stroke-linecap="round" stroke-linejoin="round">
      <polyline points="{track}" stroke="#030817" opacity=".14" stroke-width="26" transform="translate(0 11)"/>
      <polyline points="{track}" stroke="#263b81" stroke-width="20" transform="translate(0 6)"/>
      <polyline points="{track}" stroke="{line}" stroke-width="19"/>
      <g class="section">{''.join(segments)}</g>
      <polyline points="{track}" stroke="#fff" opacity=".35" stroke-width="3" transform="translate(0 -3)" pointer-events="none"/>
      <circle cx="{points[0,0]:.1f}" cy="{points[0,1]:.1f}" r="8" fill="{ink}" stroke="{panel}" stroke-width="4"/>
    </svg>
    <div id="detail"></div><div class="bars">{''.join(bars)}</div>
    <script>
    const buttons = document.querySelectorAll('button'), track = document.querySelectorAll('.section polyline');
    function show(i) {{
      document.getElementById('detail').textContent = buttons[i].title;
      buttons.forEach((b,j)=>{{ b.classList.toggle('on',j===i);track[j].classList.toggle('on',j===i); }});
    }}
    buttons.forEach((button,i)=>{{
      for (const element of [button,track[i]]) {{
        for (const event of ['pointerenter','focus','click']) element.addEventListener(event,()=>show(i));
      }}
    }});
    show({np.argmax(abs(gaps))});
    </script></body></html>"""


def render_minisectors(view, metadata, key):
    st.subheader('Minisectors')
    if not metadata.get('archived') or not metadata.get('archive_revision'):
        st.caption('Minisectors need original lap telemetry from the TracingInsights archive.')
        return
    ranked = view.sort_values(['lap_seconds', 'Driver', 'LapNumber'])
    drivers = ranked.Driver.dropna().unique().tolist()
    if len(drivers) < 2:
        st.caption('Select at least two drivers with clean laps in the filters above.')
        return
    st.caption('Choose two clean laps. Each driver starts on their fastest lap in the current selection.')
    selected = []
    for letter, column in zip('AB', st.columns(2)):
        with column:
            driver = st.selectbox(f'Driver {letter}', drivers, key=f'{key}-ms-driver-{letter}')
            drivers = [code for code in drivers if code != driver]
            laps = ranked[ranked.Driver == driver]
            labels = {int(row.LapNumber): f'Lap {int(row.LapNumber)} · {row.lap_seconds:.3f}s · {row.Compound.title()}'
                      for row in laps.itertuples()}
            lap = st.selectbox(f'Lap {letter}', list(labels), format_func=labels.get, key=f'{key}-ms-lap-{driver}')
            duration = float(laps.loc[laps.LapNumber == lap, 'lap_seconds'].iloc[0])
            selected.append((driver, lap, duration))

    choice = (metadata['archive_revision'], metadata['round'], metadata['session_code'], selected)
    if not st.button('Compare minisectors', key=f'{key}-ms-load') and st.session_state.get('minisector_selection') != choice:
        return
    st.session_state.pop('minisector_selection', None)
    try:
        session = _session(metadata)
        with st.spinner('Checking lap telemetry…'), ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(_load_trace, session, *lap) for lap in selected]
            path, splits = _compare(*(job.result() for job in jobs))
    except archive_source.ArchiveUnavailableError:
        st.info('The archive could not provide both lap recordings. Try another lap or retry later.')
        return
    except (ValueError, KeyError, TypeError, OverflowError):
        st.info('These recordings do not cover the same 25 sections reliably. Try a different pair of laps.')
        return
    st.session_state['minisector_selection'] = choice
    a, b = [item[0] for item in selected]
    delta = splits[1] - splits[0]
    gap = delta.sum()
    st.markdown(f'**{a if gap > 0 else b} faster by {abs(gap)/1000:.3f}s** across the lap.' if gap
                else '**Both drivers set the same lap time.**')
    st.iframe(_map(path, splits, (a, b), studio.current_theme()), height='content',
              alt=f'{a} and {b} minisector comparison')
    st.caption(f'The dot marks the start. Select a section on the map or bars. Bars above zero favour {a}, '
               f'below favour {b}. Splits estimate when each car crossed 25 equally spaced gates on the faster '
               'lap’s path. Position sampling and different track conditions can affect small gaps.')
    result = pd.DataFrame({'section': range(1, 26), f'{a}_lap_{selected[0][1]}_ms': splits[0],
                           f'{b}_lap_{selected[1][1]}_ms': splits[1], f'{b}_minus_{a}_ms': delta})
    st.download_button('Download minisectors', result.to_csv(index=False),
                       f'round_{metadata["round"]}_{metadata["session_code"]}_{a}_{b}_minisectors.csv',
                       'text/csv', key=f'{key}-ms-export')
