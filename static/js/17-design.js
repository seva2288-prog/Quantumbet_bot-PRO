// ============================================================
// Дизайн карточек: эмблемы команд и лиг, мини-график линии Pinnacle, таймлайн матча в Live
// ============================================================

// название -> ID API-Football (картинки с media.api-sports.io не тратят лимит запросов)
let teamLogoIds = {};
let leagueLogoIds = {};
let lineSparks = {};          // fixture_id -> {'П1': [кэфы], ..., first_at, last_at}
let _logosLoadedAt = 0;

async function loadDesignMaps() {
    const jobs = [];
    if (Date.now() - _logosLoadedAt > 30 * 60 * 1000) {
        jobs.push(apiJsonSafe('/api/team_logos').then(d => {
            if (d && d.status === 'ok') {
                teamLogoIds = d.teams || {};
                leagueLogoIds = d.leagues || {};
                _logosLoadedAt = Date.now();
            }
        }));
    }
    jobs.push(apiJsonSafe('/api/line/sparks?t=' + Date.now()).then(d => {
        if (d && d.status === 'ok') lineSparks = d.sparks || {};
    }));
    await Promise.all(jobs);
}

async function apiJsonSafe(path) {
    try {
        const r = await fetch(API_BASE + path);
        return r.ok ? await r.json() : null;
    } catch (e) {
        return null;
    }
}

function logoFallbackHtml(name, cls) {
    const ch = String(name || '?').trim().charAt(0).toUpperCase() || '?';
    return `<span class="${cls} logo-fallback">${escapeHtml(ch)}</span>`;
}

function teamLogoHtml(name) {
    const id = teamLogoIds[name];
    if (!id) return logoFallbackHtml(name, 'team-logo');
    const fb = escapeHtml(String(name || '?').trim().charAt(0).toUpperCase() || '?');
    return `<img class="team-logo" src="https://media.api-sports.io/football/teams/${Number(id)}.png" alt="" loading="lazy"
        onerror="this.outerHTML='<span class=&quot;team-logo logo-fallback&quot;>${fb}</span>'">`;
}

// «Хозяева vs Гости» с эмблемами — для карточек ставок и Live
function matchTitleHtml(home, away) {
    return `<span class="team-name">${teamLogoHtml(home)}<span>${escapeHtml(home || '?')}</span></span>
        <span class="team-vs">vs</span>
        <span class="team-name">${teamLogoHtml(away)}<span>${escapeHtml(away || '?')}</span></span>`;
}

// эмблема лиги вместо 🏆, если лига известна
function leagueIconHtml(m) {
    const id = (m && m.league_id) || leagueLogoIds[(m && m.league) || ''];
    if (!id) return '🏆';
    return `<img class="league-logo" src="https://media.api-sports.io/football/leagues/${Number(id)}.png" alt="" loading="lazy"
        onerror="this.outerHTML='🏆'">`;
}

// ------------------------------------------------------------
// мини-график линии Pinnacle в карточке матча
// ------------------------------------------------------------
const SPARK_SERIES = [
    [/^(П1|1Х|1X)(\s|$)/, 'П1'], [/^(П2|Х2|X2)(\s|$)/, 'П2'], [/^(Х|X)(\s|$)/, 'Х'],
    [/^ТБ 2\.5/, 'ТБ 2.5'], [/^ТМ 2\.5/, 'ТМ 2.5'],
];

function sparkSeriesFor(label, row) {
    const s = String(label || '').trim();
    for (const [re, name] of SPARK_SERIES) {
        if (re.test(s) && row[name]) return name;
    }
    return row['П1'] ? 'П1' : null;
}

