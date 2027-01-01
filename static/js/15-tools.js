// ============================================================
// ИНСТРУМЕНТЫ: проверка кэфа, банкролл (Келли), сигнал 85', панель CLV, разборы
// ============================================================
const OC_SELECTIONS = ['П1', 'X', 'П2', '1X', 'X2', '12', 'ТБ 1.5', 'ТМ 1.5', 'ТБ 2.5', 'ТМ 2.5',
                       'ТБ 3.5', 'ТМ 3.5', 'ОБЗ', 'ОБЗ нет'];
let ocSelection = 'П1';
let bankroll = null;            // {bank, kelly_fraction, max_pct, min_edge}
let clvWeeklyChart = null;

async function apiJson(path, opts) {
    const r = await fetch(API_BASE + path, opts);
    let data = {};
    try { data = await r.json(); } catch (e) {}
    if (!r.ok && !data.error) data.error = 'Ошибка ' + r.status;
    return data;
}

function fmtSigned(v, digits = 1) {
    if (v == null || isNaN(v)) return '—';
    return (v > 0 ? '+' : '') + Number(v).toFixed(digits) + '%';
}

function signColor(v) {
    return v == null ? 'var(--text-secondary)' : v >= 0 ? 'var(--emerald-400)' : 'var(--red-400)';
}

// ------------------------------------------------------------
// Банкролл
// ------------------------------------------------------------
async function loadBankroll() {
    const d = await apiJson('/api/bankroll?t=' + Date.now());
    if (d.status === 'ok') bankroll = d;
    return bankroll;
}

// Ставка по дробному Келли (та же формула, что на сервере). p — в процентах.
function kellyStake(probPct, odds) {
    if (!bankroll) return 0;
    const p = Number(probPct) / 100, o = Number(odds);
    if (!(p > 0 && p < 1) || !(o > 1)) return 0;
    const f = (p * o - 1) / (o - 1);
    if (f <= 0) return 0;
    const stake = bankroll.bank * f * bankroll.kelly_fraction;
    return Math.round(Math.min(stake, bankroll.bank * bankroll.max_pct / 100) * 100) / 100;
}

function fillBankrollForm() {
    if (!bankroll) return;
    document.getElementById('brBank').value = bankroll.bank;
    document.getElementById('brFraction').value = bankroll.kelly_fraction;
    document.getElementById('brMax').value = bankroll.max_pct;
    document.getElementById('brEdge').value = bankroll.min_edge;
}

async function saveBankroll() {
    const body = {
        bank: document.getElementById('brBank').value,
        kelly_fraction: document.getElementById('brFraction').value,
        max_pct: document.getElementById('brMax').value,
        min_edge: document.getElementById('brEdge').value,
    };
    const d = await apiJson('/api/bankroll', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    });
    if (d.status === 'ok') {
        bankroll = d;
        fillBankrollForm();
        showNotification('💾 Банкролл сохранён', 'success');
    } else {
        showNotification('⚠️ ' + (d.error || 'Не сохранилось'), 'error');
    }
}

// ------------------------------------------------------------
// Проверка кэфа
// ------------------------------------------------------------
function renderOcSelections() {
    const box = document.getElementById('ocSelections');
    if (!box) return;
    box.innerHTML = OC_SELECTIONS.map(s =>
        `<button class="tools-chip ${s === ocSelection ? 'on' : ''}" onclick="pickOcSelection('${s}')">${escapeHtml(s)}</button>`
    ).join('');
}

function pickOcSelection(s) {
    ocSelection = s;
    renderOcSelections();
}

async function loadOcFixtures() {
    const sel = document.getElementById('ocFixture');
    if (!sel) return;
    const d = await apiJson('/api/odds_check/fixtures?t=' + Date.now());
    const list = d.fixtures || [];
    window.ocFixtureList = list;
    if (!list.length) {
        sel.innerHTML = `<option value="">${escapeHtml(d.error || 'Нет предстоящих матчей в лигах бота')}</option>`;
        return;
    }
    const prev = sel.value;
    sel.innerHTML = '<option value="">Выберите матч…</option>' + list.map(f =>
        `<option value="${f.fixture_id}">${escapeHtml(f.time)} · ${escapeHtml(f.home)} – ${escapeHtml(f.away)} (${escapeHtml(f.league)})</option>`
    ).join('');
    if (prev) sel.value = prev;
}

