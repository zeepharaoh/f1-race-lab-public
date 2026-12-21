(() => {
  'use strict';
  const data = JSON.parse(document.getElementById('replay-data').textContent);
  const el = id => document.getElementById(id);
  const metadata = data.metadata || {};
  const times = data.times || [];
  if (!times.length) {
    el('player').textContent = 'Recorded track positions are unavailable for this session.';
    el('player').className = 'error';
    return;
  }
  const duration = times[times.length - 1];
  const race = ['R', 'S'].includes(metadata.session_code);
  const qualifying = ['Q', 'SQ'].includes(metadata.session_code);
  const stagePrefix = metadata.session_code === 'SQ' ? 'SQ' : 'Q';
  const visible = new Set(data.visible_codes || data.drivers.map(driver => driver.code));
  const drivers = data.drivers;
  const finite = value => typeof value === 'number' && Number.isFinite(value);
  const initialTime = times.find((t,index)=>drivers.some(driver=>visible.has(driver.code)
    && finite(data.cars[driver.code]?.x?.[index]) && finite(data.cars[driver.code]?.y?.[index]))) ?? times[0];
  let selected = drivers.filter(driver => visible.has(driver.code)).slice(0, 1).map(driver => driver.code);
  let current = initialTime, playing = false, previous = null, lastUi = -Infinity;
  let showStops = false, gapMode = 'interval', showLabels = true;
  let selectedSegment = null, playbackStart = times[0], playbackEnd = duration;
  const timing = data.lap_timing || {};
  const lapRecords = (timing.records || []).filter(record => drivers.some(driver => driver.code === record.code)
    && finite(record.end) && finite(record.time) && record.time > 0 && record.valid === true);
  const stageBounds = new Map();
  for (const bounds of timing.segments || []) {
    if ([1,2,3].includes(bounds.segment) && finite(bounds.start) && finite(bounds.end)
      && bounds.start >= times[0] && bounds.end <= duration && bounds.end > bounds.start
      && !stageBounds.has(bounds.segment)) stageBounds.set(bounds.segment, bounds);
  }
  const canvas = el('track'), ctx = canvas.getContext('2d');
  const light = document.documentElement?.dataset.theme === 'light';
  const circuit = light
    ? {edge:'#8ca4e5', surface:'#fff', centre:'#8295ce', ink:'#0a0c15', halo:'#f2f5fc', focus:'#244aff'}
    : {edge:'#455884', surface:'#101423', centre:'#647cac', ink:'#f6f7ff', halo:'#101423', focus:'#8cafff'};
  let width = 600, height = 570;
  const fmt = (value, digits = 0) => finite(value) ? value.toFixed(digits) : 'N/A';
  function clock(seconds) {
    const whole = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(whole / 3600), minutes = Math.floor(whole % 3600 / 60), secs = whole % 60;
    return (hours ? hours + ':' + String(minutes).padStart(2, '0') : String(minutes).padStart(2, '0')) + ':' + String(secs).padStart(2, '0');
  }
  function lapTime(seconds) {
    if (!finite(seconds)) return 'N/A';
    const millis = Math.round(seconds * 1000);
    return Math.floor(millis / 60000) + ':' + String(Math.floor(millis % 60000 / 1000)).padStart(2,'0') + '.' + String(millis % 1000).padStart(3,'0');
  }
  lapRecords.sort((a,b)=>a.end-b.end);
  function completedTiming(t) {
    const values = new Map(drivers.map(driver => [driver.code,{best:null,last:null,stages:{}}]));
    for (const record of lapRecords) {
      if (record.end > t) break;
      const value = values.get(record.code);
      if ([1,2,3].includes(record.segment)) {
        const prior = value.stages[record.segment];
        if (!finite(prior) || record.time < prior) value.stages[record.segment] = record.time;
      }
      if (selectedSegment !== null && record.segment !== selectedSegment) continue;
      if (!finite(value.best) || record.time < value.best) value.best = record.time;
      if (!value.last || record.end > value.last.end) value.last = record;
    }
    return values;
  }
  function sampleIndex(t) {
    let low = 0, high = times.length - 1;
    while (low < high) {
      const mid = Math.ceil((low + high) / 2);
      if (times[mid] <= t) low = mid; else high = mid - 1;
    }
    return low;
  }
  function sample(car, field, index) { return car?.[field]?.[index] ?? null; }
  function gap(value, leader = false) {
    if (finite(value)) return value === 0 && leader ? 'LEADER' : '+' + value.toFixed(3);
    return typeof value === 'string' && value ? value : 'N/A';
  }
  function text(tag, content, className) {
    const node = document.createElement(tag);
    node.textContent = content;
    if (className) node.className = className;
    return node;
  }
  function color(driver) { return /^#[0-9a-f]{6}$/i.test(driver.color) ? driver.color : circuit.centre; }
  function tyre(compound) {
    const name = String(compound || 'UNKNOWN').toUpperCase();
    const values = {SOFT:['S','#ff5d6b'],MEDIUM:['M','#ffe171'],HARD:['H','#edf3f8'],INTERMEDIATE:['I','#50e7a0'],WET:['W','#6bb7ff']};
    return [...(values[name] || ['?','#a6b4c8']),name];
  }
  el('sessionTitle').textContent = [metadata.event, metadata.session].filter(Boolean).join(' · ') || 'Session replay';
  el('sessionDetail').textContent = [metadata.year, metadata.location, 'Recorded session'].filter(Boolean).join(' · ');
  el('driverCount').textContent = drivers.length + ' drivers';
  el('duration').textContent = clock(duration);
  el('seek').max = duration;
  el('coverage').textContent = 'Gaps are recorded timing updates. N/A means missing or stale data. Pit stops count recorded pit lane visits.';
  if (!race) {
    el('gapMode').hidden = true;
    el('gapMode').disabled = true;
    el('positionHeading').textContent = 'Rank';
    el('boardTitle').textContent = qualifying ? 'Qualifying lap times' : 'Practice lap times';
    el('gapHeading').textContent = qualifying ? stagePrefix + '1' : 'Best';
    el('backHeading').textContent = qualifying ? stagePrefix + '2' : 'Last valid';
    el('thirdTimingHeading').textContent = stagePrefix + '3';
    el('thirdTimingHeading').hidden = !qualifying;
    el('timingNote').hidden = false;
    el('timingNote').textContent = 'Best completed valid laps at the replay clock. Rank is calculated from lap times.';
    el('coverage').textContent = 'N/A means no completed valid lap is available yet. Deleted laps and pit laps are excluded. Unknown validity is excluded. Tyres and stops follow the replay clock.';
    if (timing.note) el('coverage').textContent += ' ' + timing.note;
    if (qualifying) {
      el('segmentControls').hidden = false;
      for (const segment of [1,2,3]) {
        const option = text('option', stagePrefix + segment + (stageBounds.has(segment) ? '' : ' unavailable'));
        option.value = String(segment);
        option.disabled = !stageBounds.has(segment);
        el('sessionSegment').append(option);
      }
      if (stageBounds.size < 3) el('timingNote').textContent += ' Unavailable stages have no recorded time boundaries.';
    }
  } else if (metadata.archived) {
    el('coverage').textContent = [metadata.position_definition, metadata.gap_definition, metadata.pit_definition].filter(Boolean).join(' ');
  }
  const limitations = metadata.limitations || metadata.warnings || [];
  const playbackNote = metadata.archived ? 'Car positions use recorded lap telemetry. Missing recordings leave gaps in playback.' : 'Car positions are approximate and sampled for playback. Gaps and telemetry update at their source frequency.';
  el('sourceNote').textContent = [metadata.attribution || metadata.source || 'OpenF1', playbackNote, ...limitations].join(' ');
  const rows = new Map();
  for (const driver of drivers) {
    const row = document.createElement('tr');
    const position = text('td', 'N/A');
    const driverCell = document.createElement('td');
    const button = text('button', driver.code, 'driver-button');
    button.style.setProperty('--team', color(driver));
    button.title = driver.name + ' · ' + driver.team;
    button.setAttribute('aria-label', 'Select ' + driver.code + ' telemetry');
    button.addEventListener('click', () => {
      if (selected.includes(driver.code)) selected = selected.filter(code => code !== driver.code);
      else { selected.push(driver.code); if (selected.length > 3) selected.shift(); }
      orderCars();renderUi(sampleIndex(current)); draw(sampleIndex(current));
    });
    driverCell.append(button);
    const ahead = text('td', 'N/A'), behind = text('td', 'N/A'), third = text('td', 'N/A'), strategy = document.createElement('td');
    third.hidden = !qualifying;
    row.append(position, driverCell, ahead, behind, third, strategy);
    rows.set(driver.code,{row,position,ahead,behind,third,strategy,button});
    el('leaderboard').append(row);
  }
  const trackX = data.track?.x || [], trackY = data.track?.y || [];
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  function bounds(x,y){
    if(finite(x)&&finite(y)){minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,y);maxY=Math.max(maxY,y);}
  }
  if(trackX.length)trackX.forEach((x,i)=>bounds(x,trackY[i]));
  else Object.values(data.cars).forEach(car=>(car.x||[]).forEach((x,i)=>bounds(x,car.y?.[i])));
  if(!finite(minX)){
    el('player').textContent='Recorded track positions are unavailable for this session.';
    el('player').className='error';return;
  }
  let projection = {scale:1,cx:0,cy:0};
  /* race charts */
  const updateRaceCharts = typeof setupRaceCharts === 'function' ? setupRaceCharts() : null;
  const road = document.createElement('canvas');
  const surface = road.getContext('2d');
  const shown = drivers.filter(driver=>visible.has(driver.code));
  let paintOrder = shown;
  function orderCars(){
    paintOrder = [...shown].sort((a,b)=>Number(selected.includes(a.code))-Number(selected.includes(b.code)));
  }
  orderCars();
  function xy(x,y) {
    return [(x-(minX+maxX)/2)*projection.scale+width/2, height/2-(y-(minY+maxY)/2)*projection.scale];
  }
  function resize() {
    const bounds = canvas.getBoundingClientRect();
    width = bounds.width; height = bounds.height;
    if(width<1||height<1)return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = road.width = Math.round(width*dpr);
    canvas.height = road.height = Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    surface.setTransform(dpr,0,0,dpr,0,0);
    projection.scale = Math.min((width-100)/Math.max(1,maxX-minX),(height-125)/Math.max(1,maxY-minY));
    paintCircuit();
    draw(sampleIndex(current));
  }
  function paintCircuit() {
    if(!trackX.length)return;
    surface.lineJoin='round';surface.lineCap='round';
    surface.beginPath();
    trackX.forEach((x,i) => {
      const p=xy(x,trackY[i]);
      if(i)surface.lineTo(...p);else surface.moveTo(...p);
    });
    surface.closePath();
    surface.shadowColor=light?'#16236a38':'#02040dc0';
    surface.shadowBlur=14;surface.shadowOffsetY=8;
    surface.lineWidth=18;surface.strokeStyle=light?'#6c86d1':'#263971';surface.stroke();
    surface.shadowColor='transparent';
    for (const [size,ink] of [[16,circuit.edge],[13,light?'#dae3ff':'#6378be'],[10,circuit.surface],[1,circuit.centre]]){
      surface.lineWidth=size;surface.strokeStyle=ink;surface.stroke();
    }
    const start = xy(trackX[0],trackY[0]);
    surface.fillStyle='#ff601d';surface.fillRect(start[0]-3,start[1]-7,6,14);
  }
  function draw(index) {
    if(!road.width||!road.height)return;
    ctx.clearRect(0,0,width,height);
    ctx.lineJoin='round'; ctx.lineCap='round';
    if(trackX.length)ctx.drawImage(road,0,0,width,height);
    let seen=0;
    const next=Math.min(index+1,times.length-1);
    const fraction=next===index?0:(current-times[index])/(times[next]-times[index]);
    paintOrder.forEach(driver=>{
      const car=data.cars[driver.code];
      let x=sample(car,'x',index),y=sample(car,'y',index);
      if(!finite(x)||!finite(y))return;
      const nx=sample(car,'x',next),ny=sample(car,'y',next);
      if(finite(nx)&&finite(ny)){x+=(nx-x)*fraction;y+=(ny-y)*fraction;}
      const p=xy(x,y),chosen=selected.includes(driver.code);
      seen++;
      ctx.beginPath();ctx.arc(...p,chosen?7:5,0,Math.PI*2);
      ctx.fillStyle=color(driver);ctx.fill();ctx.strokeStyle=chosen?circuit.ink:circuit.halo;ctx.lineWidth=chosen?2:1.5;ctx.stroke();
      ctx.beginPath();ctx.arc(p[0]-1.5,p[1]-2,chosen?2.3:1.4,0,Math.PI*2);
      ctx.fillStyle='#ffffffb0';ctx.fill();
      if(showLabels||chosen){
        ctx.font=(chosen?'750 ':'600 ')+'11px "DM Sans", sans-serif';ctx.lineWidth=4;ctx.strokeStyle=circuit.halo;
        ctx.strokeText(driver.code,p[0]+10,p[1]-8);ctx.fillStyle=chosen?circuit.focus:circuit.ink;ctx.fillText(driver.code,p[0]+10,p[1]-8);
      }
    });
    if(el('mapEmpty').hidden!==(seen>0))el('mapEmpty').hidden=seen>0;
  }
  function renderCards(index) {
    el('cards').replaceChildren();
    selected.forEach(code=>{
      const driver=drivers.find(item=>item.code===code),car=data.cars[code];
      const card=document.createElement('article');card.className='driver-card';card.style.setProperty('--team',color(driver));
      const name=document.createElement('div');name.className='card-name';name.append(text('strong',code),text('span',driver.name));card.append(name);
      const values=document.createElement('div');values.className='values';
      [['Speed',fmt(sample(car,'speed',index)),'km/h'],['Gear',fmt(sample(car,'gear',index)),''],['Lap',fmt(sample(car,'lap',index)),'']].forEach(([label,value,unit])=>{
        const box=document.createElement('div'),strong=text('strong',value);strong.append(text('small',' '+unit));box.append(text('label',label),strong);values.append(box);
      });card.append(values);
      const pedals=document.createElement('div');pedals.className='pedals';
      ['throttle','brake'].forEach(field=>{
        const value=sample(car,field,index),box=document.createElement('div'),bar=document.createElement('div'),fill=document.createElement('i');
        box.append(text('label',field+' '+(finite(value)?Math.round(value)+'%':'N/A')));bar.className='meter '+field;fill.style.width=Math.max(0,Math.min(100,value||0))+'%';bar.append(fill);box.append(bar);pedals.append(box);
      });card.append(pedals);
      const drs=sample(car,'drs',index),compound=sample(car,'compound',index),age=sample(car,'age',index);
      const detail=text('div',[compound||'Tyre N/A',finite(age)?Math.round(age)+' laps':'Age N/A',finite(drs)?'DRS '+([10,12,14].includes(drs)?'on':'off'):'DRS N/A'].join(' · '),'muted');
      card.append(detail);el('cards').append(card);
    });
  }
  // Race control and pit markers share the seek bar's range and clock.
  const messages = (data.race_control || []).filter(m=>finite(m.t) && m.message).sort((a,b)=>a.t-b.t);
  const weatherFeed = (data.weather || []).filter(w=>finite(w.t)).sort((a,b)=>a.t-b.t);
  const markers = [];
  const kinds = {'safety':'Safety car / VSC','red-flag':'Red flag','caution':'Yellow flag','pit':'Pit lane'};
  for(const entry of messages){
    const flag = String(entry.flag || '').toUpperCase();
    const message = String(entry.message).toUpperCase();
    let kind;
    if(flag==='RED' || /\bRED FLAG\b/.test(message))kind='red-flag';
    else if(/\b(VSC|SAFETY CAR)\b/.test(message) || entry.category==='SafetyCar')kind='safety';
    else if(flag.includes('YELLOW') || /\bYELLOW FLAG\b/.test(message))kind='caution';
    if(kind)markers.push({kind,t:entry.t,label:entry.message});
  }
  for(const lap of data.race_analysis?.laps || []){
    if(visible.has(lap.code) && finite(lap.pit_in)){
      markers.push({kind:'pit',t:lap.pit_in,label:lap.code+' · Pit entry · Lap '+lap.lap});
    }
  }
  // Other sessions can have pit observations without a lap crossing table.
  if(!markers.some(event=>event.kind==='pit')){
    for(const driver of shown){
      const car = data.cars[driver.code];
      if(!car)continue;
      for(let i=1;i<times.length;i++){
        const entry = car.in_pit?.[i]===true && car.in_pit[i-1]===false;
        const visit = !metadata.archived && finite(car.stops?.[i-1]) && car.stops[i]>car.stops[i-1];
        if(entry||visit)markers.push({kind:'pit',t:times[i],label:driver.code+(entry?' · Pit entry':' · Pit visit')});
      }
    }
  }
  markers.sort((a,b)=>a.t-b.t);
  let timeline = [], rangeMessages = [], lastCount = -1;
  function after(feed,t,field='t'){
    let low=0,high=feed.length;
    while(low<high){
      const mid=Math.floor((high+low)/2);
      if(feed[mid][field]<=t)low=mid+1;else high=mid;
    }
    return low;
  }
  function jumpToEvent(t){
    if(!finite(t))return;
    setPlaying(false);seek(t);
  }
  function setupEvents(){
    const inRange=event=>event.t>=playbackStart && event.t<=playbackEnd;
    timeline=markers.filter(inRange);
    rangeMessages=messages.filter(inRange);
    lastCount=-1;
    el('events').hidden=!timeline.length;
    el('eventLog').hidden=!rangeMessages.length;
    el('eventTicks').replaceChildren();
    el('eventLegend').replaceChildren();
    const prompt=text('option','Jump to event');
    prompt.value='';
    el('eventJump').replaceChildren(prompt);
    for(const [kind,label] of Object.entries(kinds)){
      if(timeline.some(entry=>entry.kind===kind))el('eventLegend').append(text('span',label,kind));
    }
    timeline.forEach((entry,index)=>{
      const label=clock(entry.t)+' · '+entry.label;
      const option=text('option',label);
      option.value=String(index);
      el('eventJump').append(option);
      const tick=text('button','',entry.kind);
      tick.title=label;
      tick.setAttribute('aria-label',label);
      tick.tabIndex=-1;
      tick.style.left=(100*(entry.t-playbackStart)/Math.max(.001,playbackEnd-playbackStart))+'%';
      tick.addEventListener('click',()=>jumpToEvent(entry.t));
      el('eventTicks').append(tick);
    });
  }
  el('eventJump').addEventListener('change',event=>{
    if(event.target.value!=='')jumpToEvent(timeline[Number(event.target.value)]?.t);
    event.target.value='';
  });
  el('previousEvent').addEventListener('click',()=>jumpToEvent(timeline[after(timeline,current-.001)-1]?.t));
  el('nextEvent').addEventListener('click',()=>jumpToEvent(timeline[after(timeline,current)]?.t));
  function refreshEvents(){
    el('previousEvent').disabled=!timeline.length||current<=timeline[0].t;
    el('nextEvent').disabled=!timeline.length||current>=timeline[timeline.length-1].t;
    const count=after(rangeMessages,current);
    if(count===lastCount)return;
    const latest=rangeMessages[count-1];
    el('raceMessage').textContent=latest?clock(latest.t)+' · '+latest.message:'Recorded session positions';
    el('raceMessage').style.borderLeft=latest?.flag==='RED'?'3px solid #ff5d6b':latest?.flag?.includes('YELLOW')?'3px solid #e6ad19':'3px solid var(--blue)';
    el('messageCount').textContent='· '+count;
    const list=el('pastEvents');
    if(count<lastCount||lastCount<1){
      list.replaceChildren();
      lastCount=0;
    }
    for(let i=lastCount;i<count;i++){
      const message=rangeMessages[i];
      const button=text('button','');
      button.append(text('time',clock(message.t)),text('span',message.message));
      button.addEventListener('click',()=>jumpToEvent(message.t));
      list.prepend(button);
    }
    if(!count)list.append(text('p','No messages yet.','muted'));
    lastCount=count;
  }
  setupEvents();
  let uiSample = '', weatherIndex = -1, order = '';
  function renderUi(index) {
    el('clock').textContent=clock(current);el('elapsed').textContent=clock(current);el('seek').value=current;
    refreshEvents();
    if(updateRaceCharts)updateRaceCharts(current,selected);
    const weatherEnd=after(weatherFeed,current);
    if(weatherEnd!==weatherIndex){
      weatherIndex=weatherEnd;
      const weather=weatherFeed[weatherEnd-1];
      el('mapCaption').textContent=weather?[
        finite(weather.air_temperature)?'Air '+weather.air_temperature+'°C':null,
        finite(weather.track_temperature)?'Track '+weather.track_temperature+'°C':null,
        weather.rainfall===1?'Rain reported':weather.rainfall===0?'Dry':null
      ].filter(Boolean).join(' · '):'Recorded positions · interpolated playback';
    }
    const nextTiming=race?0:after(lapRecords,current,'end');
    const nextSample=[index,nextTiming,selectedSegment,gapMode,showStops,...selected].join('|');
    if(nextSample===uiSample)return;
    uiSample=nextSample;
    const lapValues = race ? null : completedTiming(current);
    const ordered=[...drivers].sort((a,b)=>{
      const pa=race?sample(data.cars[a.code],'position',index):lapValues.get(a.code).best;
      const pb=race?sample(data.cars[b.code],'position',index):lapValues.get(b.code).best;
      return (finite(pa)?pa:Infinity)-(finite(pb)?pb:Infinity)||drivers.indexOf(a)-drivers.indexOf(b);
    });
    const laps=ordered.map(driver=>sample(data.cars[driver.code],'lap',index)).filter(finite);
    el('lapLabel').textContent=race&&laps.length?'Lap '+Math.max(...laps)+(metadata.total_laps?' / '+metadata.total_laps:''):'Recorded session';
    ordered.forEach((driver,rank)=>{
      const car=data.cars[driver.code],nodes=rows.get(driver.code);
      const values = lapValues?.get(driver.code);
      const pos=race?sample(car,'position',index):(finite(values.best)?rank+1:null);
      nodes.position.textContent=fmt(pos);nodes.row.classList.toggle('selected',selected.includes(driver.code));nodes.row.classList.toggle('filtered',!visible.has(driver.code));
      nodes.button.setAttribute('aria-pressed',String(selected.includes(driver.code)));
      nodes.ahead.textContent=race?(pos===1?'LEADER':gap(sample(car,gapMode==='leader'?'leader':'ahead',index))):lapTime(qualifying?values.stages[1]:values.best);
      nodes.behind.textContent=race?(gapMode==='interval'?gap(sample(car,'behind',index)):' '):lapTime(qualifying?values.stages[2]:values.last?.time);
      nodes.third.textContent=qualifying?lapTime(values.stages[3]):'N/A';
      nodes.behind.hidden=race&&gapMode==='leader';
      [nodes.ahead,nodes.behind,nodes.third].forEach((node,i)=>node.classList.toggle('active-segment',qualifying&&selectedSegment===i+1));
      nodes.strategy.replaceChildren();
      if(showStops){
        const count=sample(car,'stops',index),lap=sample(car,'last_stop_lap',index);
        nodes.strategy.textContent=finite(count)?String(count)+(finite(lap)?' · L'+lap:''):'N/A';
      } else {
        const compound=sample(car,'compound',index),age=sample(car,'age',index),[letter,tint,full]=tyre(compound);
        const badge=text('span',letter,'tyre');badge.style.color=tint;badge.title=full;nodes.strategy.append(badge,text('span',finite(age)?String(Math.round(age)):'N/A','age'));
      }
    });
    const newOrder=ordered.map(driver=>driver.code).join(',');
    if(newOrder!==order){
      for(const driver of ordered)el('leaderboard').append(rows.get(driver.code).row);
      order=newOrder;
    }
    renderCards(index);
  }
  function seek(t) {current=Math.max(playbackStart,Math.min(playbackEnd,t));renderUi(sampleIndex(current));draw(sampleIndex(current));}
  function startTime() { return selectedSegment === null ? initialTime : playbackStart; }
  function togglePlaying() { if (!playing && current >= playbackEnd) seek(startTime()); setPlaying(!playing); }
  el('sessionSegment').addEventListener('change',event=>{
    const segment=event.target.value==='all'?null:Number(event.target.value);
    if (segment!==null&&!stageBounds.has(segment)) {el('sessionSegment').value=selectedSegment===null?'all':String(selectedSegment);return;}
    selectedSegment=segment;
    const bounds=stageBounds.get(segment);
    playbackStart=bounds?bounds.start:times[0];playbackEnd=bounds?bounds.end:duration;
    el('seek').min=playbackStart;el('seek').max=playbackEnd;el('duration').textContent=clock(playbackEnd);
    el('timingNote').textContent='Best completed valid laps at the replay clock. Rank uses '+(segment===null?'all qualifying laps.':stagePrefix+segment+' laps.');
    if (stageBounds.size<3) el('timingNote').textContent+=' Unavailable stages have no recorded time boundaries.';
    [el('gapHeading'),el('backHeading'),el('thirdTimingHeading')].forEach((node,i)=>node.classList.toggle('active-segment',segment===i+1));
    setupEvents();setPlaying(false);seek(startTime());
  });
  let queued = false;
  function scheduleFrame(){
    if(queued||document.hidden||!playing)return;
    queued=true;
    requestAnimationFrame(animate);
  }
  function setPlaying(value){
    playing=value;previous=null;
    el('play').textContent=playing?'Pause':'Play';
    el('play').setAttribute('aria-label',playing?'Pause replay':'Play replay');
    scheduleFrame();
  }
  el('play').addEventListener('click',togglePlaying);
  el('restart').addEventListener('click',()=>{setPlaying(false);seek(startTime());});
  el('back').addEventListener('click',()=>seek(current-10));el('forward').addEventListener('click',()=>seek(current+10));
  el('seek').addEventListener('input',event=>seek(Number(event.target.value)));
  el('strategy').addEventListener('click',()=>{showStops=!showStops;el('strategy').textContent=showStops?'Show tyres':'Show pit stops';el('strategy').setAttribute('aria-pressed',String(showStops));el('strategyHeading').textContent=showStops?'Stops · last lap':'Tyre · age';renderUi(sampleIndex(current));});
  el('gapMode').addEventListener('change',event=>{gapMode=event.target.value;el('gapHeading').textContent=gapMode==='leader'?'To leader':'Ahead';el('backHeading').hidden=gapMode==='leader';renderUi(sampleIndex(current));});
  el('labels').addEventListener('change',event=>{showLabels=event.target.checked;draw(sampleIndex(current));});
  document.addEventListener('keydown',event=>{
    if(event.ctrlKey||event.metaKey||event.altKey||['INPUT','SELECT'].includes(event.target.tagName))return;
    if(event.code==='Space' && ['BUTTON','SUMMARY'].includes(event.target.tagName))return;
    if(event.code==='ArrowUp'||event.code==='ArrowDown'){
      event.preventDefault();
      const speed=el('speed');
      speed.selectedIndex=Math.min(speed.options.length-1,Math.max(0,speed.selectedIndex+(event.code==='ArrowUp'?1:-1)));
    }
    if(event.code==='Space'){event.preventDefault();togglePlaying();}
    if(event.code==='ArrowLeft'){event.preventDefault();seek(current-10);}
    if(event.code==='ArrowRight'){event.preventDefault();seek(current+10);}
  });
  new ResizeObserver(resize).observe(canvas);
  document.fonts?.ready.then(()=>draw(sampleIndex(current)));
  document.addEventListener('visibilitychange',()=>{
    previous=null;
    scheduleFrame();
  });
  function animate(now){
    queued=false;
    if(playing&&!document.hidden){
      if(previous!==null)current=Math.min(playbackEnd,current+Math.min((now-previous)/1000,.25)*Number(el('speed').value));
      const index=sampleIndex(current);draw(index);
      if(now-lastUi>150){renderUi(index);lastUi=now;}
      if(current>=playbackEnd){setPlaying(false);renderUi(index);}
    }
    if(playing&&!document.hidden){previous=now;scheduleFrame();}
  }
  resize();renderUi(sampleIndex(current));
})();
