const fs = require('fs');
const vm = require('vm');

class ElementMock {
    constructor(id = '', tag = 'div') {
        this.id = id;
        this.tag = tag;
        this.children = [];
        this.attributes = {};
        this.value = 'all';
        this._innerHTML = '';
        this._textContent = '';
        this.style = {};
        this.hidden = id === 'member-detail-modal';
        this._classes = new Set();
        this.classList = {
            add: (cls) => this._classes.add(cls),
            remove: (cls) => this._classes.delete(cls),
            contains: (cls) => this._classes.has(cls)
        };
    }

    setAttribute(name, val) {
        this.attributes[name] = val;
        if (name === 'hidden') this.hidden = true;
    }

    removeAttribute(name) {
        delete this.attributes[name];
        if (name === 'hidden') this.hidden = false;
    }

    getAttribute(name) {
        return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null;
    }

    appendChild(child) {
        if (child && child.tag === 'fragment') {
            while (child.children.length > 0) {
                this.children.push(child.children.shift());
            }
            return child;
        }
        this.children.push(child);
        return child;
    }

    get innerHTML() {
        return this._innerHTML;
    }

    set innerHTML(html) {
        this._innerHTML = html;
        this.children = [];
    }

    get textContent() {
        return this._textContent;
    }

    set textContent(text) {
        this._textContent = text;
        this._innerHTML = text;
    }

    addEventListener(event, fn) {}
}

const elements = {};
function getElement(id) {
    if (!elements[id]) {
        elements[id] = new ElementMock(id);
    }
    return elements[id];
}

const domContentLoadedCallbacks = [];

const docElement = new ElementMock('html', 'html');
const tbody = new ElementMock('tbody', 'members-tbody');
const partyTbody = new ElementMock('tbody', 'party-tbody');
const donorLookupTbodyMock = new ElementMock('tbody', 'donor-lookup-tbody');

let copiedClipboardText = '';
let lastReplacedUrl = '';

const globalMock = {
    document: {
        title: '日本の国会議員 属性データ可視化ダッシュボード',
        documentElement: docElement,
        body: {
            appendChild: () => {},
            removeChild: () => {}
        },
        getElementById: (id) => getElement(id),
        querySelector: (sel) => {
            if (sel === '#members-table tbody') return tbody;
            if (sel === '#party-table tbody') return partyTbody;
            if (sel === '#donor-lookup-table tbody') return donorLookupTbodyMock;
            return new ElementMock();
        },
        querySelectorAll: (sel) => [],
        createElement: (tag) => new ElementMock('', tag),
        createDocumentFragment: () => new ElementMock('', 'fragment'),
        addEventListener: (event, fn) => {
            if (event === 'DOMContentLoaded') {
                domContentLoadedCallbacks.push(fn);
            }
        }
    },
    window: {},
    location: {
        protocol: 'https:',
        href: 'https://m03k0103.github.io/Giin/',
        pathname: '/Giin/',
        search: '',
        hash: ''
    },
    history: {
        replaceState: (_state, _title, url) => {
            lastReplacedUrl = url;
            const qIdx = String(url).indexOf('?');
            globalMock.location.search = qIdx >= 0 ? String(url).slice(qIdx) : '';
            globalMock.location.href = `https://m03k0103.github.io${url}`;
        }
    },
    navigator: {
        clipboard: {
            writeText: (text) => {
                copiedClipboardText = text;
            }
        }
    },
    URLSearchParams: URLSearchParams,
    setTimeout: () => 1,
    clearTimeout: () => {},
    console: console,
    Date: Date,
    Math: Math,
    Number: Number,
    isFinite: isFinite,
    parseInt: parseInt,
    parseFloat: parseFloat,
    String: String,
    Object: Object,
    Array: Array,
    Set: Set,
    RegExp: RegExp,
    Promise: Promise
};
globalMock.window = globalMock;
globalMock.window.addEventListener = () => {};

const context = vm.createContext(globalMock);

const dataJs = fs.readFileSync('data.js', 'utf8');
vm.runInContext(dataJs, context);