// «Вероятные исходы» матча: самые проходимые исходы, ✅ — вероятно и кэф выше честного
function probableRowsHtml(rows, clickable) {
    return (rows || []).map(r => {
        const isBet = r.verdict === 'bet';
        const col = isBet ? 'var(--emerald-400)' : r.verdict === 'suspicious' ? 'var(--gold-400, #fbbf24)' : 'var(--text-secondary)';
        const price = r.odds ? `${Number(r.odds).toFixed(2)}${r.bookmaker ? ' · ' + escapeHtml(r.bookmaker) : ''}` : 'нет кэфа';
        const edge = r.edge != null ? ` (${fmtSigned(r.edge)})` : '';
        const click = clickable ? ` onclick="pickProbable('${escapeHtml(r.label)}', ${r.odds || 0})" style="cursor:pointer;"` : '';
        return `<div class="prob-row ${isBet ? 'bet' : ''}"${click} title="${escapeHtml(r.verdict_text || '')}">
            <span class="prob-icon">${isBet ? '✅' : r.verdict === 'suspicious' ? '⚠️' : '▫️'}</span>
            <span class="prob-label">${escapeHtml(r.label)}</span>
            <span class="prob-pct" style="color:${col};">${Number(r.prob).toFixed(0)}%</span>
            <span class="prob-price">честный ${Number(r.fair_odds).toFixed(2)} · ${price}<span style="color:${signColor(r.edge)};">${edge}</span>${r.derived ? ' · расчёт' : ''}</span>
        </div>`;
    }).join('');
}

async function loadProbable() {
    const fid = document.getElementById('ocFixture').value;
    const box = document.getElementById('ocProbable');
    if (!box) return;
    if (!fid) { box.innerHTML = ''; return; }
    box.innerHTML = '<div class="skeleton" style="height:90px;"></div>';
    const d = await apiJson('/api/probable?fixture_id=' + encodeURIComponent(fid));
    if (d.status !== 'ok') {
        box.innerHTML = `<div style="font-size:12px;color:var(--text-tertiary);">⚠️ ${escapeHtml(d.error || 'Нет данных')}</div>`;
        return;
    }
    const verdict = d.best
        ? `<div class="head" style="color:var(--emerald-400);">🎯 Ставка: ${escapeHtml(d.best.label)} @ ${Number(d.best.odds).toFixed(2)} (${escapeHtml(d.best.bookmaker || '—')})</div>`
        : `<div class="head" style="color:var(--text-secondary);">Ставки нет: у вероятных исходов кэф не выше честного</div>`;
    box.innerHTML = `<div class="tools-verdict ${d.best ? 'bet' : ''}">
        <div style="font-size:12px;font-weight:800;margin-bottom:6px;">🎲 Вероятные исходы</div>
        ${probableRowsHtml(d.outcomes, true)}
        <div style="margin-top:6px;">${verdict}</div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-top:4px;">✅ — вероятность от ${Number(d.min_prob).toFixed(0)}% и кэф выше честного на 2%+. На истории только такие ставки были в плюсе.</div>
    </div>`;
}

function pickProbable(label, odds) {
    if (OC_SELECTIONS.includes(label)) pickOcSelection(label);
    const inp = document.getElementById('ocOdds');
    if (inp && odds > 1) inp.value = Number(odds).toFixed(2);
}

