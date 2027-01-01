// ============================================================
// МАТЧ: движение линии Pinnacle, лучший кэф по конторам, составы.
// ЭКРАНЫ: «Мои ставки» и «Бумажные стратегии».
// ============================================================
const lineCharts = {};          // canvasId -> Chart
const LINE_COLORS = { 'П1': '#34d399', 'Х': '#fbbf24', 'П2': '#60a5fa', 'ТБ 2.5': '#f472b6', 'ТМ 2.5': '#a78bfa' };

function fmtOdds(v) { return v ? Number(v).toFixed(2) : '—'; }

// ------------------------------------------------------------
// Блоки матча (вкладка «Проверка кэфа» и карточка матча)
// ------------------------------------------------------------
function matchExtrasSkeleton(prefix) {
    return `<div id="${prefix}Line" class="dm-detail"><div class="skeleton" style="height:60px;"></div></div>
        <div id="${prefix}Best" class="dm-detail"><div class="skeleton" style="height:60px;"></div></div>
        <div id="${prefix}Lineups" class="dm-detail"><div class="skeleton" style="height:40px;"></div></div>
        <div id="${prefix}Cards" class="dm-detail"><div class="skeleton" style="height:40px;"></div></div>`;
}

function renderMatchExtras(fid, box, prefix) {
    if (!box) return;
    if (!fid) { box.innerHTML = ''; return; }
    box.innerHTML = matchExtrasSkeleton(prefix);
    loadLineHistory(fid, prefix + 'Line');
    loadBestOdds(fid, prefix + 'Best');
    loadLineups(fid, prefix + 'Lineups');
    loadCardsBox(fid, prefix + 'Cards');
}

async function loadLineHistory(fid, boxId) {
    const box = document.getElementById(boxId);
    if (!box) return;
    const d = await apiJson('/api/line/history?fixture_id=' + encodeURIComponent(fid) + '&t=' + Date.now());
    const title = '<div class="dm-title">📉 Движение линии Pinnacle</div>';
    if (d.status !== 'ok' || !d.available) {
        box.innerHTML = title + `<div style="font-size:11px;color:var(--text-tertiary);">${escapeHtml(d.error || 'Замеров пока нет. Бот снимает линию Pinnacle каждые 20 минут по матчам на сегодня и завтра.')}</div>`;
        return;
    }
    const thr = d.threshold || 10;
    const chips = Object.entries(d.series).map(([k, s]) => {
        const ch = s.change_pct;
        const hot = ch <= -thr;
        return `<span class="tools-chip" style="cursor:default;${hot ? 'border-color:var(--red-400);' : ''}">${escapeHtml(k)} ${fmtOdds(s.first)} → <b>${fmtOdds(s.last)}</b>
            <i style="font-style:normal;color:${ch < 0 ? 'var(--red-400)' : ch > 0 ? 'var(--emerald-400)' : 'var(--text-tertiary)'};">${ch > 0 ? '+' : ''}${ch}%</i></span>`;
    }).join('');
    const canvasId = boxId + 'Chart';
    box.innerHTML = title + `<div class="tools-chips" style="margin-bottom:6px;">${chips}</div>
        <div class="chart-container" style="height:180px;"><canvas id="${canvasId}"></canvas></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-top:4px;">${d.labels.length} замеров с ${escapeHtml(d.labels[0])} МСК · начало ${escapeHtml(d.kickoff)} МСК.
        Падение на ${thr}% от первого замера: пуш в Telegram, если у какой-то конторы ещё есть перевес. ТБ/ТМ включаются нажатием на легенду.</div>`;
    if (lineCharts[canvasId]) { lineCharts[canvasId].destroy(); delete lineCharts[canvasId]; }
    const ctx = document.getElementById(canvasId);
    if (!ctx || typeof Chart === 'undefined') return;
    const isLight = document.documentElement.getAttribute('data-theme') === 'light';
    const textColor = isLight ? 'rgba(6, 78, 59, 0.6)' : 'rgba(236, 253, 245, 0.6)';
    const gridColor = isLight ? 'rgba(6, 78, 59, 0.06)' : 'rgba(52, 211, 153, 0.05)';
    lineCharts[canvasId] = new Chart(ctx, {
        type: 'line',
        data: {
            labels: d.labels,
            datasets: Object.entries(d.series).map(([k, s]) => ({
                label: k, data: s.values, borderColor: LINE_COLORS[k] || '#999', backgroundColor: LINE_COLORS[k] || '#999',
                borderWidth: 2, pointRadius: d.labels.length > 30 ? 0 : 2, tension: 0.2, spanGaps: true,
                stepped: false, hidden: k.startsWith('Т'),
            }))
        },
        options: {
            responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
            plugins: { legend: { labels: { color: textColor, boxWidth: 10, font: { size: 10 } } } },
            scales: {
                x: { ticks: { color: textColor, font: { size: 9 }, maxTicksLimit: 6 }, grid: { display: false } },
                y: { ticks: { color: textColor, font: { size: 9 } }, grid: { color: gridColor } }
            }
        }
    });
}

