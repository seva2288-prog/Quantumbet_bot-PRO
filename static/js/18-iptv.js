// ============================================================
// IPTV: каналы из плейлиста пользователя, открытие в VLC
// Ссылка на плейлист — только в localStorage этого телефона. Сервер бота лишь скачивает
// и разбирает плейлист (http-ссылку страница по https сама не загрузит) и ищет матч
// в телепрограмме. Видео идёт из IPTV прямо в VLC, мимо сервера.
// ============================================================
const IPTV_KEY = 'qb_iptv_playlist';
const IPTV_FAV_KEY = 'qb_iptv_favs';
const IPTV_SPORT_RE = /sport|спорт|футбол|football|soccer|матч|match|setanta|dazn|eurosport|bein|espn|premier|laliga|liga|serie|bundesliga|ligue|uefa|champions|okko|viaplay|canal\+|sky|supersport/i;
let iptvChannels = null;        // [{i, name, group, logo, url}]
let iptvGroup = 'sport';
let iptvSuggestTimer = null;

function iptvPlaylist() {
    try { return localStorage.getItem(IPTV_KEY) || ''; } catch (e) { return ''; }
}
function iptvConfigured() { return !!iptvPlaylist(); }

function iptvFavs() {
    try { return JSON.parse(localStorage.getItem(IPTV_FAV_KEY) || '[]'); } catch (e) { return []; }
}
function iptvToggleFav(name) {
    const f = iptvFavs();
    const k = f.indexOf(name);
    if (k >= 0) f.splice(k, 1); else f.push(name);
    try { localStorage.setItem(IPTV_FAV_KEY, JSON.stringify(f)); } catch (e) {}
    iptvRenderList();
}

function iptvSettingsInit() {
    const inp = document.getElementById('iptvPlaylistInput');
    const st = document.getElementById('iptvSettingsStatus');
    if (!inp) return;
    inp.value = iptvPlaylist();
    if (st) st.textContent = iptvConfigured() ? '✅ Плейлист сохранён' : 'Плейлист не задан';
}

async function iptvSavePlaylist() {
    const v = (document.getElementById('iptvPlaylistInput').value || '').trim();
    const st = document.getElementById('iptvSettingsStatus');
    if (!/^https?:\/\//i.test(v)) { showNotification('⚠️ Ссылка должна начинаться с http:// или https://', 'error'); return; }
    try { localStorage.setItem(IPTV_KEY, v); } catch (e) {}
    iptvChannels = null;
    st.textContent = '⏳ Проверяю плейлист…';
    const ok = await iptvLoad(true);
    st.textContent = ok ? `✅ Сохранено: каналов ${iptvChannels.length}` : '⚠️ Сохранено, но плейлист не загрузился (см. сообщение)';
}

function iptvClearPlaylist() {
    try { localStorage.removeItem(IPTV_KEY); } catch (e) {}
    iptvChannels = null;
    iptvSettingsInit();
    showNotification('Плейлист удалён с телефона', 'success');
}

async function iptvLoad(refresh) {
    if (iptvChannels && !refresh) return true;
    const d = await apiJson('/api/iptv/channels', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ playlist: iptvPlaylist(), refresh: !!refresh }),
    });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Плейлист не загрузился'), 'error'); return false; }
    iptvChannels = d.channels || [];
    return true;
}

function iptvVlcUrl(url) {
    return 'vlc-x-callback://x-callback-url/stream?url=' + encodeURIComponent(url);
}

function iptvPlay(i) {
    const ch = (iptvChannels || []).find(c => c.i === i) || (window.iptvSuggested || []).find(c => c.i === i);
    if (!ch) return;
    if (typeof haptic === 'function') haptic(8);
    window.location.href = iptvVlcUrl(ch.url);
}

async function iptvCopy(i) {
    const ch = (iptvChannels || []).find(c => c.i === i) || (window.iptvSuggested || []).find(c => c.i === i);
    if (!ch) return;
    try { await navigator.clipboard.writeText(ch.url); showNotification('📋 Ссылка на канал скопирована', 'success'); }
    catch (e) { showNotification('⚠️ Не удалось скопировать', 'error'); }
}

