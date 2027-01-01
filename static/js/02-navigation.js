// НАВИГАЦИЯ
// ============================================================
function switchPage(page) {
    if (page === currentPage) return;
    expandBottomNav();
    previousPage = currentPage;

    document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('active'));
    const navBtn = document.querySelector(`.nav-item[data-page="${page}"]`);
    if (navBtn) {
        navBtn.classList.add('active');
    } else if (page === 'x2' || page === 'today' || page === 'autobets' || page === 'simulator' || page === 'settings' || page === 'analytics' || page === 'calibration' || page === 'daily' || page === 'traintest' || page === 'split3way' || page === 'tools' || page === 'mybets' || page === 'paper' || page === 'clv' || page === 'reviews' || page === 'lab' || page === 'anomalies') {
        const navItems = document.querySelectorAll('.nav-item');
        const moreBtn = navItems[navItems.length - 1];
        if (moreBtn) moreBtn.classList.add('active');
    }

    document.querySelectorAll('.page').forEach(p => {
        p.classList.remove('active');
        p.style.display = 'none';
    });

    const target = document.getElementById('page-' + page);
    if (target) {
        target.classList.add('active');
        target.style.display = 'block';
        const dir = window._swipeDir; window._swipeDir = null;
        const cls = dir === 'left' ? 'slide-in-right' : dir === 'right' ? 'slide-in-left' : 'page-transition';
        target.classList.add(cls);
        setTimeout(() => target.classList.remove(cls), 400);
    }

    currentPage = page;
    if (page === 'live') {
        if (typeof closeOtherMatches === 'function') closeOtherMatches();
        setLiveTab('all');      // вкладка всегда открывается карточками всех матчей
    }
    document.body.classList.toggle('on-dashboard', page === 'dashboard');
    haptic(6);

    if (page !== 'live' && liveRefreshInterval) {
        clearInterval(liveRefreshInterval);
        liveRefreshInterval = null;
    }

    if (page === 'dashboard') loadPageData('dashboard');
    else if (page === 'matches') loadPageData('matches');
    else if (page === 'analytics') loadPageData('analytics');
    else if (page === 'live') {
        loadLive();
        startLiveRefresh();
    }
    else if (page === 'today') loadPageData('today');
    else if (page === 'x2') renderX2Page();
    else if (page === 'ht') loadHtPage();
    else if (page === 'lab') { loadLab(); loadBotHealth(); }
    else if (page === 'snapshots') loadSnapshots();
    else if (page === 'autobets') loadAutobets();
    else if (page === 'simulator') loadSimPresets();
    else if (page === 'calibration') loadCalibrationFull();
    else if (page === 'anomalies') loadAnomalies();
    else if (page === 'daily') loadDailyStats();
    else if (page === 'tools') loadToolsPage();
    else if (page === 'clv') loadClvPanel();
    else if (page === 'mybets') loadMyBetsPage();
    else if (page === 'paper') loadPaperPage();
    else if (page === 'reviews') loadReviews();
    else if (page === 'traintest') { /* Форма статичная */ }
    else if (page === 'split3way') { /* Форма статичная */ }
}

function openSettings() {
    expandBottomNav();
    previousPage = currentPage;
    document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('active'));
    const navItems = document.querySelectorAll('.nav-item');
    const moreBtn = navItems[navItems.length - 1];
    if (moreBtn) moreBtn.classList.add('active');

    document.querySelectorAll('.page').forEach(p => {
        p.classList.remove('active');
        p.style.display = 'none';
    });
    const target = document.getElementById('page-settings');
    if (target) {
        target.classList.add('active');
        target.style.display = 'block';
        target.classList.add('page-transition');
    }
    currentPage = 'settings';
    renderSettings();
    haptic(6);
}

function closeSettings() {
    switchPage(previousPage || 'dashboard');
}

// ============================================================
// НИЖНЯЯ НАВИГАЦИЯ: прокрутка вниз сворачивает её в кружок с домиком,
// нажатие на кружок (или возврат к началу страницы) раскрывает обратно
// ============================================================
function expandBottomNav() {
    const nav = document.querySelector('.bottom-nav');
    if (nav) nav.classList.remove('collapsed');
}

(function initBottomNavCollapse() {
    const nav = document.querySelector('.bottom-nav');
    if (!nav) return;
    const TOP_ZONE = 40;      // у самого верха навигация всегда раскрыта
    const DOWN_STEP = 24;     // сколько px вниз нужно прокрутить, чтобы свернуть
    let anchor = 0;           // верхняя точка, от которой считаем прокрутку вниз

    window.addEventListener('scroll', () => {
        const y = Math.max(0, window.scrollY);   // на iOS при «резинке» бывает меньше нуля
        if (y <= TOP_ZONE) {
            anchor = y;
            expandBottomNav();
        } else if (y < anchor || nav.classList.contains('collapsed')) {
            anchor = y;
        } else if (y - anchor > DOWN_STEP) {
            anchor = y;
            nav.classList.add('collapsed');
        }
    }, { passive: true });

    // Свёрнутый кружок только раскрывает навигацию и не переключает вкладку
    // Нажатие на уже открытую вкладку прокручивает страницу в начало
    nav.addEventListener('click', (e) => {
        if (!nav.classList.contains('collapsed')) {
            const btn = e.target.closest('.nav-item[data-page]');
            if (btn && btn.dataset.page === currentPage && window.scrollY > 0) {
                window.scrollTo({ top: 0, behavior: 'smooth' });
                haptic(6);
            }
            return;
        }
        e.preventDefault();
        e.stopPropagation();
        anchor = Math.max(0, window.scrollY);
        expandBottomNav();
        haptic(6);
    }, true);
})();