const partyColorsJs = fs.readFileSync('party_colors.js', 'utf8');
vm.runInContext(partyColorsJs, context);

const summaryJs = fs.readFileSync('seijishikin_summary.js', 'utf8');
vm.runInContext(summaryJs, context);

const appJs = fs.readFileSync('app.js', 'utf8');
vm.runInContext(appJs, context);

// DOMContentLoaded 発火
domContentLoadedCallbacks.forEach(fn => fn());

console.log('--- Checking Drop 22 Requirements ---');

// 1. Theme
const theme = docElement.getAttribute('data-theme');
console.log('1. Default theme on documentElement:', theme);
if (theme !== 'light') {
    throw new Error(`Expected default theme to be 'light', but got '${theme}'`);
}

// 2. Initial Sort
const curSort = vm.runInContext('currentSort', context);
console.log('2. currentSort state:', curSort);
if (curSort.field !== 'id' || curSort.direction !== 1) {
    throw new Error(`Expected currentSort { field: 'id', direction: 1 }, got: ${JSON.stringify(curSort)}`);
}
console.log('   ID sort header text:', getElement('sort-id').textContent);
if (!getElement('sort-id').textContent.includes('▲')) {
    throw new Error('ID sort header should contain ▲ indicator');
}

// 3. Status Bar Placement & Text
console.log('3. Pagination/Status text:', getElement('pagination-info').textContent);
if (!getElement('pagination-info').textContent.includes('712')) {
    throw new Error('Status bar should display member count');
}

// 4. BAN-02: 0-count options
console.log('4. Checking filter options (BAN-02):');
['filter-party', 'filter-birthplace', 'filter-school'].forEach(id => {
    const el = getElement(id);
    el.children.forEach(opt => {
        if (opt.textContent && opt.textContent.includes('(0名)')) {
            throw new Error(`Found 0-count option in ${id}: ${opt.textContent}`);
        }
    });
});
console.log('   All filter options have count > 0! (BAN-02 satisfied)');

// 5. Table Rows & escapeHtml (BAN-10)
console.log('5. Members table row count:', tbody.children.length);
if (tbody.children.length !== 712) {
    throw new Error(`Expected 712 rows, got ${tbody.children.length}`);
}

// Check first row ID & 13-column layout (Drop 27)
const firstRow = tbody.children[0];
console.log('   First row HTML sample:', firstRow.innerHTML.slice(0, 120));
if (!firstRow.innerHTML.includes('001')) {
    throw new Error('First row should have ID 001 under ascending ID sort');
}
const tdMatches = firstRow.innerHTML.match(/<td(?:\s|>)/g) || [];
if (tdMatches.length !== 13) {
    throw new Error(`Expected 13 columns (with political org, R6 income, and R6 expenditure columns), got ${tdMatches.length}`);
}
if (firstRow.innerHTML.includes('工学部')) {
    throw new Error('Faculty should not appear directly inside the table row');
}
if (!firstRow.innerHTML.includes('class="member-name-btn"') || !firstRow.innerHTML.includes('class="profile-link-icon"')) {
    throw new Error('Name cell must include both member-name-btn and profile-link-icon');
}
if (!firstRow.innerHTML.includes('class="org-name-list"') || !firstRow.innerHTML.includes('自由主義研究会') || !firstRow.innerHTML.includes('東京逢友会')) {
    throw new Error('First row (ID 001) should render stacked multi-org names in org-name-list');
}
if (!firstRow.innerHTML.includes('1,830,000円') || !firstRow.innerHTML.includes('11,632,145円')) {
    throw new Error('First row (ID 001) should render summed R7 income and expenditure amounts on latest-year load');
}

