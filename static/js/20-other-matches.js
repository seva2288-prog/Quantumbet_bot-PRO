// ============================================================
// «Лайв»: идущие матчи других лиг такими же карточками, как свои (loadOtherLive), и список
// на весь день по странам и лигам (кнопка «Другие лиги сегодня» под карточками). Карточки список не прячет.
// Нажатие на матч открывает карточку как в «Лайве» (счёт, таймлайн, VAR, статистика) и кэфы контор. Бот на эти матчи не ставит.
// ============================================================
const OM_REFRESH_MS = 20000;
let omOpen = false;
let omMatches = null;            // null — ещё не загружали
let omError = '';
let omFilter = 'soon';           // soon | live | var | all
let omQuery = '';
let omOpenFixture = null;        // матч с раскрытыми кэфами
const omOpenLeagues = new Set();
let omVarTimer = null, omVarTries = 0, omChecking = false;

const OM_UK = { 'gb-eng': ['Англия', '🏴󠁧󠁢󠁥󠁮󠁧󠁿'], 'gb-sct': ['Шотландия', '🏴󠁧󠁢󠁳󠁣󠁴󠁿'], 'gb-wls': ['Уэльс', '🏴󠁧󠁢󠁷󠁬󠁳󠁿'], 'gb-nir': ['Северная Ирландия', '🇬🇧'] };
let omRegionNames = null;
try { omRegionNames = new Intl.DisplayNames(['ru'], { type: 'region' }); } catch (e) {}

function omCountry(m) {
    const code = m.country_code || '';
    if (OM_UK[code]) return { name: OM_UK[code][0], flag: OM_UK[code][1] };
    if (!/^[a-z]{2}$/.test(code)) return { name: m.country === 'World' ? 'Мир' : m.country, flag: '🌍' };
    let name = m.country;
    try { name = (omRegionNames && omRegionNames.of(code.toUpperCase())) || name; } catch (e) {}
    return { name, flag: String.fromCodePoint(...[...code].map(c => 0x1F1E6 + c.charCodeAt(0) - 97)) };
}

function omTime(m) {
    if (m.state === 'live') return m.status === 'HT' ? 'Пер.' : (m.minute != null ? `${m.minute}${m.extra ? '+' + m.extra : ''}'` : 'LIVE');
    if (m.state === 'final') return 'Конец';
    if (m.state === 'off') return m.status === 'PST' ? 'Перен.' : 'Отм.';
    if (m.status === 'TBD' || !m.ts) return '—';
    return new Date(m.ts * 1000).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Moscow' });
}

function toggleOtherMatches() {
    omOpen = !omOpen;
    document.getElementById('otherList').style.display = omOpen ? '' : 'none';
    const btn = document.getElementById('otherLeaguesBtn');
    btn.textContent = omOpen ? '✕ Скрыть список' : '🌍 Другие лиги сегодня';
    if (omOpen) { renderOtherMatches(); loadOtherMatches(); btn.scrollIntoView({ behavior: 'smooth' }); }
}

// «Лайв» всегда открывается карточками. iOS не перезапускает приложение, а сворачивает его,
// поэтому открытый список на весь день закрываем при сворачивании и при входе на вкладку.
function closeOtherMatches() {
    if (!omOpen) return;
    toggleOtherMatches();
    if (currentPage === 'live') window.scrollTo(0, 0);
}
document.addEventListener('visibilitychange', closeOtherMatches);

async function loadOtherMatches() {
    let d;
    try { d = await apiJson('/api/other_matches?t=' + Date.now()); } catch (e) { d = { error: 'Нет связи с сервером' }; }
    omError = d.status === 'ok' ? '' : (d.error || 'Ошибка загрузки');
    if (d.status === 'ok') omMatches = d.matches || [];
    omChecking = !!d.var_checking;
    if (omOpen) renderOtherMatches();
    // лиги с VAR сервер проверяет в фоне: заглянем за ответом раньше обычного обновления
    clearTimeout(omVarTimer);
    if (omOpen && d.var_checking && omVarTries < 12) { omVarTries++; omVarTimer = setTimeout(loadOtherMatches, 8000); }
    if (!d.var_checking) omVarTries = 0;
}

