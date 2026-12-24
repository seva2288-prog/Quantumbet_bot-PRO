// ============================================================
// Карточки ставок: лестница цен у контор, кнопка 📺 «Смотреть», лента дат во вкладке «Матчи»
// ============================================================

// ---------- общая ленивая подгрузка: только карточки, которые видны на экране ----------
const _lazyQueue = [];
let _lazyRunning = 0;
const LAZY_MAX_PARALLEL = 2;

function _lazyPump() {
    while (_lazyRunning < LAZY_MAX_PARALLEL && _lazyQueue.length) {
        const job = _lazyQueue.shift();
        _lazyRunning++;
        Promise.resolve().then(job).catch(() => {}).finally(() => { _lazyRunning--; _lazyPump(); });
    }
}

const _lazyObserver = ('IntersectionObserver' in window) ? new IntersectionObserver(entries => {
    entries.forEach(en => {
        if (!en.isIntersecting) return;
        _lazyObserver.unobserve(en.target);
        const slots = en.target._lazySlots || [en.target];
        en.target._lazySlots = [];
        slots.forEach(sl => { if (sl._lazyLoad) _lazyQueue.push(sl._lazyLoad); });
        _lazyPump();
    });
}, { rootMargin: '200px 0px' }) : null;

function _lazyAttach(selector, loader) {
    document.querySelectorAll(selector).forEach(el => {
        if (el._lazyBound) return;
        el._lazyBound = true;
        el._lazyLoad = () => loader(el);
        // пустой слот скрыт (display:none) и сам не «виден» — следим за карточкой, в которой он лежит
        const target = el.closest('.bet-card') || el;
        if (_lazyObserver) {
            (target._lazySlots = target._lazySlots || []).push(el);
            _lazyObserver.observe(target);
        } else { _lazyQueue.push(el._lazyLoad); _lazyPump(); }
    });
}

// время начала (unix, МСК в строке) и «ещё не поздно ставить»
function cardKickoffTs(m) {
    const s = m.match_time || m.date || '';
    if (typeof iptvMskTs === 'function') {
        const ts = iptvMskTs(s);
        if (ts) return ts;
    }
    const iso = String(s).match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
    return iso ? Math.round(Date.UTC(+iso[1], +iso[2] - 1, +iso[3], +iso[4] - 3, +iso[5]) / 1000) : null;
}

// ============================================================
// 1. Лестница цен: кэфы контор на исход ставки против честной цены и «брать от»
// ============================================================
const LADDER_TTL_MS = 10 * 60 * 1000;
const _ladderCache = {};       // fixture_id -> {at, data}

function ladderSelection(label) {
    const s = String(label || '').trim().replace(/Х/g, 'X').replace(/х/g, 'X');
    const m = s.match(/^(1X|X2|12|П1|П2|X|ТБ 2\.5|ТМ 2\.5|ОБЗ нет|ОБЗ)(\s|$)/);
    return m ? m[1] : null;
}

function cardLadderSlot(m) {
    if (!m || !m.fixture_id || (m.result || 'pending') !== 'pending' || m.type === 'daymatch') return '';
    const best = m.best_bet || {};
    const sel = ladderSelection(best.label || m.bet);
    if (!sel) return '';
    const ko = cardKickoffTs(m);
    if (ko && ko < Date.now() / 1000) return '';          // матч начался: прематч-цены уже не нужны
    const take = best.min_odds ? Number(best.min_odds) : 0;
    const our = Number(best.odds || m.odds) || 0;
    const hit = _ladderCache[m.fixture_id];
    const inner = hit && Date.now() - hit.at < LADDER_TTL_MS ? ladderHtml(hit.data, sel, take, our) : '';
    return `<div class="card-ladder" data-fid="${Number(m.fixture_id)}" data-sel="${escapeHtml(sel)}" data-take="${take}" data-our="${our}">${inner}</div>`;
}

async function loadLadder(el) {
    const fid = el.dataset.fid;
    let hit = _ladderCache[fid];
    if (!hit || Date.now() - hit.at >= LADDER_TTL_MS) {
        let d = null;
        try {
            const r = await fetch(API_BASE + '/api/best_odds?rows=25&fixture_id=' + encodeURIComponent(fid));
            d = r.ok ? await r.json() : null;
        } catch (e) { d = null; }
        hit = _ladderCache[fid] = { at: Date.now(), data: d && d.status === 'ok' ? d : null };
    }
    document.querySelectorAll(`.card-ladder[data-fid="${fid}"]`).forEach(x => {
        x.innerHTML = ladderHtml(hit.data, x.dataset.sel, Number(x.dataset.take) || 0, Number(x.dataset.our) || 0);
    });
}