async function loadBestOdds(fid, boxId) {
    const box = document.getElementById(boxId);
    if (!box) return;
    const d = await apiJson('/api/best_odds?fixture_id=' + encodeURIComponent(fid));
    const title = '<div class="dm-title">🏆 Лучший кэф по конторам</div>';
    if (d.status !== 'ok') {
        box.innerHTML = title + `<div style="font-size:11px;color:var(--text-tertiary);">${escapeHtml(d.error || 'Нет данных')}</div>`;
        return;
    }
    if (d.started) {
        box.innerHTML = title + '<div style="font-size:11px;color:var(--text-tertiary);">Матч начался: предматчевые кэфы уже не действуют.</div>';
        return;
    }
    const items = (d.selections || []).map(s => {
        const b = s.best;
        const edge = s.edge != null ? `<span style="color:${signColor(s.edge)};font-weight:700;">${fmtSigned(s.edge)}</span>` : '';
        const eqNote = s.equivalent_better ? `<div style="font-size:10px;color:var(--gold-400,#fbbf24);margin-top:2px;">На форе кэф выше на ${s.equivalent_better}%, расчёт тот же</div>` : '';
        const rows = s.rows.map(r => `<div class="bm-row${b && r.bm === b.bm && r.market === b.market ? ' best' : ''}" style="cursor:pointer;"
            onclick="quickBetFromBest(${Number(fid)}, '${escapeHtml(s.selection)}', ${r.odds}, '${escapeHtml(r.bm).replace(/'/g, '&#39;')}', ${s.prob || 'null'})">
            <span>${escapeHtml(r.bm)}${r.equivalent ? ' · <i>' + escapeHtml(r.market) + '</i>' : ''}${r.sharp ? ' · <i>шарп</i>' : ''}${r.stale ? ' · <i style="color:var(--red-400);">устарел?</i>' : ''}</span>
            <b>${fmtOdds(r.odds)}</b></div>`).join('');
        return `<details class="dm-detail-sel" style="margin-bottom:4px;">
            <summary style="display:flex;justify-content:space-between;font-size:12px;cursor:pointer;list-style:none;">
                <b>${escapeHtml(s.selection)}</b>
                <span>${b ? `${fmtOdds(b.odds)} <span style="color:var(--text-tertiary);">${escapeHtml(b.bm)}${b.equivalent ? ', ' + escapeHtml(b.market) : ''}</span>` : '—'}
                    ${s.fair_odds ? `<span style="color:var(--text-tertiary);">· честный ${fmtOdds(s.fair_odds)}</span>` : ''} ${edge}</span>
            </summary>
            ${rows}${eqNote}
        </details>`;
    }).join('');
    box.innerHTML = title + (items || '<div style="font-size:11px;color:var(--text-tertiary);">Нет кэфов</div>') +
        `<div style="font-size:10px;color:var(--text-tertiary);margin-top:4px;">Равные рынки: П1 = фора 1 (−0.5), 1Х = фора 1 (+0.5), то же для гостей. Честный кэф — Pinnacle без маржи. Нажмите на исход, чтобы увидеть все конторы, на контору — чтобы записать ставку.</div>`;
}

function lineupPicksHtml(picks) {
    if (!picks || !picks.length) return '';
    const names = { paper_lineup: 'против ротации', paper_lineup_inv: 'инверсия' };
    return '<div style="margin-top:6px;font-size:11px;">' + picks.map(p => {
        const clv = p.clv != null ? `<span style="color:${signColor(p.clv)};font-weight:700;">CLV ${fmtSigned(p.clv)}</span>` : '<span style="color:var(--text-tertiary);">CLV перед стартом</span>';
        const res = p.result ? ` · ${p.result === 'win' ? '✅' : p.result === 'loss' ? '❌' : p.result}` : '';
        return `<div>📝 ${escapeHtml(names[p.source] || p.source)}: ${escapeHtml(p.selection)} @ ${fmtOdds(p.odds_taken)} (${escapeHtml(p.bookmaker || '—')}) · ${clv}${res}</div>`;
    }).join('') + '</div>';
}

function missingHtml(team, r, list) {
    const names = (list || []).length ? list.map(escapeHtml).join(', ') : 'все на месте';
    return `<div style="font-size:12px;margin-top:4px;"><b>${escapeHtml(team || '')}</b>
        <span style="color:${(r || 0) >= 3 ? 'var(--red-400)' : 'var(--text-tertiary)'};">${r == null ? 'мало истории' : '−' + r + ' из основы'}</span>
        <div style="color:var(--text-secondary);font-size:11px;">${r == null ? '' : names}</div></div>`;
}

async function loadLineups(fid, boxId) {
    const box = document.getElementById(boxId);
    if (!box) return;
    const d = await apiJson('/api/lineups?fixture_id=' + encodeURIComponent(fid));
    const title = '<div class="dm-title">🧩 Составы: кто не вышел</div>';
    if (d.status !== 'ok') {
        box.innerHTML = title + `<div style="font-size:11px;color:var(--text-tertiary);">${escapeHtml(d.error || 'Нет данных')}</div>`;
        return;
    }
    if (!d.available) {
        box.innerHTML = title + `<div style="font-size:11px;color:var(--text-tertiary);">${escapeHtml(d.reason || 'Составов пока нет')}</div>` + lineupPicksHtml(d.picks);
        return;
    }
    box.innerHTML = title + missingHtml(d.home, d.r_home, d.miss_home) + missingHtml(d.away, d.r_away, d.miss_away) +
        lineupPicksHtml(d.picks) +
        '<div style="font-size:10px;color:var(--text-tertiary);margin-top:4px;">Основа — игроки, которые начинали 3 из 5 последних матчей.</div>';
}

// ------------------------------------------------------------
// Карточки: линия Pinnacle, модель с судьёй, бумажная ставка
// ------------------------------------------------------------
const CARD_SIDE = { over: 'ТБ', under: 'ТМ' };

function cardsPickText(p) {
    if (!p) return '';
    const res = p.result === 'win' ? ' ✅' : p.result === 'loss' ? ' ❌' : '';
    const clv = p.clv != null ? ` · CLV <b style="color:${signColor(p.clv)};">${fmtSigned(p.clv)}</b>` : '';
    return `${CARD_SIDE[p.side] || p.side} ${p.line} @ ${fmtOdds(p.odds)}${p.edge != null ? ` (+${Number(p.edge).toFixed(0)}%)` : ''}${clv}${res}`;
}

function cardsLineHtml(m) {
    const c = m && m.fixture_id ? (cardsMap || {})[String(m.fixture_id)] : null;
    if (!c) return '';
    const ref = c.referee ? `${escapeHtml(c.referee.split(' ').slice(-1)[0])} ${fmtSigned(c.ref_eff, 1).replace('%', '')}` : '—';
    const pick = c.pick ? `📝 <b>${cardsPickText(c.pick)}</b>` : '<span style="color:var(--text-tertiary);">без ставки</span>';
    return `<div style="margin-top:6px;font-size:11px;line-height:1.5;">
        🟨 <b>Карточки</b> · линия ${c.line} · Pinnacle ждёт ${Number(c.pin_mu).toFixed(1)}, модель ${Number(c.mu).toFixed(1)}
        · судья ${ref}<br>${pick}</div>`;
}

