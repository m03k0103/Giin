// 即時テーマ適用（FOUC防止・安全フォールバック）
try {
    if (typeof localStorage !== 'undefined' && localStorage.getItem) {
        const savedTheme = localStorage.getItem('theme') || 'light';
        if (typeof document !== 'undefined' && document.documentElement) {
            document.documentElement.setAttribute('data-theme', savedTheme);
        }
    }
} catch (e) {}

let globalData = {
    members: [],
    summary: {},
    parties: {}
};

let currentSort = {
    field: 'id',
    direction: 1 // 1 for ascending, -1 for descending
};

let availableFiscalYears = ['令和6年'];
let currentFiscalYear = '令和6年';
let seijishikinYears = {};
let seijishikinDonors = [];
let donorLookupVisibleLimit = 100;

function fiscalYearShortLabel(fiscalYear, yearData = null) {
    if (yearData && yearData.short_label) {
        return yearData.short_label;
    }
    const str = String(fiscalYear || '').trim();
    if (/令和\s*元\s*年/.test(str)) return 'R1';
    const reiwa = str.match(/令和\s*(\d+)\s*年/);
    if (reiwa) return `R${parseInt(reiwa[1], 10)}`;
    const heisei = str.match(/平成\s*(\d+)\s*年/);
    if (heisei) return `H${parseInt(heisei[1], 10)}`;
    const western = str.match(/\b(20\d{2})\b/);
    if (western) return western[1];
    return str || 'R6';
}

function initSeijishikinYears(rawFundData) {
    seijishikinYears = {};
    availableFiscalYears = [];

    if (rawFundData && typeof rawFundData === 'object') {
        if (rawFundData.years && typeof rawFundData.years === 'object') {
            const ordered = Array.isArray(rawFundData.available_years) && rawFundData.available_years.length > 0
                ? rawFundData.available_years
                : Object.keys(rawFundData.years);
            ordered.forEach(yr => {
                const entry = rawFundData.years[yr];
                if (entry && typeof entry === 'object') {
                    seijishikinYears[yr] = entry;
                    availableFiscalYears.push(yr);
                }
            });
            currentFiscalYear = (rawFundData.default_year && seijishikinYears[rawFundData.default_year])
                ? rawFundData.default_year
                : (availableFiscalYears[0] || '令和6年');
        } else if (rawFundData.by_member_id) {
            const fy = rawFundData.fiscal_year || '令和6年';
            seijishikinYears[fy] = {
                fiscal_year: fy,
                short_label: rawFundData.short_label || fiscalYearShortLabel(fy),
                source: rawFundData.source || '',
                source_url: rawFundData.source_url || '',
                note: rawFundData.note || '',
                by_member_id: rawFundData.by_member_id
            };
            availableFiscalYears = [fy];
            currentFiscalYear = fy;
        }
    }

    if (availableFiscalYears.length === 0) {
        availableFiscalYears = ['令和6年'];
        currentFiscalYear = '令和6年';
    }
}

function getActiveFiscalYearData(year = null) {
    const key = year || currentFiscalYear;
    return seijishikinYears[key] || {};
}

function applyFiscalYearToMembers(year = null) {
    if (year) {
        currentFiscalYear = year;
    }
    const yearObj = getActiveFiscalYearData(currentFiscalYear);
    const fundMap = yearObj.by_member_id || {};

    (globalData.members || []).forEach(m => {
        const fundInfo = fundMap[String(m.id)] || null;
        m.political_orgs = fundInfo && Array.isArray(fundInfo.orgs) ? fundInfo.orgs : [];
        m.r6_income = fundInfo && typeof fundInfo.total_income === 'number' ? fundInfo.total_income : null;
        m.r6_expenditure = fundInfo && typeof fundInfo.total_expenditure === 'number' ? fundInfo.total_expenditure : null;
    });
}

function populateFiscalYearFilter() {
    if (typeof document === 'undefined') return;
    const select = document.getElementById('filter-fiscal-year');
    if (!select) return;

    select.innerHTML = '';
    availableFiscalYears.forEach(fy => {
        const option = document.createElement('option');
        option.value = fy;
        option.textContent = fy.endsWith('分') ? fy : `${fy}分`;
        select.appendChild(option);
    });
    select.value = currentFiscalYear;
}

function resolveDonorsForYear(year = null) {
    const raw = (typeof window !== 'undefined' && window.SEIJISHIKIN_DONORS) ? window.SEIJISHIKIN_DONORS : null;
    if (!raw) return null;
    const targetYear = year || currentFiscalYear;
    if (raw.years && raw.years[targetYear] && Array.isArray(raw.years[targetYear].donors)) {
        return raw.years[targetYear].donors;
    }
    if (Array.isArray(raw.donors) && (!raw.default_year || targetYear === raw.default_year || !raw.years || !raw.years[targetYear])) {
        return raw.donors;
    }
    return [];
}

function updateFiscalYearUI() {
    if (typeof document === 'undefined') return;
    const yearObj = getActiveFiscalYearData(currentFiscalYear);
    const shortLabel = fiscalYearShortLabel(currentFiscalYear, yearObj);
    const yearDisplay = currentFiscalYear.endsWith('分') ? currentFiscalYear : `${currentFiscalYear}分`;

    const noteEl = document.getElementById('members-source-note');
    if (noteEl) {
        noteEl.textContent =
            `※ 「政治団体」「${shortLabel}収入額（本年の収入額）」「${shortLabel}支出額（支出総額）」は総務省および都道府県選挙管理委員会公表の「${yearDisplay} 政治資金収支報告書」（政党本部を除く関係政治団体）に基づく表示です（複数団体を保有する議員は一覧に合算額を表示し、氏名クリックで団体別内訳を表示します）。`;
    }
    const donorNoteEl = document.getElementById('donor-analytics-note');
    if (donorNoteEl) {
        donorNoteEl.textContent =
            `※ 「${yearDisplay} 政治資金収支報告書（その7 寄附の内訳）」より集計（同一氏名・詳細住所の重複は名寄せしてユニーク人数を算出）。個人情報保護のため、詳細住所は非公開用DBのみに保持し、公開データ・Web上では都道府県と職業のみを表示しています。`;
    }
}

function handleFiscalYearChange(explicitYear) {
    let selected = (typeof explicitYear === 'string') ? explicitYear : null;
    if (!selected && typeof document !== 'undefined') {
        const select = document.getElementById('filter-fiscal-year');
        if (select && select.value) {
            selected = select.value;
        }
    }
    if (!selected) return;
    currentFiscalYear = selected;
    applyFiscalYearToMembers(currentFiscalYear);
    const yearDonors = resolveDonorsForYear(currentFiscalYear);
    if (Array.isArray(yearDonors)) {
        seijishikinDonors = yearDonors;
    }
    donorLookupVisibleLimit = 100;
    updateFiscalYearUI();
    updateSortHeaders();
    renderMembersList();
    populateDonorScopeValues();
    renderDonorAnalytics();
    renderDonorLookup();
}


/**
 * テーマ（Light / Dark）の初期化および切替制御 (Design.md §1.1)
 */
function getStoredTheme() {
    try {
        if (typeof localStorage !== 'undefined' && localStorage.getItem) {
            return localStorage.getItem('theme') || 'light';
        }
    } catch (e) {}
    return 'light';
}

function setStoredTheme(theme) {
    try {
        if (typeof localStorage !== 'undefined' && localStorage.setItem) {
            localStorage.setItem('theme', theme);
        }
    } catch (e) {}
}

function initTheme() {
    const savedTheme = getStoredTheme();
    applyTheme(savedTheme);

    if (typeof document !== 'undefined') {
        const toggleBtn = document.getElementById('theme-toggle');
        if (toggleBtn) {
            toggleBtn.addEventListener('click', () => {
                const currentTheme = (document.documentElement && document.documentElement.getAttribute('data-theme')) || 'light';
                const newTheme = currentTheme === 'light' ? 'dark' : 'light';
                applyTheme(newTheme);
                setStoredTheme(newTheme);
            });
        }
    }
}

function applyTheme(theme) {
    if (typeof document !== 'undefined' && document.documentElement) {
        document.documentElement.setAttribute('data-theme', theme);
        const toggleBtn = document.getElementById('theme-toggle');
        if (toggleBtn) {
            toggleBtn.textContent = theme === 'dark' ? '☀️' : '🌙';
            const label = theme === 'dark' ? 'ライトテーマに切替' : 'ダークテーマに切替';
            toggleBtn.setAttribute('aria-label', label);
            toggleBtn.title = label;
        }
    }
}

const DATA_TAB_PANELS = [
    { id: 'summary-tab-panel', btnId: 'tab-btn-summary' },
    { id: 'members-section', btnId: 'tab-btn-members' },
    { id: 'donor-analytics-section', btnId: 'tab-btn-donor-analytics' }
];

let activeTabId = 'summary-tab-panel';
let activeMemberModalId = null;
let activeDonorModalKey = null;
let isRestoringUrlState = false;
let hasInitializedUrlSync = false;
let shareToastTimer = null;

const DEFAULT_PAGE_TITLE = '日本の国会議員 属性データ可視化ダッシュボード';
const TAB_ID_TO_PARAM = {
    'summary-tab-panel': 'summary',
    'members-section': 'members',
    'donor-analytics-section': 'donor-analytics'
};
const TAB_PARAM_TO_ID = {
    'summary': 'summary-tab-panel',
    'members': 'members-section',
    'donor-analytics': 'donor-analytics-section'
};

function getSelectValue(id, fallback = '') {
    if (typeof document === 'undefined') return fallback;
    const el = document.getElementById(id);
    return (el && el.value !== undefined && el.value !== null) ? String(el.value) : fallback;
}

function setSelectValueSafe(id, value) {
    if (typeof document === 'undefined' || value === null || value === undefined) return false;
    const el = document.getElementById(id);
    if (!el) return false;
    const target = String(value);
    if (el.options && typeof el.options.length === 'number') {
        const hasOption = Array.from(el.options).some(opt => String(opt.value) === target);
        if (!hasOption) return false;
    }
    el.value = target;
    return true;
}

function createSearchParams(raw = '') {
    if (typeof URLSearchParams !== 'undefined') {
        return new URLSearchParams(raw);
    }
    const store = Object.create(null);
    const cleaned = String(raw || '').replace(/^\?/, '');
    if (cleaned) {
        cleaned.split('&').forEach(pair => {
            if (!pair) return;
            const eqIdx = pair.indexOf('=');
            const k = decodeURIComponent((eqIdx >= 0 ? pair.slice(0, eqIdx) : pair).replace(/\+/g, ' '));
            const v = decodeURIComponent((eqIdx >= 0 ? pair.slice(eqIdx + 1) : '').replace(/\+/g, ' '));
            store[k] = v;
        });
    }
    return {
        get: (k) => (Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null),
        set: (k, v) => { store[k] = String(v); },
        toString: () => Object.keys(store)
            .map(k => `${encodeURIComponent(k)}=${encodeURIComponent(store[k])}`)
            .join('&')
    };
}

function buildUrlSearchParams() {
    const params = createSearchParams();
    const tabParam = TAB_ID_TO_PARAM[activeTabId] || 'summary';
    if (tabParam !== 'summary') {
        params.set('tab', tabParam);
    }
    if (activeMemberModalId) {
        params.set('member', String(activeMemberModalId));
    } else if (activeDonorModalKey) {
        params.set('donor', String(activeDonorModalKey));
    }

    const defaultFy = availableFiscalYears[0] || '令和6年';
    if (currentFiscalYear && currentFiscalYear !== defaultFy) {
        params.set('fy', currentFiscalYear);
    }

    // 議員個別リスト
    const filterMap = [
        ['house', 'filter-house', 'all'],
        ['gender', 'filter-gender', 'all'],
        ['party', 'filter-party', 'all'],
        ['birthplace', 'filter-birthplace', 'all'],
        ['school', 'filter-school', 'all'],
        // サマリーグラフ
        ['bp_house', 'birthplace-house-filter', 'all'],
        ['bp_gender', 'birthplace-gender-mode', 'color'],
        ['bp_sort', 'birthplace-sort', 'geo'],
        ['bp_display', 'birthplace-display-mode', 'nonzero'],
        ['gen_house', 'generation-house-filter', 'all'],
        ['gen_gender', 'generation-gender-mode', 'color'],
        ['gen_sort', 'generation-sort', 'age_asc'],
        // 寄附者分析
        ['d_scope', 'donor-scope-type', 'all'],
        ['d_val', 'donor-scope-value', 'all'],
        ['d_type', 'donor-type-filter', 'all'],
        ['d_metric', 'donor-metric-mode', 'count'],
        ['d_color', 'donor-party-color-mode', 'color'],
        ['d_csort', 'donor-party-compare-sort', 'total_desc'],
        // 寄附者参照
        ['dl_type', 'donor-lookup-type', 'all'],
        ['dl_sort', 'donor-lookup-sort', 'total_desc']
    ];
    filterMap.forEach(([paramKey, elemId, defVal]) => {
        const val = getSelectValue(elemId, defVal);
        if (val && val !== defVal) {
            params.set(paramKey, val);
        }
    });

    if (typeof document !== 'undefined') {
        const searchEl = document.getElementById('donor-search-input');
        const qVal = searchEl && searchEl.value && searchEl.value !== 'all' ? String(searchEl.value).trim() : '';
        if (qVal) {
            params.set('dq', qVal);
        }
    }

    if (currentSort && (currentSort.field !== 'id' || currentSort.direction !== 1)) {
        params.set('sort', currentSort.field);
        params.set('dir', currentSort.direction === -1 ? 'desc' : 'asc');
    }

    return params;
}

function buildShareUrl() {
    const params = buildUrlSearchParams();
    const qs = params.toString();
    let base = 'https://giin.sibw.dev/';
    if (typeof window !== 'undefined' && window.location && window.location.href) {
        base = String(window.location.href).split('?')[0].split('#')[0];
    }
    return qs ? `${base}?${qs}` : base;
}

function updateDocumentTitle() {
    if (typeof document === 'undefined') return;
    if (activeMemberModalId) {
        const m = (globalData.members || []).find(item => String(item.id) === String(activeMemberModalId));
        if (m) {
            const attrs = [m.house, m.party].filter(Boolean).join('・');
            const label = attrs ? `${m.name}（${attrs}）` : (m.name || '');
            document.title = `${label} | ${DEFAULT_PAGE_TITLE}`;
            return;
        }
    }
    if (activeDonorModalKey) {
        const rawDonor = (seijishikinDonors || []).find(d => String(d.k || '') === String(activeDonorModalKey));
        if (rawDonor && rawDonor.n) {
            document.title = `${rawDonor.n}（寄附者詳細） | ${DEFAULT_PAGE_TITLE}`;
            return;
        }
    }
    if (activeTabId === 'members-section') {
        const parts = [];
        const house = getSelectValue('filter-house', 'all');
        const party = getSelectValue('filter-party', 'all');
        if (house !== 'all') parts.push(house);
        if (party !== 'all') parts.push(party);
        const prefix = parts.length > 0 ? `議員一覧（${parts.join('・')}）` : '議員 個別リスト';
        document.title = `${prefix} | ${DEFAULT_PAGE_TITLE}`;
        return;
    }
    if (activeTabId === 'donor-analytics-section') {
        const scope = getSelectValue('donor-scope-type', 'all');
        const val = getSelectValue('donor-scope-value', 'all');
        const prefix = (scope === 'party' && val !== 'all') ? `寄附者分析（${val}）` : '政治資金 寄附者分析';
        document.title = `${prefix} | ${DEFAULT_PAGE_TITLE}`;
        return;
    }
    if (activeTabId === 'donor-lookup-section') {
        document.title = `寄附者別 寄附先参照 | ${DEFAULT_PAGE_TITLE}`;
        return;
    }
    document.title = DEFAULT_PAGE_TITLE;
}