async function runOddsCheck() {
    const fid = document.getElementById('ocFixture').value;
    const odds = document.getElementById('ocOdds').value;
    const box = document.getElementById('ocResult');
    if (!fid) { showNotification('Выберите матч', 'error'); return; }
    if (!odds) { showNotification('Введите кэф', 'error'); return; }
    box.innerHTML = '<div class="skeleton" style="height:70px;"></div>';
    const q = new URLSearchParams({ fixture_id: fid, selection: ocSelection, odds: odds });
    const d = await apiJson('/api/odds_check?' + q.toString());
    if (d.status !== 'ok') {
        box.innerHTML = `<div class="tools-verdict no"><div class="head">⚠️ ${escapeHtml(d.error || 'Ошибка')}</div></div>`;
        return;
    }
    const icon = { bet: '✅', thin: '🟡', no: '⛔' }[d.verdict] || '';
    const best = d.best_odds ? `Лучший кэф на рынке: <b>${Number(d.best_odds).toFixed(2)}</b>${d.best_bookmaker ? ' (' + escapeHtml(d.best_bookmaker) + ')' : ''}` : '';
    const stake = d.verdict === 'bet' && d.stake > 0
        ? `<div style="margin-top:6px;">💰 Ставка по Келли (${d.kelly_fraction}): <b>$${Number(d.stake).toFixed(2)}</b> из банка $${Number(d.bank).toFixed(0)}</div>`
        : '';
    box.innerHTML = `
        <div class="tools-verdict ${d.verdict}">
            <div class="head">${icon} ${escapeHtml(d.text)}</div>
            <div style="font-size:12px;color:var(--text-secondary);line-height:1.6;">
                ${escapeHtml(d.selection)} @ <b>${Number(d.odds).toFixed(2)}</b> ·
                честная вероятность <b>${d.prob}%</b> (кэф ${d.fair_odds ? Number(d.fair_odds).toFixed(2) : '—'}, ${escapeHtml(d.source)})<br>
                ${best}
                ${stake}
            </div>
            <button class="btn btn-outline" style="width:100%;margin-top:8px;padding:7px;" onclick="quickBetFromOc(${d.prob}, ${d.odds})">✅ Поставил — записать в «Мои ставки»</button>
        </div>`;
    haptic && haptic(8);
}

// ------------------------------------------------------------
// Сигнал 85'
// ------------------------------------------------------------
const L85_SEEN_KEY = 'qb_l85_seen';

function late85ItemHtml(s, thr) {
    const sc = s.score || ['?', '?'];
    const side = s.fav === 'home' ? s.home : s.away;
    const state = { level: 'ничья', trails: 'проигрывает' }[s.fav_state] || '';
    const over = s.over ? `ТБ ${escapeHtml(s.line)} @ <b>${Number(s.over).toFixed(2)}</b> ${s.over >= thr ? '≥' : '<'} ${thr.toFixed(2)}` : `ТБ ${escapeHtml(s.line || '')}: лайв-кэфа нет`;
    let res = '<span style="color:var(--text-tertiary);">ждём финал</span>';
    if (Array.isArray(s.ft)) {
        res = s.late_goal
            ? `<span style="color:var(--emerald-400);font-weight:700;">⚽ гол после 85' · итог ${s.ft[0]}:${s.ft[1]}</span>`
            : `<span style="color:var(--red-400);font-weight:700;">без гола · итог ${s.ft[0]}:${s.ft[1]}</span>`;
    } else if (s.ft === 'void') {
        res = '<span style="color:var(--text-tertiary);">матч не доигран</span>';
    }
    return `<div class="l85-item ${s.value ? 'value' : ''}">
        <div style="font-weight:700;">${s.value ? '🔥 ' : ''}${escapeHtml(s.home)} – ${escapeHtml(s.away)} <span style="color:var(--text-tertiary);font-weight:400;">${sc[0]}:${sc[1]} на ${s.minute}'</span></div>
        <div style="color:var(--text-secondary);margin-top:3px;">Фаворит ${escapeHtml(side || '')} — ${state}. ${over}</div>
        <div style="margin-top:3px;">${res} <span style="color:var(--text-tertiary);font-size:10px;">${escapeHtml(s.date || '')}</span></div>
    </div>`;
}