// 6. Member Detail Popup Modal (Drop 25 & Drop 27)
vm.runInContext("openMemberModal('001')", context);
const modalEl = getElement('member-detail-modal');
if (modalEl.hidden !== false || modalEl.getAttribute('hidden') !== null) {
    throw new Error('openMemberModal should open the modal (remove hidden)');
}
const modalName = getElement('modal-member-name').textContent;
const modalFuri = getElement('modal-member-furigana').textContent;
const modalBody = getElement('modal-member-body').innerHTML;
const modalFooter = getElement('modal-member-footer').innerHTML;
if (!modalName.includes('逢沢') || !modalFuri.includes('あいさわ')) {
    throw new Error(`Unexpected modal header: ${modalName} / ${modalFuri}`);
}
if (!modalBody.includes('工学部') || !modalBody.includes('慶應義塾大学')) {
    throw new Error('Modal body must display faculty (工学部) and school');
}
if (!modalBody.includes('関係政治団体') || !modalBody.includes('合計 (2団体)') || !modalBody.includes('102430_0022.pdf')) {
    throw new Error('Modal body must display per-org finance table, total row, and PDF link for multi-org member 001');
}
if (!modalFooter.includes('001.html') || !modalFooter.includes('🔗')) {
    throw new Error('Modal footer must include external profile link');
}
vm.runInContext("openMemberModal('002')", context);
const modalBodyNoOrg = getElement('modal-member-body').innerHTML;
if (!modalBodyNoOrg.includes('modal-finance-empty')) {
    throw new Error('Member without registered MIC orgs (002) should display modal-finance-empty notice');
}
vm.runInContext('closeMemberModal()', context);
if (modalEl.hidden !== true || modalEl.getAttribute('hidden') === null) {
    throw new Error('closeMemberModal should hide the modal');
}
console.log('6. Member detail popup modal open/content/close checks passed!');

// 7. R6 Income / Expenditure Sort & Null-Last Placement (Drop 27)
vm.runInContext("handleTableSort('income')", context);
if (!getElement('sort-income').textContent.includes('▼')) {
    throw new Error('Income sort header should default to descending (▼)');
}
const topIncomeRow = tbody.children[0].innerHTML;
const bottomIncomeRowDesc = tbody.children[tbody.children.length - 1].innerHTML;
if (!topIncomeRow.includes('円') || !bottomIncomeRowDesc.includes('>-<')) {
    throw new Error('Descending income sort must put funded members first and missing (-) at bottom');
}
vm.runInContext("handleTableSort('income')", context);
if (!getElement('sort-income').textContent.includes('▲')) {
    throw new Error('Second click on income sort header should toggle to ascending (▲)');
}
const bottomIncomeRowAsc = tbody.children[tbody.children.length - 1].innerHTML;
if (!bottomIncomeRowAsc.includes('>-<')) {
    throw new Error('Ascending income sort must still keep missing (-) at bottom');
}
vm.runInContext("handleTableSort('expenditure')", context);
if (!getElement('sort-expenditure').textContent.includes('▼')) {
    throw new Error('Expenditure sort header should default to descending (▼)');
}
console.log('7. R6 income & expenditure sort checks passed!');

// 8. Multi-Year Switching & Modal Year Tabs (Drop 28)
const fySelect = getElement('filter-fiscal-year');
if (fySelect.value !== '令和7年') {
    throw new Error(`Expected initial filter-fiscal-year value '令和7年', got '${fySelect.value}'`);
}
if (!getElement('members-source-note').textContent.includes('R7収入額')) {
    throw new Error('Source note must mention R7収入額 for 令和7年');
}

vm.runInContext(`
    handleTableSort('id');
    if (currentSort.direction !== 1) handleTableSort('id');
`, context);
vm.runInContext("handleFiscalYearChange('令和6年')", context);
if (!getElement('sort-income').textContent.includes('R6収入額') || !tbody.children[0].innerHTML.includes('5,936,824円')) {
    throw new Error('Switching filter-fiscal-year to 令和6年 must display R6 header and values');
}
vm.runInContext("openMemberModal('001', '令和6年')", context);
const modalBodyRealY6Tab = getElement('modal-member-body').innerHTML;
if (!modalBodyRealY6Tab.includes('102260_0026.pdf') || !modalBodyRealY6Tab.includes('5,936,824円')) {
    throw new Error('Modal year tab switch to 令和6年 must display 令和6年 breakdown');
}