function omHasVar(m) { return !!m.league_var || (m.var || []).length > 0; }

function omSetFilter(f) { omFilter = f; omRenderList(); }
function omSetQuery(v) { omQuery = v.trim().toLowerCase(); omRenderList(); }

function omToggleLeague(el) {
    if (el.open) omOpenLeagues.add(el.dataset.key); else omOpenLeagues.delete(el.dataset.key);
}

function omToggleMatch(fid) {
    omOpenFixture = omOpenFixture === fid ? null : fid;
    omRenderList();
}

function renderOtherMatches() {
    const box = document.getElementById('otherList');
    if (!box) return;
    // поле поиска создаём один раз: при автообновлении не должны пропадать курсор и клавиатура
    if (!document.getElementById('omBody')) {
        box.innerHTML = `<div class="card">
            <div class="card-header"><h2>🌍 Другие лиги сегодня</h2></div>
            <div id="omChips" class="tools-chips"></div>
            <input class="om-search" type="search" placeholder="Страна, лига или команда" oninput="omSetQuery(this.value)">
            <div id="omBody"></div></div>`;
    }
    omRenderList();
}

function omRenderList() {
    const body = document.getElementById('omBody');
    if (!body) return;
    if (!omMatches) {
        body.innerHTML = omError
            ? `<div class="no-data"><div class="title">${escapeHtml(omError)}</div><button class="btn btn-primary" onclick="loadOtherMatches()" style="margin-top:12px;">🔄 Повторить</button></div>`
            : '<div class="skeleton" style="height:48px;"></div><div class="skeleton" style="height:48px;"></div>';
        return;
    }
    const count = s => omMatches.filter(m => m.state === s).length;
    document.getElementById('omChips').innerHTML = [['soon', 'Впереди', count('soon')], ['live', 'Идут', count('live')],
        ['var', '📺 С VAR', omMatches.filter(omHasVar).length], ['all', 'Все', omMatches.length]]
        .map(([k, t, n]) => `<button class="tools-chip ${omFilter === k ? 'on' : ''}" onclick="omSetFilter('${k}')">${t} · ${n}</button>`).join('');

    const groups = new Map();
    omMatches.forEach(m => {
        if (omFilter === 'var' ? !omHasVar(m) : (omFilter !== 'all' && m.state !== omFilter)) return;
        const c = omCountry(m);
        if (omQuery && ![c.name, m.country, m.league, m.home, m.away].join(' ').toLowerCase().includes(omQuery)) return;
        const key = String(m.league_id);
        if (!groups.has(key)) groups.set(key, { key, country: c, league: m.league, list: [] });
        groups.get(key).list.push(m);
    });
    const sorted = [...groups.values()].sort((a, b) => a.country.name.localeCompare(b.country.name, 'ru') || a.league.localeCompare(b.league));

    const keep = omOpenFixture ? document.getElementById('omBox' + omOpenFixture) : null;   // раскрытую карточку не перерисовываем
    body.innerHTML = (omError ? `<div style="font-size:11px;color:var(--red-400);margin-bottom:6px;">Не обновилось: ${escapeHtml(omError)}</div>` : '') +
        (sorted.map(g => {
            const live = g.list.filter(m => m.state === 'live').length;
            return `<details class="om-league" data-key="${escapeHtml(g.key)}" ontoggle="omToggleLeague(this)" ${omQuery || omOpenLeagues.has(g.key) ? 'open' : ''}>
                <summary><span class="om-flag">${g.country.flag}</span>
                    <span class="om-name">${escapeHtml(g.league)}${g.list[0].league_var ? ' <span class="om-var">VAR</span>' : ''}<small>${escapeHtml(g.country.name)}</small></span>
                    <span class="om-count">${live && omFilter !== 'live' ? `<span class="live">● ${live}</span>` : ''}${g.list.length}</span></summary>
                ${g.list.map(omMatchHtml).join('')}</details>`;
        }).join('') || '<div class="no-data"><div class="title">Матчей нет</div></div>') +
        '<div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Время московское. Бот на эти матчи не ставит и их не анализирует. Нажмите на матч: события, VAR, статистика, до начала — кэфы контор. Метка VAR: в последних матчах лиги API показывал решения VAR.' + (omChecking ? ' Проверяю лиги…' : '') + '</div>';

    const slot = omOpenFixture && document.getElementById('omBox' + omOpenFixture);
    if (!slot) return;
    if (keep) slot.replaceWith(keep);
    omLoadCard(omOpenFixture);
    if (keep) return;
    const m = omMatches.find(x => x.fixture_id === omOpenFixture);
    window.qbMatchCtx = { fixture_id: m.fixture_id, home: m.home, away: m.away, league: m.league, ts: m.ts };
    if (m.state === 'soon') loadBestOdds(m.fixture_id, 'omOdds' + m.fixture_id);
    else document.getElementById('omOdds' + m.fixture_id).innerHTML = '';
}