async function loadLate85Signals() {
    const box = document.getElementById('late85List');
    const d = await apiJson('/api/late85/signals?days=7&t=' + Date.now());
    if (!box) return d;
    const list = d.signals || [];
    if (d.status !== 'ok') {
        box.innerHTML = `<div class="no-data"><div class="desc">${escapeHtml(d.error || 'Ошибка')}</div></div>`;
    } else if (!list.length) {
        box.innerHTML = '<div class="no-data" style="padding:12px;"><div class="desc">За 7 дней сигналов не было</div></div>';
    } else {
        box.innerHTML = list.map(s => late85ItemHtml(s, d.threshold || 2.4)).join('');
    }
    updateL85NotifyBtn();
    return d;
}

function updateL85NotifyBtn() {
    const b = document.getElementById('l85NotifyBtn');
    if (!b) return;
    if (!('Notification' in window)) { b.style.display = 'none'; return; }
    b.textContent = Notification.permission === 'granted' ? '🔔 Уведомления в приложении включены' : '🔔 Включить уведомления в приложении';
}

async function enableLate85Notifications() {
    if (!('Notification' in window)) { showNotification('Браузер не поддерживает уведомления', 'error'); return; }
    const p = await Notification.requestPermission();
    updateL85NotifyBtn();
    showNotification(p === 'granted' ? '🔔 Уведомления включены' : 'Уведомления не разрешены', p === 'granted' ? 'success' : 'error');
}

// Пока приложение открыто: раз в 2 минуты проверяем новые сигналы 85' и показываем уведомление
async function pollLate85() {
    if (document.hidden || !getAdminToken()) return;
    let d;
    try { d = await apiJson('/api/late85/signals?days=1&t=' + Date.now()); } catch (e) { return; }
    const list = (d && d.signals) || [];
    let seen = [];
    try { seen = JSON.parse(localStorage.getItem(L85_SEEN_KEY) || '[]'); } catch (e) {}
    const first = !localStorage.getItem(L85_SEEN_KEY);
    const fresh = list.filter(s => !seen.includes(String(s.fixture_id)) && !Array.isArray(s.ft));
    if (fresh.length && !first) {
        for (const s of fresh) {
            const title = (s.value ? '🔥 Сигнал 85\': ' : '⏱ 85\': ') + s.home + ' – ' + s.away;
            const body = `${(s.score || []).join(':')} на ${s.minute}'. ТБ ${s.line}` + (s.over ? ' @ ' + Number(s.over).toFixed(2) : '');
            showNotification(title + ' · ' + body, s.value ? 'success' : '');
            if ('Notification' in window && Notification.permission === 'granted') {
                try {
                    const reg = navigator.serviceWorker && await navigator.serviceWorker.getRegistration();
                    if (reg) reg.showNotification(title, { body: body, icon: '/static/icons/icon-192x192.png', tag: 'l85-' + s.fixture_id });
                    else new Notification(title, { body: body });
                } catch (e) {}
            }
        }
    }
    const ids = list.map(s => String(s.fixture_id));
    try { localStorage.setItem(L85_SEEN_KEY, JSON.stringify(Array.from(new Set(seen.concat(ids))).slice(-200))); } catch (e) {}
    if (fresh.length && currentPage === 'tools') loadLate85Signals();
}
setInterval(pollLate85, 120000);
setTimeout(pollLate85, 15000);

async function loadToolsPage() {
    renderOcSelections();
    const [br] = await Promise.all([loadBankroll(), loadOcFixtures(), loadLate85Signals(),
        typeof loadLineAlerts === 'function' ? loadLineAlerts() : null]);
    if (br) fillBankrollForm();
}

// ------------------------------------------------------------
// Панель CLV
// ------------------------------------------------------------
function fmtWeek(w) {
    const p = String(w).split('-');
    return p.length === 3 ? `${p[2]}.${p[1]}` : w;
}