async function loadCardsBox(fid, boxId) {
    const box = document.getElementById(boxId);
    if (!box) return;
    let c = (cardsMap || {})[String(fid)];
    if (!c) {
        const d = await apiJson('/api/cards_paper?fixture_id=' + encodeURIComponent(fid));
        c = d.status === 'ok' ? d.cards : null;
    }
    const title = '<div class="dm-title">🟨 Карточки (бумажная стратегия)</div>';
    if (!c) {
        box.innerHTML = title + '<div style="font-size:11px;color:var(--text-tertiary);">Матч не разобран: считаем в АПЛ, Чемпионшипе, Лиге 1, Бундеслиге, Серии А, Ла Лиге и Сегунде за 1–30 ч до старта, когда назначен судья и есть линия Pinnacle.</div>';
        return;
    }
    const pOver = c.pin_p_over != null ? Math.round(c.pin_p_over * 100) : null;
    const mOver = c.p_model_over != null ? Math.round(c.p_model_over * 100) : null;
    box.innerHTML = title + `
        <div class="bm-row"><span>Основная линия</span><span><b>${c.line}</b> карточек (ж+к)</span></div>
        <div class="bm-row"><span>Pinnacle (без маржи)</span><span>ждёт ${Number(c.pin_mu).toFixed(2)} · ТБ ${pOver ?? '—'}%</span></div>
        <div class="bm-row"><span>Модель</span><span>ждёт ${Number(c.mu).toFixed(2)} · ТБ ${mOver ?? '—'}%</span></div>
        <div class="bm-row"><span>Средние команд (10 игр)</span><span>${Number(c.team_avg).toFixed(2)}</span></div>
        <div class="bm-row"><span>Судья</span><span>${escapeHtml(c.referee || '—')} · ${fmtSigned(c.ref_eff, 2).replace('%', '')} к средней (${c.ref_n || 0} матчей)</span></div>
        ${c.league_mean != null ? `<div class="bm-row"><span>Средняя лиги</span><span>${Number(c.league_mean).toFixed(2)}</span></div>` : ''}
        ${c.fav != null ? `<div class="bm-row"><span>Шанс фаворита</span><span>${Math.round(c.fav * 100)}%</span></div>` : ''}
        ${c.pick ? `<div style="margin-top:6px;font-size:12px;">📝 Ставка: <b>${cardsPickText(c.pick)}</b></div>` : '<div style="margin-top:6px;font-size:11px;color:var(--text-tertiary);">Перевеса от 3% нет: ставка не записана.</div>'}
        ${c.inv ? `<div style="font-size:11px;color:var(--text-secondary);">Инверсия: ${cardsPickText(c.inv)}</div>` : ''}
        <div style="font-size:10px;color:var(--text-tertiary);margin-top:4px;">Модель: средние команд, судья, уровень лиги и сила фаворита (чем сильнее фаворит, тем меньше карточек). Ставки только на бумаге, решение после 200 ставок с CLV.</div>`;
}