// ============================================================
// BOTTOM SHEET
// ============================================================
function toggleMoreMenu() {
    const modal = document.getElementById('moreMenuModal');
    if (modal.classList.contains('active')) closeMoreMenu();
    else {
        modal.classList.add('active');
        haptic(6);
    }
}

function closeMoreMenu() {
    const modal = document.getElementById('moreMenuModal');
    if (modal) modal.classList.remove('active');
}

function openFromMore(page) {
    closeMoreMenu();
    setTimeout(() => switchPage(page), 200);
}

// ============================================================
// СВАЙПЫ между страницами
// ============================================================
(function initSwipe() {
    let sx = 0, sy = 0, st = 0, blocked = false;
    const pages = ['dashboard', 'matches', 'snapshots', 'live', 'ht', 'lab'];
    // не листаем страницы, если палец начался на поле ввода, окне или прокручиваемой вбок таблице/графике
    function startsInBlockedArea(el) {
        if (el.closest('input, textarea, select, .modal-overlay.active, .bottom-sheet, .chart-container, canvas')) return true;
        let n = el;
        while (n && n !== document.body) {
            if (n.scrollWidth > n.clientWidth + 4) {
                const ox = getComputedStyle(n).overflowX;
                if (ox === 'auto' || ox === 'scroll') return true;
            }
            n = n.parentElement;
        }
        return false;
    }
    document.addEventListener('touchstart', (e) => {
        if (e.touches.length !== 1) { blocked = true; return; }
        const t = e.touches[0];
        sx = t.clientX; sy = t.clientY; st = Date.now();
        blocked = sx < 24 || sx > window.innerWidth - 24 || startsInBlockedArea(e.target);   // края экрана оставляем системе iOS
    }, { passive: true });
    document.addEventListener('touchend', (e) => {
        if (blocked) return;
        const t = e.changedTouches[0];
        const dx = t.clientX - sx, dy = t.clientY - sy;
        if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.6 || Date.now() - st > 700) return;
        const idx = pages.indexOf(currentPage);
        if (idx < 0) return;
        if (dx < 0 && idx < pages.length - 1) { window._swipeDir = 'left'; switchPage(pages[idx + 1]); }
        else if (dx > 0 && idx > 0) { window._swipeDir = 'right'; switchPage(pages[idx - 1]); }
    }, { passive: true });
})();