vm.runInContext(`
    const mockY6 = window.SEIJISHIKIN_DATA.years ? window.SEIJISHIKIN_DATA.years['令和6年'] : window.SEIJISHIKIN_DATA;
    initSeijishikinYears({
        default_year: '令和7年',
        available_years: ['令和7年', '令和6年'],
        years: {
            '令和7年': {
                fiscal_year: '令和7年',
                short_label: 'R7',
                release_id: 'SS20261127',
                by_member_id: {
                    '001': {
                        total_income: 8888000,
                        total_expenditure: 4444000,
                        org_count: 1,
                        orgs: [{
                            org_name: 'テスト令和7政治団体',
                            income: 8888000,
                            expenditure: 4444000,
                            verified: 'exact',
                            pdf_filename: 'mock_r7.pdf',
                            source_url: 'https://www.soumu.go.jp/mock_r7.pdf'
                        }]
                    }
                }
            },
            '令和6年': mockY6
        }
    });
    currentSort = { field: 'id', direction: 1 };
    applyFiscalYearToMembers(currentFiscalYear);
    populateFiscalYearFilter();
    updateFiscalYearUI();
    updateSortHeaders();
    renderMembersList();
`, context);

if (getElement('filter-fiscal-year').value !== '令和7年') {
    throw new Error('Fiscal year selector must default to latest year 令和7年 when 2 years exist');
}
if (!getElement('sort-income').textContent.includes('R7収入額') || !getElement('sort-expenditure').textContent.includes('R7支出額')) {
    throw new Error('Sort headers must dynamically update to R7収入額 / R7支出額');
}
if (!tbody.children[0].innerHTML.includes('8,888,000円') || !tbody.children[0].innerHTML.includes('テスト令和7政治団体')) {
    throw new Error('Table row 001 must render R7 data after switching to 令和7年');
}

vm.runInContext("openMemberModal('001')", context);
const modalBodyY7 = getElement('modal-member-body').innerHTML;
if (!modalBodyY7.includes('modal-finance-year-tabs') || !modalBodyY7.includes('令和7年分') || !modalBodyY7.includes('令和6年分')) {
    throw new Error('Modal must show year switch tabs when >=2 years exist');
}
if (!modalBodyY7.includes('テスト令和7政治団体') || !modalBodyY7.includes('R7収入額')) {
    throw new Error('Modal must default to selected year 令和7年 breakdown');
}
vm.runInContext("openMemberModal('001', '令和6年')", context);
const modalBodyY6Tab = getElement('modal-member-body').innerHTML;
if (!modalBodyY6Tab.includes('自由主義研究会') || !modalBodyY6Tab.includes('5,936,824円')) {
    throw new Error('Modal year tab switch to 令和6年 must display 令和6年 breakdown');
}
vm.runInContext("handleFiscalYearChange('令和6年')", context);
if (!getElement('sort-income').textContent.includes('R6収入額') || !tbody.children[0].innerHTML.includes('5,936,824円')) {
    throw new Error('Switching filter-fiscal-year back to 令和6年 must restore R6 header and values');
}
console.log('8. Multi-year selector, dynamic headers & modal year tab checks passed!');

// 9. Donor Analytics, Reverse Lookup & Modal Donor Breakdown (Drop 30 & R7 Multi-Year)
vm.runInContext(`
    window.SEIJISHIKIN_DONORS = {
        default_year: '令和7年',
        available_years: ['令和7年', '令和6年'],
        years: {
            '令和7年': {
                fiscal_year: '令和7年',
                donors: [
                    {
                        k: 'd_r7_1',
                        t: '個人',
                        n: '令和七太郎',
                        p: '神奈川県',
                        o: '会社員',
                        total: 700000,
                        gifts: [{ mid: '001', party: '自民', org: 'テスト令和7政治団体', amt: 700000, cnt: 1 }]
                    }
                ]
            },
            '令和6年': {
                fiscal_year: '令和6年',
                donors: [
                    {
                        k: 'd_test_1',
                        t: '個人',
                        n: '支援花子',
                        p: '東京都',
                        o: '医師・医療',
                        total: 300000,
                        gifts: [
                            { mid: '001', party: '自民', org: '自由主義研究会', amt: 100000, cnt: 1 },
                            { mid: '002', party: '立憲', org: '立憲テスト会', amt: 200000, cnt: 1 }
                        ]
                    },
                    {
                        k: 'd_test_2',
                        t: '法人その他の団体',
                        n: '株式会社テスト',
                        p: '大阪府',
                        o: '法人・団体',
                        total: 500000,
                        gifts: [
                            { mid: '001', party: '自民', org: '自由主義研究会', amt: 500000, cnt: 1 }
                        ]
                    }
                ]
            }
        }
    };
    handleFiscalYearChange('令和6年');
`, context);