async function loadPaperCards() {
    const box = document.getElementById('paperCards');
    if (!box) return;
    const d = await apiJson('/api/cards_paper?limit=15&t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const s = d.summary.paper_cards, inv = d.summary.paper_cards_inv, target = d.target || 200;
    const stat = (x, label) => `<div class="bm-row"><span>${label}</span><span>${x.n} ст. · CLV <b style="color:${signColor(x.avg_clv)};">${fmtSigned(x.avg_clv, 2)}</b> (${x.n_clv}) · ROI <b style="color:${signColor(x.roi)};">${fmtSigned(x.roi)}</b> (${x.wins}/${x.n_settled})</span></div>`;
    const recent = (d.picks || []).filter(p => p.source === 'paper_cards').map(p => `<div class="bm-row">
        <span>${escapeHtml(String(p.kickoff || '').slice(8, 10) + '.' + String(p.kickoff || '').slice(5, 7))} ${escapeHtml(p.home || '')} – ${escapeHtml(p.away || '')} · ${CARD_SIDE[p.side] || p.side} ${p.line} @ ${fmtOdds(p.odds)}</span>
        <span style="white-space:nowrap;"><b style="color:${signColor(p.clv)};">${fmtSigned(p.clv)}</b> ${p.result === 'win' ? '✅' : p.result === 'loss' ? '❌' : '⏳'}</span></div>`).join('');
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">ТБ/ТМ карточек (жёлтые + красные) по командам, судье, лиге и силе фаворита. Счёт начат заново после исправления формулы. Ставка, если модель × лучший кэф − 1 ≥ 3%; рядом инверсия.</div>
        <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
            <div style="height:100%;width:${Math.min(100, Math.round(s.n_clv / target * 100))}%;background:var(--emerald-400);"></div></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${s.n_clv} из ${target} ставок с CLV до решения</div>
        ${stat(s, 'Модель')}${stat(inv, 'Инверсия')}
        ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние ставки · CLV · итог</div>${recent}</div>` : ''}`;
}

// ------------------------------------------------------------
// Падения линии (вкладка «Проверка кэфа»)
// ------------------------------------------------------------
async function loadLineAlerts() {
    const box = document.getElementById('lineAlertsList');
    if (!box) return;
    const d = await apiJson('/api/line/alerts?days=2&t=' + Date.now());
    const list = d.alerts || [];
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    if (!list.length) { box.innerHTML = `<div class="no-data" style="padding:12px;"><div class="desc">За 2 дня падений на ${d.threshold || 10}%+ не было</div></div>`; return; }
    box.innerHTML = list.map(a => `<div class="l85-item" style="cursor:pointer;" onclick="openOcFixture(${a.fixture_id}, '${escapeHtml(a.home + ' – ' + a.away).replace(/'/g, '&#39;')}')">
        <div style="font-weight:700;">${escapeHtml(a.home)} – ${escapeHtml(a.away)} <span style="color:var(--text-tertiary);font-weight:400;">${escapeHtml(a.kickoff)}</span></div>
        <div style="margin-top:3px;">${escapeHtml(a.selection)}: ${fmtOdds(a.first)} → <b>${fmtOdds(a.now)}</b> <span style="color:var(--red-400);font-weight:700;">−${a.drop}%</span>
        <span style="color:var(--text-tertiary);font-size:10px;">· ${escapeHtml(a.at)}</span></div>
        ${a.offer ? `<div style="margin-top:3px;color:var(--emerald-400);">✅ ${escapeHtml(a.offer.book)} ${fmtOdds(a.offer.odds)} · честный ${fmtOdds(a.offer.fair_odds)} · перевес +${a.offer.edge}%${a.pushed ? ' · пуш отправлен' : ''}</div>`
            : '<div style="margin-top:3px;color:var(--text-tertiary);font-size:11px;">Перевеса у контор нет: все уже подтянулись, пуша не было</div>'}
    </div>`).join('');
}

// выбрать матч в «Проверке кэфа» (даже если его нет в списке)
function openOcFixture(fid, title) {
    const sel = document.getElementById('ocFixture');
    if (!sel) return;
    if (![...sel.options].some(o => o.value == fid)) {
        const o = document.createElement('option');
        o.value = fid; o.textContent = title || ('Матч ' + fid);
        sel.appendChild(o);
    }
    sel.value = String(fid);
    onOcFixtureChange();
    sel.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function onOcFixtureChange() {
    loadProbable();
    const fid = document.getElementById('ocFixture').value;
    renderMatchExtras(fid, document.getElementById('ocExtras'), 'oc');
}

// ------------------------------------------------------------
// Мои ставки
// ------------------------------------------------------------
let mbSelection = 'П1';
let mbFixtures = [];
const MB_RESULTS = { win: '✅ Выигрыш', loss: '❌ Проигрыш', push: '↩️ Возврат', half_win: '½ выигрыш', half_loss: '½ проигрыш', void: 'Отмена' };

function renderMbSelections() {
    const box = document.getElementById('mbSelections');
    if (!box) return;
    box.innerHTML = OC_SELECTIONS.map(s =>
        `<button class="tools-chip ${s === mbSelection ? 'on' : ''}" onclick="mbSelection='${s}';document.getElementById('mbCustomSel').value='';renderMbSelections()">${escapeHtml(s)}</button>`
    ).join('');
}

async function loadMyBetsPage() {
    renderMbSelections();
    const sel = document.getElementById('mbFixture');
    const d = await apiJson('/api/odds_check/fixtures?t=' + Date.now());
    mbFixtures = d.fixtures || [];
    if (sel) {
        sel.innerHTML = '<option value="">Матч не из списка (впишу сам)</option>' + mbFixtures.map(f =>
            `<option value="${f.fixture_id}">${escapeHtml(f.time)} · ${escapeHtml(f.home)} – ${escapeHtml(f.away)}</option>`).join('');
        onMbFixtureChange();
    }
    loadMyBets();
}

function onMbFixtureChange() {
    const manual = !document.getElementById('mbFixture').value;
    document.getElementById('mbManual').style.display = manual ? 'grid' : 'none';
    renderLimitLine('page');
}

async function addMyBet() {
    if (!(await limitAllows('page'))) return;
    const fid = document.getElementById('mbFixture').value;
    const f = mbFixtures.find(x => String(x.fixture_id) === fid);
    const custom = document.getElementById('mbCustomSel').value.trim();
    const body = {
        fixture_id: fid || null,
        home: f ? f.home : document.getElementById('mbHome').value.trim(),
        away: f ? f.away : document.getElementById('mbAway').value.trim(),
        league: f ? f.league : '',
        kickoff_ts: f ? f.ts : null,
        selection: custom || mbSelection,
        odds: document.getElementById('mbOdds').value,
        stake: document.getElementById('mbStake').value,
        bookmaker: document.getElementById('mbBook').value.trim(),
    };
    const d = await apiJson('/api/my_bets', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Не сохранилось'), 'error'); return; }
    showNotification('💾 Ставка добавлена', 'success');
    document.getElementById('mbOdds').value = '';
    loadMyBets();
}

async function setMyBetResult(id, result) {
    const d = await apiJson('/api/my_bets/' + id, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ result }) });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Ошибка'), 'error'); return; }
    loadMyBets();
}

async function deleteMyBet(id) {
    if (!confirmInline('mbDel' + id)) return;
    await apiJson('/api/my_bets/' + id, { method: 'DELETE' });
    loadMyBets();
}

// удаление в два нажатия без системного диалога
const _confirmState = {};
function confirmInline(key) {
    const now = Date.now();
    if (_confirmState[key] && now - _confirmState[key] < 4000) { delete _confirmState[key]; return true; }
    _confirmState[key] = now;
    showNotification('Нажмите ещё раз, чтобы удалить', '');
    return false;
}

