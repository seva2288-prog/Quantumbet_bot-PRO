// ============================================================
// ЭКРАН «СЕГОДНЯ» И КАЛЕНДАРЬ РЕЗУЛЬТАТОВ
// ============================================================
let _todayItems = [];

function refreshToday() {
    haptic(8);
    loadPageData('today');
}

function dmCountdown(it) {
    const t = dmTimeValue(it);
    if (!t) return '';
    const mins = Math.round((t - Date.now()) / 60000);
    if (mins <= 0) return 'скоро';
    if (mins < 60) return 'через ' + mins + ' мин';
    return 'через ' + Math.floor(mins / 60) + 'ч ' + (mins % 60) + 'м';
}

function todayRow(it, idx) {
    const st = dmState(it);
    const d = it.dm || {};
    const time = dmMatchTimeStr(it).split(' ')[1] || '';
    const score = (it.home_goals != null && it.away_goals != null) ? it.home_goals + ':' + it.away_goals : '';
    const mvi = dmItemMove(it);
    const mv = mvi.pct;
    const mvCol = mv < -0.05 ? 'var(--emerald-400)' : mv > 0.05 ? 'var(--red-400)' : 'var(--text-tertiary)';
    let status = '';
    if (st === 'live') status = `<span class="today-live">🔴 ${d.status === 'HT' ? 'перерыв' : (d.elapsed || it.live_minute || '') + "'"}</span>`;
    else if (st === 'soon') status = `<span class="today-soon">${time} • ${dmCountdown(it)}</span>`;
    else status = `<span class="today-fin">🏁 ${time}</span>`;
    let bet = '';
    if (it.type !== 'daymatch' && it.odds) {
        const ic = it.result === 'win' ? '✅' : it.result === 'loss' ? '❌' : it.result === 'push' ? '➖' : '🎯';
        bet = `<span class="today-bet">${ic} ${escapeHtml(String(it.bet))} @ ${Number(it.odds).toFixed(2)}</span>`;
    }
    return `<div class="today-row ${st}" onclick="showMatchDetail(_todayItems[${idx}])">
        <div class="today-main">
            <div class="today-status">${status}</div>
            <div class="today-teams">${escapeHtml(it.home)} — ${escapeHtml(it.away)}</div>
            <div class="today-sub">
                <span>${escapeHtml(it.league || '')}</span>
                <span style="color:${mvCol};font-weight:700;">${mv ? (mvi.name ? mvi.name + ' ' : '') + (mv > 0 ? '+' : '') + mv + '%' : ''}</span>
                ${dmHourBadge(d, it)} ${bet}
            </div>
        </div>
        <div class="today-score">${score}</div>
    </div>`;
}