function syncUrlWithState() {
    if (isRestoringUrlState || !hasInitializedUrlSync) return;
    updateDocumentTitle();
    if (typeof window === 'undefined' || !window.location || !window.history || typeof window.history.replaceState !== 'function') {
        return;
    }
    try {
        if (window.location.protocol === 'file:') return;
        const qs = buildUrlSearchParams().toString();
        const pathname = window.location.pathname || '/';
        const hash = window.location.hash || '';
        const nextUrl = qs ? `${pathname}?${qs}${hash}` : `${pathname}${hash}`;
        window.history.replaceState(null, '', nextUrl);
    } catch (e) {}
}

function extractSearchParams(searchOverride = null) {
    let rawSearch = '';
    if (typeof searchOverride === 'string') {
        rawSearch = searchOverride;
    } else if (typeof window !== 'undefined' && window.location) {
        rawSearch = window.location.search || '';
        if (!rawSearch && window.location.hash && window.location.hash.includes('?')) {
            rawSearch = window.location.hash.slice(window.location.hash.indexOf('?'));
        }
    }
    const normalized = rawSearch.startsWith('?') ? rawSearch.slice(1) : rawSearch;
    return createSearchParams(normalized);
}

function restoreStateFromUrl(searchOverride = null) {
    if (typeof document === 'undefined') return;
    const params = extractSearchParams(searchOverride);
    isRestoringUrlState = true;
    try {
        // 1. 収支年度
        const fyParam = params.get('fy');
        if (fyParam && seijishikinYears[fyParam]) {
            currentFiscalYear = fyParam;
            setSelectValueSafe('filter-fiscal-year', fyParam);
            applyFiscalYearToMembers(currentFiscalYear);
            const yearDonors = resolveDonorsForYear(currentFiscalYear);
            if (Array.isArray(yearDonors)) {
                seijishikinDonors = yearDonors;
            }
            updateFiscalYearUI();
        }

        // 2. タブ
        const tabParam = params.get('tab');
        const targetTabId = (tabParam && TAB_PARAM_TO_ID[tabParam]) ? TAB_PARAM_TO_ID[tabParam] : 'summary-tab-panel';
        switchDataTab(targetTabId);

        // 3. 議員一覧フィルタ・ソート
        setSelectValueSafe('filter-house', params.get('house') || 'all');
        setSelectValueSafe('filter-gender', params.get('gender') || 'all');
        setSelectValueSafe('filter-party', params.get('party') || 'all');
        setSelectValueSafe('filter-birthplace', params.get('birthplace') || 'all');
        setSelectValueSafe('filter-school', params.get('school') || 'all');

        const allowedSortFields = new Set(['id', 'name', 'party', 'elections', 'age', 'gender', 'birthplace', 'school', 'income', 'expenditure']);
        const sortParam = params.get('sort');
        const dirParam = params.get('dir');
        if (sortParam && allowedSortFields.has(sortParam)) {
            currentSort.field = sortParam;
            if (dirParam === 'desc') currentSort.direction = -1;
            else if (dirParam === 'asc') currentSort.direction = 1;
            else currentSort.direction = (sortParam === 'age' || sortParam === 'elections' || sortParam === 'income' || sortParam === 'expenditure') ? -1 : 1;
        } else {
            currentSort = { field: 'id', direction: 1 };
        }
        updateSortHeaders();
        renderMembersList();

        // 4. サマリーグラフ
        setSelectValueSafe('birthplace-house-filter', params.get('bp_house') || 'all');
        setSelectValueSafe('birthplace-gender-mode', params.get('bp_gender') || 'color');
        setSelectValueSafe('birthplace-sort', params.get('bp_sort') || 'geo');
        setSelectValueSafe('birthplace-display-mode', params.get('bp_display') || 'nonzero');
        renderBirthplaceChart();

        setSelectValueSafe('generation-house-filter', params.get('gen_house') || 'all');
        setSelectValueSafe('generation-gender-mode', params.get('gen_gender') || 'color');
        setSelectValueSafe('generation-sort', params.get('gen_sort') || 'age_asc');
        renderGenerationChart();

        // 5. 寄附者分析
        setSelectValueSafe('donor-scope-type', params.get('d_scope') || 'all');
        populateDonorScopeValues();
        if (params.get('d_val')) {
            setSelectValueSafe('donor-scope-value', params.get('d_val'));
        }
        setSelectValueSafe('donor-type-filter', params.get('d_type') || 'all');
        setSelectValueSafe('donor-metric-mode', params.get('d_metric') || 'count');
        setSelectValueSafe('donor-party-color-mode', params.get('d_color') || 'color');
        setSelectValueSafe('donor-party-compare-sort', params.get('d_csort') || 'total_desc');
        renderDonorAnalytics();

        // 6. 寄附者参照
        const searchEl = document.getElementById('donor-search-input');
        if (searchEl) {
            searchEl.value = params.get('dq') || '';
        }
        setSelectValueSafe('donor-lookup-type', params.get('dl_type') || 'all');
        setSelectValueSafe('donor-lookup-sort', params.get('dl_sort') || 'total_desc');
        renderDonorLookup();

        // 7. 詳細モーダル復元（非表示化中の寄附先参照モーダルは復元抑止）
        const memberParam = params.get('member');
        if (memberParam) {
            closeDonorModal();
            openMemberModal(memberParam, fyParam || null);
        } else {
            closeMemberModal();
            closeDonorModal();
        }
    } finally {
        isRestoringUrlState = false;
    }
    hasInitializedUrlSync = true;
    updateDocumentTitle();
    syncUrlWithState();
}

function showShareToast(message) {
    if (typeof document === 'undefined') return;
    const toast = document.getElementById('share-toast');
    if (!toast) return;
    toast.textContent = message;
    toast.hidden = false;
    if (typeof toast.removeAttribute === 'function') toast.removeAttribute('hidden');
    if (toast.classList && typeof toast.classList.add === 'function') toast.classList.add('is-visible');

    if (shareToastTimer && typeof clearTimeout === 'function') {
        clearTimeout(shareToastTimer);
    }
    if (typeof setTimeout === 'function') {
        shareToastTimer = setTimeout(() => {
            if (toast.classList && typeof toast.classList.remove === 'function') toast.classList.remove('is-visible');
            toast.hidden = true;
            if (typeof toast.setAttribute === 'function') toast.setAttribute('hidden', '');
        }, 2500);
    }
}

function fallbackCopyText(text) {
    if (typeof document === 'undefined' || typeof document.createElement !== 'function') return false;
    try {
        const ta = document.createElement('textarea');
        ta.value = text;
        if (ta.setAttribute) ta.setAttribute('readonly', '');
        if (ta.style) {
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
        }
        if (document.body && typeof document.body.appendChild === 'function') {
            document.body.appendChild(ta);
            if (typeof ta.select === 'function') ta.select();
            const ok = typeof document.execCommand === 'function' ? document.execCommand('copy') : false;
            if (typeof document.body.removeChild === 'function') document.body.removeChild(ta);
            return Boolean(ok);
        }
    } catch (e) {}
    return false;
}

function copyShareUrl() {
    const shareUrl = buildShareUrl();
    const successMsg = '表示状態のURLをコピーしました';
    const failMsg = 'URLのコピーに失敗しました';

    if (typeof navigator !== 'undefined' && navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        try {
            const ret = navigator.clipboard.writeText(shareUrl);
            if (ret && typeof ret.then === 'function') {
                return ret.then(
                    () => {
                        showShareToast(successMsg);
                        return shareUrl;
                    },
                    () => {
                        const ok = fallbackCopyText(shareUrl);
                        showShareToast(ok ? successMsg : failMsg);
                        return ok ? shareUrl : null;
                    }
                );
            }
            showShareToast(successMsg);
            return shareUrl;
        } catch (e) {}
    }

    const ok = fallbackCopyText(shareUrl);
    showShareToast(ok ? successMsg : failMsg);
    return ok ? shareUrl : null;
}

function switchDataTab(targetSectionId) {
    if (typeof document === 'undefined') return;
    const valid = DATA_TAB_PANELS.some(t => t.id === targetSectionId);
    const activeId = valid ? targetSectionId : DATA_TAB_PANELS[0].id;
    activeTabId = activeId;

    DATA_TAB_PANELS.forEach(tab => {
        const panel = document.getElementById(tab.id);
        const btn = document.getElementById(tab.btnId);
        const isActive = tab.id === activeId;

        if (panel) {
            if (isActive) {
                if (panel.removeAttribute) panel.removeAttribute('hidden');
                panel.hidden = false;
            } else {
                if (panel.setAttribute) panel.setAttribute('hidden', '');
                panel.hidden = true;
            }
        }
        if (btn) {
            if (btn.setAttribute) btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
            if (btn.classList) {
                if (isActive && btn.classList.add) btn.classList.add('is-active');
                else if (!isActive && btn.classList.remove) btn.classList.remove('is-active');
            }
        }
    });

    // 非表示化対象の「寄附者別 寄附先参照」タブ・パネルを常に非表示に固定
    const hiddenLookupPanel = document.getElementById('donor-lookup-section');
    const hiddenLookupBtn = document.getElementById('tab-btn-donor-lookup');
    if (hiddenLookupPanel) {
        if (hiddenLookupPanel.setAttribute) hiddenLookupPanel.setAttribute('hidden', '');
        hiddenLookupPanel.hidden = true;
    }
    if (hiddenLookupBtn) {
        if (hiddenLookupBtn.setAttribute) {
            hiddenLookupBtn.setAttribute('hidden', '');
            hiddenLookupBtn.setAttribute('aria-selected', 'false');
        }
        hiddenLookupBtn.hidden = true;
        if (hiddenLookupBtn.classList && hiddenLookupBtn.classList.remove) {
            hiddenLookupBtn.classList.remove('is-active');
        }
    }

    syncUrlWithState();
}

function setupDataTabs() {
    if (typeof document === 'undefined') return;
    const tabBar = document.getElementById('data-tabs-bar');
    if (tabBar && tabBar.addEventListener) {
        tabBar.addEventListener('click', (e) => {
            const btn = e.target && e.target.closest ? e.target.closest('.data-tab-btn') : null;
            if (!btn) return;
            const targetId = btn.getAttribute('data-tab-target');
            if (targetId) switchDataTab(targetId);
        });
        tabBar.addEventListener('keydown', (e) => {
            if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
            const currentBtn = e.target && e.target.closest ? e.target.closest('.data-tab-btn') : null;
            if (!currentBtn) return;
            const idx = DATA_TAB_PANELS.findIndex(t => t.btnId === currentBtn.id);
            if (idx < 0) return;
            e.preventDefault();
            const nextIdx = e.key === 'ArrowRight'
                ? (idx + 1) % DATA_TAB_PANELS.length
                : (idx - 1 + DATA_TAB_PANELS.length) % DATA_TAB_PANELS.length;
            const nextTab = DATA_TAB_PANELS[nextIdx];
            switchDataTab(nextTab.id);
            const nextEl = document.getElementById(nextTab.btnId);
            if (nextEl && nextEl.focus) nextEl.focus();
        });
    }
    switchDataTab('summary-tab-panel');
}

document.addEventListener('DOMContentLoaded', () => {
    initTheme();
    initMemberModal();
    setupDataTabs();
    fetchData();

    document.getElementById('filter-house').addEventListener('change', renderMembersList);
    document.getElementById('filter-party').addEventListener('change', renderMembersList);
    document.getElementById('filter-gender').addEventListener('change', renderMembersList);
    document.getElementById('filter-birthplace').addEventListener('change', renderMembersList);
    document.getElementById('filter-school').addEventListener('change', renderMembersList);
    const fiscalYearEl = document.getElementById('filter-fiscal-year');
    if (fiscalYearEl) fiscalYearEl.addEventListener('change', handleFiscalYearChange);
    
    document.getElementById('sort-id').addEventListener('click', () => handleTableSort('id'));
    document.getElementById('sort-name').addEventListener('click', () => handleTableSort('name'));
    document.getElementById('sort-party').addEventListener('click', () => handleTableSort('party'));
    document.getElementById('sort-elections').addEventListener('click', () => handleTableSort('elections'));
    document.getElementById('sort-age').addEventListener('click', () => handleTableSort('age'));
    document.getElementById('sort-gender').addEventListener('click', () => handleTableSort('gender'));
    document.getElementById('sort-birthplace').addEventListener('click', () => handleTableSort('birthplace'));
    document.getElementById('sort-school').addEventListener('click', () => handleTableSort('school'));
    const sortIncomeEl = document.getElementById('sort-income');
    if (sortIncomeEl) sortIncomeEl.addEventListener('click', () => handleTableSort('income'));
    const sortExpEl = document.getElementById('sort-expenditure');
    if (sortExpEl) sortExpEl.addEventListener('click', () => handleTableSort('expenditure'));

    document.getElementById('birthplace-house-filter').addEventListener('change', renderBirthplaceChart);
    document.getElementById('birthplace-sort').addEventListener('change', renderBirthplaceChart);
    document.getElementById('birthplace-gender-mode').addEventListener('change', renderBirthplaceChart);
    document.getElementById('birthplace-display-mode').addEventListener('change', renderBirthplaceChart);
    document.getElementById('generation-house-filter').addEventListener('change', renderGenerationChart);
    document.getElementById('generation-gender-mode').addEventListener('change', renderGenerationChart);
    document.getElementById('generation-sort').addEventListener('change', renderGenerationChart);

    const donorScopeTypeEl = document.getElementById('donor-scope-type');
    if (donorScopeTypeEl) {
        donorScopeTypeEl.addEventListener('change', () => {
            populateDonorScopeValues();
            renderDonorAnalytics();
        });
    }
    const donorScopeValueEl = document.getElementById('donor-scope-value');
    if (donorScopeValueEl) donorScopeValueEl.addEventListener('change', renderDonorAnalytics);
    const donorTypeFilterEl = document.getElementById('donor-type-filter');
    if (donorTypeFilterEl) donorTypeFilterEl.addEventListener('change', renderDonorAnalytics);
    const donorPartyCompareSortEl = document.getElementById('donor-party-compare-sort');
    if (donorPartyCompareSortEl) donorPartyCompareSortEl.addEventListener('change', renderDonorPartyComparison);
    const donorPartyColorModeEl = document.getElementById('donor-party-color-mode');
    if (donorPartyColorModeEl) donorPartyColorModeEl.addEventListener('change', renderDonorAnalytics);
    const donorMetricModeEl = document.getElementById('donor-metric-mode');
    if (donorMetricModeEl) donorMetricModeEl.addEventListener('change', renderDonorAnalytics);

    const donorSearchEl = document.getElementById('donor-search-input');
    if (donorSearchEl) {
        donorSearchEl.addEventListener('input', () => {
            donorLookupVisibleLimit = 100;
            renderDonorLookup();
        });
    }
    const donorLookupTypeEl = document.getElementById('donor-lookup-type');
    if (donorLookupTypeEl) {
        donorLookupTypeEl.addEventListener('change', () => {
            donorLookupVisibleLimit = 100;
            renderDonorLookup();
        });
    }
    const donorLookupSortEl = document.getElementById('donor-lookup-sort');
    if (donorLookupSortEl) {
        donorLookupSortEl.addEventListener('change', () => {
            donorLookupVisibleLimit = 100;
            renderDonorLookup();
        });
    }
    const donorLoadMoreEl = document.getElementById('donor-load-more-btn');
    if (donorLoadMoreEl) {
        donorLoadMoreEl.addEventListener('click', () => {
            donorLookupVisibleLimit += 100;
            renderDonorLookup();
        });
    }
    const donorTbody = document.querySelector('#donor-lookup-table tbody');
    if (donorTbody && donorTbody.addEventListener) {
        donorTbody.addEventListener('click', (e) => {
            const donorBtn = e.target && e.target.closest ? e.target.closest('.donor-name-btn') : null;
            if (donorBtn) {
                const donorKey = donorBtn.getAttribute('data-donor-key');
                if (donorKey) openDonorModal(donorKey);
                return;
            }
            const btn = e.target && e.target.closest ? e.target.closest('.donor-member-link-btn') : null;
            if (btn) {
                const memberId = btn.getAttribute('data-member-id');
                if (memberId) openMemberModal(memberId);
            }
        });
    }

    const shareUrlBtn = document.getElementById('share-url-btn');
    if (shareUrlBtn && shareUrlBtn.addEventListener) {
        shareUrlBtn.addEventListener('click', () => {
            copyShareUrl();
        });
    }

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('popstate', () => {
            restoreStateFromUrl();
        });
    }
});