if (getElement('donor-kpi-unique').textContent !== '2者') {
    throw new Error(`Expected donor-kpi-unique '2者', got '${getElement('donor-kpi-unique').textContent}'`);
}
if (getElement('donor-kpi-avg').textContent !== '400,000円') {
    throw new Error(`Expected donor-kpi-avg '400,000円', got '${getElement('donor-kpi-avg').textContent}'`);
}
const occChartHtml = getElement('donor-occupation-chart').children.map(c => c.innerHTML).join('');
const prefChartHtml = getElement('donor-prefecture-chart').children.map(c => c.innerHTML).join('');
if (!occChartHtml.includes('医師・医療') || !prefChartHtml.includes('東京都')) {
    throw new Error('Donor occupation/prefecture charts must render ratios');
}

const partyDonorStats = vm.runInContext("computeDonorAnalytics(seijishikinDonors, 'party', '自民', '個人')", context);
if (partyDonorStats.uniqueCount !== 1 || partyDonorStats.totalAmount !== 100000 || partyDonorStats.avgAmount !== 100000) {
    throw new Error('Party+individual donor analytics calculation mismatch');
}

const lookupFiltered = vm.runInContext("filterDonorLookup(seijishikinDonors, '支援花子', 'all', 'total_desc')", context);
if (lookupFiltered.length !== 1 || lookupFiltered[0].partyTotals.length !== 2 || lookupFiltered[0].memberTotals.length !== 2) {
    throw new Error('Donor reverse lookup filtering/aggregation failed');
}

// Check single-line #donor-lookup-table rows & Donor Detail Modal
const donorLookupTbody = vm.runInContext("document.querySelector('#donor-lookup-table tbody')", context);
const donorAllRowsHtml = (donorLookupTbody && donorLookupTbody.children)
    ? donorLookupTbody.children.map(r => r.innerHTML).join('\n')
    : '';
if (!donorAllRowsHtml.includes('donor-name-btn') || !donorAllRowsHtml.includes('2党') || !donorAllRowsHtml.includes('2名') || donorAllRowsHtml.includes('donor-chip-list')) {
    throw new Error('Donor lookup table must render 1-row summary with clickable donor-name-btn and party/member counts');
}

vm.runInContext("openDonorModal('d_test_1', '令和6年')", context);
const donorModalEl = getElement('donor-detail-modal');
if (donorModalEl.hidden !== false || donorModalEl.getAttribute('hidden') !== null) {
    throw new Error('openDonorModal should open #donor-detail-modal');
}
const donorModalBody = getElement('modal-donor-body').innerHTML;
if (!donorModalBody.includes('政党別寄附額') || !donorModalBody.includes('政治家別寄附先一覧') || !donorModalBody.includes('自民') || !donorModalBody.includes('立憲') || !donorModalBody.includes('詳細住所非表示')) {
    throw new Error('Donor detail modal must render party breakdown, politician recipient list, and privacy note');
}
vm.runInContext('closeDonorModal()', context);
if (donorModalEl.hidden !== true || donorModalEl.getAttribute('hidden') === null) {
    throw new Error('closeDonorModal should hide #donor-detail-modal');
}