function cardSparkHtml(m) {
    // у матчей дня есть своё подробное «Движение кэфов» — второй график там не нужен
    if (!m || !m.fixture_id || (m.dm && m.dm.selections)) return '';
    const row = lineSparks[String(m.fixture_id)];
    if (!row) return '';
    const best = m.best_bet || (m.bets && m.bets[0]) || {};
    const name = sparkSeriesFor(best.label || m.bet, row);
    if (!name) return '';
    const vals = row[name];
    const first = vals[0], last = vals[vals.length - 1];
    const ch = (last / first - 1) * 100;
    // кэф падает = деньги идут на исход (зелёный), растёт = уходят (красный)
    const col = ch < -0.05 ? '#34d399' : ch > 0.05 ? '#f87171' : '#94a3b8';
    const arrow = ch < -0.05 ? '▼' : ch > 0.05 ? '▲' : '•';
    const w = 96, h = 24, pad = 2;
    const mn = Math.min(...vals), mx = Math.max(...vals), rng = (mx - mn) || 1;
    const pts = vals.map((v, i) => {
        const x = pad + i * (w - 2 * pad) / (vals.length - 1);
        const y = h - pad - (v - mn) / rng * (h - 2 * pad);
        return x.toFixed(1) + ',' + y.toFixed(1);
    });
    const lastPt = pts[pts.length - 1].split(',');
    return `<div class="card-spark" title="Линия Pinnacle ${escapeHtml(name)}: ${escapeHtml(row.first_at || '')} → ${escapeHtml(row.last_at || '')}">
        <span class="card-spark-label">Pinnacle ${escapeHtml(name)}</span>
        <svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" class="card-spark-svg">
            <polyline points="${pts.join(' ')}" fill="none" stroke="${col}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
            <circle cx="${lastPt[0]}" cy="${lastPt[1]}" r="2.4" fill="${col}"/>
        </svg>
        <span class="card-spark-odds">${Number(first).toFixed(2)} → <b>${Number(last).toFixed(2)}</b></span>
        <span class="card-spark-ch" style="color:${col};">${arrow} ${ch > 0 ? '+' : ''}${ch.toFixed(1)}%</span>
    </div>`;
}

// ------------------------------------------------------------
// таймлайн матча в Live: 0–90' с голами, удалениями и отменами по VAR
// ------------------------------------------------------------
function evMinute(e) {
    const [a, b] = String(e.minute || '0').split('+');
    return (parseInt(a, 10) || 0) + (parseInt(b, 10) || 0);
}

// значки событий для таймлайна и волны давления; at — минута на шкале
function liveMarksHtml(m, evs, pos) {
    // гол, после которого VAR его отменил: та же команда, ±3 минуты
    const goals = evs.filter(e => ['goal', 'penalty', 'own_goal'].includes(e.kind));
    evs.filter(e => e.kind === 'var').forEach(v => {
        const g = goals.filter(x => !x.cancelled && x.side === v.side && Math.abs(x.at - v.at) <= 3)
            .sort((a, b) => Math.abs(a.at - v.at) - Math.abs(b.at - v.at))[0];
        if (g) g.cancelled = true;
    });
    const icon = e => {
        if (e.kind === 'red') return '<span class="tl-red"></span>';
        if (e.kind === 'var' || e.kind === 'var_other') return '<span class="tl-var">VAR</span>';
        if (e.kind === 'missed_penalty') return '<span class="tl-miss">✕</span>';
        return '<span class="tl-goal">⚽</span>';
    };
    const what = {goal: 'Гол', penalty: 'Гол с пенальти', own_goal: 'Автогол', missed_penalty: 'Пенальти мимо',
                  red: 'Удаление', var: 'VAR', var_other: 'VAR'};
    return evs.map(e => {
        const team = e.side === 'home' ? m.home : m.away;
        const tip = `${e.minute}' ${what[e.kind] || ''}${e.cancelled ? ' (отменён VAR)' : ''}: ${e.player || ''} (${team || ''})${(e.kind === 'var' || e.kind === 'var_other') && e.detail ? ' — ' + e.detail : ''}`;
        return `<span class="tl-mark ${e.side === 'home' ? 'tl-top' : 'tl-bottom'}${e.cancelled ? ' tl-cancelled' : ''}${e.kind === 'var' || e.kind === 'var_other' ? ' tl-var-mark' : ''}"
            style="left:${pos(e.x ?? e.at).toFixed(1)}%;" title="${escapeHtml(tip)}">${icon(e)}</span>`;
    }).join('');
}

