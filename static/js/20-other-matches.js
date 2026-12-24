// ============================================================
// «Лайв» → «Другие лиги сегодня»: матчи не из лиг бота, по странам и лигам.
// Нажатие на матч открывает кэфы контор (loadBestOdds). Бот на эти матчи не ставит.
// ============================================================
const OM_REFRESH_MS = 30000;
let omOpen = false;
let omMatches = null;            // null — ещё не загружали
let omError = '';
let omFilter = 'soon';           // soon | live | all
let omQuery = '';
let omOpenFixture = null;        // матч с раскрытыми кэфами
const omOpenLeagues = new Set();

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
    document.getElementById('liveList').style.display = omOpen ? 'none' : '';
    document.getElementById('otherLeaguesBtn').textContent = omOpen ? '← Назад к моим матчам' : '🌍 Другие лиги сегодня';
    if (omOpen) { renderOtherMatches(); loadOtherMatches(); }
}

async function loadOtherMatches() {
    let d;
    try { d = await apiJson('/api/other_matches?t=' + Date.now()); } catch (e) { d = { error: 'Нет связи с сервером' }; }
    omError = d.status === 'ok' ? '' : (d.error || 'Ошибка загрузки');
    if (d.status === 'ok') omMatches = d.matches || [];
    if (omOpen) renderOtherMatches();
}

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
    document.getElementById('omChips').innerHTML = [['soon', 'Впереди', count('soon')], ['live', 'Идут', count('live')], ['all', 'Все', omMatches.length]]
        .map(([k, t, n]) => `<button class="tools-chip ${omFilter === k ? 'on' : ''}" onclick="omSetFilter('${k}')">${t} · ${n}</button>`).join('');

    const groups = new Map();
    omMatches.forEach(m => {
        if (omFilter !== 'all' && m.state !== omFilter) return;
        const c = omCountry(m);
        if (omQuery && ![c.name, m.country, m.league, m.home, m.away].join(' ').toLowerCase().includes(omQuery)) return;
        const key = String(m.league_id);
        if (!groups.has(key)) groups.set(key, { key, country: c, league: m.league, list: [] });
        groups.get(key).list.push(m);
    });
    const sorted = [...groups.values()].sort((a, b) => a.country.name.localeCompare(b.country.name, 'ru') || a.league.localeCompare(b.league));

    const keep = omOpenFixture ? document.getElementById('omOdds' + omOpenFixture) : null;   // раскрытые кэфы не перезагружаем
    body.innerHTML = (omError ? `<div style="font-size:11px;color:var(--red-400);margin-bottom:6px;">Не обновилось: ${escapeHtml(omError)}</div>` : '') +
        (sorted.map(g => {
            const live = g.list.filter(m => m.state === 'live').length;
            return `<details class="om-league" data-key="${escapeHtml(g.key)}" ontoggle="omToggleLeague(this)" ${omQuery || omOpenLeagues.has(g.key) ? 'open' : ''}>
                <summary><span class="om-flag">${g.country.flag}</span>
                    <span class="om-name">${escapeHtml(g.league)}<small>${escapeHtml(g.country.name)}</small></span>
                    <span class="om-count">${live && omFilter === 'all' ? `<span class="live">● ${live}</span>` : ''}${g.list.length}</span></summary>
                ${g.list.map(omMatchHtml).join('')}</details>`;
        }).join('') || '<div class="no-data"><div class="title">Матчей нет</div></div>') +
        '<div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Время московское. Бот на эти матчи не ставит и их не анализирует. Нажмите на матч, чтобы увидеть кэфы контор.</div>';

    const slot = omOpenFixture && document.getElementById('omOdds' + omOpenFixture);
    if (!slot) return;
    if (keep) { slot.replaceWith(keep); return; }
    const m = omMatches.find(x => x.fixture_id === omOpenFixture);
    window.qbMatchCtx = { fixture_id: m.fixture_id, home: m.home, away: m.away, league: m.league, ts: m.ts };
    loadBestOdds(m.fixture_id, slot.id);
}

function omMatchHtml(m) {
    const fid = Number(m.fixture_id);
    const score = m.home_goals != null && m.away_goals != null ? `<span class="om-score">${Number(m.home_goals)}<br>${Number(m.away_goals)}</span>` : '';
    return `<div class="om-match" onclick="omToggleMatch(${fid})">
            <span class="om-time ${m.state === 'live' ? 'live' : ''}">${omTime(m)}</span>
            <span class="om-teams">${escapeHtml(m.home)}<br>${escapeHtml(m.away)}</span>${score}</div>` +
        (omOpenFixture === fid ? `<div class="om-odds" id="omOdds${fid}"><div class="skeleton" style="height:40px;"></div></div>` : '');
}

setInterval(() => {
    if (omOpen && document.visibilityState === 'visible' && currentPage === 'live') loadOtherMatches();
}, OM_REFRESH_MS);