async function loadMyBets() {
    const totals = document.getElementById('mbTotals');
    const list = document.getElementById('mbList');
    loadLimitCard();
    const d = await apiJson('/api/my_bets?t=' + Date.now());
    if (d.status !== 'ok') { list.innerHTML = `<div class="card">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const s = d.summary || {};
    totals.innerHTML = `
        <div><b style="color:${signColor(s.roi)};">${fmtSigned(s.roi)}</b><span>ROI (${s.settled || 0} рассч.)</span></div>
        <div><b style="color:${signColor(s.profit)};">${s.profit > 0 ? '+' : ''}${Number(s.profit || 0).toFixed(2)}</b><span>прибыль</span></div>
        <div><b style="color:${signColor(s.avg_clv)};">${fmtSigned(s.avg_clv, 2)}</b><span>средний CLV (${s.n_clv || 0})</span></div>
        <div><b>${s.beat == null ? '—' : s.beat + '%'}</b><span>лучше закрытия</span></div>`;
    const bets = d.bets || [];
    if (!bets.length) { list.innerHTML = '<div class="card"><div class="no-data" style="padding:12px;"><div class="desc">Пока нет ставок. Добавьте первую выше.</div></div></div>'; return; }
    list.innerHTML = bets.map(b => {
        const pending = b.result === 'pending';
        const res = pending ? '<span style="color:var(--text-tertiary);">ждём</span>'
            : `<b style="color:${signColor(b.profit)};">${MB_RESULTS[b.result] || b.result} ${b.profit != null ? (b.profit > 0 ? '+' : '') + Number(b.profit).toFixed(2) : ''}</b>`;
        const clv = b.clv != null
            ? `<span style="color:${signColor(b.clv)};font-weight:700;">CLV ${fmtSigned(b.clv)}</span> <span style="color:var(--text-tertiary);">закр. ${fmtOdds(b.close_odds)}</span>`
            : (b.fixture_id ? '<span style="color:var(--text-tertiary);">CLV посчитаем перед стартом</span>' : '<span style="color:var(--text-tertiary);">без CLV: матч не из списка</span>');
        const btns = pending
            ? ['win', 'loss', 'push'].map(r => `<button class="btn btn-outline" style="padding:3px 8px;font-size:10px;" onclick="setMyBetResult(${b.id}, '${r}')">${MB_RESULTS[r]}</button>`).join('')
            : `<button class="btn btn-outline" style="padding:3px 8px;font-size:10px;" onclick="setMyBetResult(${b.id}, 'pending')">Сбросить</button>`;
        return `<div class="l85-item">
            <div style="display:flex;justify-content:space-between;gap:6px;">
                <div style="font-weight:700;">${escapeHtml(b.home || '')} – ${escapeHtml(b.away || '')}</div>
                <div>${res}</div>
            </div>
            <div style="margin-top:3px;color:var(--text-secondary);">${escapeHtml(b.selection)} @ <b>${fmtOdds(b.odds)}</b> × ${Number(b.stake).toFixed(2)}${b.bookmaker ? ' · ' + escapeHtml(b.bookmaker) : ''}
                <span style="color:var(--text-tertiary);font-size:10px;">· ${escapeHtml(String(b.created_at || '').slice(0, 10))}</span></div>
            <div style="margin-top:3px;font-size:11px;">${clv}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${btns}
                <button class="btn btn-outline" style="padding:3px 8px;font-size:10px;margin-left:auto;" onclick="deleteMyBet(${b.id})">🗑</button></div>
        </div>`;
    }).join('');
}

// ------------------------------------------------------------
// Бумажные стратегии
// ------------------------------------------------------------
async function loadPaperPage() {
    const box = document.getElementById('paperList');
    box.innerHTML = '<div class="skeleton" style="height:120px;"></div>';
    const d = await apiJson('/api/paper?limit=10&t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = `<div class="card">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const vcol = { good: 'var(--emerald-400)', bad: 'var(--red-400)', neutral: 'var(--gold-400,#fbbf24)', wait: 'var(--text-secondary)' };
    box.innerHTML = (d.strategies || []).map(s => {
        const recent = (s.recent || []).map(r => `<div class="bm-row">
            <span>${escapeHtml(String(r.kickoff_utc || r.created_at || '').slice(8, 10) + '.' + String(r.kickoff_utc || r.created_at || '').slice(5, 7))}
                ${escapeHtml(r.home || '')} – ${escapeHtml(r.away || '')} · ${escapeHtml(r.selection)} @ ${fmtOdds(r.odds_taken)}</span>
            <span style="white-space:nowrap;"><b style="color:${signColor(r.clv)};">${fmtSigned(r.clv)}</b> ${r.result === 'win' ? '✅' : r.result === 'loss' ? '❌' : r.result === 'push' ? '↩️' : '⏳'}</span></div>`).join('');
        return `<div class="card">
            <div class="card-header" style="margin-bottom:6px;"><h2 style="font-size:14px;">📝 ${escapeHtml(s.name)}</h2>
                <span style="font-size:11px;font-weight:700;color:${vcol[s.verdict]};">${escapeHtml(s.verdict_text)}</span></div>
            <div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">${escapeHtml(s.rule)} ${escapeHtml(s.backtest)}</div>
            <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
                <div style="height:100%;width:${s.progress}%;background:${vcol[s.verdict] === 'var(--text-secondary)' ? 'var(--emerald-400)' : vcol[s.verdict]};"></div></div>
            <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${s.n_clv} из ${s.target} ставок с CLV до решения · всего записано ${s.n}</div>
            <div class="tools-stats">
                <div><b style="color:${signColor(s.avg_clv)};">${fmtSigned(s.avg_clv, 2)}</b><span>средний CLV</span></div>
                <div><b>${s.beat == null ? '—' : s.beat + '%'}</b><span>лучше закрытия</span></div>
                <div><b style="color:${signColor(s.roi)};">${fmtSigned(s.roi)}</b><span>ROI (${s.settled})</span></div>
                <div><b>${s.wins}/${s.settled}</b><span>выигрыши</span></div>
            </div>
            ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние ставки · CLV · итог</div>${recent}</div>` : ''}
        </div>`;
    }).join('') + `<div style="font-size:10px;color:var(--text-tertiary);padding:0 4px 8px;">
        Решение по CLV, а не по прибыли: правила в блоке «Автопереключение».</div>`;
    loadStrategyAuto();
    loadPaperCards();
    loadPaperLineups();
    loadPaperLive71();
    loadPaperLive();
    loadPaperHt2();
    loadPaperVar();
}

// ------------------------------------------------------------
// Автопереключение: режим каждой стратегии, ручной откат
// ------------------------------------------------------------
const SA_MODES = { real: '🟢 Ставим', paper: '📝 Бумага', off: '⛔ Выкл' };
let saAuto = true;

async function loadStrategyAuto() {
    renderStrategyAuto(await apiJson('/api/strategies?t=' + Date.now()));
}

function renderStrategyAuto(d) {
    const box = document.getElementById('strategyAuto');
    if (!box) return;
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    saAuto = d.auto;
    const tg = document.getElementById('saToggle');
    tg.textContent = d.auto ? 'Автомат включён' : 'Автомат выключен';
    tg.classList.toggle('on', d.auto);
    const vcol = { good: 'var(--emerald-400)', bad: 'var(--red-400)' };
    const order = { real: 0, paper: 1, off: 2 };
    const items = (d.strategies || []).slice().sort((a, b) => order[a.mode] - order[b.mode]).map(s => `<div class="l85-item">
        <div style="font-weight:700;">${escapeHtml(s.name)}${s.manual ? ' <span style="font-size:10px;color:var(--text-tertiary);font-weight:400;">🔒 закреплено вручную</span>' : ''}</div>
        <div style="font-size:11px;margin-top:3px;color:${vcol[s.verdict] || 'var(--text-secondary)'};">${escapeHtml(s.verdict_text)}</div>
        <div class="tools-chips" style="margin-top:6px;">
            ${Object.entries(SA_MODES).map(([m, t]) => `<button class="tools-chip ${s.mode === m ? 'on' : ''}" onclick="saSetMode('${s.key}', '${m}')">${t}</button>`).join('')}
            ${s.manual ? `<button class="tools-chip" onclick="saPost({ key: '${s.key}', auto: true })">Вернуть автомат</button>` : ''}
        </div></div>`).join('');
    const log = (d.log || []).slice(0, 10).map(l => `<div class="bm-row"><span>${escapeHtml(l.at.slice(8, 10) + '.' + l.at.slice(5, 7))} ${escapeHtml(l.name)}</span>
        <span>${SA_MODES[l.from]} → ${SA_MODES[l.to]}${l.by === 'manual' ? ' · вручную' : ''}</span></div>`).join('');
    const r = d.rules;
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">По понедельникам в 10:15. Включаем: набрана выборка, CLV от +${r.min_clv}% (в лайве ROI от +${r.min_roi}%) и t от ${r.t_up}. Отключаем: среднее ниже нуля и t до ${r.t_down}. После переключения счёт начинается заново.</div>
        ${items}
        ${log ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние переключения</div>${log}</div>` : ''}`;
}

async function saPost(body) {
    const d = await apiJson('/api/strategies', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Не сохранилось'), 'error'); return; }
    renderStrategyAuto(d);
}

function saSetMode(key, mode) { return saPost({ key, mode }); }
function saSetAuto() { return saPost({ enabled: !saAuto }); }

async function loadPaperVar() {
    const box = document.getElementById('paperVar');
    if (!box) return;
    const d = await apiJson('/api/var_bets?days=60&t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const mk = Object.entries(d.markets || {}).map(([, m]) => `<div class="bm-row"><span>${escapeHtml(m.label)}</span>
        <span>${m.n ? `${m.wins}/${m.n} · кэф ${m.avg_odds ?? '—'} · ROI <b style="color:${signColor(m.roi)};">${fmtSigned(m.roi)}</b>` : '—'}</span></div>`).join('');
    const ic = r => r === 'won' ? '✅' : r === 'lost' ? '❌' : '⏳';
    const od = v => v ? fmtOdds(v) : '—';
    const recent = (d.recent || []).slice(0, 10).map(b => {
        const o = b.odds || {}, r = b.results || {};
        const fin = b.status === 'void' ? ' · отменён' : (b.ft ? ` · 1-й тайм ${(b.ht || []).join(':')}` : '');
        return `<div class="l85-item">
            <div style="font-weight:700;">${escapeHtml(b.home || '')} – ${escapeHtml(b.away || '')} <span style="color:var(--text-tertiary);font-weight:400;font-size:10px;">${escapeHtml(b.league || '')}</span></div>
            <div style="font-size:11px;color:var(--text-secondary);margin-top:3px;">${escapeHtml(String(b.minute))}' ${escapeHtml(b.detail || '')} · счёт ${escapeHtml((b.score || []).join(':'))}${b.prev ? ' (было ' + escapeHtml(b.prev.join(':')) + ')' : ''}${escapeHtml(fin)}</div>
            <div style="font-size:11px;margin-top:3px;">1-й тайм: ТБ ${escapeHtml(b.line)} @ ${od(o.h1_over)} ${ic(r.h1_over)} · ТМ ${escapeHtml(b.line)} @ ${od(o.h1_under)} ${ic(r.h1_under)}</div>
        </div>`;
    }).join('');
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">Гол отменили в 1-м тайме (VAR или откат счёта) → бот записывает по 1 ед. на ТБ и ТМ 1-го тайма (голов сейчас + 0.5; при 0:0 это 0.5) по лайв-кэфу. Все лайв-матчи.</div>
        <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
            <div style="height:100%;width:${Math.min(100, Math.round(d.n_priced / d.target * 100))}%;background:var(--emerald-400);"></div></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${d.n_priced} из ${d.target} отмен с кэфами · всего рассчитано ${d.n} · ждут итога ${d.pending}</div>
        ${mk}
        ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние отмены</div>${recent}</div>` : '<div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Пока отмен не было</div>'}`;
}

async function loadPaperHt2() {
    const box = document.getElementById('paperHt2');
    if (!box) return;
    const d = await apiJson('/api/live_probable/ht2?t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const pct = v => v == null ? '—' : v + '%';
    const recent = (d.recent || []).slice(0, 10).map(r => `<div class="bm-row">
        <span>${escapeHtml(r.home || '')} – ${escapeHtml(r.away || '')} · ${escapeHtml((r.score || []).join(':'))} в перерыве · П1 @ ${r.odds ? fmtOdds(r.odds) : '—'} (модель ${r.model}%)</span>
        <span>${r.result === 'won' ? '✅' : r.result === 'lost' ? '❌' : '⏳'}</span></div>`).join('');
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">Хозяин-фаворит (от 55% до матча по Pinnacle) проигрывает 2 мяча к перерыву → П1. Бэктест: побеждает в ${d.backtest.hit_rate}% против ${d.backtest.model}% по модели, безубыток при кэфе от ${d.backtest.breakeven_odds}. Сигналов мало (~1 в неделю), поэтому только бумага.</div>
        <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
            <div style="height:100%;width:${Math.min(100, Math.round(d.n / d.target * 100))}%;background:var(--emerald-400);"></div></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${d.n} из ${d.target} рассчитанных · ждут итога ${d.pending}</div>
        <div class="tools-stats">
            <div><b>${pct(d.hit_rate)}</b><span>прошло</span></div>
            <div><b>${pct(d.model_hit_rate)}</b><span>ждали по модели</span></div>
            <div><b style="color:${signColor(d.roi)};">${fmtSigned(d.roi)}</b><span>ROI</span></div>
            <div><b>${d.avg_odds ?? '—'}</b><span>средний кэф</span></div>
        </div>
        ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние сигналы</div>${recent}</div>` : '<div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Пока сигналов не было</div>'}`;
}

async function loadPaperLive71() {
    const box = document.getElementById('paperLive71'), other = document.getElementById('paperLive71Other');
    if (!box || !other) return;
    const d = await apiJson('/api/live_probable/live71?t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = other.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    renderLive71(box, d, `Прежние ${d.before.n} сигналов (доходность ${fmtSigned(d.before.roi)}) сюда не входят.`);
    renderLive71(other, d.other, 'Вторая лига Алжира и новые лиги из эксперимента, счёт отдельный от основных лиг.');
}

function renderLive71(box, d, note) {
    const pct = v => v == null ? '—' : v + '%';
    const recent = (d.recent || []).slice(0, 10).map(r => `<div class="bm-row">
        <span>${escapeHtml(r.home || '')} – ${escapeHtml(r.away || '')} · ${escapeHtml(String(r.minute))}' ${escapeHtml((r.score || []).join(':'))} · ${escapeHtml(r.label)} @ ${fmtOdds(r.odds)}</span>
        <span>${r.result === 'won' ? '✅' : r.result === 'lost' ? '❌' : r.void ? '↩️' : '⏳'}</span></div>`).join('');
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">Без денег: первый сигнал матча на 71–85-й минуте, одна ставка на матч. После ${d.target} ставок бот сам проверит итог. Если плюс не случайный, начнёт присылать такие ставки в Telegram. ${note}</div>
        <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
            <div style="height:100%;width:${Math.min(100, Math.round(d.n / d.target * 100))}%;background:var(--emerald-400);"></div></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${d.n} из ${d.target} ставок · ждут итога ${d.pending}</div>
        <div class="tools-stats">
            <div><b>${pct(d.hit_rate)}</b><span>зашло</span></div>
            <div><b>${pct(d.breakeven)}</b><span>нужно, чтобы выйти в ноль</span></div>
            <div><b style="color:${signColor(d.roi)};">${fmtSigned(d.roi)}</b><span>доходность</span></div>
            <div><b>${d.avg_odds ?? '—'}</b><span>средний кэф</span></div>
        </div>
        ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние ставки</div>${recent}</div>` : '<div style="font-size:10px;color:var(--text-tertiary);margin-top:8px;">Пока ставок не было</div>'}`;
}

// лайв-сигналы экспериментальных лиг: отдельный счёт под общим
function expLine(e, name) {
    if (!e || !(e.n || e.pending)) return '';
    const res = e.n ? `${e.n} · ${e.hit_rate}% (ждали ${e.expected_hit_rate}%) · ROI <b style="color:${signColor(e.roi)};">${fmtSigned(e.roi)}</b>` : '';
    const wait = e.pending ? `ждут итога ${e.pending}` : '';
    return `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Отдельный счёт, в итоги выше не входит</div>
        <div class="bm-row"><span>${name}</span><span>${[res, wait].filter(Boolean).join(' · ')}</span></div></div>`;
}

async function loadPaperLive() {
    const box = document.getElementById('paperLive');
    if (!box) return;
    const d = await apiJson('/api/live_probable/paper?days=60&t=' + Date.now());
    if (d.status !== 'ok') { box.innerHTML = `<div style="font-size:11px;">${escapeHtml(d.error || 'Ошибка')}</div>`; return; }
    const pct = v => v == null ? '—' : v + '%';
    const groups = Object.entries(d.by_time || {}).filter(([, g]) => g).map(([k, g]) =>
        `<div class="bm-row"><span>${escapeHtml(k)}</span><span>${g.n} · ${g.hit_rate}% (ждали ${g.expected}%) · ROI <b style="color:${signColor(g.roi)};">${fmtSigned(g.roi)}</b></span></div>`).join('');
    const recent = (d.recent || []).slice(0, 10).map(r => `<div class="bm-row">
        <span>${escapeHtml(r.home || '')} – ${escapeHtml(r.away || '')} · ${escapeHtml(String(r.minute))}' ${escapeHtml((r.score || []).join(':'))} · ${escapeHtml(r.label)} @ ${fmtOdds(r.odds)} (${r.prob}%)</span>
        <span>${r.result === 'won' ? '✅' : r.result === 'lost' ? '❌' : '⏳'}</span></div>`).join('');
    box.innerHTML = `<div style="font-size:11px;color:var(--text-tertiary);margin-bottom:8px;">Модель: линия Pinnacle до матча + счёт, минута, красные. Сигнал: вероятность от 60%, лайв-кэф выше честного на 3–15%, без удалений, до 85'. Проверка: проходимость должна быть не ниже ожидаемой, и ROI в плюсе на ${d.target}+ сигналах.</div>
        <div style="height:8px;border-radius:999px;background:var(--border-color);overflow:hidden;margin-bottom:4px;">
            <div style="height:100%;width:${Math.min(100, Math.round(d.n / d.target * 100))}%;background:var(--emerald-400);"></div></div>
        <div style="font-size:10px;color:var(--text-tertiary);margin-bottom:8px;">${d.n} из ${d.target} рассчитанных сигналов · ждут итога ${d.pending}</div>
        <div class="tools-stats">
            <div><b>${pct(d.hit_rate)}</b><span>прошло</span></div>
            <div><b>${pct(d.expected_hit_rate)}</b><span>ждали по модели</span></div>
            <div><b style="color:${signColor(d.roi)};">${fmtSigned(d.roi)}</b><span>ROI</span></div>
            <div><b>${d.avg_odds ?? '—'}</b><span>средний кэф</span></div>
        </div>
        ${groups ? `<div style="margin-top:8px;">${groups}</div>` : ''}
        ${recent ? `<div style="margin-top:8px;"><div style="font-size:10px;color:var(--text-tertiary);">Последние сигналы</div>${recent}</div>` : ''}
        ${expLine(d.experiment_new, '🧪 Новые лиги')}${expLine(d.experiment, '🇩🇿 2-я лига Алжира')}`;
}

async function loadPaperLineups() {
    const box = document.getElementById('paperLineups');
    if (!box) return;
    const d = await apiJson('/api/lineups/recent?limit=30&t=' + Date.now());
    const items = d.items || [];
    if (!items.length) { box.innerHTML = '<div class="no-data" style="padding:12px;"><div class="desc">Журнал пуст: составы ловятся за час до матча</div></div>'; return; }
    box.innerHTML = items.map(e => `<div class="l85-item">
        <div style="font-weight:700;">${escapeHtml(e.home)} – ${escapeHtml(e.away)} <span style="color:var(--text-tertiary);font-weight:400;font-size:10px;">${escapeHtml(e.league || '')} · ${escapeHtml(e.at || '')} UTC</span></div>
        ${e.miss_home ? missingHtml(e.home, e.r_home, e.miss_home) + missingHtml(e.away, e.r_away, e.miss_away)
            : `<div style="font-size:11px;color:var(--text-secondary);margin-top:3px;">Нет из основы: ${escapeHtml(e.home)} ${e.r_home ?? '—'}, ${escapeHtml(e.away)} ${e.r_away ?? '—'}</div>`}
        ${lineupPicksHtml(e.picks)}
    </div>`).join('');
}

// ------------------------------------------------------------
// «Поставил»: ставка в «Мои ставки» одним нажатием (исход, кэф, сумма по Келли уже заполнены)
// ------------------------------------------------------------
let qbCtx = null;               // матч и ставка, из которых открыли окно
let qbSel = 'П1';
const QB_STAKE_KEY = 'qb_last_stake';

function qbNormalize(label) {
    const head = String(label || '').split(' (')[0].split(' 📉')[0].split(' 📈')[0].trim()
        .replace('Х', 'X').replace('х', 'X');
    if (OC_SELECTIONS.includes(head)) return head;
    const up = head.toUpperCase();
    return OC_SELECTIONS.includes(up) ? up : null;
}

function openQuickBet(ctx) {
    qbCtx = ctx || {};
    const sel = qbCtx.selection || qbNormalize(qbCtx.label);
    qbSel = sel || 'П1';
    document.getElementById('qbTitle').textContent = `${qbCtx.home || ''} – ${qbCtx.away || ''}`;
    document.getElementById('qbCustomSel').value = sel ? '' : (qbCtx.label || '');
    document.getElementById('qbOdds').value = qbCtx.odds ? Number(qbCtx.odds).toFixed(2) : '';
    document.getElementById('qbBook').value = qbCtx.bookmaker && qbCtx.bookmaker !== '—' ? qbCtx.bookmaker : '';
    renderQbSelections();
    qbRecalcStake(true);
    refreshLimitLine('quick');
    document.getElementById('quickBetModal').classList.add('active');
    if (typeof haptic === 'function') haptic(8);
}

function closeQuickBet() {
    document.getElementById('quickBetModal').classList.remove('active');
}

function renderQbSelections() {
    const box = document.getElementById('qbSelections');
    const custom = document.getElementById('qbCustomSel').value;
    box.innerHTML = OC_SELECTIONS.map(s =>
        `<button class="tools-chip ${s === qbSel && !custom ? 'on' : ''}" onclick="qbPick('${s}')">${escapeHtml(s)}</button>`
    ).join('');
}

function qbPick(s) {
    if (s !== qbSel) qbCtx.prob = null;          // вероятность была для другого исхода
    qbSel = s;
    document.getElementById('qbCustomSel').value = '';
    renderQbSelections();
    qbRecalcStake(false);
}

// сумма: по Келли, если знаем вероятность и банкролл, иначе прошлая сумма
function qbRecalcStake(initial) {
    const inp = document.getElementById('qbStake');
    const hint = document.getElementById('qbStakeHint');
    const odds = parseFloat(String(document.getElementById('qbOdds').value).replace(',', '.'));
    let st = 0;
    if (qbCtx && qbCtx.prob && odds > 1 && typeof kellyStake === 'function' && bankroll) st = kellyStake(qbCtx.prob, odds);
    if (st > 0) {
        inp.value = st.toFixed(2);
        hint.textContent = `По Келли (${bankroll.kelly_fraction}) от банка $${Number(bankroll.bank).toFixed(0)}, вероятность ${Number(qbCtx.prob).toFixed(0)}%`;
    } else if (initial || !inp.value) {
        inp.value = localStorage.getItem(QB_STAKE_KEY) || '';
        hint.textContent = qbCtx && qbCtx.prob ? 'По Келли перевеса нет: сумма как в прошлый раз' : 'Сумма как в прошлый раз';
    }
    renderLimitLine('quick');
}

async function saveQuickBet() {
    if (!(await limitAllows('quick'))) return;
    const custom = document.getElementById('qbCustomSel').value.trim();
    const stake = document.getElementById('qbStake').value;
    const body = {
        fixture_id: qbCtx.fixture_id || null, home: qbCtx.home || '', away: qbCtx.away || '',
        league: qbCtx.league || '', kickoff_ts: qbCtx.kickoff_ts || null, match_time: qbCtx.match_time || null,
        selection: custom || qbSel,
        odds: document.getElementById('qbOdds').value, stake: stake,
        bookmaker: document.getElementById('qbBook').value.trim(),
    };
    const d = await apiJson('/api/my_bets', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Не сохранилось'), 'error'); return; }
    try { localStorage.setItem(QB_STAKE_KEY, stake); } catch (e) {}
    closeQuickBet();
    showNotification(`✅ В «Моих ставках»: ${d.bet.selection} @ ${Number(d.bet.odds).toFixed(2)}`, 'success');
    if (currentPage === 'mybets') loadMyBets();
}

// из карточки матча (ставка бота)
function quickBetFromMatch(m) {
    const b = m.best_bet || {};
    openQuickBet({
        fixture_id: m.fixture_id, home: m.home, away: m.away, league: m.league, match_time: m.match_time,
        label: b.label || m.bet, odds: b.odds || m.odds, bookmaker: b.bookmaker,
        prob: b.market_anchored ? b.prob : null,
    });
}

// из «Проверки кэфа»: выбранный матч, исход и введённый кэф
function quickBetFromOc(prob, odds) {
    const fid = document.getElementById('ocFixture').value;
    const f = (window.ocFixtureList || []).find(x => String(x.fixture_id) === String(fid)) || {};
    const t = (document.getElementById('ocFixture').selectedOptions[0] || {}).textContent || '';
    const teams = t.split(' · ').pop().split(' (')[0].split(' – ');
    openQuickBet({
        fixture_id: fid, home: f.home || teams[0], away: f.away || teams[1], league: f.league, kickoff_ts: f.ts,
        selection: ocSelection, odds: odds, prob: prob,
    });
}

// из «Лучшего кэфа»: строка конторы
function quickBetFromBest(fid, sel, odds, bm, prob) {
    let f = (window.ocFixtureList || []).find(x => String(x.fixture_id) === String(fid));
    if (!f && window.qbMatchCtx && String(window.qbMatchCtx.fixture_id) === String(fid)) f = window.qbMatchCtx;
    f = f || {};
    openQuickBet({ fixture_id: fid, home: f.home, away: f.away, league: f.league, kickoff_ts: f.ts,
        match_time: f.match_time, selection: sel, odds: odds, bookmaker: bm, prob: prob });
}