/**
 * 生年月（日）または生年文字列から基準日（当日時点）での満年齢を計算する
 * - 年月日 / 年月の場合: 基準日（当日時点）での満年齢
 * - 生年のみの場合: 当年時点での推計年齢（当年 - 生年）
 */
/**
 * HTML特殊文字のエスケープ
 */
function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function calculateAge(birthdateStr, refDate) {
    if (!birthdateStr || birthdateStr === "不明") return null;
    
    // 1. YYYY年M月D日 または YYYY年M月
    const mFull = birthdateStr.match(/(\d{4})年(\d{1,2})月(?:(\d{1,2})日)?/);
    if (mFull) {
        const birthYear = parseInt(mFull[1], 10);
        const birthMonth = parseInt(mFull[2], 10) - 1; // 0-indexed (0=Jan)
        const birthDay = mFull[3] ? parseInt(mFull[3], 10) : 1;
        
        const birthDate = new Date(birthYear, birthMonth, birthDay);
        let age = refDate.getFullYear() - birthDate.getFullYear();
        const monthDiff = refDate.getMonth() - birthDate.getMonth();
        
        if (monthDiff < 0 || (monthDiff === 0 && refDate.getDate() < birthDate.getDate())) {
            age--;
        }
        return age;
    }

    // 2. 生年のみ（YYYY年）の場合: 当年1月1日時点での年齢（当年 - 生年）
    const mYearOnly = birthdateStr.match(/(\d{4})年/);
    if (mYearOnly) {
        const birthYear = parseInt(mYearOnly[1], 10);
        return refDate.getFullYear() - birthYear;
    }
    
    return null;
}

/**
 * 年齢集計計算（平均、中央値、最高年齢、人数）
 */
function computeStats(members, filterFn) {
    const filtered = filterFn ? members.filter(filterFn) : members;
    const ages = filtered
        .map(m => m.age)
        .filter(a => a !== null && a !== undefined)
        .sort((a, b) => a - b);
        
    if (ages.length === 0) {
        return { mean: null, median: null, max: null, count: filtered.length };
    }
    
    const sum = ages.reduce((acc, v) => acc + v, 0);
    const mean = Math.round((sum / ages.length) * 10) / 10;
    
    let median;
    const mid = Math.floor(ages.length / 2);
    if (ages.length % 2 === 0) {
        median = Math.round(((ages[mid - 1] + ages[mid]) / 2) * 10) / 10;
    } else {
        median = ages[mid];
    }
    
    const femaleCount = filtered.filter(m => m.gender === '女性').length;
    const femaleRatio = filtered.length > 0 ? Math.round((femaleCount / filtered.length) * 1000) / 10 : 0;

    return {
        mean: mean,
        median: median,
        max: ages[ages.length - 1],
        count: filtered.length,
        femaleCount: femaleCount,
        femaleRatio: femaleRatio
    };
}

async function fetchData() {
    try {
        let data = null;
        
        // data.js により定義されたグローバル変数（window.DIET_DATA）を利用
        if (typeof window.DIET_DATA !== 'undefined' && window.DIET_DATA && window.DIET_DATA.members) {
            data = window.DIET_DATA;
        } else if (typeof window.membersData !== 'undefined' && window.membersData && window.membersData.members) {
            data = window.membersData;
        } else if (typeof membersData !== 'undefined' && membersData && membersData.members) {
            data = membersData;
        } else {
            throw new Error("議員データ（window.DIET_DATA）が見つかりません。data.js が正しく読み込まれているか確認してください。");
        }
        
        // 年齢の基準日: 当日時点
        const now = new Date();
        const refDate = new Date(now.getFullYear(), now.getMonth(), now.getDate());
        initSeijishikinYears(typeof window !== 'undefined' ? window.SEIJISHIKIN_DATA : null);
        seijishikinDonors = resolveDonorsForYear(currentFiscalYear) || [];

        // 各議員レコードに対して生年月（日）から動的に年齢を計算・付与
        const enrichedMembers = (data.members || []).map(m => ({
            ...m,
            age: calculateAge(m.birthdate, refDate),
            political_orgs: [],
            r6_income: null,
            r6_expenditure: null
        }));

        // 集計データを動的に算出
        const summary = {
            overall: computeStats(enrichedMembers),
            shugiin: computeStats(enrichedMembers, m => m.house === "衆議院"),
            sangiin: computeStats(enrichedMembers, m => m.house === "参議院")
        };
        
        // 会派別集計
        const partySet = new Set(enrichedMembers.map(m => m.party).filter(Boolean));
        const parties = {};
        partySet.forEach(partyName => {
            parties[partyName] = computeStats(enrichedMembers, m => m.party === partyName);
        });

        globalData = {
            members: enrichedMembers,
            summary: summary,
            parties: parties,
            last_updated: data.last_updated
        };
        applyFiscalYearToMembers(currentFiscalYear);

        // UI更新
        updateHeader(data.last_updated, refDate);
        updateSummary(globalData.summary);
        populatePartyFilter(globalData.parties);
        populateBirthplaceFilter(enrichedMembers);
        populateSchoolFilter(enrichedMembers);
        populateFiscalYearFilter();
        updateFiscalYearUI();
        renderPartyTable(globalData.parties);
        renderBirthplaceChart();
        renderGenerationChart();
        
        // 初回はIDの昇順でソート（HTMLヘッダーの ID ▲ と完全同期: Design.md §1.4-2）
        currentSort = { field: 'id', direction: 1 };
        updateSortHeaders();
        globalData.members.sort((a, b) => {
            const idA = parseInt(a.id, 10) || 0;
            const idB = parseInt(b.id, 10) || 0;
            return idA - idB;
        });
        
        renderMembersList();
        populateDonorScopeValues();
        renderDonorAnalytics();
        renderDonorLookup();
        restoreStateFromUrl();

    } catch (e) {
        console.error("データの読み込みに失敗しました", e);
        document.getElementById('last-updated-text').textContent = 'データの読み込みに失敗しました。';
    }
}

/**
 * 汎用横棒グラフ行の描画（単色 / 男女スタックバー両対応）
 * @param {HTMLElement} container - 描画先コンテナ
 * @param {Array} chartData - 各項目データ [{ name, count/total, male, female, barClass }]
 * @param {Object} options - { totalCount, maxCount, genderMode }
 */
function renderBarChartRows(container, chartData, options) {
    const { totalCount, maxCount, genderMode } = options;
    container.innerHTML = '';
    const fragment = document.createDocumentFragment();

    chartData.forEach(item => {
        const count = item.count !== undefined ? item.count : (item.total || 0);
        const male = item.male || 0;
        const female = item.female || 0;

        const row = document.createElement('div');
        row.className = 'bar-row';

        const percentage = totalCount > 0 ? ((count / totalCount) * 100).toFixed(1) : '0.0';
        const femaleRatio = count > 0 ? ((female / count) * 100).toFixed(1) : null;
        const femaleRatioDisplay = femaleRatio !== null ? `${femaleRatio}%` : '-';
        const femaleBadgeHtml = `<span class="bar-female-badge" title="${item.name}の女性比率: ${femaleRatioDisplay}">女性比率 ${femaleRatioDisplay}</span>`;

        let trackHtml = '';
        let valueHtml = '';

        if (genderMode === 'color') {
            const maleWidth = maxCount > 0 ? ((male / maxCount) * 100).toFixed(1) : '0';
            const femaleWidth = maxCount > 0 ? ((female / maxCount) * 100).toFixed(1) : '0';

            trackHtml = `
                <div class="bar-track stacked" title="${item.name}: 全体 ${count}名 (男性 ${male}名, 女性 ${female}名 / 女性比率 ${femaleRatioDisplay})">
                    ${male > 0 ? `<div class="bar-fill male" style="width: ${maleWidth}%;" title="男性: ${male}名"></div>` : ''}
                    ${female > 0 ? `<div class="bar-fill female" style="width: ${femaleWidth}%;" title="女性: ${female}名"></div>` : ''}
                </div>
            `;
            valueHtml = `
                <div class="bar-value">
                    <span class="bar-count">${count}名</span>
                    <span class="bar-percentage">(${percentage}%)</span>
                    <span class="bar-gender-detail">(男:${male} 女:${female})</span>
                    ${femaleBadgeHtml}
                </div>
            `;
        } else {
            const widthPercent = maxCount > 0 ? ((count / maxCount) * 100).toFixed(1) : '0';
            let barClass = 'bar-fill';
            if (item.barClass) {
                barClass += ` ${item.barClass}`;
            } else {
                if (item.name === '日本国外' || item.name === '外国') barClass += ' foreign';
                if (item.name === '不明') barClass += ' unknown';
            }

            trackHtml = `
                <div class="bar-track" title="${item.name}: ${count}名 (${percentage}%) / 女性比率: ${femaleRatioDisplay}">
                    <div class="${barClass}" style="width: ${widthPercent}%;"></div>
                </div>
            `;
            valueHtml = `
                <div class="bar-value">
                    <span class="bar-count">${count}名</span>
                    <span class="bar-percentage">(${percentage}%)</span>
                    ${femaleBadgeHtml}
                </div>
            `;
        }

        row.innerHTML = `
            <div class="bar-label">${item.name}</div>
            ${trackHtml}
            ${valueHtml}
        `;
        fragment.appendChild(row);
    });

    if (fragment !== container) { container.appendChild(fragment); }
}

const PREFECTURE_ORDER = [
    '北海道', '青森県', '岩手県', '宮城県', '秋田県', '山形県', '福島県',
    '茨城県', '栃木県', '群馬県', '埼玉県', '千葉県', '東京都', '神奈川県',
    '新潟県', '富山県', '石川県', '福井県', '山梨県', '長野県', '岐阜県',
    '静岡県', '愛知県', '三重県', '滋賀県', '京都府', '大阪府', '兵庫県',
    '奈良県', '和歌山県', '鳥取県', '島根県', '岡山県', '広島県', '山口県',
    '徳島県', '香川県', '愛媛県', '高知県', '福岡県', '佐賀県', '長崎県',
    '熊本県', '大分県', '宮崎県', '鹿児島県', '沖縄県', '日本国外'
];

function normalizeBirthplace(bp) {
    if (!bp) return '不明';
    if (bp === '外国') return '日本国外';
    return bp;
}

function renderBirthplaceChart() {
    const houseFilter = document.getElementById('birthplace-house-filter').value;
    const genderMode = document.getElementById('birthplace-gender-mode').value;
    const sortMode = document.getElementById('birthplace-sort').value;
    const displayMode = document.getElementById('birthplace-display-mode').value;
    const legendEl = document.getElementById('birthplace-legend');

    if (genderMode === 'color') {
        legendEl.style.display = 'flex';
    } else {
        legendEl.style.display = 'none';
    }

    const filteredMembers = globalData.members.filter(m => {
        return houseFilter === 'all' || m.house === houseFilter;
    });

    const totalCount = filteredMembers.length;
    const container = document.getElementById('birthplace-chart');
    const summaryEl = document.getElementById('birthplace-chart-summary');

    if (totalCount === 0) {
        container.innerHTML = '<div style="padding: 20px; text-align: center; color: var(--text-secondary);">該当するデータがありません。</div>';
        summaryEl.textContent = '';
        return;
    }

    // 各出身地の人数・男女内訳を集計
    const statsMap = {};
    PREFECTURE_ORDER.forEach(p => {
        statsMap[p] = { name: p, count: 0, male: 0, female: 0 };
    });
    
    filteredMembers.forEach(m => {
        const bp = normalizeBirthplace(m.birthplace);
        if (!statsMap[bp]) {
            statsMap[bp] = { name: bp, count: 0, male: 0, female: 0 };
        }
        statsMap[bp].count++;
        if (m.gender === '女性') {
            statsMap[bp].female++;
        } else {
            statsMap[bp].male++;
        }
    });

    let chartData = [];
    if (displayMode === 'all') {
        chartData = PREFECTURE_ORDER.map(name => statsMap[name] || { name, count: 0, male: 0, female: 0 });
    } else {
        // 出身者がいる地域のみ (nonzero / top20)
        chartData = Object.keys(statsMap)
            .filter(name => name !== '不明' && statsMap[name].count > 0)
            .map(name => statsMap[name]);
    }
    // 「不明」は0件前提で棒グラフ非表示
    chartData = chartData.filter(item => item.name !== '不明');

    // ソート適用
    if (sortMode === 'count_desc') {
        chartData.sort((a, b) => b.count - a.count || PREFECTURE_ORDER.indexOf(a.name) - PREFECTURE_ORDER.indexOf(b.name));
    } else if (sortMode === 'count_asc') {
        chartData.sort((a, b) => a.count - b.count || PREFECTURE_ORDER.indexOf(a.name) - PREFECTURE_ORDER.indexOf(b.name));
    } else if (sortMode === 'female_desc') {
        chartData.sort((a, b) => {
            const ratioA = a.count > 0 ? (a.female / a.count) : -1;
            const ratioB = b.count > 0 ? (b.female / b.count) : -1;
            return ratioB - ratioA || b.count - a.count || PREFECTURE_ORDER.indexOf(a.name) - PREFECTURE_ORDER.indexOf(b.name);
        });
    } else if (sortMode === 'female_asc') {
        chartData.sort((a, b) => {
            const ratioA = a.count > 0 ? (a.female / a.count) : 999;
            const ratioB = b.count > 0 ? (b.female / b.count) : 999;
            return ratioA - ratioB || a.count - b.count || PREFECTURE_ORDER.indexOf(a.name) - PREFECTURE_ORDER.indexOf(b.name);
        });
    } else if (sortMode === 'geo') {
        chartData.sort((a, b) => PREFECTURE_ORDER.indexOf(a.name) - PREFECTURE_ORDER.indexOf(b.name));
    }

    if (displayMode === 'top20') {
        chartData = chartData.slice(0, 20);
    }

    const maxCount = Math.max(...chartData.map(d => d.count), 1);
    renderBarChartRows(container, chartData, { totalCount, maxCount, genderMode });

    const houseLabel = houseFilter === 'all' ? '全体 (衆参両院)' : houseFilter;
    const distinctRegions = Object.keys(statsMap).filter(k => statsMap[k].count > 0 && k !== '不明' && k !== '日本国外' && k !== '外国').length;
    summaryEl.textContent = 
        `集計対象: ${houseLabel}（計${totalCount}名） / 出身都道府県数: ${distinctRegions}/47都道府県`;
    syncUrlWithState();
}