async function loadClvPanel() {
    const weeks = document.getElementById('clvWeeks')?.value || 12;
    const totals = document.getElementById('clvTotals');
    const table = document.getElementById('clvStrategyTable');
    totals.innerHTML = '<div class="skeleton" style="height:50px;grid-column:1/-1;"></div>';
    const d = await apiJson('/api/clv/weekly?weeks=' + weeks + '&t=' + Date.now());
    if (d.status !== 'ok') {
        totals.innerHTML = `<div style="grid-column:1/-1;">${escapeHtml(d.error || 'Ошибка')}</div>`;
        return;
    }
    const t = d.total || {};
    totals.innerHTML = `
        <div><b style="color:${signColor(t.avg_clv)};">${fmtSigned(t.avg_clv, 2)}</b><span>средний CLV</span></div>
        <div><b>${t.beat == null ? '—' : t.beat + '%'}</b><span>ставок лучше закрытия</span></div>
        <div><b>${t.n_clv || 0}/${t.n || 0}</b><span>с CLV / всего</span></div>
        <div><b style="color:${signColor(t.roi)};">${fmtSigned(t.roi)}</b><span>ROI (${t.settled || 0} рассч.)</span></div>`;

    // график: средний CLV по неделям (столбики, зелёный ≥ 0, красный < 0)
    const labels = (d.weeks || []).map(fmtWeek);
    const values = (d.weeks || []).map(w => (d.by_week[w] || {}).avg_clv);
    const ns = (d.weeks || []).map(w => (d.by_week[w] || {}).n_clv || 0);
    const ctx = document.getElementById('clvWeeklyChart');
    if (clvWeeklyChart) { clvWeeklyChart.destroy(); clvWeeklyChart = null; }
    if (ctx && typeof Chart !== 'undefined') {
        const isLight = document.documentElement.getAttribute('data-theme') === 'light';
        const textColor = isLight ? 'rgba(6, 78, 59, 0.6)' : 'rgba(236, 253, 245, 0.6)';
        const gridColor = isLight ? 'rgba(6, 78, 59, 0.06)' : 'rgba(52, 211, 153, 0.05)';
        const pos = isLight ? '#059669' : '#34d399', neg = isLight ? '#dc2626' : '#f87171';
        clvWeeklyChart = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: labels,
                datasets: [{
                    label: 'Средний CLV, %',
                    data: values,
                    backgroundColor: values.map(v => (v == null ? 'transparent' : v >= 0 ? pos : neg)),
                    borderRadius: 4, borderSkipped: 'start', maxBarThickness: 28,
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: {
                        title: items => 'Неделя с ' + items[0].label,
                        label: item => `CLV ${fmtSigned(item.raw, 2)} · ставок с CLV: ${ns[item.dataIndex]}`
                    } }
                },
                scales: {
                    x: { ticks: { color: textColor, font: { size: 9 } }, grid: { display: false } },
                    y: { ticks: { color: textColor, font: { size: 9 }, callback: v => v + '%' }, grid: { color: gridColor } }
                }
            }
        });
    }

    // ставки на победу: сильные, обычные, слабые
    const strength = d.strength || [];
    document.getElementById('strengthCard').style.display = strength.length ? '' : 'none';
    document.getElementById('strengthTable').innerHTML = `<table class="tools-table" style="min-width:0;">
        <thead><tr><th>Группа</th><th>Ставок</th><th>CLV</th><th>ROI</th></tr></thead>
        <tbody>${strength.map(s => `<tr>
            <td><b>${escapeHtml(s.name)}</b></td>
            <td>${s.settled}/${s.n}</td>
            <td style="color:${signColor(s.avg_clv)};font-weight:700;">${fmtSigned(s.avg_clv, 2)}</td>
            <td style="color:${signColor(s.roi)};">${fmtSigned(s.roi)}</td>
        </tr>`).join('')}</tbody></table>
        <div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Ставок: рассчитано / всего. Вывод не раньше 50 ставок в группе.</div>`;

    // таблица по стратегиям: итог + последние недели
    const strat = Object.entries(d.by_strategy || {});
    if (!strat.length) {
        table.innerHTML = '<div class="no-data" style="padding:12px;"><div class="desc">Пока нет ставок с учётом CLV. CLV считается перед стартом матча.</div></div>';
        return;
    }
    const lastWeeks = (d.weeks || []).slice(-4);
    strat.sort((a, b) => (b[1].avg_clv ?? -1e9) - (a[1].avg_clv ?? -1e9));
    table.innerHTML = `<table class="tools-table">
        <thead><tr><th>Стратегия</th><th>Ставок</th><th>CLV</th><th>Лучше закр.</th><th>ROI</th>
            ${lastWeeks.map(w => `<th>${fmtWeek(w)}</th>`).join('')}</tr></thead>
        <tbody>${strat.map(([name, s]) => `<tr>
            <td><b>${escapeHtml(name)}</b></td>
            <td>${s.n_clv}/${s.n}</td>
            <td style="color:${signColor(s.avg_clv)};font-weight:700;">${fmtSigned(s.avg_clv, 2)}</td>
            <td>${s.beat == null ? '—' : s.beat + '%'}</td>
            <td style="color:${signColor(s.roi)};">${fmtSigned(s.roi)}</td>
            ${lastWeeks.map(w => `<td style="color:${signColor(s.weeks[w])};">${fmtSigned(s.weeks[w])}</td>`).join('')}
        </tr>`).join('')}</tbody></table>
        <div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">
            Вывод о стратегии — не раньше 50–100 ставок с CLV: на малой выборке разброс больше перевеса.
        </div>`;
}