let omCardAt = 0, omCardFid = null;
async function omLoadCard(fid) {
    if (omCardFid === fid && Date.now() - omCardAt < 5000) return;      // фильтр и поиск не должны дёргать сервер
    omCardFid = fid; omCardAt = Date.now();
    const d = await apiJson('/api/other_match?fixture_id=' + fid + '&t=' + Date.now()).catch(() => ({ error: 'Нет связи с сервером' }));
    const box = document.getElementById('omLive' + fid);
    if (!box) return;
    if (d.status !== 'ok') {
        if (!box.dataset.ok) box.innerHTML = `<div class="om-hint">${escapeHtml(d.error || 'Нет данных')}</div>`;
        return;
    }
    const m = d.match, played = m.is_live || m.is_final;
    const events = m.events || [];
    if (played) document.getElementById('omOdds' + fid).innerHTML = '';     // предматчевые кэфы во время игры не действуют
    box.dataset.ok = '1';
    box.innerHTML = (typeof iptvWatchBtnHtml === 'function' && !m.is_final ? iptvWatchBtnHtml(m) : '') +
        (played && events.length ? liveTimelineHtml({ ...m, minute: m.is_final ? 90 : m.minute }) : '') +
        renderLiveExtras(m) + (m.is_live ? otherLiveOddsHtml(m) : '') +
        (played && !events.length ? '<div class="om-hint">Событий по этому матчу API пока не отдал.</div>' : '') +
        (!played ? '<div class="om-hint">События, VAR и статистика появятся после начала матча.</div>' : '') +
        (m.is_live && m.league_var === false ? '<div class="om-hint">В последних матчах этой лиги решений VAR в данных не было.</div>' : '');
}

function omMatchHtml(m) {
    const fid = Number(m.fixture_id);
    const score = m.home_goals != null && m.away_goals != null ? `<span class="om-score">${Number(m.home_goals)}<br>${Number(m.away_goals)}</span>` : '';
    const v = (m.var || [])[(m.var || []).length - 1];
    const lastVar = v ? `<span class="om-var ${v.cancel ? 'cancel' : ''}">VAR ${Number(v.minute) || ''}'</span>` : '';
    return `<div class="om-match" onclick="omToggleMatch(${fid})">
            <span class="om-time ${m.state === 'live' ? 'live' : ''}">${omTime(m)}</span>
            <span class="om-teams">${escapeHtml(m.home)}<br>${escapeHtml(m.away)}</span>${lastVar}${score}</div>` +
        (omOpenFixture === fid ? `<div class="om-odds" id="omBox${fid}"><div id="omLive${fid}"></div>
            <div id="omOdds${fid}" style="margin-top:10px;"><div class="skeleton" style="height:40px;"></div></div></div>` : '');
}

// ------------------------------------------------------------
// Идущие матчи других лиг карточками под своими
// ------------------------------------------------------------
let otherLiveData = null;
let otherLiveVarOnly = localStorage.getItem('qb_other_var') === '1';

function otherLiveCount() { return (otherLiveData || []).length; }