const GENERATION_KEYS = ['20代', '30代', '40代', '50代', '60代', '70代', '80代'];

/**
 * 年代別データ（棒グラフ）の描画
 */
function renderGenerationChart() {
    const houseFilter = document.getElementById('generation-house-filter').value;
    const genderMode = document.getElementById('generation-gender-mode').value;
    const sortMode = document.getElementById('generation-sort').value;
    const legendEl = document.getElementById('generation-legend');

    if (genderMode === 'color') {
        legendEl.style.display = 'flex';
    } else {
        legendEl.style.display = 'none';
    }

    const filteredMembers = globalData.members.filter(m => {
        return houseFilter === 'all' || m.house === houseFilter;
    });

    const totalCount = filteredMembers.length;
    const container = document.getElementById('generation-chart');
    const summaryEl = document.getElementById('generation-chart-summary');

    if (totalCount === 0) {
        container.innerHTML = '<div style="padding: 20px; text-align: center; color: var(--text-secondary);">該当するデータがありません。</div>';
        summaryEl.textContent = '';
        return;
    }

    // 集計初期化
    const genMap = {};
    GENERATION_KEYS.forEach(g => {
        genMap[g] = { name: g, total: 0, male: 0, female: 0 };
    });
    let others = { name: 'その他・不明', total: 0, male: 0, female: 0 };

    filteredMembers.forEach(m => {
        let key = null;
        if (m.age !== null && m.age !== undefined) {
            if (m.age >= 20 && m.age < 30) key = '20代';
            else if (m.age >= 30 && m.age < 40) key = '30代';
            else if (m.age >= 40 && m.age < 50) key = '40代';
            else if (m.age >= 50 && m.age < 60) key = '50代';
            else if (m.age >= 60 && m.age < 70) key = '60代';
            else if (m.age >= 70 && m.age < 80) key = '70代';
            else if (m.age >= 80 && m.age < 90) key = '80代';
            else if (m.age >= 90) key = '90代以上';
        }

        const target = key ? (genMap[key] || (genMap[key] = { name: key, total: 0, male: 0, female: 0 })) : others;
        target.total++;
        if (m.gender === '女性') {
            target.female++;
        } else {
            target.male++;
        }
    });

    let chartData = GENERATION_KEYS.map(g => genMap[g]);
    if (others.total > 0) {
        chartData.push(others);
    }

    // ソート処理
    if (sortMode === 'age_desc') {
        chartData.reverse();
    } else if (sortMode === 'count_desc') {
        chartData.sort((a, b) => b.total - a.total);
    } else if (sortMode === 'count_asc') {
        chartData.sort((a, b) => a.total - b.total);
    } else if (sortMode === 'female_desc') {
        chartData.sort((a, b) => {
            const ratioA = a.total > 0 ? (a.female / a.total) : -1;
            const ratioB = b.total > 0 ? (b.female / b.total) : -1;
            return ratioB - ratioA || b.total - a.total;
        });
    } else if (sortMode === 'female_asc') {
        chartData.sort((a, b) => {
            const ratioA = a.total > 0 ? (a.female / a.total) : 999;
            const ratioB = b.total > 0 ? (b.female / b.total) : 999;
            return ratioA - ratioB || a.total - b.total;
        });
    } // 'age_asc' の場合は GENERATION_KEYS 順のまま

    const maxCount = Math.max(...chartData.map(d => d.total), 1);
    renderBarChartRows(container, chartData, { totalCount, maxCount, genderMode });

    // サマリー生成
    const houseLabel = houseFilter === 'all' ? '全体 (衆参両院)' : houseFilter;
    const sortedByCount = [...chartData].sort((a, b) => b.total - a.total);
    const topGen = sortedByCount[0];
    const topGenText = topGen && topGen.total > 0 ? `最多年代: ${topGen.name}（${topGen.total}名, ${((topGen.total / totalCount) * 100).toFixed(1)}%）` : '';

    const validGens = chartData.filter(d => d.total > 0);
    const topFemaleGen = [...validGens].sort((a, b) => (b.female / b.total) - (a.female / a.total))[0];
    const topFemaleText = topFemaleGen && topFemaleGen.female > 0 
        ? ` / 女性比率最高: ${topFemaleGen.name}（${((topFemaleGen.female / topFemaleGen.total) * 100).toFixed(1)}%, ${topFemaleGen.female}名）` 
        : '';

    summaryEl.textContent = `集計対象: ${houseLabel}（計${totalCount}名） / ${topGenText}${topFemaleText}`;
    syncUrlWithState();
}

function updateHeader(lastUpdatedStr, refDate) {
    const formattedRef = `${refDate.getFullYear()}年${refDate.getMonth() + 1}月${refDate.getDate()}日時点`;
    let updateText = `年齢基準日: ${formattedRef}`;
    
    if (lastUpdatedStr) {
        const date = new Date(lastUpdatedStr);
        const formattedDate = `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
        updateText += ` / データ取得日: ${formattedDate}`;
    }
    document.getElementById('last-updated-text').textContent = updateText;
}

function formatAge(age) {
    return age !== null && age !== undefined ? `${age}歳` : '-';
}

function updateSummary(summary) {
    if (summary.shugiin) {
        document.getElementById('shugiin-mean').textContent = formatAge(summary.shugiin.mean);
        document.getElementById('shugiin-median').textContent = formatAge(summary.shugiin.median);
        document.getElementById('shugiin-max').textContent = formatAge(summary.shugiin.max);
        const shugFem = document.getElementById('shugiin-female');
        if (shugFem) shugFem.textContent = `${summary.shugiin.femaleCount}名 (${summary.shugiin.femaleRatio}%)`;
    }

    if (summary.sangiin) {
        document.getElementById('sangiin-mean').textContent = formatAge(summary.sangiin.mean);
        document.getElementById('sangiin-median').textContent = formatAge(summary.sangiin.median);
        document.getElementById('sangiin-max').textContent = formatAge(summary.sangiin.max);
        const sangFem = document.getElementById('sangiin-female');
        if (sangFem) sangFem.textContent = `${summary.sangiin.femaleCount}名 (${summary.sangiin.femaleRatio}%)`;
    }
}

function populatePartyFilter(parties) {
    const select = document.getElementById('filter-party');
    if (!select) return;
    const partyNames = Object.keys(parties).sort();
    
    // 既存のオプション（すべて以外）をクリア
    select.innerHTML = '<option value="all">すべて</option>';
    
    partyNames.forEach(party => {
        const count = (parties[party] && parties[party].count) || 0;
        // 0件要素は露出させない (Design.md BAN-02)
        if (count > 0) {
            const option = document.createElement('option');
            option.value = party;
            option.textContent = `${party} (${count}名)`;
            select.appendChild(option);
        }
    });
}

function populateBirthplaceFilter(members) {
    const select = document.getElementById('filter-birthplace');
    if (!select) return;

    const bpCounts = {};
    members.forEach(m => {
        const bp = normalizeBirthplace(m.birthplace);
        if (bp !== '不明') {
            bpCounts[bp] = (bpCounts[bp] || 0) + 1;
        }
    });

    select.innerHTML = '<option value="all">すべて (全都道府県)</option>';
    
    // PREFECTURE_ORDER に基づき地域順（北海道〜沖縄・日本国外）で追加
    const added = new Set();
    PREFECTURE_ORDER.forEach(bp => {
        const count = bpCounts[bp] || 0;
        if (count > 0) {
            const option = document.createElement('option');
            option.value = bp;
            option.textContent = `${bp} (${count}名)`;
            select.appendChild(option);
            added.add(bp);
        }
    });

    // 既存定義外の地域があれば末尾に追加
    Object.keys(bpCounts).forEach(bp => {
        if (!added.has(bp) && bpCounts[bp] > 0) {
            const option = document.createElement('option');
            option.value = bp;
            option.textContent = `${bp} (${bpCounts[bp]}名)`;
            select.appendChild(option);
        }
    });
}

function populateSchoolFilter(members) {
    const select = document.getElementById('filter-school');
    if (!select) return;
    
    const schoolCounts = {};
    members.forEach(m => {
        const s = m.school || '不明';
        schoolCounts[s] = (schoolCounts[s] || 0) + 1;
    });
    
    const schools = Object.keys(schoolCounts).sort((a, b) => {
        if (a === '不明') return 1;
        if (b === '不明') return -1;
        return schoolCounts[b] - schoolCounts[a] || a.localeCompare(b, 'ja');
    });

    select.innerHTML = '<option value="all">すべて (全校)</option>';
    schools.forEach(school => {
        const count = schoolCounts[school] || 0;
        // 0件要素は露出させない (Design.md BAN-02)
        if (count > 0) {
            const option = document.createElement('option');
            option.value = school;
            option.textContent = `${school} (${count}名)`;
            select.appendChild(option);
        }
    });
}

function renderPartyTable(parties) {
    const tbody = document.querySelector('#party-table tbody');
    tbody.innerHTML = '';
    const fragment = document.createDocumentFragment();
    
    const partyArray = Object.keys(parties).map(key => ({
        name: key,
        ...parties[key]
    })).sort((a, b) => b.count - a.count);

    partyArray.forEach(party => {
        const tr = document.createElement('tr');
        tr.innerHTML = `
            <td>${party.name}</td>
            <td>${party.count}名</td>
            <td>${formatAge(party.mean)}</td>
            <td>${formatAge(party.median)}</td>
            <td>${formatAge(party.max)}</td>
        `;
        fragment.appendChild(tr);
    });
    if (fragment !== tbody) { tbody.appendChild(fragment); }
}

function formatYen(val) {
    if (val === null || val === undefined || typeof val !== 'number' || !isFinite(val)) {
        return '-';
    }
    return `${Math.round(val).toLocaleString('ja-JP')}円`;
}

function handleTableSort(field) {
    if (currentSort.field === field) {
        currentSort.direction *= -1;
    } else {
        currentSort.field = field;
        currentSort.direction = (field === 'age' || field === 'elections' || field === 'income' || field === 'expenditure') ? -1 : 1;
    }
    updateSortHeaders();
    renderMembersList();
}

function updateSortHeaders() {
    const idTh = document.getElementById('sort-id');
    const nameTh = document.getElementById('sort-name');
    const partyTh = document.getElementById('sort-party');
    const elecTh = document.getElementById('sort-elections');
    const ageTh = document.getElementById('sort-age');
    const genderTh = document.getElementById('sort-gender');
    const bpTh = document.getElementById('sort-birthplace');
    const schTh = document.getElementById('sort-school');
    const incTh = document.getElementById('sort-income');
    const expTh = document.getElementById('sort-expenditure');
    const fyShort = fiscalYearShortLabel(currentFiscalYear, getActiveFiscalYearData(currentFiscalYear));

    if (idTh) idTh.textContent = `ID ${currentSort.field === 'id' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (nameTh) nameTh.textContent = `氏名 ${currentSort.field === 'name' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (partyTh) partyTh.textContent = `会派 ${currentSort.field === 'party' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (elecTh) elecTh.textContent = `当選回数 ${currentSort.field === 'elections' ? (currentSort.direction === -1 ? '▼' : '▲') : ''}`;
    if (ageTh) ageTh.textContent = `年齢 ${currentSort.field === 'age' ? (currentSort.direction === -1 ? '▼' : '▲') : ''}`;
    if (genderTh) genderTh.textContent = `性別 ${currentSort.field === 'gender' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (bpTh) bpTh.textContent = `出身地 ${currentSort.field === 'birthplace' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (schTh) schTh.textContent = `出身校 ${currentSort.field === 'school' ? (currentSort.direction === 1 ? '▲' : '▼') : ''}`;
    if (incTh) incTh.textContent = `${fyShort}収入額 ${currentSort.field === 'income' ? (currentSort.direction === -1 ? '▼' : '▲') : ''}`;
    if (expTh) expTh.textContent = `${fyShort}支出額 ${currentSort.field === 'expenditure' ? (currentSort.direction === -1 ? '▼' : '▲') : ''}`;
}

/**
 * 議員属性の表示用HTML（XSSエスケープ済・Wikipedia補完色分け済）を共通生成
 */
function formatMemberAttributes(m) {
    const elecDisplay = (m.elections !== undefined && m.elections !== null) ? `${escapeHtml(m.elections)}回` : '-';

    const secFields = m.secondary_fields || (m.secondary_source === 'wikipedia' ? ['birthplace'] : []);
    const isWikiBdateFull = secFields.includes('birthdate');
    const isWikiBdateDay = secFields.includes('birthdate_day');
    const isWikiBdateMonthDay = secFields.includes('birthdate_month_day');
    const isWikiBplace = secFields.includes('birthplace');
    const isWikiSchool = secFields.includes('school');
    const isWikiGender = secFields.includes('gender');

    let bdateDisplay = escapeHtml(m.birthdate || '-');
    if (m.birthdate) {
        const rawBdate = String(m.birthdate);
        if (isWikiBdateDay) {
            // 日のみ補完: YYYY年M月 は通常色、D日 のみオレンジ色
            const match = rawBdate.match(/^(\d+年\d+月)(\d+日)$/);
            if (match) {
                bdateDisplay = `${escapeHtml(match[1])}<span class="source-wiki" title="日をWikipediaより補完">${escapeHtml(match[2])}</span>`;
            }
        } else if (isWikiBdateMonthDay) {
            // 月日を補完: YYYY年 は通常色、M月D日 のみオレンジ色
            const match = rawBdate.match(/^(\d+年)(\d+月\d+日)$/);
            if (match) {
                bdateDisplay = `${escapeHtml(match[1])}<span class="source-wiki" title="月日をWikipediaより補完">${escapeHtml(match[2])}</span>`;
            }
        } else if (isWikiBdateFull) {
            // 公式に生年月日未記載で全量補完: 生年は通常色、月日のみオレンジ色
            const match = rawBdate.match(/^(\d+年)(.*)$/);
            if (match) {
                bdateDisplay = `${escapeHtml(match[1])}<span class="source-wiki" title="月日をWikipediaより補完">${escapeHtml(match[2])}</span>`;
            } else {
                bdateDisplay = `<span class="source-wiki" title="Wikipediaより補完">${escapeHtml(rawBdate)}</span>`;
            }
        }
    }

    // 年齢（生年に基づくため通常色を維持）
    const ageDisplay = escapeHtml(formatAge(m.age));

    const safeBplace = escapeHtml(m.birthplace ? normalizeBirthplace(m.birthplace) : '-');
    const bplaceDisplay = isWikiBplace
        ? `<span class="source-wiki" title="Wikipedia（二次情報源）より取得">${safeBplace}</span>`
        : safeBplace;

    const safeSchool = escapeHtml(m.school || '-');
    const schoolDisplay = isWikiSchool
        ? `<span class="source-wiki" title="Wikipedia（二次情報源）より取得">${safeSchool}</span>`
        : safeSchool;

    const safeFaculty = escapeHtml(m.faculty || '-');
    const facultyDisplay = (isWikiSchool && m.faculty && m.faculty !== '-' && m.faculty !== 'N/A')
        ? `<span class="source-wiki" title="Wikipedia（二次情報源）より取得">${safeFaculty}</span>`
        : safeFaculty;

    const safeGender = escapeHtml(m.gender || '-');
    const genderDisplay = isWikiGender
        ? `<span class="source-wiki" title="Wikipedia（二次情報源）より取得">${safeGender}</span>`
        : safeGender;

    return {
        elecDisplay,
        bdateDisplay,
        ageDisplay,
        genderDisplay,
        bplaceDisplay,
        schoolDisplay,
        facultyDisplay
    };
}

function initMemberModal() {
    if (typeof document === 'undefined') return;
    const modal = document.getElementById('member-detail-modal');
    const closeBtn = document.getElementById('modal-close-btn');
    const tbody = document.querySelector('#members-table tbody');
    const bodyEl = document.getElementById('modal-member-body');

    if (tbody) {
        tbody.addEventListener('click', (e) => {
            const btn = e.target && e.target.closest ? e.target.closest('.member-name-btn') : null;
            if (btn) {
                const memberId = btn.getAttribute('data-member-id');
                openMemberModal(memberId);
            }
        });
    }

    if (bodyEl) {
        bodyEl.addEventListener('click', (e) => {
            const yearBtn = e.target && e.target.closest ? e.target.closest('.modal-year-btn') : null;
            if (yearBtn) {
                const targetId = yearBtn.getAttribute('data-modal-member-id');
                const targetYear = yearBtn.getAttribute('data-modal-year');
                if (targetId && targetYear) {
                    openMemberModal(targetId, targetYear);
                }
            }
        });
    }

    if (closeBtn) {
        closeBtn.addEventListener('click', closeMemberModal);
    }

    if (modal) {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) {
                closeMemberModal();
            }
        });
    }

    const donorModal = document.getElementById('donor-detail-modal');
    const donorCloseBtn = document.getElementById('donor-modal-close-btn');
    const donorBodyEl = document.getElementById('modal-donor-body');
    if (donorCloseBtn) {
        donorCloseBtn.addEventListener('click', closeDonorModal);
    }
    if (donorModal) {
        donorModal.addEventListener('click', (e) => {
            if (e.target === donorModal) {
                closeDonorModal();
            }
        });
    }
    const memberFooterEl = document.getElementById('modal-member-footer');
    if (memberFooterEl && memberFooterEl.addEventListener) {
        memberFooterEl.addEventListener('click', (e) => {
            const shareBtn = e.target && e.target.closest ? e.target.closest('.modal-share-btn') : null;
            if (shareBtn) copyShareUrl();
        });
    }
    const donorFooterEl = document.getElementById('modal-donor-footer');
    if (donorFooterEl && donorFooterEl.addEventListener) {
        donorFooterEl.addEventListener('click', (e) => {
            const shareBtn = e.target && e.target.closest ? e.target.closest('.modal-share-btn') : null;
            if (shareBtn) copyShareUrl();
        });
    }
    if (donorBodyEl && donorBodyEl.addEventListener) {
        donorBodyEl.addEventListener('click', (e) => {
            const memBtn = e.target && e.target.closest ? e.target.closest('.donor-member-link-btn') : null;
            if (memBtn) {
                const memberId = memBtn.getAttribute('data-member-id');
                const yr = memBtn.getAttribute('data-modal-year') || null;
                if (memberId) {
                    closeDonorModal();
                    openMemberModal(memberId, yr);
                }
            }
        });
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            const activeDonorModal = document.getElementById('donor-detail-modal');
            if (activeDonorModal && !activeDonorModal.hidden && activeDonorModal.getAttribute('hidden') === null) {
                closeDonorModal();
                return;
            }
            const activeModal = document.getElementById('member-detail-modal');
            if (activeModal && !activeModal.hidden && activeModal.getAttribute('hidden') === null) {
                closeMemberModal();
            }
        }
    });
}