vm.runInContext("openMemberModal('001', '令和6年')", context);
const modalDonorHtml = getElement('modal-member-body').innerHTML;
if (!modalDonorHtml.includes('寄附者内訳') || !modalDonorHtml.includes('支援花子') || !modalDonorHtml.includes('詳細住所非表示')) {
    throw new Error('Modal must render donor breakdown without detailed addresses');
}

vm.runInContext("handleFiscalYearChange('令和7年')", context);
if (getElement('donor-kpi-unique').textContent !== '1者' || getElement('donor-kpi-avg').textContent !== '700,000円') {
    throw new Error('Switching fiscal year to 令和7年 must switch Donor KPIs to 令和7年 data');
}
vm.runInContext("openMemberModal('001', '令和7年')", context);
if (!getElement('modal-member-body').innerHTML.includes('令和七太郎')) {
    throw new Error('Modal donor breakdown must display 令和7年 donors for 令和7年 tab');
}
console.log('9. Donor analytics, reverse lookup & modal multi-year donor checks passed!');

// 10. 4-Tab Switching (Summary / Members / Donor Analytics / Donor Lookup)
const summaryPanel = getElement('summary-tab-panel');
const membersSec = getElement('members-section');
const analyticsSec = getElement('donor-analytics-section');
const lookupSec = getElement('donor-lookup-section');
if (summaryPanel.hidden !== false || membersSec.hidden !== true || analyticsSec.hidden !== true || lookupSec.hidden !== true) {
    throw new Error('Default active tab must be summary-tab-panel with other panels hidden');
}
vm.runInContext("switchDataTab('members-section')", context);
if (summaryPanel.hidden !== true || membersSec.hidden !== false || getElement('tab-btn-members').getAttribute('aria-selected') !== 'true') {
    throw new Error('switchDataTab(members-section) failed to activate members tab');
}
vm.runInContext("switchDataTab('donor-analytics-section')", context);
if (membersSec.hidden !== true || analyticsSec.hidden !== false || lookupSec.hidden !== true || getElement('tab-btn-donor-analytics').getAttribute('aria-selected') !== 'true') {
    throw new Error('switchDataTab(donor-analytics-section) failed to activate analytics tab');
}
vm.runInContext("switchDataTab('donor-lookup-section')", context);
if (membersSec.hidden !== true || analyticsSec.hidden !== true || lookupSec.hidden !== false || getElement('tab-btn-donor-lookup').getAttribute('aria-selected') !== 'true') {
    throw new Error('switchDataTab(donor-lookup-section) failed to activate lookup tab');
}
vm.runInContext("switchDataTab('summary-tab-panel')", context);
if (summaryPanel.hidden !== false || getElement('tab-btn-summary').getAttribute('aria-selected') !== 'true') {
    throw new Error('switchDataTab(summary-tab-panel) failed to restore summary tab');
}
console.log('10. 4-tab switching checks passed!');

// 11. Donor Party Side-by-Side Comparison
vm.runInContext("handleFiscalYearChange('令和6年')", context);
const partyComp = vm.runInContext("computeDonorPartyComparison(seijishikinDonors, 'all', 'total_desc')", context);
if (!Array.isArray(partyComp) || partyComp.length !== 2) {
    throw new Error(`Expected 2 parties in comparison, got ${partyComp && partyComp.length}`);
}
if (partyComp[0].party !== '自民' || partyComp[0].totalAmount !== 600000 || partyComp[0].uniqueCount !== 2) {
    throw new Error(`Unexpected top party comparison row: ${JSON.stringify(partyComp[0])}`);
}
if (partyComp[0].typeRatios['個人'] !== 50 || partyComp[0].typeRatios['法人その他の団体'] !== 50) {
    throw new Error(`Unexpected party donor type ratios: ${JSON.stringify(partyComp[0].typeRatios)}`);
}
const partyCompByRatio = vm.runInContext("computeDonorPartyComparison(seijishikinDonors, 'all', 'indiv_ratio_desc')", context);
if (partyCompByRatio[0].indivRatio !== 100 || partyCompByRatio[1].party !== '自民' || partyCompByRatio[1].indivRatio !== 50) {
    throw new Error(`Expected 100%-individual party first then 自民(50%), got ${JSON.stringify(partyCompByRatio)}`);
}
const partyGrid = getElement('donor-party-compare-grid');
const partyGridHtml = partyGrid.children.map(c => c.innerHTML).join('\n');
if (!partyGridHtml.includes('自民') || !partyGridHtml.includes(partyComp[1].party) || !partyGridHtml.includes('donor-type-stack-track') || !partyGridHtml.includes('医師・医療')) {
    throw new Error('renderDonorPartyComparison must render party cards with type stacks and top occupations');
}

