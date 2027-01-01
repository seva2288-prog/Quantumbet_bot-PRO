// ============================================================
// Дневной лимит «Моих ставок»: остаток в окне «Поставил» и в форме, предупреждение при превышении.
// Запись не запрещаем: ставка в конторе уже сделана. При превышении просим второе нажатие.
// ============================================================
let betLimits = null;           // ответ /api/my_bets/limits
const _limitConfirmed = {};     // форма -> текст предупреждения, который уже показали

function fmtMoney(v) {
    return Number(v || 0).toLocaleString('ru-RU', { maximumFractionDigits: 2 });
}

async function fetchBetLimits() {
    const d = await apiJson('/api/my_bets/limits?t=' + Date.now()).catch(() => ({}));
    betLimits = d.status === 'ok' ? d : null;
    return betLimits;
}

// день матча по МСК 'гггг-мм-дд' (нет времени матча — сегодня)
function limitMatchDay(ctx) {
    const m = /^(\d\d)\.(\d\d)\.(\d{4})/.exec((ctx && ctx.match_time) || '');
    if (ctx && ctx.kickoff_ts) return new Date((Number(ctx.kickoff_ts) + 3 * 3600) * 1000).toISOString().slice(0, 10);
    return m ? `${m[3]}-${m[2]}-${m[1]}` : betLimits.day;
}

function limitWarnings(stake, ctx) {
    if (!betLimits) return [];
    const L = betLimits, out = [];
    const s = parseFloat(String(stake).replace(',', '.')) || 0;
    if (L.limits.stake != null) {
        if (L.left.stake <= 0) out.push(`Лимит ставок на сегодня исчерпан: поставлено ${fmtMoney(L.staked)} из ${fmtMoney(L.limits.stake)}.`);
        else if (s > L.left.stake) out.push(`Сумма больше остатка на сегодня: осталось ${fmtMoney(L.left.stake)}.`);
    }
    if (L.limits.loss != null) {
        if (L.left.loss <= 0) out.push(`Лимит проигрыша на сегодня исчерпан: минус ${fmtMoney(L.loss)} при лимите ${fmtMoney(L.limits.loss)}.`);
        else if (limitMatchDay(ctx) === L.day && s > 0 && L.pending + s > L.left.loss) {
            out.push(L.pending > 0
                ? `Если проиграют эта ставка и те, что ещё в игре (${fmtMoney(L.pending)}), лимит проигрыша будет превышен.`
                : 'Если ставка проиграет, лимит проигрыша будет превышен.');
        }
    }
    return out;
}

function renderLimitLine(form) {
    const f = LIMIT_FORMS[form];
    const box = document.getElementById(f.box), btn = document.getElementById(f.btn);
    if (!box || !btn) return;
    const warn = limitWarnings(document.getElementById(f.stake).value, f.ctx());
    if (_limitConfirmed[form] !== warn.join(' ')) delete _limitConfirmed[form];
    btn.textContent = _limitConfirmed[form] ? '⚠️ Всё равно записать' : f.label;
    const L = betLimits;
    if (!L || (L.limits.stake == null && L.limits.loss == null)) { box.innerHTML = ''; return; }
    const left = [
        L.limits.stake != null ? `поставить <b>${fmtMoney(L.left.stake)}</b> из ${fmtMoney(L.limits.stake)}` : '',
        L.limits.loss != null ? `проиграть <b>${fmtMoney(L.left.loss)}</b> из ${fmtMoney(L.limits.loss)}` : '',
    ].filter(Boolean).join(' · ');
    box.innerHTML = `<div class="limit-left">Осталось на сегодня: ${left}</div>`
        + (warn.length ? `<div class="limit-warn">⚠️ ${warn.join('<br>')}</div>` : '');
}

// true — можно записывать; false — показали предупреждение и ждём второе нажатие
async function limitAllows(form) {
    const f = LIMIT_FORMS[form];
    await fetchBetLimits();
    const warn = limitWarnings(document.getElementById(f.stake).value, f.ctx()).join(' ');
    const ok = !warn || _limitConfirmed[form] === warn;
    if (ok) delete _limitConfirmed[form]; else _limitConfirmed[form] = warn;
    renderLimitLine(form);
    return ok;
}

const LIMIT_FORMS = {
    quick: { box: 'qbLimit', btn: 'qbSave', stake: 'qbStake', label: '💾 Записать', ctx: () => qbCtx },
    page: {
        box: 'mbLimit', btn: 'mbSave', stake: 'mbStake', label: '💾 Сохранить ставку',
        ctx: () => {
            const f = mbFixtures.find(x => String(x.fixture_id) === document.getElementById('mbFixture').value);
            return f ? { kickoff_ts: f.ts } : null;
        },
    },
};

// открыли окно или страницу: прошлое подтверждение не действует
async function refreshLimitLine(form) {
    delete _limitConfirmed[form];
    renderLimitLine(form);
    await fetchBetLimits();
    renderLimitLine(form);
}

// ------------------------------------------------------------
// карточка «Дневной лимит» в «Моих ставках»
// ------------------------------------------------------------
function limitBar(name, used, limit) {
    if (limit == null) return '';
    const pct = Math.min(100, Math.round(used / limit * 100));
    const col = pct >= 100 ? 'var(--red-400)' : pct >= 80 ? 'var(--gold-400,#fbbf24)' : 'var(--emerald-400)';
    return `<div class="limit-row"><span>${name}</span><span><b>${fmtMoney(used)}</b> из ${fmtMoney(limit)}</span></div>
        <div class="limit-bar"><div style="width:${pct}%;background:${col};"></div></div>`;
}

function renderLimitCard(fillForm) {
    const L = betLimits, box = document.getElementById('limitBars');
    if (!L) { box.innerHTML = '<div class="limit-left">Не удалось загрузить лимит</div>'; return; }
    box.innerHTML = limitBar('Поставлено сегодня', L.staked, L.limits.stake) + limitBar('Проигрыш сегодня', L.loss, L.limits.loss);
    if (fillForm) {
        document.getElementById('limStake').value = L.limits.stake ?? '';
        document.getElementById('limLoss').value = L.limits.loss ?? '';
    }
}

async function loadLimitCard() {
    await refreshLimitLine('page');
    // не затираем то, что человек сейчас вводит
    const typing = ['limStake', 'limLoss'].includes((document.activeElement || {}).id);
    renderLimitCard(!typing);
}

async function saveBetLimits() {
    const body = { stake: document.getElementById('limStake').value, loss: document.getElementById('limLoss').value };
    const d = await apiJson('/api/my_bets/limits', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (d.status !== 'ok') { showNotification('⚠️ ' + (d.error || 'Не сохранилось'), 'error'); return; }
    betLimits = d;
    renderLimitCard(true);
    renderLimitLine('page');
    const off = d.limits.stake == null && d.limits.loss == null;
    showNotification(off ? 'Дневной лимит выключен' : '💾 Дневной лимит сохранён', 'success');
}