function buildModalFinanceSection(member, requestedYear = null) {
    const activeYear = (requestedYear && seijishikinYears[requestedYear]) ? requestedYear : currentFiscalYear;
    const yearObj = getActiveFiscalYearData(activeYear);
    const shortLabel = fiscalYearShortLabel(activeYear, yearObj);
    const safeShortLabel = escapeHtml(shortLabel);
    const yearDisplay = activeYear.endsWith('分') ? activeYear : `${activeYear}分`;
    const safeYearDisplay = escapeHtml(yearDisplay);

    let fundInfo = null;
    if (yearObj && yearObj.by_member_id) {
        fundInfo = yearObj.by_member_id[String(member.id)] || null;
    } else if (activeYear === currentFiscalYear) {
        fundInfo = {
            orgs: member.political_orgs,
            total_income: member.r6_income,
            total_expenditure: member.r6_expenditure
        };
    }

    const orgs = fundInfo && Array.isArray(fundInfo.orgs) ? fundInfo.orgs : [];
    const totalIncome = fundInfo && typeof fundInfo.total_income === 'number' ? fundInfo.total_income : null;
    const totalExpenditure = fundInfo && typeof fundInfo.total_expenditure === 'number' ? fundInfo.total_expenditure : null;
    const orgCountText = escapeHtml(String(orgs.length));

    const tabsHtml = availableFiscalYears.length >= 2
        ? `<div class="modal-finance-year-tabs">${availableFiscalYears.map(yr => {
            const isActive = yr === activeYear;
            const lbl = yr.endsWith('分') ? yr : `${yr}分`;
            return `<button type="button" class="modal-year-btn${isActive ? ' is-active' : ''}" data-modal-member-id="${escapeHtml(String(member.id))}" data-modal-year="${escapeHtml(yr)}">${escapeHtml(lbl)}</button>`;
        }).join('')}</div>`
        : '';

    if (orgs.length === 0) {
        return `
            <section class="modal-finance-section">
                <div class="modal-finance-header">
                    <span class="modal-finance-title">関係政治団体（${safeYearDisplay} 収支状況）</span>
                    <span class="modal-finance-sub">出典: 総務省・都道府県選管公表資料</span>
                </div>
                ${tabsHtml}
                <p class="modal-finance-empty">総務省・都道府県選挙管理委員会公表の政治資金収支報告書（${safeYearDisplay}・政党本部を除く）に該当記録はありません。</p>
            </section>
        `;
    }

    const rowsHtml = orgs.map(org => {
        const rawUrl = org.source_url && /^https?:\/\//i.test(org.source_url) ? org.source_url : '';
        const pdfLink = rawUrl
            ? `<a href="${escapeHtml(rawUrl)}" target="_blank" rel="noopener noreferrer" class="modal-finance-link" title="収支報告書PDFを開く">PDF 🔗</a>`
            : '-';
        return `
            <tr>
                <td>${escapeHtml(org.org_name || '-')}</td>
                <td class="num-cell">${escapeHtml(formatYen(org.income))}</td>
                <td class="num-cell">${escapeHtml(formatYen(org.expenditure))}</td>
                <td>${pdfLink}</td>
            </tr>
        `;
    }).join('');

    const totalRowHtml = orgs.length >= 2 ? `
        <tr class="modal-finance-total">
            <td>合計 (${orgCountText}団体)</td>
            <td class="num-cell">${escapeHtml(formatYen(totalIncome))}</td>
            <td class="num-cell">${escapeHtml(formatYen(totalExpenditure))}</td>
            <td></td>
        </tr>
    ` : '';

    return `
        <section class="modal-finance-section">
            <div class="modal-finance-header">
                <span class="modal-finance-title">関係政治団体（${safeYearDisplay} 収支状況）</span>
                <span class="modal-finance-sub">出典: 総務省・都道府県選管公表 政治資金収支報告書 (${orgCountText}団体)</span>
            </div>
            ${tabsHtml}
            <table class="modal-finance-table">
                <thead>
                    <tr>
                        <th>政治団体名</th>
                        <th style="text-align: right;">${safeShortLabel}収入額</th>
                        <th style="text-align: right;">${safeShortLabel}支出額</th>
                        <th>資料</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml}
                    ${totalRowHtml}
                </tbody>
            </table>
        </section>
    `;
}

function openMemberModal(memberId, modalYear = null) {
    if (typeof document === 'undefined') return;
    const modal = document.getElementById('member-detail-modal');
    if (!modal) return;

    const m = (globalData.members || []).find(item => String(item.id) === String(memberId));
    if (!m) return;

    activeMemberModalId = String(m.id);
    activeDonorModalKey = null;

    const nameEl = document.getElementById('modal-member-name');
    const furiEl = document.getElementById('modal-member-furigana');
    const bodyEl = document.getElementById('modal-member-body');
    const footerEl = document.getElementById('modal-member-footer');

    if (nameEl) nameEl.textContent = m.name || '-';
    if (furiEl) furiEl.textContent = m.furigana || '';

    const attrs = formatMemberAttributes(m);

    if (bodyEl) {
        bodyEl.innerHTML = `
            <dl class="modal-detail-grid">
                <div class="modal-detail-item">
                    <dt>ID</dt>
                    <dd>${escapeHtml(m.id || '-')}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>議院</dt>
                    <dd>${escapeHtml(m.house || '-')}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>会派</dt>
                    <dd>${escapeHtml(m.party || '-')}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>当選回数</dt>
                    <dd>${attrs.elecDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>生年月日</dt>
                    <dd>${attrs.bdateDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>年齢</dt>
                    <dd>${attrs.ageDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>性別</dt>
                    <dd>${attrs.genderDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>出身地</dt>
                    <dd>${attrs.bplaceDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>出身校</dt>
                    <dd>${attrs.schoolDisplay}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>学部名</dt>
                    <dd>${attrs.facultyDisplay}</dd>
                </div>
            </dl>
            ${buildModalFinanceSection(m, modalYear)}
            ${buildModalDonorSection(m, modalYear)}
        `;
    }

    if (footerEl) {
        const safeUrl = m.profile_url ? escapeHtml(m.profile_url) : '';
        const extHtml = safeUrl
            ? `<a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="modal-external-link">公式プロフィールページを開く 🔗</a>`
            : '';
        footerEl.innerHTML = `
            <span class="modal-source-note"><span class="source-wiki">オレンジ色</span>は Wikipedia / Wikidata 補完情報です</span>
            <div class="modal-footer-actions">
                <button type="button" class="modal-share-btn" data-share-action="copy">🔗 URLをコピー</button>
                ${extHtml}
            </div>
        `;
    }

    if (modal.removeAttribute) modal.removeAttribute('hidden');
    modal.hidden = false;
    if (modal.classList && modal.classList.add) modal.classList.add('is-open');
    syncUrlWithState();
}

function closeMemberModal() {
    if (typeof document === 'undefined') return;
    const wasOpen = activeMemberModalId !== null;
    activeMemberModalId = null;
    const modal = document.getElementById('member-detail-modal');
    if (!modal) return;
    if (modal.setAttribute) modal.setAttribute('hidden', '');
    modal.hidden = true;
    if (modal.classList && modal.classList.remove) modal.classList.remove('is-open');
    if (wasOpen) syncUrlWithState();
}