const statsWithParty = vm.runInContext("computeDonorAnalytics(seijishikinDonors, 'all', 'all', 'all')", context);
if (!Array.isArray(statsWithParty.partyOrder) || statsWithParty.partyOrder.length === 0 || !statsWithParty.occupations[0].byParty || !statsWithParty.occupations[0].amountByParty) {
    throw new Error('computeDonorAnalytics must return partyOrder, byParty, and amountByParty breakdown');
}
// Default is party color mode ('color') even without explicit select change
const occDefaultHtml = getElement('donor-occupation-chart').children.map(c => c.innerHTML).join('\n');
const legendElMock = getElement('donor-party-color-legend');
if (!occDefaultHtml.includes('party-seg') || legendElMock.hidden !== false || !legendElMock.innerHTML.includes('donor-party-legend-dot')) {
    throw new Error('Default donor analytics mode must render stacked party-seg bars and visible party legend');
}
const coloredCardClasses = getElement('donor-party-compare-grid').children.map(c => c.className).join(' ');
if (!coloredCardClasses.includes('is-party-colored')) {
    throw new Error('Default donor analytics mode must add is-party-colored class to party comparison cards');
}

// Switch metric mode to amount ('金額ベース')
vm.runInContext("document.getElementById('donor-metric-mode').value = 'amount'; renderDonorAnalytics();", context);
const occAmountHtml = getElement('donor-occupation-chart').children.map(c => c.innerHTML).join('\n');
if (!occAmountHtml.includes('500,000円') || !getElement('donor-occupation-title').textContent.includes('金額ベース')) {
    throw new Error('Amount metric mode must render yen values and update occupation title to 金額ベース');
}
const partyCompAmt = vm.runInContext("computeDonorPartyComparison(seijishikinDonors, 'all', 'total_desc', null, 'amount')", context);
if (partyCompAmt[0].typeRatios['法人その他の団体'] !== 83.3 || partyCompAmt[0].typeRatios['個人'] !== 16.7) {
    throw new Error(`Expected 自民 amount ratios 法人=83.3% / 個人=16.7%, got ${JSON.stringify(partyCompAmt[0].typeRatios)}`);
}

// Switch color mode to 'mono'
vm.runInContext("document.getElementById('donor-party-color-mode').value = 'mono'; renderDonorAnalytics();", context);
const occMonoHtml = getElement('donor-occupation-chart').children.map(c => c.innerHTML).join('\n');
if (occMonoHtml.includes('party-seg') || legendElMock.hidden !== true) {
    throw new Error('Mono mode must hide legend and render single-color bars');
}
vm.runInContext("document.getElementById('donor-party-color-mode').value = 'color'; document.getElementById('donor-metric-mode').value = 'count'; renderDonorAnalytics();", context);
const colorChecks = [
    ['自民', '#D32F2F'], ['維新', '#6FBA2C'], ['国民', '#FBC02D'],
    ['公明', '#F48FB1'], ['立憲', '#1565C0'], ['参政', '#EF6C00'],
    ['民主改革の会', '#5C6BC0'], ['みらい', '#00BFA5'], ['共産', '#8E24AA'],
    ['いのち', '#D81B60'], ['社民', '#29B6F6'], ['保守', '#1A237E'],
    ['中道', '#607D8B']
];
colorChecks.forEach(([p, hex]) => {
    const got = vm.runInContext(`getPartyColor('${p}')`, context);
    if (got !== hex) {
        throw new Error(`Expected getPartyColor('${p}') === '${hex}', got '${got}'`);
    }
});
console.log('11. Donor party side-by-side comparison, metric mode & party color mode checks passed!');

