/* Public league board. All persisted strings are escaped before rendering. */
const $ = (selector) => document.querySelector(selector);
const escapeHTML = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = (value, options = {}) => new Intl.DateTimeFormat('en-GB', {timeZone:'UTC', ...options}).format(new Date(value));
const date = (value) => fmt(value, {day:'numeric',month:'short'});
const time = (value) => fmt(value, {hour:'2-digit',minute:'2-digit',hour12:false});
let data, busy = false;
let division = '', round = '', query = '', calendarView = false;
let month = new Date(Date.UTC(new Date().getUTCFullYear(), new Date().getUTCMonth(), 1));
const labels = {confirmed:'Confirmed',disputed:'Under review',score_submitted:'Awaiting confirmation',played_awaiting_score:'Awaiting score',event_cancelled:'Being rescheduled',missed:'Date not confirmed',unorganised:'Date to be agreed',planning:'Planning',planned:'Scheduled',scheduled:'Date to be agreed'};
const played = (f) => ['confirmed','disputed','score_submitted','played_awaiting_score'].includes(f.status);
const view = () => ['standings','results','fixtures','rulebook','trophy-room','leaderboard'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'standings';
const heading = (eyebrow,title,copy) => `<div class="heading"><div><p class="eyebrow">${eyebrow}</p><h2>${title}</h2></div><p>${copy}</p></div>`;
const clanLogo = (name) => data.clan_logos?.[name] ? `<img class="clan-logo" src="${escapeHTML(data.clan_logos[name])}" alt="" loading="lazy">` : '';
const clan = (name) => `<span class="clan-identity">${clanLogo(name)}${escapeHTML(name)}</span>`;
const empty = (text) => `<p class="empty">${text}</p>`;

async function refresh() {
  if (busy) return;
  busy = true;
  $('#refresh').disabled = true;
  try {
    const response = await fetch('/api/league' + (periodQuery ? '?' + periodQuery : ''), {cache:'no-store', signal:AbortSignal.timeout(12000)});
    if (!response.ok) throw new Error('unavailable');
    const incoming = await response.json();
    data = incoming;
    $('#error').hidden = true;
    $('#sync').textContent = `${data.source === 'live' ? 'League data' : 'Configured schedule · live match data not connected'} · Updated ${time(data.updated_at)} UTC`;
    $("#sync").dataset.state = data.source === "live" ? "live" : "waiting";
    render();
  } catch {
    $('#sync').dataset.state = 'error';
    $('#error').hidden = false;
    $('#error').textContent = data ? 'Could not refresh. Showing the last successfully loaded report. Use Refresh to try again; if your entry challenge has expired, reload this page.' : 'The league report could not be loaded. Try Refresh, or reload this page to renew your entry challenge.';
    $('#sync').textContent = data ? 'Connection interrupted · report may be out of date' : 'League data unavailable';
    if (!data) $('#content').innerHTML = empty('Waiting for a league report.');
  } finally {
    busy = false;
    $('#refresh').disabled = false;
  }
}

function standings(divisions = data.divisions, archive = false) {
  return (archive ? '' : heading('THE CAMPAIGN SO FAR','Division scoreboards','Two divisions. One campaign. Standings follow the league’s confirmed scores.')) +
    `<div class="division-grid">${divisions.map(d=>`<section class="division"><div class="division-head"><h3>${escapeHTML(d.name)}</h3><small>${d.rows.length} CLANS</small></div><div class="table-wrap"><table aria-label="${escapeHTML(d.name)} standings"><thead><tr>${['#','CLAN','MP','W','L','DIFF','SCORE'].map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${d.rows.map((r,i)=>`<tr><td>${String(i+1).padStart(2,'0')}</td><td>${clan(r.name)}</td><td>${r.played}</td><td>${r.w}</td><td>${r.l}</td><td>${r.difference > 0 ? '+' : ''}${r.difference}</td><td>${r.maps_for}</td></tr>`).join('')}</tbody></table></div><p class="table-note">Ranked by maps won, then map difference and match record.</p></section>`).join('')}</div><p class="legend">MP — matches played &nbsp; / &nbsp; W — wins &nbsp; / &nbsp; L — losses &nbsp; / &nbsp; DIFF — map difference &nbsp; / &nbsp; SCORE — maps won</p>`;
}

function filters() {
  return `<div class="filters"><label>Division<select id="division"><option value="">All divisions</option>${data.divisions.map(d=>`<option ${division===d.name?'selected':''} value="${escapeHTML(d.name)}">${escapeHTML(d.name)}</option>`).join('')}</select></label><label>Round<select id="round"><option value="">All rounds</option>${data.rounds.map(r=>`<option value="${r.number}" ${String(r.number)===round?'selected':''}>Round ${r.number}</option>`).join('')}</select></label><label><span>Clan</span><input id="query" type="search" placeholder="Find a clan…" value="${escapeHTML(query)}" maxlength="50"></label>${view()==='fixtures'?`<div class="toggle"><button id="list-view" class="${!calendarView?'selected':''}" aria-pressed="${!calendarView}">List</button><button id="calendar-view" class="${calendarView?'selected':''}" aria-pressed="${calendarView}">Calendar</button></div>`:''}</div>`;
}

function filtered() {
  return data.fixtures.filter(f=>(!division||f.division===division)&&(!round||String(f.round)===round)&&(!query||`${f.a} ${f.b}`.toLowerCase().includes(query.toLowerCase().trim())));
}

function winnerArt(f) {
  if (f.status !== 'confirmed' || f.score_a == null || f.score_b == null || Number(f.score_a) === Number(f.score_b)) return '';
  const winner = Number(f.score_a) > Number(f.score_b) ? f.a : f.b;
  return data.clan_logos?.[winner] ? `<img class="winner-art" src="${escapeHTML(data.clan_logos[winner])}" alt="" loading="lazy" aria-hidden="true">` : '';
}

function fixtureDraw(draw) {
  if (!draw) return '';
  return `<div class="fixture-draw"><strong>${escapeHTML(draw.current_map)} · ${escapeHTML(draw.current_midpoint)}</strong>
    <span>Allies <b>${escapeHTML(draw.sides_allies)}</b></span><span>Axis <b>${escapeHTML(draw.sides_axis)}</b></span>
    <span>Server host <b>${escapeHTML(draw.server_host)}</b></span></div>`;
}

function matches(fixtures) {
  if (!fixtures.length) return empty(view()==='results'?'No played matches match these filters. Confirmed scores will appear here after validation.':'No fixtures match these filters.');
  return `<div class="match-list">${fixtures.map(f=>`<article class="match">${winnerArt(f)}<div class="match-meta"><b>ROUND ${f.round}</b>${escapeHTML(f.division)}</div><div class="match-teams">${clan(f.a)} <span class="${f.status==='confirmed'?'score':'versus'}">${f.status==='confirmed'?`${f.score_a ?? '–'} : ${f.score_b ?? '–'}`:'vs'}</span> ${clan(f.b)}</div><div class="match-meta">${f.scheduled_at?`<b>${date(f.scheduled_at)} · ${time(f.scheduled_at)} UTC</b>`:`<b>${date(f.window_start)} – ${date(f.window_end)}</b>Round window · kickoff TBC`}</div><div class="match-state" data-status="${escapeHTML(f.status)}">${labels[f.status]||'Date to be agreed'}${f.stats_url?`<a href="${escapeHTML(f.stats_url)}" target="_blank" rel="noopener noreferrer">Match stats ↗</a>`:''}</div>${fixtureDraw(f.draw)}</article>`).join('')}</div>`;
}

function calendar(fixtures) {
  const start = new Date(month);
  start.setUTCDate(1 - ((start.getUTCDay()+6)%7));
  const today = new Date().toISOString().slice(0,10);
  let cells = ['MON','TUE','WED','THU','FRI','SAT','SUN'].map(d=>`<div class="weekday">${d}</div>`).join('');
  for (let i=0;i<42;i++) {
    const day = new Date(start);
    day.setUTCDate(start.getUTCDate()+i);
    const iso = day.toISOString().slice(0,10);
    const events = fixtures.filter(f=>f.scheduled_at && new Date(f.scheduled_at).toISOString().slice(0,10)===iso);
    cells += `<div class="day ${day.getUTCMonth()!==month.getUTCMonth()?'outside':''} ${iso===today?'today':''}" aria-label="${fmt(day,{day:'numeric',month:'long',year:'numeric'})}"><span class="day-number">${day.getUTCDate()}</span><div class="day-events">${events.map(f=>`<button type="button" class="calendar-event" data-date="${iso}" aria-label="${escapeHTML(f.a)} vs ${escapeHTML(f.b)}, ${time(f.scheduled_at)} UTC, ${labels[f.status]||'Scheduled'}"><time>${time(f.scheduled_at)}</time><span>${escapeHTML(f.a)} vs ${escapeHTML(f.b)}</span></button>`).join('')}</div></div>`;
  }
  const unscheduled = fixtures.filter(f=>!f.scheduled_at);
  return `<div class="calendar-bar"><h3>${fmt(month,{month:'long',year:'numeric'})}</h3><div><button id="previous" aria-label="Previous month">←</button><button id="today">Today</button><button id="next" aria-label="Next month">→</button></div></div><div class="calendar-scroll"><div class="calendar">${cells}</div></div><div id="calendar-detail" aria-live="polite"></div><p class="calendar-note">Select a match to see the full details. All times UTC. Only agreed kickoff times appear on the calendar. Round windows are not kickoff dates.</p>${unscheduled.length?`<h3>Kickoff to be confirmed <small>(${unscheduled.length})</small></h3><p class="calendar-note">These fixtures remain in their allocated round window.</p>${matches(unscheduled)}`:''}`;
}

function resultsBody() {
  const fixtures = filtered().filter(played).sort((a,b)=>(b.scheduled_at||b.confirmed_at||b.window_end).localeCompare(a.scheduled_at||a.confirmed_at||a.window_end));
  return matches(fixtures);
}

function fixturesBody() {
  const fixtures = filtered().sort((a,b)=>a.round-b.round||(a.scheduled_at||a.window_end).localeCompare(b.scheduled_at||b.window_end));
  return calendarView ? calendar(fixtures) : matches(fixtures.filter(f=>!played(f)));
}

const boardGroups = {
  Combat: {kills:'Kills', matches:'Matches played', deaths:'Deaths', kd:'K/D', kills_per_match:'Kills / match', best_kills:'Best game', kills_per_minute:'KPM', combat:'Combat', support:'Support', offense:'Offense', defense:'Defense'},
  Specialists: {artillery_kills:'Artillery', satchel_kills:'Satchels', grenade_kills:'Grenades', vehicles_destroyed:'Vehicles destroyed', vehicle_kills:'Kills from vehicles'},
  'HLL Records': {hscore:'H-Score', hscore_gain:'H-Score gain', elo:'Infantry ELO', global_rank:'Global rank', rank_gain:'Places gained', elo_gain:'ELO gain', impact:'Win impact'}
};
let group = 'Combat', order = 'kills', ascending = false, playerQuery = '', periodQuery = '';
function awardTiles(board) {
  if (!board.rows.length || group==='Specialists') return '';
  const number = n=>n.toLocaleString('en-GB',{maximumFractionDigits:2});
  const leaders = key=>board.rows.filter(r=>r[key]>0)
    .sort((a,b)=>b[key]-a[key] || a.name.localeCompare(b.name)).slice(0,5);
  function card(title,rows,key,kicker='',gain=false) {
    const items = rows.map(r=>`<li><button type="button" data-player="${escapeHTML(r.name)}" title="${escapeHTML(r.name)}">${escapeHTML(r.name)}</button>
      <strong>${gain?'+':''}${number(r[key])}</strong></li>`).join('');
    const blank = !board.ratings_day?'Awaiting ratings':!board.baseline?'Awaiting a second snapshot':'No gains recorded';
    return `<article class="award-card">${kicker?`<small>${kicker}</small>`:''}<h4>${escapeHTML(title)}</h4>
      ${items?`<ol>${items}</ol>`:`<p>${blank}</p>`}</article>`;
  }
  function section(title,detail,tiles,style) {
    return `<section class="award-section"><header><h3>${title}</h3><span>${detail}</span></header>
      <div class="award-grid ${style}">${tiles}</div></section>`;
  }
  if (group==='HLL Records') {
    const day = s=>fmt(s,{day:'numeric',month:'short',year:'numeric'});
    const dates = board.baseline ? `${day(board.baseline)} – ${day(board.ratings_day)}` : '';
    return section('Most improved',dates,[['H-Score','hscore_gain'],['Kill ELO','elo_gain'],['Places gained','rank_gain']]
      .map(([title,key])=>card(title,leaders(key),key,'',true)).join(''),'improvements');
  }
  const kills = board.rows.reduce((sum,r)=>sum+r.kills,0);
  const tiles = (board.top_weapons||[]).map((w,i)=>card(w.name,w.leaders,'kills',`#${i+1} · ${number(w.kills)} kills`));
  const matches = card('Matches played',leaders('matches'),'matches',`${number(board.imported)} ${board.imported===1?'match':'matches'} imported`);
  return section('Top weapons',`${number(board.weapon_kills||0)} of ${number(kills)} kills attributed`,
    tiles.join('')+matches,'combat-awards');
}

function playerLeaderboard() {
  const board = data.player_leaderboard;
  const groupButtons = Object.keys(boardGroups).map(key =>
    `<button type="button" data-group="${key}" aria-pressed="${key===group}" class="${key===group?'selected':''}">${key}</button>`).join('');
  const selected = new URLSearchParams(periodQuery);
  const kind = selected.keys().next().value || 'season';
  const value = selected.get(kind) || '';
  const dates = kind==='round' ? `<select id="board-value" aria-label="Round">${data.rounds.map(r=>`<option value="${r.number}" ${String(r.number)===value?'selected':''}>Round ${r.number}</option>`).join('')}</select>` :
    kind==='season' ? '' : `<input id="board-value" type="${kind==='week'?'date':'month'}" aria-label="Choose ${kind}" value="${kind==='week'?value.split('/').reverse().join('-'):value}">`;
  const controls = `<div class="filters board-controls"><label>Period <select id="board-period">${['season','round','month','week'].map(k=>`<option value="${k}" ${kind===k?'selected':''}>${k[0].toUpperCase()+k.slice(1)}</option>`).join('')}</select></label>${dates}
    <label>Player <input id="board-search" type="search" placeholder="Find a player" value="${escapeHTML(playerQuery)}"></label>
    <div class="toggle">${groupButtons}</div></div>`;
  const info = `<p class="leaderboard-coverage" role="status"><strong>${escapeHTML(board.period)}</strong> · Stats imported for <strong>${board.imported} of ${board.confirmed}</strong> confirmed matches. ${board.updated_at ? `Updated ${date(board.updated_at)} at ${time(board.updated_at)} UTC.` : ''}</p>`;
  const notes = [board.stale && 'Some refreshes failed. Saved totals are included.', board.missing_links && `${board.missing_links} missing links.`,
    board.duplicate_links && `${board.duplicate_links} fixtures excluded for duplicate links.`, kind==='week' && 'Weeks close Sunday at 19:00 UK time.',
    group==='HLL Records' && escapeHTML(board.ratings_status || ''),
    group==='HLL Records' && board.ratings_day && `Global ratings on ${board.ratings_day}. ${board.baseline?'Changes since '+board.baseline+'.':'Gains require a second snapshot.'}`,
    group==='Combat' && 'KPM uses total time played. Poster awards require three games for KPM.',
    group==='Specialists' && 'Artillery includes howitzers and the QF 25-pounder. Vehicle destruction counts all vehicle types.'].filter(Boolean);
  return heading('LEAGUE STATISTICS','Player Leaderboard','Explore confirmed matches and weekly global ratings.') + controls + info +
    `<p class="calendar-note">${notes.join(' ')}</p>${awardTiles(board)}<div id="board-results"></div><p class="calendar-note">Select a column to sort. Equal results share a rank. * Partial total. — No recorded value.</p>`;
}

function drawPlayers() {
  const board = data.player_leaderboard;
  const columns = Object.entries(boardGroups[group]);
  const sorted = [...board.rows].sort((a,b)=>{
    const x=a[order], y=b[order];
    if (x==null || y==null) return Number(x==null)-Number(y==null);
    return (ascending?x-y:y-x) || a.name.localeCompare(b.name);
  });
  let rank = 0;
  const rows = sorted.map((r,i)=>{
    if (!i || r[order]!==sorted[i-1][order]) rank=i+1;
    if (!r.name.toLowerCase().includes(playerQuery.trim().toLowerCase())) return '';
    const cells = columns.map(([key])=>{
      const num=r[key], partial=(r.coverage?.[key]??r.matches)<r.matches;
      const score = num==null?'—':num.toLocaleString('en-GB',{maximumFractionDigits:2,minimumFractionDigits:['kd','kills_per_minute'].includes(key)?2:0});
      return `<td class="${order===key?'ranked-value':''}">${score}${partial?'*':''}</td>`;
    });
    return `<tr><td>${r[order]==null?'—':rank}</td><td>${escapeHTML(r.name)}</td>${cells.join('')}</tr>`;
  }).join('');
  const head = columns.map(([key,label])=>`<th scope="col" aria-sort="${order===key?(ascending?'ascending':'descending'):'none'}"><button data-sort="${key}">${label} ${order===key?(ascending?'↑':'↓'):''}</button></th>`).join('');
  $('#board-results').innerHTML = rows ? `<div class="table-wrap player-table"><table aria-label="${group} leaderboard"><thead><tr><th>#</th><th>PLAYER</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>` : empty(board.rows.length?'No players match your search.':'No player stats imported for this period.');
}

function bindPlayers() {
  drawPlayers();
  $('#board-search').oninput = e=>{playerQuery=e.target.value; drawPlayers();};
  document.querySelectorAll('[data-group]').forEach(b=>b.onclick=()=>{
    group=b.dataset.group; order=Object.keys(boardGroups[group])[0]; ascending=false; render();
  });
  document.querySelectorAll('.award-card [data-player]').forEach(b=>b.onclick=()=>{
    playerQuery=b.dataset.player;
    $('#board-search').value=playerQuery;
    drawPlayers();
    $('#board-results').scrollIntoView({block:'start'});
  });
  $('#board-results').onclick = e=>{
    const key=e.target.closest('button')?.dataset.sort;
    if (!key) return;
    ascending=order===key?!ascending:key==='global_rank'; order=key;
    drawPlayers();
    document.querySelector(`[data-sort="${key}"]`).focus();
  };
  const change = async (kind,value)=>{
    if (busy) { render(); return; }
    const previous=periodQuery;
    periodQuery=kind==='season'?'':new URLSearchParams({[kind]:kind==='week'?value.split('-').reverse().join('/'):value}).toString();
    await refresh();
    if (!$('#error').hidden) {periodQuery=previous;render();}
  };
  $('#board-period').onchange = e=>{
    const kind=e.target.value;
    const last=data.fixtures.filter(f=>f.status==='confirmed').map(f=>f.scheduled_at||f.confirmed_at).filter(Boolean).sort().at(-1) || data.updated_at;
    change(kind,kind==='round'?String(data.rounds[0].number):last.slice(0,kind==='month'?7:10));
  };
  if ($('#board-value')) $('#board-value').onchange=e=>{if(e.target.value)change($('#board-period').value,e.target.value);};
}

function trophyRoom() {
  const trophy = '<svg class="trophy-icon" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M14 6h20v12a10 10 0 0 1-20 0V6ZM14 10H6v5a10 10 0 0 0 10 10m18-15h8v5a10 10 0 0 1-10 10M24 28v10m-8 4h16m-12-4h8v4h-8z"/></svg>';
  return heading('LEAGUE HONOURS','Trophy Room','The champions of The Allied Front.') + `<div class="trophy-grid">
    <article class="trophy-card">${trophy}<p class="eyebrow">SEASON 1</p><h3>RMC</h3><div class="trophy-clan">${clanLogo('RMC')}</div><p class="trophy-title">Champions</p><p class="trophy-note">One division. One winner.</p></article>
    <article class="trophy-card">${trophy}<p class="eyebrow">SEASON 2</p><h3>HG</h3><div class="trophy-clan">${clanLogo('HG')}</div><p class="trophy-title">Axis Division Champions</p></article>
    <article class="trophy-card">${trophy}<p class="eyebrow">SEASON 2</p><h3>7PD</h3><div class="trophy-clan">${clanLogo('7PD')}</div><p class="trophy-title">Allied Division Champions</p></article>
  </div>` + (data.season_archives || []).map(season => `<section class="season-archive"><div class="heading"><div><p class="eyebrow">ARCHIVED STANDINGS</p><h2>Season ${season.season_number}</h2></div><p>${date(season.starts_on)} &ndash; ${date(season.ends_on)} ${new Date(season.ends_on).getUTCFullYear()}</p></div>${standings(season.divisions, true)}</section>`).join('');
}

function rulebook() {
  const rules = data.rulebook;
  const posterUrl = rules.poster ? `/assets/${encodeURIComponent(rules.poster)}` : '';
  return heading('THE RULES OF ENGAGEMENT',escapeHTML(rules.title),escapeHTML(rules.version)) + (rules.published && posterUrl
    ? `<div class="rulebook-poster"><a href="${posterUrl}" target="_blank" rel="noopener" aria-label="Open rules poster at full size"><img src="${posterUrl}" alt="The Allied Front Rules — Season 3" width="2481" height="3509"></a><p><a href="${posterUrl}" target="_blank" rel="noopener">Open full-size rules poster</a></p></div>`
    : empty('The official rulebook has not been published here yet. League organisers will provide the approved rules before publication.'));
}

function bindCalendar() {
  if (!$('#previous')) return;
  document.querySelectorAll('.calendar-event').forEach(button => {
    button.onclick = () => {
      const selected = filtered().filter(f => f.scheduled_at && new Date(f.scheduled_at).toISOString().slice(0,10) === button.dataset.date);
      $('#calendar-detail').innerHTML = `<h3>${fmt(button.dataset.date,{day:'numeric',month:'long'})}</h3>` + matches(selected);
      document.querySelectorAll('.calendar-event').forEach(event => event.setAttribute('aria-pressed', String(event.dataset.date === button.dataset.date)));
    };
  });
  $('#previous').onclick = ()=>{month.setUTCMonth(month.getUTCMonth()-1);renderBody();};
  $('#next').onclick = ()=>{month.setUTCMonth(month.getUTCMonth()+1);renderBody();};
  $('#today').onclick = ()=>{const now=new Date();month=new Date(Date.UTC(now.getUTCFullYear(),now.getUTCMonth(),1));renderBody();};
}

function renderBody() {
  $('#match-body').innerHTML = view()==='results'?resultsBody():fixturesBody();
  bindCalendar();
}

function showArtwork() {
  const section = view();
  const hero = $('.hero');
  if (hero.dataset.section === section) return;
  hero.dataset.section = section;
  $('.season-art').src = `/assets/season4/${section}.webp`;
}
showArtwork();

function render() {
  showArtwork();
  const current = view();
  document.querySelectorAll('.tabs a').forEach(a=>{const active = a.hash===`#${current}`;a.classList.toggle('active',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});
  if (!data) return;
  if (current==='standings') $('#content').innerHTML=standings();
  else if (current==='leaderboard') { $('#content').innerHTML=playerLeaderboard(); bindPlayers(); }
  else if (current==='trophy-room') $('#content').innerHTML=trophyRoom();
  else if (current==='rulebook') $('#content').innerHTML=rulebook();
  else {
    $('#content').innerHTML = (current==='results'?heading('AFTER THE ACTION','Results','Confirmed results and played fixtures awaiting score validation.'):heading('THE ROAD AHEAD','Fixtures & calendar','Every round, every matchup. All kickoff times are shown in UTC.')) + filters() + '<div id="match-body"></div>';
    renderBody();
    $('#division').onchange = e=>{division=e.target.value;renderBody();};
    $('#round').onchange = e=>{round=e.target.value;renderBody();};
    $('#query').oninput = e=>{query=e.target.value;renderBody();};
    if ($('#list-view')) {
      $('#list-view').onclick=()=>{calendarView=false;render();$('#list-view').focus();};
      $('#calendar-view').onclick=()=>{calendarView=true;render();$('#calendar-view').focus();};
    }
  }
}

const desktop = matchMedia('(min-width: 1081px)');
const menu = $('#hub-nav');
const toggle = $('#nav-toggle');
function setMenu(open) {
  document.body.classList.toggle('nav-open', open);
  toggle.setAttribute('aria-expanded', String(open));
  menu.inert = !open;
  $('#nav-shade').hidden = !open || desktop.matches;
  $('main').inert = open && !desktop.matches;
}
setMenu(desktop.matches);
desktop.addEventListener('change', () => setMenu(desktop.matches));
toggle.onclick = () => setMenu(menu.inert);
$('#nav-shade').onclick = () => { setMenu(false); toggle.focus(); };
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !menu.inert) { setMenu(false); toggle.focus(); }
});
document.querySelectorAll('.tabs a, .brand').forEach(link => link.addEventListener('click', () => {
  if (!desktop.matches) { setMenu(false); toggle.focus(); }
  window.scrollTo(0, 0);
}));
window.addEventListener('hashchange', render);
$('#refresh').addEventListener('click',refresh);
// Pause polling while a filter is being edited to preserve focus and selection.
setInterval(()=>{if(!document.hidden && !['INPUT','SELECT'].includes(document.activeElement.tagName))refresh();},60000);
refresh();