function renderMembersList() {
    const houseFilter = document.getElementById('filter-house').value;
    const genderFilter = document.getElementById('filter-gender') ? document.getElementById('filter-gender').value : 'all';
    const partyFilter = document.getElementById('filter-party').value;
    const birthplaceFilter = document.getElementById('filter-birthplace') ? document.getElementById('filter-birthplace').value : 'all';
    const schoolFilter = document.getElementById('filter-school') ? document.getElementById('filter-school').value : 'all';
    
    let filtered = globalData.members.filter(m => {
        const matchHouse = houseFilter === 'all' || m.house === houseFilter;
        const matchGender = genderFilter === 'all' || m.gender === genderFilter;
        const matchParty = partyFilter === 'all' || m.party === partyFilter;
        const matchBirthplace = birthplaceFilter === 'all' || normalizeBirthplace(m.birthplace) === birthplaceFilter;
        const matchSchool = schoolFilter === 'all' || (m.school || '不明') === schoolFilter;
        return matchHouse && matchGender && matchParty && matchBirthplace && matchSchool;
    });

    filtered.sort((a, b) => {
        if (currentSort.field === 'age') {
            if (a.age === null && b.age === null) return 0;
            if (a.age === null) return 1;
            if (b.age === null) return -1;
            return (a.age - b.age) * currentSort.direction;
        } else if (currentSort.field === 'elections') {
            const elA = a.elections || 0;
            const elB = b.elections || 0;
            if (elA !== elB) {
                return (elA - elB) * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'birthplace') {
            const orderA = PREFECTURE_ORDER.indexOf(normalizeBirthplace(a.birthplace));
            const orderB = PREFECTURE_ORDER.indexOf(normalizeBirthplace(b.birthplace));
            const idxA = orderA !== -1 ? orderA : 999;
            const idxB = orderB !== -1 ? orderB : 999;
            if (idxA !== idxB) {
                return (idxA - idxB) * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'gender') {
            const gA = a.gender || '';
            const gB = b.gender || '';
            if (gA !== gB) {
                return gA.localeCompare(gB, 'ja') * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'school') {
            const sA = a.school || '不明';
            const sB = b.school || '不明';
            if (sA !== sB) {
                return sA.localeCompare(sB, 'ja') * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'name') {
            const nA = a.name || '';
            const nB = b.name || '';
            if (nA !== nB) {
                return nA.localeCompare(nB, 'ja') * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'party') {
            const pA = a.party || '';
            const pB = b.party || '';
            if (pA !== pB) {
                return pA.localeCompare(pB, 'ja') * currentSort.direction;
            }
            return (a.id || '').localeCompare(b.id || '') * currentSort.direction;
        } else if (currentSort.field === 'income' || currentSort.field === 'expenditure') {
            const key = currentSort.field === 'income' ? 'r6_income' : 'r6_expenditure';
            const vA = a[key];
            const vB = b[key];
            if (vA === null && vB === null) {
                return (parseInt(a.id, 10) || 0) - (parseInt(b.id, 10) || 0);
            }
            if (vA === null) return 1;
            if (vB === null) return -1;
            if (vA !== vB) {
                return (vA - vB) * currentSort.direction;
            }
            return (parseInt(a.id, 10) || 0) - (parseInt(b.id, 10) || 0);
        } else {
            const idA = parseInt(a.id, 10) || 0;
            const idB = parseInt(b.id, 10) || 0;
            return (idA - idB) * currentSort.direction;
        }
    });

    const tbody = document.querySelector('#members-table tbody');
    tbody.innerHTML = '';
    const fragment = document.createDocumentFragment();

    filtered.forEach(m => {
        const tr = document.createElement('tr');
        const safeIdAttr = escapeHtml(m.id || '');
        const safeName = escapeHtml(m.name || '-');
        const safeUrl = m.profile_url ? escapeHtml(m.profile_url) : '';
        const nameButton = `<button type="button" class="member-name-btn" data-member-id="${safeIdAttr}" title="議員詳細を表示">${safeName}</button>`;
        const externalLink = safeUrl
            ? `<a href="${safeUrl}" target="_blank" rel="noopener noreferrer" class="profile-link-icon" title="公式プロフィールページを開く" aria-label="${safeName}の公式プロフィールを新しいタブで開く">🔗</a>`
            : '';
        const nameCell = `<span class="member-name-cell">${nameButton}${externalLink}</span>`;

        const attrs = formatMemberAttributes(m);
        const orgs = Array.isArray(m.political_orgs) ? m.political_orgs : [];
        const orgsHtml = orgs.length > 0
            ? `<div class="org-name-list">${orgs.map(o => `<div class="org-name-item">${escapeHtml(o.org_name || '-')}</div>`).join('')}</div>`
            : '-';

        tr.innerHTML = `
            <td>${escapeHtml(m.id || '-')}</td>
            <td>${nameCell}</td>
            <td>${escapeHtml(m.house || '-')}</td>
            <td>${escapeHtml(m.party || '-')}</td>
            <td>${attrs.elecDisplay}</td>
            <td>${attrs.bdateDisplay}</td>
            <td>${attrs.ageDisplay}</td>
            <td>${attrs.genderDisplay}</td>
            <td>${attrs.bplaceDisplay}</td>
            <td>${attrs.schoolDisplay}</td>
            <td>${orgsHtml}</td>
            <td class="num-cell">${escapeHtml(formatYen(m.r6_income))}</td>
            <td class="num-cell">${escapeHtml(formatYen(m.r6_expenditure))}</td>
        `;
        fragment.appendChild(tr);
    });

    if (fragment !== tbody) { tbody.appendChild(fragment); }
    const pagInfo = document.getElementById('pagination-info');
    if (pagInfo) {
        pagInfo.textContent = `表示: ${filtered.length} 名 / 全 ${globalData.members.length} 名`;
    }
    syncUrlWithState();
}

/**
 * 議員ID -> 議員オブジェクト参照マップを生成
 */
function buildMemberLookupMap(membersList = null) {
    const map = {};
    const list = Array.isArray(membersList) ? membersList : (globalData.members || []);
    list.forEach(m => {
        if (m && m.id !== undefined && m.id !== null) {
            map[String(m.id)] = m;
        }
    });
    return map;
}

// カラーパレットは party_colors.js (window.PARTY_COLOR_MAP) で一元定義
const PARTY_COLOR_FALLBACK = ['#6366f1', '#14b8a6', '#f97316', '#84cc16', '#a855f7'];

function getPartyColorMap() {
    return (typeof window !== 'undefined' && window.PARTY_COLOR_MAP) ? window.PARTY_COLOR_MAP : {};
}

function getPartyColor(party) {
    const key = String(party || '').trim();
    const colorMap = getPartyColorMap();
    if (colorMap[key]) return colorMap[key];
    let hash = 0;
    for (let i = 0; i < key.length; i += 1) {
        hash = ((hash * 31) + key.charCodeAt(i)) >>> 0;
    }
    return PARTY_COLOR_FALLBACK[hash % PARTY_COLOR_FALLBACK.length];
}

/**
 * 政治家全体 / 政党ごと / 政治家ごと × 寄附者区分別の集計（人数ベース・金額ベース・政党別内訳）
 */
function computeDonorAnalytics(donors, scopeType = 'all', scopeValue = 'all', donorType = 'all', membersList = null) {
    const memberMap = buildMemberLookupMap(membersList);
    const list = Array.isArray(donors) ? donors : [];

    let uniqueCount = 0;
    let totalAmount = 0;
    const memberIdSet = new Set();
    const occMap = {};
    const prefMap = {};
    const overallPartyCounts = {};
    const overallPartyAmounts = {};

    list.forEach(d => {
        if (!d) return;
        const dType = d.t || '個人';
        if (donorType && donorType !== 'all' && dType !== donorType) {
            return;
        }
        const gifts = Array.isArray(d.gifts) ? d.gifts : [];
        let matchedAmt = 0;
        const donorPartyAmt = {};
        gifts.forEach(g => {
            if (!g) return;
            const mid = String(g.mid || '');
            const mem = memberMap[mid];
            const partyName = (mem && mem.party) ? mem.party : (g.party || '');
            if (scopeType === 'party' && partyName !== scopeValue) return;
            if (scopeType === 'member' && mid !== String(scopeValue)) return;
            const amt = Number(g.amt) || 0;
            if (amt > 0) {
                matchedAmt += amt;
                if (mid) memberIdSet.add(mid);
                const pKey = partyName || '不明';
                donorPartyAmt[pKey] = (donorPartyAmt[pKey] || 0) + amt;
            }
        });

        if (matchedAmt <= 0) return;

        const primaryPartyEntry = Object.entries(donorPartyAmt).sort(
            (a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0], 'ja')
        )[0];
        const primaryParty = primaryPartyEntry ? primaryPartyEntry[0] : '不明';

        uniqueCount += 1;
        totalAmount += matchedAmt;
        overallPartyCounts[primaryParty] = (overallPartyCounts[primaryParty] || 0) + 1;
        Object.entries(donorPartyAmt).forEach(([pKey, pAmt]) => {
            overallPartyAmounts[pKey] = (overallPartyAmounts[pKey] || 0) + pAmt;
        });

        const occKey = d.o || (dType === '個人' ? 'その他・不明' : dType);
        if (!occMap[occKey]) occMap[occKey] = { name: occKey, count: 0, amount: 0, byParty: {}, amountByParty: {} };
        occMap[occKey].count += 1;
        occMap[occKey].amount += matchedAmt;
        occMap[occKey].byParty[primaryParty] = (occMap[occKey].byParty[primaryParty] || 0) + 1;
        Object.entries(donorPartyAmt).forEach(([pKey, pAmt]) => {
            occMap[occKey].amountByParty[pKey] = (occMap[occKey].amountByParty[pKey] || 0) + pAmt;
        });

        const prefKey = d.p || '不明';
        if (!prefMap[prefKey]) prefMap[prefKey] = { name: prefKey, count: 0, amount: 0, byParty: {}, amountByParty: {} };
        prefMap[prefKey].count += 1;
        prefMap[prefKey].amount += matchedAmt;
        prefMap[prefKey].byParty[primaryParty] = (prefMap[prefKey].byParty[primaryParty] || 0) + 1;
        Object.entries(donorPartyAmt).forEach(([pKey, pAmt]) => {
            prefMap[prefKey].amountByParty[pKey] = (prefMap[prefKey].amountByParty[pKey] || 0) + pAmt;
        });
    });

    const avgAmount = uniqueCount > 0 ? Math.round(totalAmount / uniqueCount) : null;
    const partyOrder = Object.entries(overallPartyCounts)
        .sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0], 'ja'))
        .map(([p]) => p);
    const partyOrderByAmount = Object.entries(overallPartyAmounts)
        .sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0], 'ja'))
        .map(([p]) => p);

    const toSortedRatioList = (rawMap, usePrefOrder = false) => {
        return Object.values(rawMap)
            .sort((a, b) => {
                if (b.count !== a.count) return b.count - a.count;
                if (b.amount !== a.amount) return b.amount - a.amount;
                if (usePrefOrder) {
                    const ia = PREFECTURE_ORDER.indexOf(a.name);
                    const ib = PREFECTURE_ORDER.indexOf(b.name);
                    return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
                }
                return a.name.localeCompare(b.name, 'ja');
            })
            .map(item => ({
                ...item,
                ratio: uniqueCount > 0 ? Math.round((item.count / uniqueCount) * 1000) / 10 : 0,
                amountRatio: totalAmount > 0 ? Math.round((item.amount / totalAmount) * 1000) / 10 : 0
            }));
    };

    return {
        uniqueCount,
        totalAmount,
        avgAmount,
        memberCount: memberIdSet.size,
        partyOrder,
        partyOrderByAmount,
        occupations: toSortedRatioList(occMap, false),
        prefectures: toSortedRatioList(prefMap, true)
    };
}

/**
 * 寄附者分析用の横棒グラフ描画（人数ベース・金額ベース・政党色分け対応、全項目 escapeHtml）
 */
function renderDonorRatioChart(containerId, summaryId, items, totalBase, emptyMessage, maxRows = 15, partyColorMode = 'color', partyOrder = [], metricMode = 'count') {
    if (typeof document === 'undefined') return;
    const container = document.getElementById(containerId);
    const summaryEl = document.getElementById(summaryId);
    if (!container) return;

    if (!items || items.length === 0 || totalBase === 0) {
        container.innerHTML = `<div class="modal-finance-empty">${escapeHtml(emptyMessage)}</div>`;
        if (summaryEl) summaryEl.textContent = '';
        return;
    }

    const isAmount = metricMode === 'amount';
    const sortedItems = isAmount
        ? [...items].sort((a, b) => (b.amount - a.amount) || (b.count - a.count) || a.name.localeCompare(b.name, 'ja'))
        : items;

    const displayItems = sortedItems.slice(0, maxRows);
    const valOf = it => (isAmount ? (it.amount || 0) : (it.count || 0));
    const maxVal = Math.max(...displayItems.map(valOf), 1);

    container.innerHTML = '';
    const fragment = document.createDocumentFragment();
    displayItems.forEach(item => {
        const row = document.createElement('div');
        row.className = 'bar-row';
        const val = valOf(item);
        const pct = (isAmount ? (item.amountRatio || 0) : (item.ratio || 0)).toFixed(1);
        const formattedVal = isAmount ? formatYen(val) : `${val}者`;
        const safeName = escapeHtml(item.name);
        const partyBreakdown = isAmount ? item.amountByParty : item.byParty;

        let trackHtml = '';
        if (partyColorMode === 'color' && partyBreakdown) {
            const parties = Array.isArray(partyOrder) && partyOrder.length > 0
                ? [...partyOrder]
                : Object.keys(partyBreakdown);
            Object.keys(partyBreakdown).forEach(p => {
                if ((partyBreakdown[p] || 0) > 0 && !parties.includes(p)) {
                    parties.push(p);
                }
            });
            const activeParties = parties.filter(p => (partyBreakdown[p] || 0) > 0);
            const tipParts = activeParties.map(p => `${p} ${isAmount ? formatYen(partyBreakdown[p]) : `${partyBreakdown[p]}者`}`);
            const segHtml = activeParties.map(p => {
                const pVal = partyBreakdown[p] || 0;
                const segW = Math.max(0.4, (pVal / maxVal) * 100).toFixed(2);
                const pColor = escapeHtml(getPartyColor(p));
                const segTip = escapeHtml(`${p}: ${isAmount ? formatYen(pVal) : `${pVal}者`}`);
                return `<span class="bar-fill party-seg" style="width: ${escapeHtml(segW)}%; background-color: ${pColor};" title="${segTip}"></span>`;
            }).join('');
            const rowTip = escapeHtml(`${item.name}: ${formattedVal} (${tipParts.join(', ')})`);
            trackHtml = `<div class="bar-track stacked" title="${rowTip}">${segHtml}</div>`;
        } else {
            const widthPct = Math.max(2, (val / maxVal) * 100).toFixed(1);
            trackHtml = `<div class="bar-track"><div class="bar-fill overall-bar" style="width: ${escapeHtml(widthPct)}%"></div></div>`;
        }

        row.innerHTML = `
            <span class="bar-label" title="${safeName}">${safeName}</span>
            ${trackHtml}
            <span class="bar-value">
                <span class="bar-count">${escapeHtml(formattedVal)}</span>
                <span class="bar-percentage">(${escapeHtml(pct)}%)</span>
            </span>
        `;
        fragment.appendChild(row);
    });
    if (fragment !== container) container.appendChild(fragment);

    if (summaryEl) {
        const top = displayItems[0];
        const topValStr = isAmount ? formatYen(top.amount) : `${top.count}者`;
        const topPctStr = (isAmount ? (top.amountRatio || 0) : (top.ratio || 0)).toFixed(1);
        const omitted = sortedItems.length > displayItems.length ? ` / 全${sortedItems.length}区分中上位${displayItems.length}件表示` : '';
        summaryEl.textContent = `最多: ${top.name}（${topValStr}・${topPctStr}%）${omitted}`;
    }
}

/**
 * 集計単位（全体 / 政党 / 政治家）に応じた対象ドロップダウン選択肢を生成
 */
function populateDonorScopeValues() {
    if (typeof document === 'undefined') return;
    const typeEl = document.getElementById('donor-scope-type');
    const valEl = document.getElementById('donor-scope-value');
    if (!typeEl || !valEl) return;

    const scopeType = (typeEl.value === 'party' || typeEl.value === 'member') ? typeEl.value : 'all';
    const prevVal = valEl.value;
    valEl.innerHTML = '';

    if (scopeType === 'all') {
        const opt = document.createElement('option');
        opt.value = 'all';
        opt.textContent = '全体（全政党・全議員）';
        valEl.appendChild(opt);
        valEl.value = 'all';
        valEl.disabled = true;
        return;
    }

    valEl.disabled = false;
    if (scopeType === 'party') {
        const partyCounts = {};
        const memberMap = buildMemberLookupMap();
        seijishikinDonors.forEach(d => {
            (d.gifts || []).forEach(g => {
                const p = (memberMap[String(g.mid)] && memberMap[String(g.mid)].party) || g.party || '';
                if (p) partyCounts[p] = (partyCounts[p] || 0) + 1;
            });
        });
        const parties = Object.keys(globalData.parties || {}).sort((a, b) => {
            return (partyCounts[b] || 0) - (partyCounts[a] || 0) || a.localeCompare(b, 'ja');
        });
        parties.forEach(p => {
            const opt = document.createElement('option');
            opt.value = p;
            opt.textContent = partyCounts[p] ? `${p} (寄附${partyCounts[p]}件)` : p;
            valEl.appendChild(opt);
        });
        valEl.value = parties.includes(prevVal) ? prevVal : (parties[0] || '');
        return;
    }

    const memberDonorSet = new Set();
    seijishikinDonors.forEach(d => {
        (d.gifts || []).forEach(g => {
            if (g && g.mid) memberDonorSet.add(String(g.mid));
        });
    });
    const sortedMembers = [...(globalData.members || [])].sort((a, b) => {
        const ha = memberDonorSet.has(String(a.id)) ? 0 : 1;
        const hb = memberDonorSet.has(String(b.id)) ? 0 : 1;
        if (ha !== hb) return ha - hb;
        return (parseInt(a.id, 10) || 0) - (parseInt(b.id, 10) || 0);
    });
    sortedMembers.forEach(m => {
        const opt = document.createElement('option');
        opt.value = String(m.id);
        const tag = memberDonorSet.has(String(m.id)) ? '' : ' [明細なし]';
        opt.textContent = `${m.id} ${m.name} (${m.party || '-'})${tag}`;
        valEl.appendChild(opt);
    });
    const validIds = sortedMembers.map(m => String(m.id));
    valEl.value = validIds.includes(prevVal) ? prevVal : (validIds[0] || '');
}

/**
 * 寄附者分析セクション全体（KPI 4カード + 職業・都道府県棒グラフ）を描画
 */