function renderTodayPage() {
    const body = document.getElementById('todayBody');
    if (!body) return;
    const history = (cachedData && cachedData.history) || [];
    const matches = (cachedData && cachedData.matches) || [];
    const items = buildAllItems(history, matches).filter(i => i.dm);
    const groups = {live: [], soon: [], fin: []};
    items.forEach(i => groups[dmState(i)].push(i));
    groups.live.sort((a, b) => (b.dm.elapsed || 0) - (a.dm.elapsed || 0));
    groups.soon.sort((a, b) => dmTimeValue(a) - dmTimeValue(b));
    groups.fin.sort((a, b) => dmTimeValue(b) - dmTimeValue(a));
    _todayItems = [...groups.live, ...groups.soon, ...groups.fin];

    const hot = items.filter(i => Math.abs(dmMaxMove(i.dm)) >= DM_HOT_PCT || Math.abs(dmMaxHour(i.dm)) >= DM_HOUR_PCT).length;
    const sum = document.getElementById('todaySummary');
    if (sum) sum.innerHTML = `<div class="dm-summary" style="grid-template-columns:repeat(4,1fr);">
        <div class="dm-sum-item"><b>${groups.live.length}</b><span>🔴 идут</span></div>
        <div class="dm-sum-item"><b>${groups.soon.length}</b><span>🕒 скоро</span></div>
        <div class="dm-sum-item"><b>${groups.fin.length}</b><span>🏁 завершены</span></div>
        <div class="dm-sum-item"><b>${hot}</b><span>🔥 движение</span></div></div>`;

    let idx = 0;
    const section = (title, arr) => arr.length
        ? `<div class="today-section">${title} <span>${arr.length}</span></div>` + arr.map(i => todayRow(i, idx++)).join('')
        : '';
    body.innerHTML = _todayItems.length
        ? section('🔴 Идут сейчас', groups.live) + section('🕒 Ближайшие', groups.soon) + section('🏁 Завершены', groups.fin)
        : '<div class="card"><div style="font-size:13px;color:var(--text-tertiary);">Сегодня пока нет матчей со снимками. Бот делает снимки для матчей 6 лиг Line Movement.</div></div>';

    const feed = document.getElementById('todayFeed');
    if (feed) feed.innerHTML = (dayFeed && dayFeed.length)
        ? dayFeed.map(e => `<div class="feed-item"><span class="feed-time">${escapeHtml(e.time || '')}</span><span>${escapeHtml(e.text || '')}</span></div>`).join('')
        : '<div style="font-size:12px;color:var(--text-tertiary);">Событий пока нет</div>';
}

// ===== Календарь результатов =====
let calMonth = null;     // первый день показываемого месяца
let calSelected = null;  // 'YYYY-MM-DD'

function betDayKey(b) {
    const m = String(b.match_time || '').match(/^(\d{2})\.(\d{2})\.(\d{4})/);
    if (m) return m[3] + '-' + m[2] + '-' + m[1];
    const d = String(b.date || '').match(/^(\d{4})-(\d{2})-(\d{2})/);
    return d ? d[0] : null;
}
function calShift(delta) {
    calMonth = new Date(calMonth.getFullYear(), calMonth.getMonth() + delta, 1);
    calSelected = null;
    renderCalendar();
}
function calSelect(key) {
    calSelected = (calSelected === key) ? null : key;
    haptic(6);
    renderCalendar();
}
function renderCalendar() {
    const box = document.getElementById('calBody');
    if (!box) return;
    if (!calMonth) { const n = new Date(); calMonth = new Date(n.getFullYear(), n.getMonth(), 1); }
    const hist = (cachedData && cachedData.history) || [];
    const days = {};
    hist.forEach(b => {
        const k = betDayKey(b);
        if (!k) return;
        const d = days[k] || (days[k] = {profit: 0, n: 0, settled: 0, bets: []});
        d.n++; d.bets.push(b);
        if (b.result === 'win' || b.result === 'loss') { d.settled++; d.profit += Number(b.profit) || 0; }
    });
    const y = calMonth.getFullYear(), m = calMonth.getMonth();
    const first = new Date(y, m, 1);
    const lead = (first.getDay() + 6) % 7;                 // неделя с понедельника
    const dim = new Date(y, m + 1, 0).getDate();
    const pad = n => String(n).padStart(2, '0');
    const nowD = new Date();
    const todayKey = nowD.getFullYear() + '-' + pad(nowD.getMonth() + 1) + '-' + pad(nowD.getDate());
    let cells = '', monthProfit = 0, monthBets = 0;
    for (let i = 0; i < lead; i++) cells += '<div class="cal-cell empty"></div>';
    for (let day = 1; day <= dim; day++) {
        const key = y + '-' + pad(m + 1) + '-' + pad(day);
        const d = days[key];
        let cls = 'cal-cell', val = '';
        if (d) {
            monthBets += d.n;
            if (d.settled) { monthProfit += d.profit; cls += d.profit > 0 ? ' plus' : d.profit < 0 ? ' minus' : ' zero'; val = (d.profit > 0 ? '+' : '') + Math.round(d.profit); }
            else { cls += ' pend'; val = '⏳'; }
        }
        if (key === todayKey) cls += ' today';
        if (key === calSelected) cls += ' sel';
        cells += `<div class="${cls}" ${d ? `onclick="calSelect('${key}')"` : ''}><span class="cal-d">${day}</span><span class="cal-v">${val}</span></div>`;
    }
    const monthNames = ['Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь'];
    let detail = '';
    if (calSelected && days[calSelected]) {
        const d = days[calSelected];
        detail = `<div class="dm-title" style="margin-top:12px;">${calSelected.split('-').reverse().join('.')} • ${d.n} ставок • ${d.profit > 0 ? '+' : ''}${d.profit.toFixed(2)}</div>` +
            d.bets.map(b => {
                const ic = b.result === 'win' ? '✅' : b.result === 'loss' ? '❌' : b.result === 'push' ? '➖' : '⏳';
                const p = (b.result === 'win' || b.result === 'loss') ? ` • ${Number(b.profit) > 0 ? '+' : ''}${Number(b.profit).toFixed(2)}` : '';
                return `<div class="feed-item"><span>${ic}</span><span>${escapeHtml(String(b.home))} — ${escapeHtml(String(b.away))} • ${escapeHtml(String(b.bet))} @ ${b.odds}${p}</span></div>`;
            }).join('');
    }
    box.innerHTML = `
        <div class="cal-head">
            <button class="btn btn-outline" onclick="calShift(-1)" style="padding:4px 12px;">◀</button>
            <b>${monthNames[m]} ${y}</b>
            <button class="btn btn-outline" onclick="calShift(1)" style="padding:4px 12px;">▶</button>
        </div>
        <div class="cal-grid cal-dow">${['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(x => `<div>${x}</div>`).join('')}</div>
        <div class="cal-grid">${cells}</div>
        <div style="font-size:11px;color:var(--text-tertiary);margin-top:8px;">За месяц: ${monthBets} ставок, прибыль <b style="color:${monthProfit > 0 ? 'var(--emerald-400)' : monthProfit < 0 ? 'var(--red-400)' : 'inherit'};">${monthProfit > 0 ? '+' : ''}${monthProfit.toFixed(2)}</b>. Нажмите на день, чтобы увидеть ставки.</div>
        ${detail}`;
}