function ladderHtml(data, sel, take, our) {
    if (!data) return '';
    const s = (data.selections || []).find(x => x.selection === sel);
    if (!s || !(s.rows || []).length) return '';
    const fair = Number(s.fair_odds) || 0;
    const thr = take || fair;                               // без «брать от» — порог честная цена
    const rows = s.rows.filter(r => !r.stale);
    if (!rows.length) return '';
    const vals = rows.map(r => r.odds).concat([fair, take, our].filter(v => v > 1));
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const padV = Math.max((hi - lo) * 0.12, 0.02);
    lo -= padV; hi += padV;
    const pos = v => ((v - lo) / (hi - lo) * 100).toFixed(1);
    const good = r => thr > 1 && r.odds >= thr - 1e-9;
    const dots = rows.slice().reverse().map(r => {
        const cls = r.sharp ? 'lad-dot sharp' : good(r) ? 'lad-dot good' : 'lad-dot';
        return `<span class="${cls}" style="left:${pos(r.odds)}%;" title="${escapeHtml(r.bm)} ${Number(r.odds).toFixed(2)}${r.equivalent ? ' · ' + escapeHtml(r.market) : ''}"></span>`;
    }).join('');
    const marks = (fair > 1 ? `<span class="lad-fair" style="left:${pos(fair)}%;"></span><span class="lad-lbl lad-lbl-fair" style="left:${pos(fair)}%;">честный ${fair.toFixed(2)}</span>` : '')
        + (take > 1 ? `<span class="lad-take" style="left:${pos(take)}%;"></span><span class="lad-lbl lad-lbl-take" style="left:${pos(take)}%;">от ${take.toFixed(2)}</span>` : '');
    const greens = rows.filter(r => good(r) && !r.sharp);
    const chips = rows.slice(0, 6).map(r =>
        `<span class="lad-chip ${r.sharp ? 'sharp' : good(r) ? 'good' : ''}">${escapeHtml(r.bm)} <b>${Number(r.odds).toFixed(2)}</b>${r.equivalent ? '*' : ''}</span>`
    ).join('') + (rows.length > 6 ? `<span class="lad-chip more">+${rows.length - 6}</span>` : '');
    const verdict = thr > 1
        ? (greens.length
            ? `<span style="color:var(--emerald-400);font-weight:800;">${greens.length} ${greens.length === 1 ? 'контора даёт' : greens.length < 5 ? 'конторы дают' : 'контор дают'} от ${thr.toFixed(2)}</span>`
            : `<span style="color:var(--text-tertiary);font-weight:700;">Сейчас никто не даёт от ${thr.toFixed(2)}</span>`)
        : '';
    const eq = rows.slice(0, 6).some(r => r.equivalent) ? ' · * равный рынок (фора ±0.5)' : '';
    return `<div class="lad-head">💹 Цены контор · ${escapeHtml(sel)} ${verdict}</div>
        <div class="lad-scale">${marks}<div class="lad-track"></div>${dots}</div>
        <div class="lad-chips">${chips}</div>
        <div class="lad-note">🔵 Pinnacle${eq}</div>`;
}

// ============================================================
// 4. Кнопка 📺 на карточке: если в телепрограмме плейлиста нашёлся этот матч
// ============================================================
const TV_TTL_MS = 15 * 60 * 1000;
const _tvCache = {};            // ключ матча -> {at, channels}

function cardTvSlot(m) {
    if (typeof iptvConfigured !== 'function' || !iptvConfigured()) return '';
    if (!m || !m.home || !m.away || (m.result || 'pending') !== 'pending') return '';
    const ko = cardKickoffTs(m);
    const now = Date.now() / 1000;
    if (!ko || ko < now - 2.5 * 3600 || ko > now + 24 * 3600) return '';   // только сегодня-завтра и идущие
    const key = `${m.home}|${m.away}|${ko}`;
    const hit = _tvCache[key];
    const inner = hit && Date.now() - hit.at < TV_TTL_MS ? tvBtnHtml(hit.channels) : '';
    return `<span class="card-tv" data-key="${escapeHtml(key)}" data-home="${escapeHtml(m.home)}" data-away="${escapeHtml(m.away)}"
        data-league="${escapeHtml(m.league || '')}" data-ts="${ko}">${inner}</span>`;
}