function renderDonorAnalytics() {
    if (typeof document === 'undefined') return;
    const scopeTypeEl = document.getElementById('donor-scope-type');
    const scopeValEl = document.getElementById('donor-scope-value');
    const donorTypeEl = document.getElementById('donor-type-filter');
    if (!scopeTypeEl || !scopeValEl || !donorTypeEl) return;

    const scopeType = (scopeTypeEl.value === 'party' || scopeTypeEl.value === 'member') ? scopeTypeEl.value : 'all';
    const scopeValue = scopeValEl.value || 'all';
    const donorType = donorTypeEl.value || 'all';
    const partyColorEl = document.getElementById('donor-party-color-mode');
    const partyColorMode = (partyColorEl && partyColorEl.value === 'mono') ? 'mono' : 'color';
    const metricModeEl = document.getElementById('donor-metric-mode');
    const metricMode = (metricModeEl && metricModeEl.value === 'amount') ? 'amount' : 'count';

    const stats = computeDonorAnalytics(seijishikinDonors, scopeType, scopeValue, donorType);

    const kpiUnique = document.getElementById('donor-kpi-unique');
    const kpiTotal = document.getElementById('donor-kpi-total');
    const kpiAvg = document.getElementById('donor-kpi-avg');
    const kpiMembers = document.getElementById('donor-kpi-members');

    if (kpiUnique) kpiUnique.textContent = `${stats.uniqueCount.toLocaleString('ja-JP')}者`;
    if (kpiTotal) kpiTotal.textContent = stats.uniqueCount > 0 ? formatYen(stats.totalAmount) : '-';
    if (kpiAvg) kpiAvg.textContent = stats.avgAmount !== null ? formatYen(stats.avgAmount) : '-';
    if (kpiMembers) kpiMembers.textContent = `${stats.memberCount.toLocaleString('ja-JP')}名`;

    const occTitleEl = document.getElementById('donor-occupation-title');
    if (occTitleEl) occTitleEl.textContent = metricMode === 'amount' ? '職業の割合（金額ベース）' : '職業の割合（人数ベース）';
    const prefTitleEl = document.getElementById('donor-prefecture-title');
    if (prefTitleEl) prefTitleEl.textContent = metricMode === 'amount' ? '都道府県の割合（金額ベース）' : '都道府県の割合（人数ベース）';

    const legendParties = metricMode === 'amount' ? stats.partyOrderByAmount : stats.partyOrder;
    const legendEl = document.getElementById('donor-party-color-legend');
    if (legendEl) {
        if (partyColorMode === 'color' && legendParties.length > 0) {
            legendEl.hidden = false;
            if (typeof legendEl.removeAttribute === 'function') legendEl.removeAttribute('hidden');
            legendEl.innerHTML = legendParties.map(p => {
                const c = escapeHtml(getPartyColor(p));
                return `<span class="donor-party-legend-item"><span class="donor-party-legend-dot" style="background-color: ${c};"></span>${escapeHtml(p)}</span>`;
            }).join('');
        } else {
            legendEl.hidden = true;
            if (typeof legendEl.setAttribute === 'function') legendEl.setAttribute('hidden', '');
            legendEl.innerHTML = '';
        }
    }

    const totalBase = metricMode === 'amount' ? stats.totalAmount : stats.uniqueCount;
    renderDonorRatioChart(
        'donor-occupation-chart',
        'donor-occupation-summary',
        stats.occupations,
        totalBase,
        '該当条件の寄附データがありません。',
        12,
        partyColorMode,
        legendParties,
        metricMode
    );
    renderDonorRatioChart(
        'donor-prefecture-chart',
        'donor-prefecture-summary',
        stats.prefectures,
        totalBase,
        '該当条件の都道府県データがありません。',
        20,
        partyColorMode,
        legendParties,
        metricMode
    );

    renderDonorPartyComparison();
    syncUrlWithState();
}

/**
 * 政党（会派）ごとの寄附傾向を横並び比較用に集計・ソートする純粋関数（人数ベース／金額ベース対応）
 */
function computeDonorPartyComparison(donors, donorType = 'all', sortBy = 'total_desc', membersList = null, metricMode = 'count') {
    const memberMap = buildMemberLookupMap(membersList);
    const list = Array.isArray(donors) ? donors : [];
    const partyBuckets = {};
    const isAmount = metricMode === 'amount';

    list.forEach(d => {
        if (!d) return;
        const dType = d.t || '個人';
        if (donorType && donorType !== 'all' && dType !== donorType) return;

        const perPartyAmount = {};
        const perPartyMembers = {};
        (d.gifts || []).forEach(g => {
            if (!g) return;
            const mid = String(g.mid || '');
            const mem = memberMap[mid];
            const partyName = (mem && mem.party) ? mem.party : (g.party || '不明');
            const amt = Number(g.amt) || 0;
            if (!partyName || amt <= 0) return;

            perPartyAmount[partyName] = (perPartyAmount[partyName] || 0) + amt;
            if (mid) {
                if (!perPartyMembers[partyName]) perPartyMembers[partyName] = new Set();
                perPartyMembers[partyName].add(mid);
            }
        });

        Object.entries(perPartyAmount).forEach(([partyName, amt]) => {
            if (!partyBuckets[partyName]) {
                partyBuckets[partyName] = {
                    party: partyName,
                    uniqueCount: 0,
                    totalAmount: 0,
                    memberIdSet: new Set(),
                    typeCounts: { '個人': 0, '法人その他の団体': 0, '政治団体': 0 },
                    typeAmounts: { '個人': 0, '法人その他の団体': 0, '政治団体': 0 },
                    occMap: {},
                    prefMap: {}
                };
            }
            const bucket = partyBuckets[partyName];
            bucket.uniqueCount += 1;
            bucket.totalAmount += amt;
            if (perPartyMembers[partyName]) {
                perPartyMembers[partyName].forEach(mid => bucket.memberIdSet.add(mid));
            }
            if (bucket.typeCounts[dType] !== undefined) {
                bucket.typeCounts[dType] += 1;
                bucket.typeAmounts[dType] += amt;
            } else {
                bucket.typeCounts['法人その他の団体'] += 1;
                bucket.typeAmounts['法人その他の団体'] += amt;
            }
            const occKey = d.o || (dType === '個人' ? 'その他・不明' : dType);
            if (!bucket.occMap[occKey]) bucket.occMap[occKey] = { count: 0, amount: 0 };
            bucket.occMap[occKey].count += 1;
            bucket.occMap[occKey].amount += amt;

            const prefKey = d.p || '不明';
            if (!bucket.prefMap[prefKey]) bucket.prefMap[prefKey] = { count: 0, amount: 0 };
            bucket.prefMap[prefKey].count += 1;
            bucket.prefMap[prefKey].amount += amt;
        });
    });

    const rows = Object.values(partyBuckets)
        .filter(b => b.uniqueCount > 0)
        .map(b => {
            const u = b.uniqueCount;
            const tot = b.totalAmount;
            const denom = isAmount ? tot : u;
            const avgAmount = Math.round(tot / u);
            const pct = val => (denom > 0 ? Math.round((val / denom) * 1000) / 10 : 0);
            const metricSrc = isAmount ? b.typeAmounts : b.typeCounts;
            const toTop3 = rawMap => Object.entries(rawMap)
                .map(([name, obj]) => ({
                    name,
                    count: obj.count,
                    amount: obj.amount,
                    value: isAmount ? obj.amount : obj.count,
                    ratio: pct(isAmount ? obj.amount : obj.count)
                }))
                .sort((x, y) => (y.value - x.value) || (y.amount - x.amount) || x.name.localeCompare(y.name, 'ja'))
                .slice(0, 3);
            return {
                party: b.party,
                uniqueCount: u,
                totalAmount: tot,
                avgAmount,
                memberCount: b.memberIdSet.size,
                typeCounts: b.typeCounts,
                typeAmounts: b.typeAmounts,
                typeRatios: {
                    '個人': pct(metricSrc['個人']),
                    '法人その他の団体': pct(metricSrc['法人その他の団体']),
                    '政治団体': pct(metricSrc['政治団体'])
                },
                indivRatio: pct(metricSrc['個人']),
                topOccupations: toTop3(b.occMap),
                topPrefectures: toTop3(b.prefMap)
            };
        });

    rows.sort((a, b) => {
        if (sortBy === 'unique_desc') {
            return (b.uniqueCount - a.uniqueCount) || (b.totalAmount - a.totalAmount);
        }
        if (sortBy === 'avg_desc') {
            return (b.avgAmount - a.avgAmount) || (b.totalAmount - a.totalAmount);
        }
        if (sortBy === 'indiv_ratio_desc') {
            return (b.indivRatio - a.indivRatio) || (b.totalAmount - a.totalAmount);
        }
        return (b.totalAmount - a.totalAmount) || (b.uniqueCount - a.uniqueCount) || a.party.localeCompare(b.party, 'ja');
    });

    return rows;
}

/**
 * 政党（会派）別 横並び傾向比較カードグリッドを描画
 */
function renderDonorPartyComparison() {
    if (typeof document === 'undefined') return;
    const gridEl = document.getElementById('donor-party-compare-grid');
    if (!gridEl) return;

    const summaryEl = document.getElementById('donor-party-compare-summary');
    const donorTypeEl = document.getElementById('donor-type-filter');
    const sortEl = document.getElementById('donor-party-compare-sort');
    const scopeTypeEl = document.getElementById('donor-scope-type');
    const scopeValEl = document.getElementById('donor-scope-value');
    const metricModeEl = document.getElementById('donor-metric-mode');

    const donorType = donorTypeEl ? (donorTypeEl.value || 'all') : 'all';
    const sortBy = sortEl ? (sortEl.value || 'total_desc') : 'total_desc';
    const activeParty = (scopeTypeEl && scopeTypeEl.value === 'party' && scopeValEl) ? scopeValEl.value : '';
    const partyColorEl = document.getElementById('donor-party-color-mode');
    const isPartyColored = !(partyColorEl && partyColorEl.value === 'mono');
    const metricMode = (metricModeEl && metricModeEl.value === 'amount') ? 'amount' : 'count';
    const metricSuffix = metricMode === 'amount' ? '（金額比）' : '（人数比）';

    const items = computeDonorPartyComparison(seijishikinDonors, donorType, sortBy, null, metricMode);
    gridEl.innerHTML = '';

    if (items.length === 0) {
        gridEl.innerHTML = `<div class="modal-finance-empty">${escapeHtml('比較対象の政党データがありません。')}</div>`;
        if (summaryEl) summaryEl.textContent = '';
        return;
    }

    const fragment = document.createDocumentFragment();
    items.forEach(item => {
        const card = document.createElement('div');
        const cls = ['donor-party-card'];
        if (item.party === activeParty) cls.push('is-selected');
        const partyColor = getPartyColor(item.party);
        if (isPartyColored) {
            cls.push('is-party-colored');
            if (card.style && typeof card.style.setProperty === 'function') {
                card.style.setProperty('--party-accent', partyColor);
            }
        }
        card.className = cls.join(' ');
        const partyDotHtml = isPartyColored
            ? `<span class="donor-party-color-dot" style="background-color: ${escapeHtml(partyColor)};"></span>`
            : '';

        const rInd = item.typeRatios['個人'].toFixed(1);
        const rCorp = item.typeRatios['法人その他の団体'].toFixed(1);
        const rOrg = item.typeRatios['政治団体'].toFixed(1);

        const maxOcc = item.topOccupations.length > 0 ? Math.max(...item.topOccupations.map(o => o.value), 1) : 1;
        const occRowsHtml = item.topOccupations.map(o => {
            const wPct = Math.max(4, (o.value / maxOcc) * 100).toFixed(1);
            return `
                <div class="donor-mini-bar-row">
                    <span class="donor-mini-bar-label" title="${escapeHtml(o.name)}">${escapeHtml(o.name)}</span>
                    <div class="donor-mini-bar-track"><div class="donor-mini-bar-fill" style="width: ${escapeHtml(wPct)}%"></div></div>
                    <span class="donor-mini-bar-pct">${escapeHtml(o.ratio.toFixed(1))}%</span>
                </div>
            `;
        }).join('');

        const prefTagsHtml = item.topPrefectures.map(p =>
            `<span class="donor-mini-pref-tag">${escapeHtml(p.name)} ${escapeHtml(p.ratio.toFixed(1))}%</span>`
        ).join('');

        card.innerHTML = `
            <div class="donor-party-card-head">
                <button type="button" class="donor-party-card-btn" data-party="${escapeHtml(item.party)}">${partyDotHtml}${escapeHtml(item.party)}</button>
                <span class="donor-party-member-badge">${escapeHtml(String(item.memberCount))}名</span>
            </div>
            <div class="donor-party-metrics">
                <div>
                    <div class="donor-party-metric-label">寄附者数</div>
                    <div class="donor-party-metric-val">${escapeHtml(item.uniqueCount.toLocaleString('ja-JP'))}者</div>
                </div>
                <div>
                    <div class="donor-party-metric-label">寄附総額</div>
                    <div class="donor-party-metric-val">${escapeHtml(formatYen(item.totalAmount))}</div>
                </div>
                <div>
                    <div class="donor-party-metric-label">平均額</div>
                    <div class="donor-party-metric-val">${escapeHtml(formatYen(item.avgAmount))}</div>
                </div>
            </div>
            <div class="donor-party-mini-section">
                <div class="donor-party-mini-title">${escapeHtml(`寄附者区分構成${metricSuffix}`)}</div>
                <div class="donor-type-stack-track" aria-label="${escapeHtml(`${item.party} 寄附者区分構成`)}">
                    <div class="donor-type-seg is-individual" style="width: ${escapeHtml(rInd)}%" title="${escapeHtml(`個人 ${rInd}%`)}"></div>
                    <div class="donor-type-seg is-corp" style="width: ${escapeHtml(rCorp)}%" title="${escapeHtml(`法人その他の団体 ${rCorp}%`)}"></div>
                    <div class="donor-type-seg is-party-org" style="width: ${escapeHtml(rOrg)}%" title="${escapeHtml(`政治団体 ${rOrg}%`)}"></div>
                </div>
                <div class="donor-type-stack-labels">
                    <span>個人 ${escapeHtml(rInd)}%</span>
                    <span>法人 ${escapeHtml(rCorp)}%</span>
                    <span>政治団体 ${escapeHtml(rOrg)}%</span>
                </div>
            </div>
            <div class="donor-party-mini-section">
                <div class="donor-party-mini-title">${escapeHtml(`主な職業 上位3${metricSuffix}`)}</div>
                <div class="donor-mini-bars">${occRowsHtml}</div>
            </div>
            <div class="donor-party-mini-section">
                <div class="donor-party-mini-title">${escapeHtml(`主な都道府県 上位3${metricSuffix}`)}</div>
                <div class="donor-mini-pref-tags">${prefTagsHtml}</div>
            </div>
        `;

        fragment.appendChild(card);
    });

    if (fragment !== gridEl) gridEl.appendChild(fragment);
    if (!gridEl._partyCompareClickBound && typeof gridEl.addEventListener === 'function') {
        gridEl._partyCompareClickBound = true;
        gridEl.addEventListener('click', (e) => {
            const btn = e && e.target && typeof e.target.closest === 'function'
                ? e.target.closest('.donor-party-card-btn')
                : null;
            if (!btn) return;
            const party = btn.getAttribute('data-party') || '';
            if (party && scopeTypeEl) {
                scopeTypeEl.value = 'party';
                populateDonorScopeValues();
                if (scopeValEl) scopeValEl.value = party;
                renderDonorAnalytics();
            }
        });
    }
    if (summaryEl) {
        const typeNote = donorType === 'all' ? '全区分' : donorType;
        summaryEl.textContent = `表示対象: ${items.length} 政党・会派（区分: ${typeNote} / 政党名クリックで上段の詳細グラフを該当政党に切替）`;
    }
    syncUrlWithState();
}

/**
 * 個人・団体別 寄附先逆引き検索のフィルタ・集計・ソート
 */