// ===== Сравнение букмекеров (в окне матча) =====
async function loadBmCompare(m) {
    const box = document.getElementById('bmCompare');
    if (!box || !m || !m.fixture_id) return;
    try {
        const r = await fetch(API_BASE + '/api/bookmaker_odds/' + m.fixture_id + '?t=' + Date.now());
        if (!r.ok) return;
        const d = await r.json();
        if (d.status !== 'ok') return;
        if (!d.available) {
            box.innerHTML = '<div class="dm-detail"><div class="dm-title">🏦 Букмекеры</div><div style="font-size:11px;color:var(--text-tertiary);">Данные по букмекерам появятся после следующего снимка (после обновления бота).</div></div>';
            return;
        }
        const names = {'1': 'П1', 'X': 'Х', '2': 'П2', '1X': '1Х', 'X2': 'Х2'};
        const betKey = dmBetSelection(m.bet);
        let h = '<div class="dm-detail"><div class="dm-title">🏦 Сравнение букмекеров' + (d.updated ? ' <span style="opacity:.6;">• ' + escapeHtml(String(d.updated).slice(11, 16)) + '</span>' : '') + '</div>';
        ['1', 'X', '2', '1X', 'X2'].filter(k => d.selections[k]).forEach(k => {
            const x = d.selections[k];
            let mine = '';
            if (k === betKey && m.odds) {
                const diff = (x.best_odds / Number(m.odds) - 1) * 100;
                mine = `<div style="font-size:11px;margin-top:4px;color:${diff > 0.5 ? 'var(--amber-400,#fbbf24)' : 'var(--emerald-400)'};">Ваша ставка ${Number(m.odds).toFixed(2)} • лучший кэф ${x.best_odds.toFixed(2)} (${x.best}) ${diff > 0.5 ? '— можно было взять на ' + diff.toFixed(1) + '% выше' : '— вы взяли лучшую цену'}</div>`;
            }
            h += `<div class="dm-detail-sel">
                <div style="display:flex;justify-content:space-between;font-size:12px;"><b>${names[k]}${k === betKey ? ' • ваша ставка' : ''}</b>
                    <span style="color:var(--text-tertiary);">среднее ${x.avg.toFixed(2)} • лучший +${x.best_vs_avg_pct}%</span></div>
                ${x.rows.slice(0, 6).map((r, i) => `<div class="bm-row${i === 0 ? ' best' : ''}"><span>${escapeHtml(r.bm)}</span>
                    <span>${r.change_pct != null && r.change_pct !== 0 ? `<i style="color:${r.change_pct < 0 ? 'var(--emerald-400)' : 'var(--red-400)'};">${r.change_pct > 0 ? '+' : ''}${r.change_pct}%</i> ` : ''}<b>${r.odds.toFixed(2)}</b></span></div>`).join('')}
                ${mine}
            </div>`;
        });
        box.innerHTML = h + '</div>';
    } catch (e) {}
}

