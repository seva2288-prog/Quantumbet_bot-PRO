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

function liveTimelineHtml(m) {
    const minute = Number(m.minute) || 0;
    const evs = (m.events || []).map(e => ({...e, at: evMinute(e)}));
    const end = Math.max(90, minute, ...evs.map(e => e.at));
    const pos = at => Math.max(0, Math.min(100, at / end * 100));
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
    const marks = evs.map(e => {
        const team = e.side === 'home' ? m.home : m.away;
        const tip = `${e.minute}' ${what[e.kind] || ''}${e.cancelled ? ' (отменён VAR)' : ''}: ${e.player || ''} (${team || ''})${(e.kind === 'var' || e.kind === 'var_other') && e.detail ? ' — ' + e.detail : ''}`;
        return `<span class="tl-mark ${e.side === 'home' ? 'tl-top' : 'tl-bottom'}${e.cancelled ? ' tl-cancelled' : ''}${e.kind === 'var' || e.kind === 'var_other' ? ' tl-var-mark' : ''}"
            style="left:${pos(e.at).toFixed(1)}%;" title="${escapeHtml(tip)}">${icon(e)}</span>`;
    }).join('');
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
// «Кто давит» за последние 10 минут (botcore/pressure.py): словами, одной полосой и обычными цифрами
// ------------------------------------------------------------
function livePressureHtml(m) {
    const p = m.pressure;
    if (!p || m.status === 'HT') return '';
    const title = p.side === 'home' ? `<span class="pr-h">Давит ${escapeHtml(m.home)}</span>`
        : p.side === 'away' ? `<span class="pr-a">Давит ${escapeHtml(m.away)}</span>`
        : p.side === 'quiet' ? 'Игра затихла' : 'Играют на равных';
    const rows = [['shots', 'Удары'], ['on_target', 'В створ'], ['corners', 'Угловые']].map(([k, name]) =>
        `<div class="pr-row"><b class="pr-h">${Number(p[k][0])}</b><span>${name}</span><b class="pr-a">${Number(p[k][1])}</b></div>`).join('');
    const share = Math.max(6, Math.min(94, p.share * 100));
    return `<div class="live-pressure">
        <div class="pr-title">${title}</div>
        <div class="pr-sub">последние 10 минут</div>
        <div class="pr-names"><span class="pr-h">${escapeHtml(m.home)}</span><span class="pr-a">${escapeHtml(m.away)}</span></div>
        <div class="pr-bar"><i style="width:${share}%;"></i><i></i></div>
        ${rows}
    </div>`;
}