function filterDonorLookup(donors, query = '', donorType = 'all', sortBy = 'total_desc', membersList = null) {
    const memberMap = buildMemberLookupMap(membersList);
    const list = Array.isArray(donors) ? donors : [];
    const q = String(query || '').normalize('NFKC').trim().toLowerCase();

    const matched = [];
    list.forEach(d => {
        if (!d) return;
        const dType = d.t || '個人';
        if (donorType && donorType !== 'all' && dType !== donorType) return;

        const partyMap = {};
        const memAgg = {};
        (d.gifts || []).forEach(g => {
            if (!g) return;
            const mid = String(g.mid || '');
            const mem = memberMap[mid];
            const memName = (mem && mem.name) ? mem.name : (mid ? `ID:${mid}` : '-');
            const party = (mem && mem.party) ? mem.party : (g.party || '不明');
            const amt = Number(g.amt) || 0;
            if (amt <= 0) return;

            partyMap[party] = (partyMap[party] || 0) + amt;
            if (!memAgg[mid]) {
                memAgg[mid] = { mid, name: memName, party, amount: 0, orgs: [] };
            }
            memAgg[mid].amount += amt;
            if (g.org && !memAgg[mid].orgs.includes(g.org)) {
                memAgg[mid].orgs.push(g.org);
            }
        });

        const partyTotals = Object.entries(partyMap)
            .map(([party, amount]) => ({ party, amount }))
            .sort((a, b) => b.amount - a.amount);
        const memberTotals = Object.values(memAgg).sort((a, b) => b.amount - a.amount);
        if (memberTotals.length === 0) return;

        if (q) {
            const hay = [
                d.n || '',
                d.p || '',
                d.o || '',
                ...partyTotals.map(x => x.party),
                ...memberTotals.map(x => `${x.name} ${x.orgs.join(' ')}`)
            ].join(' ').normalize('NFKC').toLowerCase();
            if (!hay.includes(q)) return;
        }

        matched.push({
            donorKey: d.k || '',
            donorType: dType,
            donorName: d.n || '-',
            prefecture: d.p || '不明',
            occupation: d.o || 'その他・不明',
            totalAmount: Number(d.total) || memberTotals.reduce((acc, m) => acc + m.amount, 0),
            partyTotals,
            memberTotals
        });
    });

    matched.sort((a, b) => {
        if (sortBy === 'members_desc') {
            if (b.memberTotals.length !== a.memberTotals.length) {
                return b.memberTotals.length - a.memberTotals.length;
            }
            return b.totalAmount - a.totalAmount;
        }
        if (sortBy === 'name_asc') {
            return a.donorName.localeCompare(b.donorName, 'ja') || (b.totalAmount - a.totalAmount);
        }
        if (b.totalAmount !== a.totalAmount) return b.totalAmount - a.totalAmount;
        return a.donorName.localeCompare(b.donorName, 'ja');
    });

    return matched;
}

function getDonorTypeBadgeClass(donorType) {
    if (donorType === '個人') return 'donor-badge is-individual';
    if (donorType === '政治団体') return 'donor-badge is-party-org';
    return 'donor-badge is-corp';
}

/**
 * 個人・団体別 寄附先逆引きテーブルを描画
 */
function renderDonorLookup() {
    if (typeof document === 'undefined') return;
    const tbody = document.querySelector('#donor-lookup-table tbody');
    if (!tbody) return;

    const searchEl = document.getElementById('donor-search-input');
    const typeEl = document.getElementById('donor-lookup-type');
    const sortEl = document.getElementById('donor-lookup-sort');
    const infoEl = document.getElementById('donor-lookup-info');
    const moreBtn = document.getElementById('donor-load-more-btn');

    const query = searchEl ? (searchEl.value === 'all' ? '' : searchEl.value) : '';
    const donorType = typeEl ? typeEl.value : 'all';
    const sortBy = (sortEl && sortEl.value && sortEl.value !== 'all') ? sortEl.value : 'total_desc';

    const matched = filterDonorLookup(seijishikinDonors, query, donorType, sortBy);
    const visible = matched.slice(0, donorLookupVisibleLimit);

    tbody.innerHTML = '';
    const fragment = document.createDocumentFragment();

    if (visible.length === 0) {
        const tr = document.createElement('tr');
        tr.innerHTML = `<td colspan="7">${escapeHtml('該当する寄附者データがありません。')}</td>`;
        fragment.appendChild(tr);
    } else {
        visible.forEach(item => {
            const tr = document.createElement('tr');
            const badgeCls = getDonorTypeBadgeClass(item.donorType);

            tr.innerHTML = `
                <td><button type="button" class="member-name-btn donor-name-btn" data-donor-key="${escapeHtml(item.donorKey)}" title="寄附先の詳細を表示">${escapeHtml(item.donorName)}</button></td>
                <td><span class="${escapeHtml(badgeCls)}">${escapeHtml(item.donorType)}</span></td>
                <td>${escapeHtml(item.prefecture)}</td>
                <td>${escapeHtml(item.occupation)}</td>
                <td class="num-cell">${escapeHtml(formatYen(item.totalAmount))}</td>
                <td class="num-cell">${escapeHtml(`${item.partyTotals.length}党`)}</td>
                <td class="num-cell">${escapeHtml(`${item.memberTotals.length}名`)}</td>
            `;
            fragment.appendChild(tr);
        });
    }

    if (fragment !== tbody) tbody.appendChild(fragment);
    if (infoEl) {
        infoEl.textContent = `表示: ${visible.length} 件 / 該当 ${matched.length} 件（全 ${seijishikinDonors.length} 件）`;
    }
    if (moreBtn) {
        if (matched.length > visible.length) {
            moreBtn.hidden = false;
            if (moreBtn.removeAttribute) moreBtn.removeAttribute('hidden');
            moreBtn.textContent = `さらに表示（残り ${matched.length - visible.length} 件）`;
        } else {
            moreBtn.hidden = true;
            if (moreBtn.setAttribute) moreBtn.setAttribute('hidden', '');
        }
    }
    syncUrlWithState();
}

/**
 * 寄附者詳細ポップアップモーダルを開く（政党別寄附額・政治家別寄附先一覧）
 */
function openDonorModal(donorKey, requestedYear = null) {
    if (typeof document === 'undefined') return;
    const modal = document.getElementById('donor-detail-modal');
    if (!modal) return;

    const activeYear = (requestedYear && seijishikinYears[requestedYear]) ? requestedYear : currentFiscalYear;
    const activeDonors = resolveDonorsForYear(activeYear) || seijishikinDonors;
    const rawDonor = (activeDonors || []).find(d => String(d.k || '') === String(donorKey));
    if (!rawDonor) return;

    const agg = filterDonorLookup([rawDonor], '', 'all', 'total_desc')[0];
    if (!agg) return;

    activeDonorModalKey = String(donorKey);
    activeMemberModalId = null;

    const nameEl = document.getElementById('modal-donor-name');
    const metaEl = document.getElementById('modal-donor-meta');
    const bodyEl = document.getElementById('modal-donor-body');
    const footerEl = document.getElementById('modal-donor-footer');

    const yearDisplay = activeYear.endsWith('分') ? activeYear : `${activeYear}分`;
    if (nameEl) nameEl.textContent = agg.donorName;
    if (metaEl) metaEl.textContent = `${agg.donorType} / ${agg.prefecture} / ${yearDisplay}`;

    const partyRowsHtml = agg.partyTotals.map(pt => `
        <tr>
            <td>${escapeHtml(pt.party)}</td>
            <td class="num-cell">${escapeHtml(formatYen(pt.amount))}</td>
        </tr>
    `).join('');

    const memberRowsHtml = agg.memberTotals.map(mt => `
        <tr>
            <td><button type="button" class="donor-member-link-btn" data-member-id="${escapeHtml(mt.mid)}" data-modal-year="${escapeHtml(activeYear)}" title="議員詳細を開く">${escapeHtml(mt.name)}</button></td>
            <td>${escapeHtml(mt.party || '-')}</td>
            <td>${escapeHtml((mt.orgs || []).join(' / ') || '-')}</td>
            <td class="num-cell">${escapeHtml(formatYen(mt.amount))}</td>
        </tr>
    `).join('');

    if (bodyEl) {
        bodyEl.innerHTML = `
            <dl class="modal-detail-grid">
                <div class="modal-detail-item">
                    <dt>区分</dt>
                    <dd>${escapeHtml(agg.donorType)}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>都道府県</dt>
                    <dd>${escapeHtml(agg.prefecture)}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>職業・種別</dt>
                    <dd>${escapeHtml(agg.occupation)}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>対象年度</dt>
                    <dd>${escapeHtml(yearDisplay)}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>寄附総額</dt>
                    <dd>${escapeHtml(formatYen(agg.totalAmount))}</dd>
                </div>
                <div class="modal-detail-item">
                    <dt>寄附先数</dt>
                    <dd>${escapeHtml(`${agg.partyTotals.length}党 / ${agg.memberTotals.length}名`)}</dd>
                </div>
            </dl>

            <section class="modal-finance-section">
                <div class="modal-finance-header">
                    <span class="modal-finance-title">政党別寄附額（${escapeHtml(yearDisplay)}）</span>
                    <span class="modal-finance-sub">詳細住所非表示（市区町村以下非公開）</span>
                </div>
                <table class="modal-finance-table">
                    <thead>
                        <tr>
                            <th>政党・会派</th>
                            <th class="num-col">寄附額</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${partyRowsHtml}
                    </tbody>
                </table>
            </section>

            <section class="modal-finance-section">
                <div class="modal-finance-header">
                    <span class="modal-finance-title">政治家別寄附先一覧（${escapeHtml(yearDisplay)}・${escapeHtml(String(agg.memberTotals.length))}名）</span>
                    <span class="modal-finance-sub">議員名クリックで詳細を表示</span>
                </div>
                <table class="modal-finance-table">
                    <thead>
                        <tr>
                            <th>国会議員</th>
                            <th>会派</th>
                            <th>受領政治団体</th>
                            <th class="num-col">寄附額</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${memberRowsHtml}
                    </tbody>
                </table>
            </section>
        `;
    }

    if (footerEl) {
        footerEl.innerHTML = `
            <span class="modal-source-note">※ 各国会議員関係政治団体の「(その7) 寄附の内訳」集計値です（個人情報保護のため詳細住所非表示）。</span>
            <div class="modal-footer-actions">
                <button type="button" class="modal-share-btn" data-share-action="copy">🔗 URLをコピー</button>
            </div>
        `;
    }

    if (modal.removeAttribute) modal.removeAttribute('hidden');
    modal.hidden = false;
    if (modal.classList && modal.classList.add) modal.classList.add('is-open');
    syncUrlWithState();
}

function closeDonorModal() {
    if (typeof document === 'undefined') return;
    const wasOpen = activeDonorModalKey !== null;
    activeDonorModalKey = null;
    const modal = document.getElementById('donor-detail-modal');
    if (!modal) return;
    if (modal.setAttribute) modal.setAttribute('hidden', '');
    modal.hidden = true;
    if (modal.classList && modal.classList.remove) modal.classList.remove('is-open');
    if (wasOpen) syncUrlWithState();
}

/**
 * 議員詳細ポップアップモーダル内の寄附者内訳セクション生成（詳細住所は一切非表示）
 */
function buildModalDonorSection(member, requestedYear = null) {
    const memberId = String((member && member.id) || '');
    const activeYear = (requestedYear && seijishikinYears[requestedYear]) ? requestedYear : currentFiscalYear;
    const yearDisplay = activeYear.endsWith('分') ? activeYear : `${activeYear}分`;
    const activeDonors = resolveDonorsForYear(activeYear) || seijishikinDonors;
    const stats = computeDonorAnalytics(activeDonors, 'member', memberId, 'all');

    if (stats.uniqueCount === 0) {
        return `
            <section class="modal-finance-section">
                <div class="modal-finance-header">
                    <span class="modal-finance-title">寄附者内訳（${escapeHtml(yearDisplay)}・その7）</span>
                    <span class="modal-finance-sub">都道府県・職業別（詳細住所非表示）</span>
                </div>
                <p class="modal-finance-empty">公開収支報告書の「寄附の内訳（その7）」に該当明細はありません。</p>
            </section>
        `;
    }

    const occTop = stats.occupations.slice(0, 5).map(o =>
        `<li>${escapeHtml(o.name)}: ${escapeHtml(String(o.count))}者 (${escapeHtml(o.ratio.toFixed(1))}%)</li>`
    ).join('');
    const prefTop = stats.prefectures.slice(0, 5).map(p =>
        `<li>${escapeHtml(p.name)}: ${escapeHtml(String(p.count))}者 (${escapeHtml(p.ratio.toFixed(1))}%)</li>`
    ).join('');

    const topDonors = [];
    activeDonors.forEach(d => {
        let amt = 0;
        (d.gifts || []).forEach(g => {
            if (g && String(g.mid) === memberId) amt += Number(g.amt) || 0;
        });
        if (amt > 0) {
            topDonors.push({ name: d.n || '-', type: d.t || '個人', pref: d.p || '不明', occ: d.o || '-', amt });
        }
    });
    topDonors.sort((a, b) => b.amt - a.amt || a.name.localeCompare(b.name, 'ja'));

    const donorRowsHtml = topDonors.slice(0, 10).map(td => `
        <tr>
            <td>${escapeHtml(td.name)}</td>
            <td>${escapeHtml(td.type)}</td>
            <td>${escapeHtml(td.pref)}</td>
            <td>${escapeHtml(td.occ)}</td>
            <td class="num-cell">${escapeHtml(formatYen(td.amt))}</td>
        </tr>
    `).join('');

    return `
        <section class="modal-finance-section">
            <div class="modal-finance-header">
                <span class="modal-finance-title">寄附者内訳（${escapeHtml(yearDisplay)}・その7）</span>
                <span class="modal-finance-sub">詳細住所非表示（都道府県・職業のみ表示）</span>
            </div>
            <div class="modal-donor-kpi-row">
                <div class="modal-donor-kpi-box">
                    <div class="k-label">寄附者数（ユニーク）</div>
                    <div class="k-val">${escapeHtml(String(stats.uniqueCount))}者</div>
                </div>
                <div class="modal-donor-kpi-box">
                    <div class="k-label">寄附明細合計</div>
                    <div class="k-val">${escapeHtml(formatYen(stats.totalAmount))}</div>
                </div>
                <div class="modal-donor-kpi-box">
                    <div class="k-label">平均寄附額</div>
                    <div class="k-val">${escapeHtml(formatYen(stats.avgAmount))}</div>
                </div>
            </div>
            <div class="modal-donor-ratios">
                <div class="modal-donor-ratio-card">
                    <h4>職業の割合（上位）</h4>
                    <ul class="modal-donor-ratio-list">${occTop}</ul>
                </div>
                <div class="modal-donor-ratio-card">
                    <h4>都道府県の割合（上位）</h4>
                    <ul class="modal-donor-ratio-list">${prefTop}</ul>
                </div>
            </div>
            <table class="modal-finance-table">
                <thead>
                    <tr>
                        <th>寄附者名</th>
                        <th>区分</th>
                        <th>都道府県</th>
                        <th>職業・種別</th>
                        <th class="num-cell">寄附額</th>
                    </tr>
                </thead>
                <tbody>
                    ${donorRowsHtml}
                </tbody>
            </table>
        </section>
    `;
}