// ------------------------------------------------------------
// Разборы Claude и отчёты
// ------------------------------------------------------------
function stripTags(s) {
    return String(s || '').replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '')
        .replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
}

async function loadReviews() {
    const box = document.getElementById('reviewsList');
    const kind = document.getElementById('reviewsKind')?.value || '';
    box.innerHTML = '<div class="skeleton" style="height:80px;"></div>';
    const d = await apiJson('/api/reviews?limit=100' + (kind ? '&kind=' + kind : '') + '&t=' + Date.now());
    const items = d.items || [];
    if (d.status !== 'ok') {
        box.innerHTML = `<div class="card">${escapeHtml(d.error || 'Ошибка')}</div>`;
        return;
    }
    if (!items.length) {
        box.innerHTML = '<div class="card"><div class="no-data" style="padding:12px;"><div class="desc">Пока пусто. Новые разборы и отчёты появятся здесь, как только бот их отправит.</div></div></div>';
        return;
    }
    const kindName = { claude: '🤖 Claude', report: '📊 Отчёт' };
    box.innerHTML = items.map((r, i) => {
        const text = stripTags(r.text);
        const long = text.length > 400;
        return `<div class="card">
            <div class="card-header" style="margin-bottom:6px;">
                <h2 style="font-size:13px;">${escapeHtml(r.title || kindName[r.kind] || r.kind || 'Разбор')}</h2>
                <span style="font-size:10px;color:var(--text-tertiary);">${escapeHtml(kindName[r.kind] || r.kind || '')} · ${escapeHtml(r.ts || '')} МСК</span>
            </div>
            <div class="review-item ${long ? 'collapsed' : ''}" id="review-${i}">${escapeHtml(text)}</div>
            ${long ? `<button class="btn btn-outline" style="margin-top:6px;padding:4px 10px;font-size:10px;" onclick="toggleReview(${i}, this)">Показать полностью</button>` : ''}
        </div>`;
    }).join('');
}

function toggleReview(i, btn) {
    const el = document.getElementById('review-' + i);
    const collapsed = el.classList.toggle('collapsed');
    btn.textContent = collapsed ? 'Показать полностью' : 'Свернуть';
}

// банкролл нужен карточкам ставок (строка «Ставка по Келли»)
setTimeout(() => { if (getAdminToken()) loadBankroll(); }, 2000);