// ===== Аномалии: чем заканчивались =====
async function loadAnomalyOutcomes() {
    const box = document.getElementById('anomalyOutcomeBody');
    if (!box) return;
    const thr = document.getElementById('anThr').value;
    const od = document.getElementById('anOdds').value.split('-');
    let q = 'threshold=' + thr;
    if (od.length === 2) q += '&min_odds=' + od[0] + '&max_odds=' + od[1];
    try {
        const r = await fetch(API_BASE + '/api/anomaly_outcomes?days=60&' + q);
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        const names = {'1': 'П1', 'X': 'Х', '2': 'П2', '1X': '1Х', 'X2': 'Х2', 'ALL': 'Все исходы'};
        const col = v => v > 0 ? 'var(--emerald-400)' : v < 0 ? 'var(--red-400)' : '';
        const rows = d.rows.map(x => `<tr${x.selection === 'ALL' ? ' style="font-weight:800;"' : ''}>
            <td>${x.direction === 'drop' ? '📉 падение' : '📈 рост'} • ${names[x.selection] || x.selection}</td>
            <td>${x.n}</td><td>${x.hit}%</td><td>${x.implied}%</td>
            <td style="color:${col(x.edge)};">${x.edge > 0 ? '+' : ''}${x.edge}</td>
            <td style="color:${col(x.roi)};">${x.roi > 0 ? '+' : ''}${x.roi}%</td></tr>`).join('');
        box.innerHTML = `<div class="dm-tablewrap"><table class="dm-table">
            <thead><tr><th></th><th>Ст.</th><th>Выиг.</th><th>Кэф</th><th>Перев.</th><th>ROI</th></tr></thead>
            <tbody>${rows || '<tr><td colspan="6">Нет данных</td></tr>'}</tbody></table></div>
            <div style="font-size:11px;color:var(--text-tertiary);margin-top:8px;">Матчей со снимками: ${d.coverage.fixtures}, со счётом: ${d.coverage.with_result}. «Выиг.» — как часто исход сыграл, «Кэф» — вероятность по кэфу, «Перев.» — разница в п.п. Меньше 30 случаев в строке — скорее шум.</div>`;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== Счёт 1-го тайма -> итог =====
async function refreshHtStats() {
    const box = document.getElementById('htStatsBody');
    if (box) box.innerHTML = '<div style="font-size:12px;">Загрузка данных с API… (около минуты)</div>';
    try { await fetch(API_BASE + '/api/ht_stats/refresh', {method: 'POST'}); } catch (e) {}
    setTimeout(loadHtStats, 15000);
}
async function loadHtStats() {
    const box = document.getElementById('htStatsBody');
    if (!box) return;
    const ht = document.getElementById('htSel').value;
    try {
        const r = await fetch(API_BASE + '/api/ht_stats?ht=' + ht);
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        if (d.job && d.job.running) {
            box.innerHTML = '<div style="font-size:12px;">Загрузка: ' + d.job.done + ' из ' + d.job.total + '…</div>';
            setTimeout(loadHtStats, 8000); return;
        }
        if (!d.total) { box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Данных нет. Нажмите «Обновить данные».</div>'; return; }
        const o = d.detail ? d.detail.overall : null;
        let h = '';
        if (o) {
            h += `<div style="font-size:13px;margin-bottom:8px;"><b>При ${ht}</b> (матчей: ${o.n}): итог остаётся ${ht} — <b>${o.g0}%</b>; 1 гол во 2т — ${o.g1}%; 2+ голов — ${o.g2p}%.<br>
            Итог: П1 ${o.home}% • Х ${o.draw}% • П2 ${o.away}% • обе забьют ${o.btts}% • 2-й тайм сыгран тем же счётом ${o.same2h}% • среднее голов во 2т ${o.avg2h}</div>`;
            const lr = d.detail.leagues.map(x => `<tr><td>${x.league}</td><td>${x.n}</td><td>${x.g0}%</td><td>${x.draw}%</td><td>${x.avg2h}</td></tr>`).join('');
            h += `<div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Лига</th><th>Матчей</th><th>Без голов 2т</th><th>Ничья</th><th>Голов 2т</th></tr></thead><tbody>${lr}</tbody></table></div>`;
        }
        h += `<div style="font-size:11px;color:var(--text-tertiary);margin-top:8px;">Всего матчей в базе: ${d.total}, обновлено: ${d.updated || '—'}. Меньше 30 матчей в строке — скорее шум. Для сравнения со ставкой: справедливый кэф = 100 / вероятность.</div>`;
        box.innerHTML = h;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== Live-кэфы в перерыве против реальности =====
async function loadHtLive() {
    const box = document.getElementById('htLiveBody');
    if (!box) return;
    const sel = document.getElementById('htSel');
    const ht = sel ? sel.value : '';
    try {
        const r = await fetch(API_BASE + '/api/ht_live?ht=' + ht);
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        const col = v => v > 0 ? 'var(--emerald-400)' : v < 0 ? 'var(--red-400)' : '';
        let h = `<div style="font-size:12px;margin-bottom:8px;">Сохранено матчей: ${d.saved}, с итогом: ${d.finished}. При счёте ${ht || 'любом'}: ${d.matching}.</div>`;
        if (d.rows.length) {
            const rows = d.rows.map(x => `<tr><td>${x.sel}</td><td>${x.n}</td><td>${x.avg_odds}</td><td>${x.hit}%</td><td>${x.implied}%</td>
                <td style="color:${col(x.hit - x.implied)};">${x.hit - x.implied > 0 ? '+' : ''}${(x.hit - x.implied).toFixed(1)}</td>
                <td style="color:${col(x.roi)};">${x.roi > 0 ? '+' : ''}${x.roi}%</td></tr>`).join('');
            h += `<div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Исход</th><th>Ст.</th><th>Ср.кэф</th><th>Сыграл</th><th>Кэф</th><th>Перев.</th><th>ROI</th></tr></thead><tbody>${rows}</tbody></table></div>`;
        } else {
            h += '<div style="font-size:12px;color:var(--text-tertiary);">Данных пока нет: бот начнёт собирать кэфы с ближайшего матча в перерыве (обычно после 13:00 по Москве).</div>';
        }
        if (d.fav && d.fav.length) {
            h += '<div style="font-size:12px;margin:12px 0 6px;"><b>Если ведёт на 1 гол: кто проигрывает?</b></div><div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Случай</th><th>Матчей</th><th>Ничья</th><th>Отыгр. и выигр.</th><th>Гол отст.</th><th>Тотал&gt;1.5</th></tr></thead><tbody>' +
                d.fav.map(x => `<tr><td>${x.case}</td><td>${x.n}</td><td>${x.draw}%</td><td>${x.comeback}%</td><td>${x.tscores}%</td><td>${x.over15}%</td></tr>`).join('') + '</tbody></table></div>';
        }
        if (d.markets_seen && d.markets_seen.length) h += `<div style="font-size:10px;color:var(--text-tertiary);margin-top:6px;">Рынки у API: ${d.markets_seen.join(', ')}</div>`;
        box.innerHTML = h;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== Стратегия «Перерыв» =====
async function loadHtPage() {
    const list = document.getElementById('htsList');
    if (!list) return;
    loadHtZero();
    try {
        const r = await fetch(API_BASE + '/api/ht_signals');
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        document.getElementById('htsTotal').textContent = d.total;
        document.getElementById('htsWins').textContent = d.wins;
        document.getElementById('htsLosses').textContent = d.losses;
        document.getElementById('htsRoi').textContent = (d.roi > 0 ? '+' : '') + d.roi + '%';
        const col = v => v > 0 ? 'var(--emerald-400)' : v < 0 ? 'var(--red-400)' : '';
        const bs = document.getElementById('htsBySel');
        bs.innerHTML = d.by_sel.length ? '<div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Рынок</th><th>Ст.</th><th>WIN</th><th>ROI</th></tr></thead><tbody>' +
            d.by_sel.map(x => `<tr><td>${x.sel}</td><td>${x.n}</td><td>${x.wins}</td><td style="color:${col(x.roi)};">${x.roi > 0 ? '+' : ''}${x.roi}%</td></tr>`).join('') + '</tbody></table></div>' : '';
        if (!d.items.length) {
            list.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Сигналов пока нет. Они появятся, когда в перерыве матча ваших лиг кэф окажется выгоднее исторической частоты (порог: перевес от ' + Math.round(d.params.min_ev * 100) + '%, кэф ' + d.params.odds[0] + '–' + d.params.odds[1] + '). Выводы можно делать после 30+ сигналов.</div>';
            return;
        }
        list.innerHTML = d.items.map(x => {
            const st = x.result === 'win' ? '✅' : x.result === 'loss' ? '❌' : '⏳';
            return `<div style="padding:10px 0;border-bottom:1px solid var(--border,rgba(255,255,255,.08));">
                <div style="display:flex;justify-content:space-between;gap:8px;"><b>${x.match}</b><span>${st}</span></div>
                <div style="font-size:11px;color:var(--text-tertiary);">${x.league} • перерыв ${x.ht}${x.ft ? ' • итог ' + x.ft : ''}</div>
                <div style="font-size:13px;margin-top:3px;">${x.sel} @ <b>${x.odds}</b>
                    <span style="color:var(--text-tertiary);font-size:11px;">шанс ${x.p}% против ${x.implied}% • EV +${x.ev}% • выборка ${x.n}</span></div>
            </div>`;
        }).join('');
    } catch (e) {
        list.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== ТМ 0.5 в 1-м тайме =====
async function loadHtZero() {
    const box = document.getElementById('htzBody');
    if (!box) return;
    try {
        const r = await fetch(API_BASE + '/api/ht_zero');
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        const col = v => v > 0 ? 'var(--emerald-400)' : v < 0 ? 'var(--red-400)' : '';
        const s = d.signals;
        let h = `<div class="stats-grid" style="grid-template-columns: repeat(4, 1fr);">
            <div class="stat-card"><div class="value">${s.done}/${s.total}</div><div class="label">Сигналов (рассчитано)</div></div>
            <div class="stat-card"><div class="value green">${s.wins}</div><div class="label">WIN</div></div>
            <div class="stat-card"><div class="value red">${s.losses}</div><div class="label">LOSS</div></div>
            <div class="stat-card"><div class="value gold">${s.roi > 0 ? '+' : ''}${s.roi}%</div><div class="label">ROI</div></div></div>`;
        if (d.calib) h += `<div style="font-size:12px;margin:8px 0;">Проверка прогноза по ${d.calib.n} матчам: ждали 0-0 в <b>${d.calib.pred}%</b>, было в <b>${d.calib.real}%</b>.${s.clv !== null ? ' CLV сигналов: ' + (s.clv > 0 ? '+' : '') + s.clv + '%.' : ''}</div>`;
        if (!d.history_ready) h += '<div style="font-size:12px;color:var(--text-tertiary);margin:8px 0;">История команд ещё загружается (до ~20 минут после запуска). Матчи появятся ниже.</div>';
        const icon = {value: '✅', trap: '❌', fair: '➖', few: '❔', no_odds: '⏳'};
        const rows = d.upcoming.map(x => {
            const res = x.result === 'zero' ? ' 🟰0-0' : x.result === 'goal' ? ' ⚽' + escapeHtml(x.ht || '') : '';
            return `<tr><td>${escapeHtml(x.home)} – ${escapeHtml(x.away)}<div style="font-size:10px;color:var(--text-tertiary);">${escapeHtml(x.league)} • ${x.time}</div></td>
            <td>${x.p}%</td><td>${x.fair || '—'}</td><td>${x.odds || '—'}</td>
            <td style="color:${col(x.ev)};">${icon[x.flag] || ''} ${x.ev === null ? '' : (x.ev > 0 ? '+' : '') + x.ev + '%'}${res}</td></tr>`;
        });
        h += rows.length ? `<div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Матч</th><th>0-0 в 1Т</th><th>Честный</th><th>Кэф</th><th>Перевес</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>
            <div style="font-size:10px;color:var(--text-tertiary);margin-top:6px;">❔ — у команды мало матчей в истории, ⏳ — кэф ещё не получен. Кэф — медиана по букмекерам. Выводы можно делать после 30+ сигналов.</div>`
            : '<div style="font-size:12px;color:var(--text-tertiary);">Ближайших матчей ваших лиг нет.</div>';
        box.innerHTML = h;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== Светофор стратегий (главная) =====
async function loadStratBoard() {
    const box = document.getElementById('stratBoardBody');
    if (!box) return;
    try {
        const r = await fetch(API_BASE + '/api/strategy_board');
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        const dot = {green: '🟢', red: '🔴', grey: '⚪'};
        const txt = {green: 'в плюсе', red: 'в минусе', grey: 'мало данных'};
        const rows = d.rows.map(x => `<tr><td>${dot[x.color]} ${escapeHtml(x.name)}</td><td>${x.n || x.color !== 'grey' ? x.metric + ' ' + (x.value > 0 ? '+' : '') + x.value : '—'}</td><td>${x.n}${x.picks && x.picks !== x.n ? ' <span style="color:var(--text-tertiary);">/ ' + x.picks + '</span>' : ''}</td><td>${txt[x.color]}</td></tr>`).join('');
        box.innerHTML = `<div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Стратегия</th><th>Показатель</th><th>Ставок</th><th>Статус</th></tr></thead><tbody>${rows || '<tr><td colspan="4">Нет данных</td></tr>'}</tbody></table></div>
            <div style="font-size:11px;color:var(--text-tertiary);margin-top:8px;">🟢 — показатель выше нуля при ${d.min_n}+ ставках, 🔴 — ниже нуля, ⚪ — рано судить. CLV: насколько кэф ставки был лучше закрывающей линии Pinnacle (за 5 недель). «Ставок» — с посчитанным CLV / всего сигналов.</div>`;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}

// ===== Гол после 40-й минуты =====
async function loadLateGoal() {
    const box = document.getElementById('lateGoalBody');
    if (!box) return;
    try {
        const r = await fetch(API_BASE + '/api/late_goal');
        const d = await r.json();
        if (!r.ok || d.status !== 'ok') throw new Error(d.error || r.status);
        const col = v => v > 0 ? 'var(--emerald-400)' : v < 0 ? 'var(--red-400)' : '';
        const tbl = (title, head, rows) => rows.length ? `<div style="font-size:12px;margin:12px 0 6px;"><b>${title}</b></div><div class="dm-tablewrap"><table class="dm-table"><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table></div>` : '';
        const grp = (arr, withTeams) => arr.map(x => `<tr><td>${escapeHtml(String(x.key))}${withTeams && x.late_matches && x.late_matches.length ? '<div style="font-size:11px;color:var(--text-tertiary);margin-top:4px;line-height:1.5;">' + x.late_matches.map(escapeHtml).join('<br>') + '</div>' : ''}</td><td>${x.n}</td><td>${x.late}%</td><td>${x.late41}%</td></tr>`);
        let h = `<div style="font-size:13px;margin-bottom:6px;">Матчей отслеживается: <b>${d.tracked}</b>, 1-й тайм завершён: <b>${d.finished_1h}</b>, с данными около 40-й минуты: <b>${d.with_cp40}</b>.</div>`;
        if (!d.with_cp40) {
            h += '<div style="font-size:12px;color:var(--text-tertiary);">Данных пока нет: бот начнёт собирать с ближайшего матча (окно сбора 13:00–01:00 по Москве).</div>';
            box.innerHTML = h; return;
        }
        h += `<div style="font-size:13px;margin-bottom:6px;">Гол после последней точки до 40-й минуты: <b>${d.late}%</b> • гол на 41–45-й и в добавленное: <b>${d.late41}%</b></div>`;
        const head3 = '<th>Случай</th><th>Матчей</th><th>Гол после ≤40′</th><th>Гол 41′+</th>';
        h += tbl('По счёту на 40-й минуте', head3, grp(d.by_score));
        h += tbl('По ударам в створ (обе команды)', head3, grp(d.by_sot));
        h += tbl('Кто проигрывает / ведёт', head3, grp(d.by_fav));
        h += tbl('По лигам', head3, grp(d.by_league, true));
        const oddsTbl = (title, arr, note) => arr && arr.length ? `<div style="font-size:12px;margin:12px 0 6px;"><b>${title}</b>${note || ''}</div><div class="dm-tablewrap"><table class="dm-table"><thead><tr><th>Кэф</th><th>Ст.</th><th>Ср.кэф</th><th>Гол был</th><th>В кэфе</th><th>ROI</th></tr></thead><tbody>` +
            arr.map(x => `<tr><td>${x.bucket}</td><td>${x.n}</td><td>${x.avg_odds}</td><td>${x.hit}%</td><td>${x.implied}%</td><td style="color:${col(x.roi)};">${x.roi > 0 ? '+' : ''}${x.roi}%</td></tr>`).join('') + '</tbody></table></div>' : '';
        if (d.odds_all) {
            const o = d.odds_all;
            h += `<div style="font-size:13px;margin:12px 0 4px;"><b>Кэф на 40-й минуте</b> на «ещё гол в 1-м тайме» (тотал 1Т больше текущие голы + 0,5): ${o.n} матчей, гол после 40′ был в ${o.hit}% случаев, кэф обещал ${o.implied}%, ROI <span style="color:${col(o.roi)};">${o.roi > 0 ? '+' : ''}${o.roi}%</span></div>`;
        }
        h += oddsTbl('По величине кэфа на 40-й минуте (все счета)', d.odds_buckets);
        h += oddsTbl('То же, только при счёте 0-0', d.odds_buckets_00);
        h += oddsTbl('Как менялся этот кэф с 26–36′ до 40′', d.move_buckets);
        box.innerHTML = h;
    } catch (e) {
        box.innerHTML = '<div style="font-size:12px;color:var(--text-tertiary);">Нет данных (обновите сервер)</div>';
    }
}
