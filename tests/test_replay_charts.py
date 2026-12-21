"""Playback behaviour at exact lap crossings in the browser chart panels."""
import pytest

from test_replay_player import browser_state, timing_payload


@pytest.fixture
def race_payload(timing_payload):
    timing_payload['metadata'].update(session_code='R', session='Race')
    timing_payload['race_analysis'] = {
        'laps': [
            {'code': code, 'lap': lap, 'position': position, 'end': end,
             'compound': 'SOFT' if lap < 3 else 'MEDIUM', 'stint': 1 if lap < 3 else 2}
            for code, lap, position, end in [
                ('NOR', 1, 1, 100), ('LEC', 1, 2, 102),
                ('LEC', 2, 1, 200), ('NOR', 2, 2, 202.513),
                ('LEC', 3, 1, 300), ('NOR', 3, 2, 304),
            ]
        ],
        'pass_coverage': True,
        'coverage_start': {'NOR': 202.513, 'LEC': 202.513},
        'passes': [{'driver': 'LEC', 'passed': 'NOR', 'lap': 2, 'end': 202.513}],
    }
    return timing_payload


PANEL = """
const assert = require('node:assert/strict');
const [header, controls, body] = node('raceCharts').children;
const [positions, tyres, passes, summary, choice] = controls.children;
const jump = header.children[2], finish = header.children[3];
const cells = row => row.children.map(cell => cell.textContent);
"""


def test_pass_estimates_require_both_crossings_and_clear_on_rewind(race_payload):
    browser_state(race_payload, PANEL + """
        assert.equal(body.hidden, true);
        passes.click();
        action('seek', 'input', 202.512);
        const [table, events] = body.children[1].children;
        const log = events.children[1];
        const counter = table.children[0].children[1];
        assert.ok(counter.children.every(row => cells(row)[1] === 'N/A'));
        assert.equal(log.children[0].tagName, 'P');
        finish.click();
        assert.deepEqual(cells(counter.children[0]), ['LEC','1','0','+1']);
        assert.deepEqual(cells(counter.children[1]), ['NOR','0','1','-1']);
        assert.deepEqual(cells(counter.children[2]), ['HAM','N/A','N/A','N/A']);
        log.children[0].click();
        assert.equal(Number(node('seek').value), 202.513);
        assert.equal(log.children[0].tagName, 'BUTTON');
        action('seek', 'input', 202.512);
        assert.equal(log.children[0].tagName, 'P');
        assert.ok(counter.children.every(row => cells(row)[1] === 'N/A'));
    """)


def test_lap_navigation_stints_driver_selection_and_summary_sort(race_payload):
    race_payload['metadata']['session_code'] = 'S'
    race_payload['visible_codes'] = ['NOR', 'LEC']
    browser_state(race_payload, PANEL + """
        finish.click();
        const legend = body.children[2];
        assert.deepEqual(cells(legend), ['NORP2','LECP1']);
        choice.children[0].checked = true;
        choice.children[0].handlers.change();
        assert.equal(legend.children[1].hidden, true);
        choice.children[0].checked = false;
        choice.children[0].handlers.change();
        legend.children[1].click();
        assert.equal(legend.children[1].attrs['aria-pressed'], 'true');
        summary.click();
        const [head, records] = body.children[1].children[0].children;
        assert.equal(records.children.length, 2);
        assert.deepEqual(cells(records.children[0]).slice(0,5), ['LEC','3','2','1','+1']);
        head.children[0].children[3].children[0].click();
        assert.equal(cells(records.children[0])[0], 'NOR');
        tyres.click();
        const runs = () => body.children[2].children.find(strip => strip.children[0].textContent==='LEC').children[1];
        assert.deepEqual(cells(runs()), ['S · 2','M · 1']);
        jump.value = '2';
        jump.handlers.change();
        assert.equal(Number(node('seek').value), 200);
        assert.deepEqual(cells(runs()), ['S · 2']);
        positions.click();
        assert.deepEqual(cells(legend), ['NORP1','LECP1']);
        action('restart', 'click');
        assert.equal(body.hidden, true);
    """)


def test_unavailable_crossings_leave_replay_controls_intact(race_payload):
    del race_payload['race_analysis']
    state = browser_state(race_payload, """
        require('node:assert/strict').match(node('raceCharts').textContent, /unavailable/);
        action('seek','input',240);
    """)
    assert state['clock'] == '04:00'


def test_missing_position_data_retains_tyres_without_inventing_passes(race_payload):
    analysis = race_payload['race_analysis']
    analysis.update(pass_coverage=False, passes=[], coverage_start={})
    for row in analysis['laps']:
        row['position'] = None
    browser_state(race_payload, PANEL + """
        finish.click();
        assert.equal(body.hidden, true);
        tyres.click();
        assert.equal(body.hidden, false);
        assert.equal(body.children[2].children.length, 2);
        passes.click();
        const counter = body.children[1].children[0].children[0].children[1];
        assert.ok(counter.children.every(row => cells(row)[1] === 'N/A'));
        assert.ok(body.textContent.includes('Estimated passes · N/A'));
    """)