// 12. URL parameter restore, real-time URL sync, share copy & toast checks (Drop 52)
vm.runInContext("restoreStateFromUrl('?member=001');", context);
if (getElement('member-detail-modal').hidden !== false) {
    throw new Error('Expected member-detail-modal to open when ?member=001 is restored');
}
if (!globalMock.document.title.includes('逢沢')) {
    throw new Error(`Expected document.title to include member name, got '${globalMock.document.title}'`);
}
const memberShareUrl = vm.runInContext("buildShareUrl();", context);
if (!memberShareUrl.includes('member=001')) {
    throw new Error(`Expected buildShareUrl() to include member=001, got '${memberShareUrl}'`);
}
if (!getElement('modal-member-footer').innerHTML.includes('modal-share-btn')) {
    throw new Error('Expected modal-member-footer to include .modal-share-btn');
}
vm.runInContext("closeMemberModal();", context);
const afterCloseUrl = vm.runInContext("buildShareUrl();", context);
if (afterCloseUrl.includes('member=001')) {
    throw new Error(`Expected member=001 to be removed after closeMemberModal(), got '${afterCloseUrl}'`);
}

vm.runInContext("restoreStateFromUrl('?tab=members&house=衆議院&party=自民&sort=age&dir=desc');", context);
if (getElement('members-section').hidden !== false || getElement('summary-tab-panel').hidden !== true) {
    throw new Error('Expected members tab to be active after ?tab=members restore');
}
if (getElement('filter-house').value !== '衆議院' || getElement('filter-party').value !== '自民') {
    throw new Error('Expected house=衆議院 & party=自民 filters to be restored');
}
const sortAfterRestore = vm.runInContext('currentSort', context);
if (sortAfterRestore.field !== 'age' || sortAfterRestore.direction !== -1) {
    throw new Error(`Expected sort age desc (-1), got ${JSON.stringify(sortAfterRestore)}`);
}

vm.runInContext("restoreStateFromUrl('?tab=donor-analytics&d_scope=party&d_val=自民&d_metric=amount');", context);
if (getElement('donor-analytics-section').hidden !== false) {
    throw new Error('Expected donor-analytics tab to be active after restore');
}
if (getElement('donor-scope-type').value !== 'party' || getElement('donor-scope-value').value !== '自民' || getElement('donor-metric-mode').value !== 'amount') {
    throw new Error('Expected donor-analytics scope/val/metric parameters to be restored');
}

vm.runInContext("copyShareUrl();", context);
if (!copiedClipboardText.includes('tab=donor-analytics') || !copiedClipboardText.includes('d_scope=party') || !copiedClipboardText.includes('d_metric=amount')) {
    throw new Error(`Expected clipboard URL to preserve state params, got '${copiedClipboardText}'`);
}
const toastEl = getElement('share-toast');
if (toastEl.hidden !== false || !toastEl.textContent.includes('コピー')) {
    throw new Error('Expected share-toast to become visible with copy confirmation text');
}

// Initial boot guard check: location.search must not be stripped by setupDataTabs() before fetchData() restores it
globalMock.location.search = '?member=001';
globalMock.location.href = 'https://m03k0103.github.io/Giin/?member=001';
vm.runInContext("hasInitializedUrlSync = false; setupDataTabs(); fetchData();", context);
if (getElement('member-detail-modal').hidden !== false || !globalMock.location.search.includes('member=001')) {
    throw new Error(`Expected initial load to preserve and restore ?member=001, got search='${globalMock.location.search}'`);
}
console.log('12. URL parameter restore, real-time URL sync, share copy & toast checks passed!');

console.log('\nALL DROP 22, DROP 25, DROP 27, DROP 28, DROP 30, DROP 32, DROP 37, DROP 38, DROP 39, DROP 52 & TAB UNIT CHECKS PASSED SUCCESSFULLY!');