function tvBtnHtml(channels) {
    if (!channels || !channels.length) return '';
    const names = channels.slice(0, 3).map(c => c.name).join(', ');
    return `<button class="tv-btn" onclick="cardTvPlay(this, event)" title="${escapeHtml(names)}">📺</button>`;
}

async function loadCardTv(el, attempt = 0) {
    const key = el.dataset.key;
    let hit = _tvCache[key];
    if (!hit || Date.now() - hit.at >= TV_TTL_MS) {
        let d = null;
        try {
            const r = await fetch(API_BASE + '/api/iptv/suggest', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ playlist: iptvPlaylist(), home: el.dataset.home, away: el.dataset.away,
                                       league: el.dataset.league, kickoff_ts: Number(el.dataset.ts) || null }),
            });
            d = r.ok ? await r.json() : null;
        } catch (e) { d = null; }
        if (d && d.status === 'ok' && d.epg_status === 'loading' && attempt < 6) {
            setTimeout(() => { _lazyQueue.push(() => loadCardTv(el, attempt + 1)); _lazyPump(); }, 8000);
            return;
        }
        // только совпадения по телепрограмме: «по названию лиги» — догадка, значок не показываем
        const ch = d && d.status === 'ok' ? (d.channels || []).filter(c => c.why === 'epg') : [];
        hit = _tvCache[key] = { at: Date.now(), channels: ch };
    }
    document.querySelectorAll('.card-tv').forEach(x => {
        if (x.dataset.key === key) x.innerHTML = tvBtnHtml(hit.channels);
    });
}

function cardTvPlay(btn, ev) {
    if (ev) { ev.stopPropagation(); ev.preventDefault(); }
    const el = btn.closest('.card-tv');
    const hit = el ? _tvCache[el.dataset.key] : null;
    if (!hit || !hit.channels.length) return;
    if (hit.channels.length === 1) {
        // один канал — сразу в VLC
        window.iptvSuggested = hit.channels;
        iptvPlay(hit.channels[0].i);
        return;
    }
    iptvOpen({ home: el.dataset.home, away: el.dataset.away, league: el.dataset.league,
               kickoff_ts: Number(el.dataset.ts) || null });
}

function initCardExtras() {
    _lazyAttach('.card-ladder[data-fid]', el => el.innerHTML ? null : loadLadder(el));
    _lazyAttach('.card-tv[data-key]', el => el.innerHTML ? null : loadCardTv(el));
}