function iptvRowHtml(c, extra) {
    const fav = iptvFavs().includes(c.name);
    const logo = c.logo && /^https:\/\//i.test(c.logo)
        ? `<img src="${escapeHtml(c.logo)}" alt="" loading="lazy" style="width:28px;height:28px;object-fit:contain;border-radius:4px;flex-shrink:0;" onerror="this.style.display='none'">`
        : '<span style="width:28px;text-align:center;flex-shrink:0;">📺</span>';
    return `<div style="display:flex;align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid var(--border-color);">
        ${logo}
        <div style="flex:1;min-width:0;">
            <div style="font-weight:700;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escapeHtml(c.name)}</div>
            <div style="font-size:10px;color:var(--text-tertiary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${extra || escapeHtml(c.group || '')}</div>
        </div>
        <button class="btn btn-outline" style="padding:4px 8px;font-size:12px;" onclick="iptvToggleFav(${JSON.stringify(c.name).replace(/"/g, '&quot;')})">${fav ? '★' : '☆'}</button>
        <button class="btn btn-outline" style="padding:4px 8px;font-size:12px;" onclick="iptvCopy(${c.i})" title="Скопировать ссылку">📋</button>
        <button class="btn btn-primary" style="padding:5px 10px;font-size:11px;" onclick="iptvPlay(${c.i})">▶ VLC</button>
    </div>`;
}

function iptvRenderGroups() {
    const box = document.getElementById('iptvGroups');
    const opts = [['fav', '★ Избранное'], ['sport', '⚽ Спорт'], ['all', 'Все']];
    box.innerHTML = opts.map(([k, t]) =>
        `<button class="tools-chip ${iptvGroup === k ? 'on' : ''}" onclick="iptvGroup='${k}';iptvRenderGroups();iptvRenderList();">${t}</button>`).join('');
}

function iptvRenderList() {
    const box = document.getElementById('iptvList');
    if (!box) return;
    if (!iptvChannels) { box.innerHTML = '<div style="padding:12px;color:var(--text-tertiary);">⏳ Загружаю каналы…</div>'; return; }
    const q = (document.getElementById('iptvSearch').value || '').trim().toLowerCase();
    const favs = iptvFavs();
    let list = iptvChannels;
    if (q) list = list.filter(c => (c.name + ' ' + c.group).toLowerCase().includes(q));
    else if (iptvGroup === 'fav') list = list.filter(c => favs.includes(c.name));
    else if (iptvGroup === 'sport') list = list.filter(c => IPTV_SPORT_RE.test(c.group + ' ' + c.name));
    if (!q) list = list.slice().sort((a, b) => (favs.includes(b.name) ? 1 : 0) - (favs.includes(a.name) ? 1 : 0));
    const shown = list.slice(0, 150);
    box.innerHTML = shown.length
        ? shown.map(c => iptvRowHtml(c)).join('') +
          (list.length > shown.length ? `<div style="font-size:10px;color:var(--text-tertiary);padding:8px 0;">Показано 150 из ${list.length}. Уточните поиск.</div>` : '')
        : `<div style="padding:12px;color:var(--text-tertiary);">${iptvGroup === 'fav' && !q ? 'В избранном пусто: нажмите ☆ у канала.' : 'Ничего не найдено.'}</div>`;
}

async function iptvOpen(ctx) {
    if (!iptvConfigured()) {
        showNotification('Сначала вставьте ссылку на плейлист в Настройках → IPTV', 'error');
        if (typeof openSettings === 'function') openSettings();
        return;
    }
    clearTimeout(iptvSuggestTimer);
    document.getElementById('iptvTitle').textContent = ctx ? `📺 ${ctx.home} – ${ctx.away}` : '📺 Каналы';
    document.getElementById('iptvSuggest').innerHTML = '';
    document.getElementById('iptvSearch').value = '';
    iptvGroup = iptvFavs().length ? 'fav' : 'sport';
    iptvRenderGroups();
    document.getElementById('iptvModal').classList.add('active');
    iptvRenderList();
    const ok = await iptvLoad(false);
    if (ok && iptvGroup === 'fav' && !iptvChannels.some(c => iptvFavs().includes(c.name))) iptvGroup = 'sport';
    iptvRenderGroups();
    iptvRenderList();
    if (ctx && ok) iptvSuggestFor(ctx, 0);
}