function liveTimelineHtml(m) {
    const minute = Number(m.minute) || 0;
    const evs = (m.events || []).map(e => ({...e, at: evMinute(e)}));
    const end = Math.max(90, minute, ...evs.map(e => e.at));
    const pos = at => Math.max(0, Math.min(100, at / end * 100));
    const marks = liveMarksHtml(m, evs, pos);
    return `<div class="live-timeline">
        <div class="tl-lane-names"><span>${teamLogoHtml(m.home)}</span><span>${teamLogoHtml(m.away)}</span></div>
        <div class="tl-track">
            ${marks}
            <div class="tl-bar">
                <div class="tl-played" style="width:${pos(minute).toFixed(1)}%;"></div>
                <div class="tl-ht" style="left:${pos(45).toFixed(1)}%;"></div>
                ${minute ? `<div class="tl-now" style="left:${pos(minute).toFixed(1)}%;"></div>` : ''}
            </div>
            <div class="tl-scale"><span>0'</span><span style="left:${pos(45).toFixed(1)}%;">45'</span><span style="right:0;left:auto;">${end}'</span></div>
        </div>
    </div>`;
}

// ------------------------------------------------------------
// волна давления: кто давил по пятиминуткам (botcore/pressure.py)
// вверх — хозяева, вниз — гости; высота — перевес по ударам, ударам в створ и угловым
// ------------------------------------------------------------
function liveWaveHtml(m) {
    const p = m.pressure;
    if (!p || !(p.bars || []).length) return '';
    const total = p.bars.length > 18 ? 24 : 18;                 // с дополнительным временем шкала до 120'
    const end = total * p.step;
    const pos = at => Math.max(0, Math.min(100, at / end * 100));
    const top = Math.max(4, ...p.bars.filter(Boolean).map(b => Math.abs(b[0] - b[1])));
    const bars = p.bars.map((b, i) => {
        const from = i * p.step, span = `${from + 1}–${from + p.step}'`;
        const box = `left:${pos(from).toFixed(2)}%;width:${(100 / total).toFixed(2)}%;`;
        if (!b) return `<i class="wv-bar wv-none" style="${box}" title="${span}: нет данных"></i>`;
        const d = b[0] - b[1];
        if (!b[0] && !b[1]) return '';
        const cls = Math.abs(d) < 0.5 ? 'wv-even' : d > 0 ? 'wv-home' : 'wv-away';
        const h = cls === 'wv-even' ? '' : `height:${Math.max(5, Math.abs(d) / top * 50).toFixed(1)}%;`;
        return `<i class="wv-bar ${cls}${i === p.bars.length - 1 && m.status !== 'HT' ? ' wv-live' : ''}" style="${box}${h}"
            title="${span}: ${escapeHtml(m.home)} ${b[0]}, ${escapeHtml(m.away)} ${b[1]}"></i>`;
    }).join('');
    // добавленное время рисуем у конца тайма: 45+8 не должно попасть во второй тайм
    const evs = (m.events || []).map(e => ({...e, at: Math.min(evMinute(e), end), x: Math.min(parseInt(e.minute, 10) || 0, end)}));
    const marks = liveMarksHtml(m, evs, pos);
    return `<div class="wv-box">
        <div class="wv-team wv-h">${escapeHtml(m.home)}</div>
        <div class="wv-plot">
            <div class="wv-bars">${bars}<i class="wv-zero"></i></div>
            <i class="wv-ht" style="left:${pos(45)}%;"></i>${end > 90 ? `<i class="wv-ht" style="left:${pos(90)}%;"></i>` : ''}
            ${marks}
        </div>
        <div class="wv-team wv-a">${escapeHtml(m.away)}</div>
        <div class="wv-scale"><span>0'</span><span style="left:${pos(45)}%;">45'</span>${end > 90 ? `<span style="left:${pos(90)}%;">90'</span>` : ''}<span>${end}'</span></div>
    </div>`;
}

// ------------------------------------------------------------
// объёмное поле: хозяева атакуют слева направо, гости — справа налево.
// Положения мяча в данных нет: клин и мяч показывают, кто давил последние 10 минут и насколько сильно.
// ------------------------------------------------------------
const PITCH_W = 360, PITCH_H = 186;
// точка поля (u — вдоль, v — от дальней бровки к ближней, 0..1; z — высота) -> экран
function pitchXY(u, v, z = 0) {
    const k = 1 / (1 + 0.36 * (1 - v)), f = (1 - k) / (1 - 1 / 1.36);
    return [(PITCH_W / 2 + (u - 0.5) * 322 * k).toFixed(1), (164 - 126 * f - z * k).toFixed(1)];
}
const pitchPts = list => list.map(p => pitchXY(...p).join(',')).join(' ');

let pitchBaseCache = '';
function pitchBaseSvg() {
    if (pitchBaseCache) return pitchBaseCache;
    const poly = (list, attrs) => `<polygon points="${pitchPts(list)}" ${attrs}/>`;
    const line = list => `<polyline points="${pitchPts(list)}"/>`;
    const E = 0.05, sides = [u => u, u => 1 - u];
    const [lx, ly] = pitchXY(-E, 1 + E), [rx] = pitchXY(1 + E, 1 + E);
    let s = `<path d="M${lx} ${ly}H${rx}v5H${lx}z" fill="#2c6b27"/><path d="M${lx} ${+ly + 5}H${rx}v9H${lx}z" fill="#5a3d25"/>`;
    s += poly([[-E, -E], [1 + E, -E], [1 + E, 1 + E], [-E, 1 + E]], 'fill="#3c8a31"');
    for (let i = 0; i < 12; i += 2) s += poly([[i / 12, 0], [(i + 1) / 12, 0], [(i + 1) / 12, 1], [i / 12, 1]], 'fill="#4b9f3d"');
    s += '<!--wedge--><g fill="none" stroke="#fff" stroke-width="1.4" stroke-linejoin="round" stroke-opacity=".92">';
    s += line([[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]) + line([[0.5, 0], [0.5, 1]]);
    s += line(Array.from({length: 37}, (_, t) => [0.5 + 0.087 * Math.cos(t / 18 * Math.PI), 0.5 + 0.135 * Math.sin(t / 18 * Math.PI)]));
    sides.forEach(m => {
        s += line([[m(0), 0.22], [m(0.157), 0.22], [m(0.157), 0.78], [m(0), 0.78]]);
        s += line([[m(0), 0.37], [m(0.055), 0.37], [m(0.055), 0.63], [m(0), 0.63]]);
        s += line(Array.from({length: 9}, (_, t) => [m(0.157 + 0.045 * Math.sin(t / 8 * Math.PI)), 0.5 - 0.11 * Math.cos(t / 8 * Math.PI)]));
    });
    s += '</g>';
    // ворота: сетка (боковые, задняя, верх), затем штанги и перекладина
    const H = 30, B = 23, D = -0.042, a = 0.4, b = 0.6;
    sides.forEach(m => {
        s += poly([[m(D), a, 0], [m(D), a, B], [m(D), b, B], [m(D), b, 0]], 'fill="#fff" fill-opacity=".14"');
        s += poly([[m(0), a, H], [m(0), b, H], [m(D), b, B], [m(D), a, B]], 'fill="#fff" fill-opacity=".2"');
        let net = '';
        for (let i = 0; i <= 5; i++) {
            const v = a + (b - a) * i / 5, z = i / 5;
            net += line([[m(0), v, H], [m(D), v, B], [m(D), v, 0]]) + line([[m(D), a, B * z], [m(D), b, B * z]])
                + line([[m(0), a, H * z], [m(D), a, B * z]]) + line([[m(0), b, H * z], [m(D), b, B * z]]);
        }
        s += `<g fill="none" stroke="#fff" stroke-width=".5" stroke-opacity=".55">${net}</g>`;
        s += `<polyline points="${pitchPts([[m(0), a, 0], [m(0), a, H], [m(0), b, H], [m(0), b, 0]])}" fill="none" stroke="#fff" stroke-width="2.4" stroke-linejoin="round"/>`;
        [0, 1].forEach(v => {
            const [x, y] = pitchXY(m(0), v).map(Number), k = v ? 1 : 0.75;
            s += `<path d="M${x} ${y}v${-16 * k}" stroke="#fff" stroke-width="1.2"/><path d="M${x} ${y - 16 * k}l${9 * k} ${3 * k}l${-9 * k} ${4 * k}z" fill="#ff8a1f"/>`;
        });
    });
    return (pitchBaseCache = s);
}

function livePitch3dHtml(m) {
    const n = m.pressure.now, active = n && n.side !== 'even' && m.status !== 'HT';
    // чем сильнее перевес, тем ближе клин к чужим воротам
    const share = active ? Math.max(n.share, 1 - n.share) : 0.5;
    const depth = active ? 0.54 + Math.min(1, (share - 0.55) / 0.45) * 0.24 : 0.5;
    const home = active && n.side === 'home', x = u => home ? u : 1 - u;
    let wedge = '';
    if (active) {
        const front = [[x(depth - 0.1), 0], [x(depth), 0.5], [x(depth - 0.1), 1]];
        wedge = `<g class="p3-wedge ${home ? 'to-right' : 'to-left'}"><polygon points="${pitchPts([[x(0), 0], ...front, [x(0), 1]])}" fill="#fff" fill-opacity=".27"/>
            <polyline points="${pitchPts(front)}" fill="none" stroke="var(--wv-${n.side})" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/></g>`;
    }
    const [bx, by] = pitchXY(active ? x(depth + 0.025) : 0.5, 0.5).map(Number);
    const ball = `<ellipse cx="${bx}" cy="${by + 1}" rx="8" ry="2.8" fill="#000" fill-opacity=".38"/>
        <g class="${active ? 'p3-ball' : ''}"><g transform="translate(${bx} ${by - 6})"><circle r="7.5" fill="#fff"/>
        <path d="M0-3l2.900 2.100-1.100 3.400h-3.600l-1.100-3.400z" fill="#20242b"/>
        <path d="M0-3v-4.300M2.900-.9l4.100-1.400M1.800 2.500l2.500 3.500M-1.800 2.500l-2.500 3.500M-2.900-.9l-4.100-1.400" stroke="#20242b" stroke-width="1"/>
        <circle r="7.500" fill="none" stroke="#20242b" stroke-opacity=".35" stroke-width=".8"/></g></g>`;
    const label = active ? `давит ${home ? m.home : m.away}` : 'равная игра';
    return `<div class="p3-box"><svg viewBox="0 20 ${PITCH_W} ${PITCH_H - 20}" role="img" aria-label="Поле: ${escapeHtml(label)}">${pitchBaseSvg().replace('<!--wedge-->', () => wedge)}${ball}</svg></div>`;
}

let livePitchView = 'field';
try { livePitchView = localStorage.getItem('qb_live_pitch') === 'wave' ? 'wave' : 'field'; } catch (e) {}
function setLivePitchView(v) {
    livePitchView = v === 'wave' ? 'wave' : 'field';
    try { localStorage.setItem('qb_live_pitch', livePitchView); } catch (e) {}
    renderLive();
}

// поле или волна + владение; переключатель общий для всех карточек
function livePitchBlockHtml(m) {
    if (!m.pressure) return '';
    const n = m.pressure.now;
    let title = 'Данных за 10 минут пока нет', sub = '';
    if (m.status === 'HT') title = 'Перерыв';
    else if (n && n.side === 'even') title = 'Равная игра';
    else if (n) {
        title = `<span class="${n.side === 'home' ? 'wv-h' : 'wv-a'}">Давит ${escapeHtml(n.side === 'home' ? m.home : m.away)}</span>`;
        const what = [n.shots ? `удары ${n.shots}` : '', n.corners ? `угловые ${n.corners}` : ''].filter(Boolean).join(', ');
        sub = what ? `10 минут: ${what}` : '';
    }
    const st = m.stats || {}, ph = Number((st.home || {}).possession), pa = Number((st.away || {}).possession);
    const poss = ph + pa > 0 ? `<div class="wv-poss"><div class="wv-h"><b>${ph}%</b><span class="wv-team">${escapeHtml(m.home)}</span></div><span>Владение</span><div class="wv-a"><span class="wv-team">${escapeHtml(m.away)}</span><b>${pa}%</b></div></div>
        <div class="wv-poss-bar"><i style="width:${ph / (ph + pa) * 100}%;"></i><i></i></div>` : '';
    const btn = (v, name) => `<button type="button" class="${livePitchView === v ? 'on' : ''}" aria-pressed="${livePitchView === v}" onclick="setLivePitchView('${v}')">${name}</button>`;
    return `<div class="live-wave">
        <div class="wv-head"><div class="wv-now"><b>${title}</b>${sub ? `<div>${sub}</div>` : ''}</div>
            <div class="wv-switch">${btn('field', 'Поле')}${btn('wave', 'Волна')}</div></div>
        ${livePitchView === 'wave' ? liveWaveHtml(m) : livePitch3dHtml(m)}
        ${poss}
        ${livePitchView === 'wave' ? '' : liveTimelineHtml(m)}
    </div>`;
}