// ============================================================
// PULL-TO-REFRESH
// ============================================================
(async function initPullToRefresh() {
    const PULL_THRESHOLD = 80;
    const PULL_RESISTANCE = 0.5;
    const INDICATOR_HEIGHT = 74;

    let startY = 0;
    let currentY = 0;
    let isPulling = false;
    let isRefreshing = false;
    let scrollableParent = null;

    const indicator = document.createElement('div');
    indicator.id = 'pullToRefreshIndicator';
    indicator.className = 'ptr-icon';
    indicator.innerHTML = '<svg class="ptr-ring" viewBox="0 0 60 60" aria-hidden="true"><circle class="ptr-ring-bg" cx="30" cy="30" r="27"/><circle class="ptr-ring-fg" cx="30" cy="30" r="27"/></svg>'
        + '<span class="ptr-disc"><svg class="ptr-arrow" viewBox="0 0 40 40" width="20" height="20" aria-hidden="true"><defs><linearGradient id="ptrG" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#4fb3f0"/><stop offset="1" stop-color="#8fe3ff"/></linearGradient></defs><path d="M37 20 L5 35 L13 20 L5 5 Z" fill="url(#ptrG)" stroke="#bdeeff" stroke-width="1" stroke-linejoin="round"/></svg></span>';
    document.body.appendChild(indicator);

    const arrow = indicator.querySelector('.ptr-arrow');
    const ringFg = indicator.querySelector('.ptr-ring-fg');
    const RING_LEN = 2 * Math.PI * 27;
    ringFg.style.strokeDasharray = RING_LEN;
    // стрелка едет слева направо вслед за протяжкой, кольцо заполняется по кругу
    function setArrow(progress) {
        const x = (progress - 0.5) * 40;
        arrow.style.transform = `translateX(${x}px)`;
        arrow.style.opacity = progress < 0.05 ? 0 : 1;
        ringFg.style.strokeDashoffset = RING_LEN * (1 - progress);
        indicator.style.setProperty('--ptr-p', progress);
    }
    setArrow(0);

    function isScrollableElement(el) {
        if (!el || el === document.body) return false;
        const style = window.getComputedStyle(el);
        const overflowY = style.overflowY;
        return (overflowY === 'auto' || overflowY === 'scroll') && el.scrollHeight > el.clientHeight;
    }

    function findScrollableParent(el) {
        while (el && el !== document.body) {
            if (isScrollableElement(el)) return el;
            el = el.parentElement;
        }
        return null;
    }

    function canPull() {
        if (document.querySelector('.modal-overlay.active')) return false;
        if (isRefreshing) return false;
        const windowScroll = window.scrollY || window.pageYOffset || document.documentElement.scrollTop;
        if (windowScroll > 0) return false;
        if (scrollableParent && scrollableParent.scrollTop > 0) return false;
        return true;
    }

    function onTouchStart(e) {
        if (e.touches.length !== 1) return;
        if (e.target.closest('.modal-overlay.active, .bottom-sheet, input, textarea, button, .bet-card, .live-card, .snapshot-card')) return;
        scrollableParent = findScrollableParent(e.target);
        if (!canPull()) return;
        startY = e.touches[0].clientY;
        currentY = startY;
        isPulling = false;
    }

    function onTouchMove(e) {
        if (!startY || isRefreshing) return;
        if (e.touches.length !== 1) return;
        currentY = e.touches[0].clientY;
        const deltaY = currentY - startY;

        if (deltaY <= 0 || !canPull()) {
            if (!isPulling) return;
            isPulling = false;
            indicator.style.transform = 'translateX(-50%) translateY(-170%)';
            indicator.style.opacity = '0';
            return;
        }

        isPulling = true;
        const distance = Math.min(deltaY * PULL_RESISTANCE, PULL_THRESHOLD * 1.5);
        const offsetY = -INDICATOR_HEIGHT + distance;
        indicator.style.transform = `translateX(-50%) translateY(${offsetY}px)`;
        indicator.style.opacity = Math.min(distance / PULL_THRESHOLD, 1);

        const progress = Math.min(distance / PULL_THRESHOLD, 1);
        setArrow(progress);

        if (progress >= 1 && !indicator._thresholdHit) {
            indicator._thresholdHit = true;
            haptic(15);
        } else if (progress < 1) {
            indicator._thresholdHit = false;
        }
    }

    async function onTouchEnd() {
        if (!isPulling) {
            startY = 0;
            return;
        }
        const deltaY = currentY - startY;
        const distance = Math.min(deltaY * PULL_RESISTANCE, PULL_THRESHOLD * 1.5);

        if (distance >= PULL_THRESHOLD && !isRefreshing) {
            isRefreshing = true;
            indicator.style.transform = 'translateX(-50%) translateY(14px)';
            indicator.style.opacity = '1';
            arrow.style.transform = '';
            arrow.style.opacity = '';
            ringFg.style.strokeDashoffset = '';
            indicator.classList.add('ptr-loading');
            haptic(30);

            try {
                await refreshCurrentPage();
                showNotification('✅ Обновлено', 'success');
            } catch (err) {
                console.error('Pull-to-refresh error:', err);
                showNotification('❌ Ошибка обновления', 'error');
            }

            setTimeout(() => {
                indicator.style.transform = 'translateX(-50%) translateY(-170%)';
                indicator.style.opacity = '0';
                indicator.classList.remove('ptr-loading');
                setArrow(0);
                isRefreshing = false;
            }, 400);
        } else {
            indicator.style.transform = 'translateX(-50%) translateY(-170%)';
            indicator.style.opacity = '0';
        }

        startY = 0;
        currentY = 0;
        isPulling = false;
        indicator._thresholdHit = false;
    }

    async function refreshCurrentPage() {
        switch (currentPage) {
            case 'dashboard':
                cachedData = null;
                await loadPageData('dashboard');
                await loadDashboardAnomalies();
                await loadDashboardAutobets();
                break;
            case 'matches':
                cachedData = null;
                await loadPageData('matches');
                break;
            case 'snapshots':
                await loadSnapshots();
                break;
            case 'live':
                await loadLive(true);
                break;
            case 'x2':
                await renderX2Page();
                break;
            case 'ht':
                await loadHtPage();
                break;
            case 'analytics':
                cachedData = null;
                await loadPageData('analytics');
                break;
            case 'calibration':
                await loadCalibrationFull();
                break;
            case 'daily':
                await loadDailyStats();
                break;
            case 'autobets':
                await loadAutobets();
                break;
            case 'simulator':
                await loadSimPresets();
                break;
            case 'settings':
                renderSettings();
                break;
            default:
                cachedData = null;
                await loadPageData(currentPage);
        }
    }

    document.addEventListener('touchstart', onTouchStart, { passive: true });
    document.addEventListener('touchmove', onTouchMove, { passive: true });
    document.addEventListener('touchend', onTouchEnd, { passive: true });
    document.addEventListener('touchcancel', onTouchEnd, { passive: true });

    window.__pullToRefreshCurrentPage = refreshCurrentPage;
})();

// ============================================================