async function loadOtherLive() {
    const d = await apiJson('/api/other_live?t=' + Date.now()).catch(() => ({ error: 'Нет связи с сервером' }));
    const box = document.getElementById('otherLive');
    if (!box) return;
    if (d.status !== 'ok') {
        if (!otherLiveData) document.getElementById('liveCountOther').textContent = '—';
        if (!otherLiveData) box.innerHTML = `<div class="om-hint" style="text-align:center;">Другие лиги: ${escapeHtml(d.error || 'ошибка загрузки')}</div>`;
        return;
    }
    otherLiveData = (d.matches || []).map(m => {
        const c = omCountry(m);
        if (m.home_id) teamLogoIds[m.home] = teamLogoIds[m.home] || m.home_id;
        if (m.away_id) teamLogoIds[m.away] = teamLogoIds[m.away] || m.away_id;
        return { ...m, country: c.name, country_flag: c.flag };
    });
    renderLive();
    renderOtherLive();
}

function toggleOtherLiveVar(on) {
    otherLiveVarOnly = on;
    localStorage.setItem('qb_other_var', on ? '1' : '0');
    renderOtherLive();
}

function renderOtherLive() {
    const box = document.getElementById('otherLive');
    if (!box) return;
    if (!otherLiveData) {
        if (liveTab === 'other' && !box.innerHTML) box.innerHTML = '<div class="skeleton" style="height:100px;"></div>';
        return;
    }
    document.getElementById('liveCountOther').textContent = otherLiveData.length;
    if (!otherLiveData.length) {
        box.innerHTML = liveTab === 'other' ? '<div class="om-hint" style="text-align:center;margin:14px 0;">В других лигах сейчас никто не играет</div>' : '';
        return;
    }
    const withVar = otherLiveData.filter(m => m.league_var || (m.events || []).some(e => e.kind === 'var' || e.kind === 'var_other'));
    const shown = otherLiveVarOnly ? withVar : otherLiveData;
    box.innerHTML = `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin:14px 2px 8px;">
            <b style="font-size:14px;">🌍 Другие лиги</b>
            <span class="tools-chips"><button class="tools-chip ${otherLiveVarOnly ? '' : 'on'}" onclick="toggleOtherLiveVar(false)">Все · ${otherLiveData.length}</button>
            <button class="tools-chip ${otherLiveVarOnly ? 'on' : ''}" onclick="toggleOtherLiveVar(true)">📺 С VAR · ${withVar.length}</button></span></div>` +
        (shown.map(m => renderLiveCard(m)).join('') || '<div class="om-hint" style="text-align:center;">В лигах с VAR сейчас никто не играет</div>');
}

// лайв-кэфы вместо блока «Ставка бота»: на эти матчи бот не ставит
function otherLiveOddsHtml(m) {
    const o = m.live_odds;
    if (!o) return '<div class="om-hint">Лайв-кэфов в данных нет. Смотрите у своей конторы.</div>';
    const f = v => v ? Number(v).toFixed(2) : '—';
    const cell = (name, v) => `<div class="bet-stat"><span class="stat-label">${name}</span><span class="stat-value">${v}</span></div>`;
    const x = o.x12 || {};
    const tot = (name, t) => t ? cell(`${name} ${escapeHtml(o.line)} Б / М`, `${f(t.over)} / ${f(t.under)}`) : '';
    const totals = tot('Тотал', o.total) + tot('1-й тайм', o.h1);
    return (o.x12 ? `<div class="bet-stats" style="margin-top:10px;">${cell('П1', f(x['1']))}${cell('X', f(x['X']))}${cell('П2', f(x['2']))}</div>` : '') +
        (totals ? `<div class="bet-stats" style="margin-top:6px;grid-template-columns:repeat(${o.total && o.h1 ? 2 : 1},1fr);">${totals}</div>` : '') +
        '<div class="om-hint">Лайв-кэфы из общей ленты, могут отставать. У вашей конторы цена другая.</div>';
}

setInterval(() => {
    if (omOpen && document.visibilityState === 'visible' && currentPage === 'live') loadOtherMatches();
}, OM_REFRESH_MS);
