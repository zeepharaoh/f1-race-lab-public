// Runs inside the replay player, sharing its clock, filters and driver choices.
function setupRaceCharts() {
  const panel = el('raceCharts');
  if (!panel || !race) return () => {};
  const analysis = data.race_analysis;
  if (!analysis?.laps?.length) {
    panel.append(text('p', 'Lap-by-lap analysis is unavailable for this recording.', 'note'));
    return () => {};
  }

  const field = drivers.filter(driver => visible.has(driver.code));
  const laps = analysis.laps.filter(row => finite(row.end) && row.end >= 0 && row.lap > 0);
  const passes = analysis.passes || [];
  const firstCrossing = new Map();
  for (const row of laps) {
    if (!firstCrossing.has(row.lap)) firstCrossing.set(row.lap, row.end);
  }
  const lapNumbers = [...firstCrossing.keys()].sort((a,b) => a-b);
  const lastLap = lapNumbers.at(-1);
  const coverage = analysis.coverage_start || {};
  const formatChange = value => value > 0 ? '+' + value : String(value);
  let liveRows = [], passList = [], highlights = [];
  let active = 'Positions', lapCount = 0, signature = '';
  let lastTime = 0, selection = [];

  function jump(seconds) {
    setPlaying(false);
    seek(seconds);
  }

  const header = text('div', '', 'rc-header');
  const label = text('span', '', 'rc-stamp');
  const go = text('select', '');
  go.setAttribute('aria-label', 'Jump to the first recorded finish of a lap');
  const prompt = text('option', 'Jump to lap');
  prompt.value = '';
  go.append(prompt);
  for (const lap of lapNumbers) {
    const option = text('option', 'Lap ' + lap);
    option.value = String(lap);
    go.append(option);
  }
  go.addEventListener('change', () => {
    const seconds = firstCrossing.get(Number(go.value));
    if (finite(seconds)) jump(seconds);
    go.value = '';
  });
  const finish = text('button', 'Race end');
  finish.addEventListener('click', () => jump(duration));
  header.append(text('h2', 'Race analysis', 'title'), label, go, finish);

  const controls = text('div', '', 'rc-controls');
  const choice = text('label', '', 'rc-choice');
  const only = document.createElement('input');
  only.type = 'checkbox';
  only.addEventListener('change', () => update(lastTime, selection));
  choice.append(only, text('span', 'Selected only'));
  const buttons = new Map();
  const body = text('div', '', 'rc-body');
  for (const name of ['Positions', 'Tyres', 'Overtakes', 'Summary']) {
    const button = text('button', name);
    button.setAttribute('aria-pressed', String(active === name));
    button.addEventListener('click', () => {
      if (active === name) return;
      buttons.get(active).setAttribute('aria-pressed', 'false');
      active = name;
      button.setAttribute('aria-pressed', 'true');
      body.replaceChildren(...sections.get(active));
      paint();
    });
    controls.append(button);
    buttons.set(name, button);
  }
  controls.append(choice);
  panel.append(header, controls, body);

  const plot = document.createElement('canvas');
  plot.className = 'rc-plot';
  plot.setAttribute('role', 'img');
  const pen = plot.getContext('2d');
  const legend = text('div', '', 'rc-legend');
  const legendItems = new Map();
  const readout = text('span', '', 'rc-stamp');
  const palette = light ? ['#2146e2','#b54100','#007e75'] : ['#91b6ff','#ff9959','#69ead6'];
  const ink = light ? '#52596a' : '#acb4c9';
  const positionHelp = text('p',
    'Choose up to three drivers. Move over a lap to inspect it or tap to jump. Gaps in a line mean a missing position.', 'muted');
  positionHelp.append(readout);
  for (const driver of field) {
    const button = text('button', '', 'rc-driver');
    const value = text('span', '');
    button.append(text('strong', driver.code), value);
    button.setAttribute('aria-label', 'Compare ' + driver.code);
    button.title = [driver.name, driver.team].filter(Boolean).join(' · ');
    button.addEventListener('click', () => rows.get(driver.code).button.click());
    legendItems.set(driver.code, {button, value});
    legend.append(button);
  }

  let plotWidth = 0, plotHeight = 0, hoverLap = null, axisEnd = 1;
  const left = 35, topY = 18, right = 18, bottom = 32;
  function pointX(lap) {
    return left + (lap-1) * (plotWidth-left-right) / Math.max(1,axisEnd-1);
  }
  function showLap(event) {
    if (!lapCount || plotWidth <= left+right) return;
    const lap = Math.round(1 + (event.offsetX-left) * (axisEnd-1) / (plotWidth-left-right));
    const next = Math.min(lapCount, Math.max(1,lap));
    if (next !== hoverLap) {
      hoverLap = next;
      drawPositions();
    }
  }
  plot.addEventListener('pointermove', showLap);
  plot.addEventListener('pointerleave', () => {
    hoverLap = null;
    drawPositions();
  });
  plot.addEventListener('click', event => {
    showLap(event);
    const seconds = firstCrossing.get(hoverLap);
    hoverLap = null;
    if (finite(seconds)) jump(seconds);
    drawPositions();
  });
  new ResizeObserver(() => {
    if (active === 'Positions') drawPositions();
  }).observe(plot);

  function drawPositions() {
    const bounds = plot.getBoundingClientRect();
    const scale = Math.min(2, window.devicePixelRatio || 1);
    plotWidth = bounds.width;
    plotHeight = bounds.height;
    if (!plotWidth || !plotHeight) return;
    if (plot.width !== Math.round(plotWidth*scale) || plot.height !== Math.round(plotHeight*scale)) {
      plot.width = Math.round(plotWidth*scale);
      plot.height = Math.round(plotHeight*scale);
    }
    pen.setTransform(scale,0,0,scale,0,0);
    pen.clearRect(0,0,plotWidth,plotHeight);
    const places = Math.max(2,drivers.length);
    const y = position => topY + (position-1)*(plotHeight-topY-bottom)/(places-1);
    axisEnd = Math.min(lastLap,Math.max(5,lapCount));
    const tick = Math.max(1,Math.ceil(axisEnd*48/plotWidth));
    pen.fillStyle = ink;
    pen.font = '11px Menlo, monospace';
    pen.textAlign = 'left';
    pen.textBaseline = 'middle';
    pen.lineWidth = 1;
    pen.shadowBlur = 0;
    for (let rank=1; rank<=places; rank++) {
      if (rank!==1 && rank!==places && (rank%5!==0 || places-rank<2)) continue;
      pen.fillText('P'+rank, 2, y(rank));
      pen.strokeStyle = light ? '#dce0ea' : '#282d40';
      pen.beginPath(); pen.moveTo(left,y(rank)); pen.lineTo(plotWidth-right,y(rank)); pen.stroke();
    }
    pen.textAlign = 'center';
    for (let lap=1; lap<=axisEnd; lap++) {
      if (lap!==1 && lap!==axisEnd && ((lap-1)%tick || lap+tick>axisEnd)) continue;
      pen.fillText('L'+lap,pointX(lap),plotHeight-12);
    }
    if (hoverLap !== null) {
      pen.strokeStyle = ink;
      pen.beginPath(); pen.moveTo(pointX(hoverLap),topY);
      pen.lineTo(pointX(hoverLap),plotHeight-bottom); pen.stroke();
    }
    const ordered = [...liveRows].sort((a,b) => Number(a.highlight)-Number(b.highlight));
    for (const item of ordered) {
      const {driver, points, highlight, tint} = item;
      const chip = legendItems.get(driver.code);
      const focus = hoverLap === null ? points.at(-1) : points.find(row => row.lap===hoverLap);
      chip.value.textContent = focus ? 'P'+focus.position : '–';
      pen.lineWidth = highlight ? 3.2 : 1.65;
      pen.lineJoin = 'round';
      pen.lineCap = 'round';
      pen.strokeStyle = tint;
      pen.globalAlpha = highlight ? 1 : (highlights.length ? .46 : .85);
      pen.shadowColor = tint;
      pen.shadowBlur = highlight ? 5 : 0;
      pen.beginPath();
      let previousLap = null;
      for (const point of points) {
        const x = pointX(point.lap), pos = y(point.position);
        if (previousLap === null || previousLap+1!==point.lap) pen.moveTo(x,pos);
        pen.lineTo(x,pos);
        previousLap = point.lap;
      }
      pen.stroke();
      pen.shadowBlur = 0;
      if (focus) {
        pen.beginPath();
        pen.arc(pointX(focus.lap),y(focus.position),highlight ? 4.5 : 2.8,0,2*Math.PI);
        pen.fillStyle = tint;
        pen.fill();
        pen.lineWidth = 1.25;
        pen.strokeStyle = circuit.surface;
        pen.stroke();
      }
    }
    pen.globalAlpha = 1;
    readout.textContent = hoverLap === null ? 'Latest recorded positions' : 'Lap ' + hoverLap;
    plot.setAttribute('aria-label','Driver positions by completed lap. '+readout.textContent+'. Values in the driver buttons and summary.');
  }

  const tyreBody = text('div', '', 'rc-stints');
  const tyreKey = text('div', '', 'rc-tyre-key');
  for (const name of ['Soft','Medium','Hard','Intermediate','Wet']) {
    const [letter, tint] = tyre(name);
    const key = text('span', letter, 'tyre');
    key.style.color = tint;
    const label = text('span', '');
    label.append(key, text('span', name));
    tyreKey.append(label);
  }

  function drawStints() {
    const ordered = [...liveRows].sort((a,b) => (a.position ?? Infinity)-(b.position ?? Infinity));
    const strips = [];
    for (const {driver, laps, highlight} of ordered) {
      if (!laps.length) continue;
      const strip = text('div', '', 'rc-strip');
      const lane = text('div', '', 'rc-lane');
      const name = text('strong', driver.code);
      if (highlight) name.className = 'rc-accent';
      const runs = [];
      for (const row of laps) {
        const run = runs.at(-1);
        if (run && run.last.lap+1 === row.lap && run.last.compound === row.compound
            && run.last.stint === row.stint && !finite(row.pit_out) && !finite(run.last.pit_in)) {
          run.last = row;
        } else {
          runs.push({first:row, last:row});
        }
      }
      for (const {first,last} of runs) {
        const [letter, tint, compound] = tyre(first.compound);
        const count = last.lap-first.lap+1;
        const segment = text('span', letter + ' · ' + count, 'rc-segment');
        segment.style.setProperty('--tyre',tint);
        segment.style.left = (first.lap-1)*100/lapCount + '%';
        segment.style.width = count*100/lapCount + '%';
        const age = finite(last.age) ? ' · Tyre age ' + last.age : '';
        segment.title = driver.code + ' · ' + compound + ' · Laps ' + first.lap + ' to ' + last.lap + age;
        segment.setAttribute('role','img');
        segment.setAttribute('aria-label',segment.title);
        lane.append(segment);
      }
      strip.append(name,lane,text('span','L'+laps.at(-1).lap,'muted'));
      strips.push(strip);
    }
    tyreBody.replaceChildren(...strips);
  }

  function makeTable(columns, name, initial, descending) {
    const box = text('div', '', 'rc-scroll');
    box.tabIndex = 0;
    const table = document.createElement('table');
    table.setAttribute('aria-label', name);
    const head = document.createElement('thead');
    const line = document.createElement('tr');
    const records = document.createElement('tbody');
    const headings = [];
    let sort = initial;
    for (const [field,title] of columns) {
      const cell = document.createElement('th');
      const button = text('button', title);
      button.addEventListener('click', () => {
        descending = field===sort ? !descending : !['code','position','best','worst'].includes(field);
        sort = field;
        render();
      });
      headings.push(cell);
      cell.append(button);
      line.append(cell);
    }
    head.append(line);
    table.append(head,records);
    box.append(table);
    function render() {
      headings.forEach((head,i) => head.setAttribute('aria-sort',
        columns[i][0] === sort ? (descending ? 'descending' : 'ascending') : 'none'));
      const sorted = [...liveRows].sort((a,b) => {
        if (a[sort]==null || b[sort]==null) return Number(a[sort]==null)-Number(b[sort]==null);
        const delta = sort==='code' ? a.code.localeCompare(b.code) : a[sort]-b[sort];
        return (descending ? -delta : delta) || a.code.localeCompare(b.code);
      });
      const lines = [];
      for (const row of sorted) {
        const line = document.createElement('tr');
        if (row.highlight) line.className = 'rc-selected';
        for (const [field] of columns) {
          const value = row[field];
          const change = ['gain','net'].includes(field);
          const cell = text('td',value == null ? 'N/A' : change ? formatChange(value) : String(value));
          if (field==='code') cell.style.setProperty('--team',row.tint);
          if (change && value) cell.className = value > 0 ? 'rc-accent' : 'rc-loss';
          line.append(cell);
        }
        lines.push(line);
      }
      records.replaceChildren(...lines);
    }
    return {box, render};
  }

  const summary = makeTable([
    ['code','Driver'],['lap','Lap'],['first','First pos.'],['position','Last pos.'],['gain','Gain'],
    ['best','Best'],['worst','Worst'],['led','Led'],['stops','Pit visits']
  ],'Race summary','position',false);
  const counter = makeTable([['code','Driver'],['made','Made'],['lost','Suffered'],['net','Net']],
    'Estimated overtakes','made',true);
  const log = text('div','','rc-log');
  const logTitle = text('strong','Estimated passes');
  const overview = text('div','','rc-passes');
  const events = text('div','','rc-events');
  events.append(logTitle,log);
  overview.append(counter.box,events);
  const passNote = text('p', analysis.pass_coverage
    ? 'Estimates compare consecutive lap-end positions across the field. Pit laps, non-green laps and final recorded laps are excluded. Passes reversed within a lap are missed. N/A means no eligible comparison yet.'
    : 'This recording lacks the timing or track status needed to estimate overtakes reliably.', 'muted');
  function drawPasses() {
    counter.render();
    const codes = new Set(liveRows.map(row=>row.code));
    const items = [];
    for (const event of passList) {
      if (!codes.has(event.driver) && !codes.has(event.passed)) continue;
      const action = text('button','');
      action.append(text('span','L'+event.lap,'rc-stamp'),text('strong',event.driver+' over '+event.passed),
        text('span',clock(event.end),'muted'));
      action.title = 'Jump to the later crossing of these drivers';
      action.addEventListener('click',()=>jump(event.end));
      items.push(action);
    }
    logTitle.textContent = 'Estimated passes · ' + (liveRows.some(row => row.made !== null) ? items.length : 'N/A');
    if (!items.length) items.push(text('p','No passes to display at this point.', 'muted'));
    log.replaceChildren(...items.reverse());
  }

  const sections = new Map([
    ['Positions', [positionHelp,plot,legend]],
    ['Tyres', [text('p','Bars show compound and completed laps per run. Blank space means no recorded lap. Hover for lap ranges and tyre age.','muted'),tyreKey,tyreBody]],
    ['Overtakes',[passNote,overview]],
    ['Summary',[text('p','Gain compares the first and latest recorded positions for each driver. Led counts laps completed in first place. Pit visits include drive-throughs. Select a heading to sort.','muted'),summary.box]]
  ]);
  body.append(...sections.get(active));
  const status = text('p','','rc-status');
  panel.append(status);

  function paint() {
    const empty = !liveRows.some(row => row.laps.length);
    const missing = (active==='Positions' || active==='Summary') && !liveRows.some(row => row.points.length);
    body.hidden = empty || missing;
    status.hidden = !body.hidden;
    if (body.hidden) {
      status.textContent = empty ? 'Play or jump to a completed lap to see the analysis.' : 'No positions recorded yet for these drivers.';
    }
    if (active === 'Positions') {
      for (const chip of legendItems.values()) {
        chip.button.hidden = true;
        chip.value.textContent = '';
      }
      for (const item of liveRows) {
        const {button} = legendItems.get(item.code);
        button.hidden = false;
        button.setAttribute('aria-pressed',String(item.highlight));
        button.style.setProperty('--team',item.tint);
      }
      drawPositions();
    } else if (active === 'Tyres') drawStints();
    else if (active === 'Overtakes') drawPasses();
    else summary.render();
  }

  function completed(records,t) {
    let low = 0, high = records.length;
    while (low < high) {
      const middle = Math.floor((low+high)/2);
      if (records[middle].end <= t) low = middle+1;
      else high = middle;
    }
    return low;
  }

  function update(t, picked) {
    lastTime = t;
    selection = picked;
    const end = completed(laps,t);
    const passEnd = completed(passes,t);
    highlights = picked.filter(code => visible.has(code));
    only.disabled = !highlights.length;
    if (only.disabled) only.checked = false;
    const focus = only.checked && !only.disabled;
    const index = sampleIndex(t);
    const stops = field.map(driver => sample(data.cars[driver.code],'stops',index));
    const next = [end,passEnd,focus,highlights.join(','),stops.join(',')].join('|');
    if (next === signature) return;
    signature = next;
    hoverLap = null;
    const completedByDriver = new Map(field.map(driver => [driver.code,[]]));
    lapCount = 0;
    for (let i=0; i<end; i++) {
      const lap = laps[i];
      completedByDriver.get(lap.code)?.push(lap);
      lapCount = Math.max(lapCount,lap.lap);
    }
    label.textContent = 'Completed ' + lapCount + ' / ' + lastLap;
    passList = passes.slice(0,passEnd);
    liveRows = [];
    field.forEach((driver,i) => {
      const code = driver.code;
      const highlight = highlights.includes(code);
      if (focus && !highlight) return;
      const tint = highlight ? palette[highlights.indexOf(code)] : color(driver);
      const history = completedByDriver.get(code);
      const points = history.filter(row => finite(row.position) && row.position > 0);
      const positions = points.map(row=>row.position);
      const first = positions[0], position = positions.at(-1);
      const eligible = analysis.pass_coverage && (finite(coverage[code]) ? coverage[code]<=t : !analysis.coverage_start && points.length>=2);
      const made = eligible ? passList.filter(event=>event.driver===code).length : null;
      const lost = eligible ? passList.filter(event=>event.passed===code).length : null;
      liveRows.push({code,driver,highlight,tint,laps:history,points,first,position,
        lap:points.at(-1)?.lap, gain:positions.length>1 ? first-position : null,
        best:points.length ? Math.min(...positions) : null, worst:points.length ? Math.max(...positions) : null,
        led:points.length ? positions.filter(x=>x===1).length : null, stops:stops[i],
        made,lost,net:eligible ? made-lost : null});
    });
    paint();
  }
  return update;
}