function iptvClose() {
    clearTimeout(iptvSuggestTimer);
    document.getElementById('iptvModal').classList.remove('active');
}

async function iptvSuggestFor(ctx, attempt) {
    const box = document.getElementById('iptvSuggest');
    if (!document.getElementById('iptvModal').classList.contains('active')) return;
    if (attempt === 0) box.innerHTML = '<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">🔎 Ищу матч в телепрограмме…</div>';
    const d = await apiJson('/api/iptv/suggest', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ playlist: iptvPlaylist(), home: ctx.home, away: ctx.away,
                               league: ctx.league || '', kickoff_ts: ctx.kickoff_ts || null }),
    });
    if (d.status !== 'ok') { box.innerHTML = ''; return; }
    window.iptvSuggested = d.channels || [];
    const head = '<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:4px;text-transform:uppercase;letter-spacing:1px;font-weight:700;">Где показывают</div>';
    let note = '';
    if (d.epg_status === 'loading' && attempt < 8) {
        note = '⏳ Загружается телепрограмма, обновлю через несколько секунд…';
        iptvSuggestTimer = setTimeout(() => iptvSuggestFor(ctx, attempt + 1), 5000);
    } else if (d.epg_status === 'none') {
        note = 'В плейлисте нет телепрограммы: выберите канал вручную.';
    } else if (d.epg_status === 'error') {
        note = 'Телепрограмма не загрузилась: выберите канал вручную.';
    } else if (!window.iptvSuggested.length) {
        note = 'В телепрограмме матч не нашёл: выберите канал вручную.';
    }
    const rows = window.iptvSuggested.map(c => iptvRowHtml(c,
        c.why === 'epg' ? `🕒 ${escapeHtml(c.start)} · ${escapeHtml(c.title)}` : `по названию лиги · ${escapeHtml(c.group || '')}`)).join('');
    box.innerHTML = head + rows + (note ? `<div style="font-size:11px;color:var(--text-tertiary);margin:6px 0 10px;">${note}</div>` : '<div style="height:10px;"></div>');
}

// из карточек: данные матча лежат в data-атрибутах кнопки
function iptvWatchFromEl(el, ev) {
    if (ev) ev.stopPropagation();
    const ds = el.dataset;
    iptvOpen({ home: ds.home || '', away: ds.away || '', league: ds.league || '',
               kickoff_ts: ds.ts ? Number(ds.ts) : null });
}

// «18.12.2026 22:45» или «18.12 22:45» (МСК) -> unix-время
function iptvMskTs(s) {
    const mt = String(s || '').match(/(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\s+(\d{1,2}):(\d{2})/);
    if (!mt) return null;
    const y = mt[3] ? Number(mt[3]) : new Date().getFullYear();
    return Math.round(Date.UTC(y, Number(mt[2]) - 1, Number(mt[1]), Number(mt[4]) - 3, Number(mt[5])) / 1000);
}

function iptvWatchBtnHtml(m, style) {
    if (!iptvConfigured() || !m || !m.home) return '';
    const ts = m.kickoff_ts || m.timestamp || m.ts || iptvMskTs(m.match_time) || '';
    return `<button class="btn btn-outline" style="${style || 'padding:4px 8px;font-size:11px;'}" onclick="iptvWatchFromEl(this, event)"
        data-home="${escapeHtml(m.home)}" data-away="${escapeHtml(m.away || '')}" data-league="${escapeHtml(m.league || '')}" data-ts="${escapeHtml(ts)}">📺 Смотреть</button>`;
}

document.addEventListener('DOMContentLoaded', iptvSettingsInit);
if (document.readyState !== 'loading') iptvSettingsInit();