// ============================================================
// 6. Лента дат во вкладке «Матчи» (как в Майскоре): неделя назад и неделя вперёд
// ============================================================
const DAY_STRIP_BACK = 7;
const DAY_STRIP_FWD = 7;
const _WD = ['ВС', 'ПН', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ'];

function mskNow() { return new Date(Date.now() + 3 * 3600 * 1000); }     // поля UTC = время МСК
function dayKeyOf(d) { return String(d.getUTCDate()).padStart(2, '0') + '.' + String(d.getUTCMonth() + 1).padStart(2, '0'); }
function todayDayKey() { return dayKeyOf(mskNow()); }

let matchesDay = null;          // null — ещё не выбран (первый показ: сегодня), 'all' — все дни

// «24.12.2026 21:00», «24.12 21:00» или «2026-12-24 ...» -> «24.12»
function itemDayKey(it) {
    for (const s of [it.match_time, it.date]) {
        const t = String(s || '');
        let mt = t.match(/^(\d{1,2})\.(\d{1,2})/);
        if (mt) return mt[1].padStart(2, '0') + '.' + mt[2].padStart(2, '0');
        mt = t.match(/^\d{4}-(\d{2})-(\d{2})/);
        if (mt) return mt[2] + '.' + mt[1];
    }
    return '';
}

function dayStripDays() {
    const base = mskNow();
    const out = [];
    for (let i = -DAY_STRIP_BACK; i <= DAY_STRIP_FWD; i++) {
        const d = new Date(base.getTime() + i * 86400000);
        out.push({ key: dayKeyOf(d), wd: i === 0 ? 'Сегодня' : i === -1 ? 'Вчера' : i === 1 ? 'Завтра' : _WD[d.getUTCDay()], offset: i });
    }
    return out;
}

// фильтр по дню; counts — сколько ставок по каждому дню до фильтра
function applyDayFilter(items) {
    if (matchesDay === null) matchesDay = todayDayKey();
    loadWeekMatches();
    const counts = {};
    items.forEach(it => { const k = itemDayKey(it); if (k) counts[k] = (counts[k] || 0) + 1; });
    renderDayStrip(counts, items.length);
    if (matchesDay === 'all') return items;
    return items.filter(it => itemDayKey(it) === matchesDay);
}

function renderDayStrip(counts, total) {
    const box = document.getElementById('dayStrip');
    if (!box) return;
    const prevScroll = box.querySelector('.day-strip-scroll');
    const keepX = prevScroll ? prevScroll.scrollLeft : null;
    // n — ставок бота в этот день (зелёный бейдж), games — всех матчей лиг бота (серым, если сервер их отдаёт)
    const chip = (key, top, bottom, n, extra, games) => `<button class="day-chip ${matchesDay === key ? 'sel' : ''} ${extra || ''}"
        onclick="setMatchesDay('${key}')"><span class="dc-top">${top}</span><span class="dc-date">${bottom}</span>
        <span class="dc-n">${n ? n : ''}</span>${games ? `<span class="dc-games">${games} матч.</span>` : ''}</button>`;
    const all = weekData && weekData.ok ? weekData.counts : {};
    const days = dayStripDays().map(d => chip(d.key, d.wd, d.key, counts[d.key] || 0,
        (d.offset === 0 ? 'today' : '') + (weekData && weekData.ok && !all[d.key] && !weekData.failed.has(d.key) ? ' no-games' : ''), all[d.key]));
    box.innerHTML = `<div class="day-strip-scroll">${chip('all', 'Все', 'дни', total, 'all')}${days.join('')}</div>`;
    const sc = box.querySelector('.day-strip-scroll');
    if (keepX !== null && !box._needCenter) { sc.style.scrollBehavior = 'auto'; sc.scrollLeft = keepX; sc.style.scrollBehavior = ''; return; }
    centerDayStrip(box);
}

function centerDayStrip(box, tries = 0) {
    const sc = box.querySelector('.day-strip-scroll');
    const sel = sc && sc.querySelector('.day-chip.sel');
    if (!sel) return;
    if (!sc.clientWidth) {                       // вкладка ещё скрыта — попробуем на следующих кадрах
        box._needCenter = true;
        if (tries < 60) requestAnimationFrame(() => centerDayStrip(box, tries + 1));
        return;
    }
    box._needCenter = false;
    sc.style.scrollBehavior = 'auto';
    sc.scrollLeft = sel.offsetLeft - (sc.clientWidth - sel.offsetWidth) / 2;
    sc.style.scrollBehavior = '';
}

function setMatchesDay(key) {
    matchesDay = key;
    const box = document.getElementById('dayStrip');
    if (box) box._needCenter = true;
    if (typeof haptic === 'function') haptic(6);
    if (typeof renderMatchesPage === 'function') renderMatchesPage();
    window.scrollTo({ top: 0, behavior: 'smooth' });
}

// пусто в выбранный день — подсказка с ближайшим днём, где есть ставки
function dayEmptyHint() {
    if (!matchesDay || matchesDay === 'all') return '';
    const box = document.getElementById('dayStrip');
    const days = dayStripDays();
    const idx = days.findIndex(d => d.key === matchesDay);
    const withBets = [...(box ? box.querySelectorAll('.day-chip') : [])]
        .filter(b => !b.classList.contains('all') && b.querySelector('.dc-n').textContent)
        .map(b => b.querySelector('.dc-date').textContent);
    const later = days.slice(idx + 1).find(d => withBets.includes(d.key));
    const earlier = days.slice(0, Math.max(idx, 0)).reverse().find(d => withBets.includes(d.key));
    const target = later || earlier;
    return target ? `<button class="btn btn-outline" style="margin-top:12px;padding:6px 14px;font-size:12px;"
        onclick="setMatchesDay('${target.key}')">Ближайшие ставки: ${target.key} →</button>` : '';
}

// ---------- все матчи недели (если сервер умеет /api/week_matches): счётчики в ленте и «другие матчи дня» ----------
const WEEK_TTL_MS = 5 * 60 * 1000;
let weekData = null;            // {at, ok, byDate: {'24.12': [матчи]}, counts: {'24.12': N}}
let _weekLoading = false;

function isoToDayKey(iso) {
    const mt = String(iso || '').match(/^\d{4}-(\d{2})-(\d{2})/);
    return mt ? mt[2] + '.' + mt[1] : '';
}

async function loadWeekMatches() {
    if (_weekLoading) return;
    if (weekData && Date.now() - weekData.at < WEEK_TTL_MS) return;
    _weekLoading = true;
    let d = null;
    try {
        const r = await fetch(API_BASE + `/api/week_matches?days=${DAY_STRIP_FWD}&back=${DAY_STRIP_BACK}`);
        d = r.ok ? await r.json() : null;
    } catch (e) { d = null; }
    _weekLoading = false;
    const byDate = {}, counts = {};
    if (d && d.status === 'ok') {
        (d.matches || []).forEach(m => { const k = isoToDayKey(m.date); (byDate[k] = byDate[k] || []).push(m); });
        (d.dates || []).forEach(x => { counts[isoToDayKey(x.date)] = x.matches || 0; });
    }
    // failed_dates: API не ответил по дню — это не «матчей нет», такой день не гасим
    const failed = new Set(((d && d.failed_dates) || []).map(isoToDayKey));
    weekData = { at: Date.now(), ok: !!(d && d.status === 'ok'), byDate, counts, failed };
    if (weekData.ok && typeof currentPage !== 'undefined' && currentPage === 'matches') renderMatchesPage();
}

function weekMatchStatusHtml(m) {
    const st = m.status || '';
    const hasScore = m.home_goals != null && m.away_goals != null;
    if (['1H', '2H', 'HT', 'ET', 'P', 'BT', 'LIVE'].includes(st)) {
        return `<span class="wm-live">${st === 'HT' ? 'HT' : (m.elapsed || '') + "'"}</span>${hasScore ? `<b class="wm-score live">${m.home_goals}:${m.away_goals}</b>` : ''}`;
    }
    if (['FT', 'AET', 'PEN'].includes(st) && hasScore) return `<b class="wm-score">${m.home_goals}:${m.away_goals}</b>`;
    if (['PST', 'CANC', 'ABD'].includes(st)) return '<span class="wm-off">перенесён</span>';
    const t = String(m.match_time || '').match(/(\d{1,2}:\d{2})/);
    return `<span class="wm-time">${t ? t[1] : ''}</span>`;
}

// матчи выбранного дня без ставки бота, по лигам — как список в Майскоре
function renderDayOtherMatches(shownItems) {
    const box = document.getElementById('dayOtherMatches');
    if (!box) return;
    if (!weekData || !weekData.ok || !matchesDay || matchesDay === 'all') { box.innerHTML = ''; return; }
    const withCard = new Set((shownItems || []).map(i => String(i.fixture_id || '')));
    const list = (weekData.byDate[matchesDay] || []).filter(m => !withCard.has(String(m.fixture_id)));
    if (!list.length) { box.innerHTML = ''; return; }
    const groups = {};
    list.forEach(m => { const k = m.league || '—'; (groups[k] = groups[k] || []).push(m); });
    const html = Object.entries(groups).map(([lg, ms]) => {
        const f = ms[0];
        return `<div class="wm-league">${typeof leagueIconHtml === 'function' ? leagueIconHtml(f) : '🏆'}
                <span>${escapeHtml(lg)}</span>${f.country ? `<span class="wm-country">${escapeHtml(f.country)}</span>` : ''}
                <span class="wm-n">${ms.length}</span></div>`
            + ms.map(m => `<div class="wm-row">
                <div class="wm-st">${weekMatchStatusHtml(m)}</div>
                <div class="wm-teams">
                    <div>${typeof teamLogoHtml === 'function' ? teamLogoHtml(m.home) : ''}<span>${escapeHtml(m.home)}</span></div>
                    <div>${typeof teamLogoHtml === 'function' ? teamLogoHtml(m.away) : ''}<span>${escapeHtml(m.away)}</span></div>
                </div>
                ${m.bet ? `<span class="wm-bet">${escapeHtml(m.bet.bet || '')}</span>` : ''}
            </div>`).join('');
    }).join('');
    box.innerHTML = `<div class="card wm-card"><div class="card-header"><h2>⚽ Все матчи дня</h2>
        <span style="font-size:11px;color:var(--text-tertiary);">${list.length} без ставки бота</span></div>${html}</div>`;
}
