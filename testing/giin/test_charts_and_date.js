const fs = require('fs');
const vm = require('vm');

// 簡易DOMモック
class ElementMock {
    constructor(id = '', tagName = 'div') {
        this.id = id;
        this.tagName = tagName;
        this.value = 'all';
        this._innerHTML = '';
        this.textContent = '';
        this.style = {};
        this.className = '';
        this.children = [];
        this.listeners = {};
    }

    get innerHTML() {
        return this._innerHTML;
    }

    set innerHTML(val) {
        this._innerHTML = val;
        if (val === '') {
            this.children = [];
        }
    }

    addEventListener(event, fn) {
        if (!this.listeners[event]) this.listeners[event] = [];
        this.listeners[event].push(fn);
    }

    trigger(event) {
        if (this.listeners[event]) {
            this.listeners[event].forEach(fn => fn());
        }
    }

    appendChild(child) {
        if (child.tagName === 'fragment') {
            this.children.push(...child.children);
            child.children = [];
        } else {
            this.children.push(child);
        }
    }
}

const elements = {};
function getElement(id) {
    if (!elements[id]) {
        elements[id] = new ElementMock(id);
    }
    return elements[id];
}

const domContentLoadedCallbacks = [];

const globalMock = {
    document: {
        getElementById: (id) => getElement(id),
        querySelector: (sel) => new ElementMock(),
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
    console: console
};

const dataJs = fs.readFileSync('data.js', 'utf8');
eval(dataJs.replace('window.DIET_DATA', 'globalMock.window.DIET_DATA'));

const appJs = fs.readFileSync('app.js', 'utf8');
const context = vm.createContext({
    ...globalMock,
    window: globalMock.window,
    document: globalMock.document
});
vm.runInContext(appJs, context);

domContentLoadedCallbacks.forEach(fn => fn());

// 初期値セット (index.html のデフォルトと一致)
getElement('birthplace-house-filter').value = 'all';
getElement('birthplace-gender-mode').value = 'color';
getElement('birthplace-sort').value = 'geo';
getElement('birthplace-display-mode').value = 'nonzero';

getElement('generation-house-filter').value = 'all';
getElement('generation-gender-mode').value = 'color';
getElement('generation-sort').value = 'age_asc';

function assert(cond, msg) {
    if (!cond) {
        throw new Error(msg);
    }
}

function getLabel(row) {
    const m = row.innerHTML.match(/bar-label">(.*?)<\/div>/);
    return m ? m[1] : '';
}

function getCount(row) {
    const m = row.innerHTML.match(/bar-count">(\d+)名<\/span>/);
    assert(m !== null, `bar-count missing in row: ${row.innerHTML}`);
    return parseInt(m[1], 10);
}

function getFemaleRatio(row) {
    const m = row.innerHTML.match(/bar-female-badge[^>]*>女性比率\s*([^<]+)<\/span>/);
    assert(m !== null, `bar-female-badge missing in row: ${row.innerHTML}`);
    const val = m[1].trim();
    if (val === '-') return -1;
    return parseFloat(val.replace('%', ''));
}

function assertDescending(values, label) {
    for (let i = 1; i < values.length; i++) {
        assert(
            values[i - 1] >= values[i],
            `${label} is not descending at index ${i}: ${values[i - 1]} < ${values[i]} (${JSON.stringify(values)})`
        );
    }
}

context.fetchData().then(() => {
    // 1. 当日時点ヘッダー日付チェック
    const header = getElement('last-updated-text');
    const now = new Date();
    const expectedDate = `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日時点`;
    assert(
        header.textContent.includes(expectedDate),
        `Expected header to include ${expectedDate}, got ${header.textContent}`
    );

    // 2. 年代別チャートテスト (初期状態 / mono / 議院フィルタ / ソート順アサーション)
    const genChart = getElement('generation-chart');
    const genLegend = getElement('generation-legend');
    assert(genChart.children.length === 7, `Expected 7 generation rows, got ${genChart.children.length}`);
    genChart.children.forEach(row => {
        assert(row.innerHTML.includes('bar-female-badge'), 'bar-female-badge missing in generation color row');
    });

    getElement('generation-gender-mode').value = 'mono';
    context.renderGenerationChart();
    assert(genLegend.style.display === 'none', 'Generation legend should be none in mono mode');
    genChart.children.forEach(row => {
        assert(row.innerHTML.includes('bar-female-badge'), 'bar-female-badge missing in generation mono row');
    });

    getElement('generation-house-filter').value = '衆議院';
    getElement('generation-gender-mode').value = 'color';
    context.renderGenerationChart();
    assert(getElement('generation-chart-summary').textContent.includes('衆議院'), 'Summary should include 衆議院');

    getElement('generation-house-filter').value = '参議院';
    getElement('generation-sort').value = 'female_desc';
    context.renderGenerationChart();
    assert(getElement('generation-chart-summary').textContent.includes('参議院'), 'Summary should include 参議院');
    assertDescending(genChart.children.map(getFemaleRatio), 'Generation Sangiin female_desc');

    getElement('generation-house-filter').value = 'all';
    getElement('generation-sort').value = 'count_desc';
    context.renderGenerationChart();
    assertDescending(genChart.children.map(getCount), 'Generation count_desc');

    getElement('generation-sort').value = 'age_desc';
    context.renderGenerationChart();
    const ageLabels = genChart.children.map(getLabel);
    assert(
        JSON.stringify(ageLabels) === JSON.stringify(['80代', '70代', '60代', '50代', '40代', '30代', '20代']),
        `Unexpected age_desc order: ${JSON.stringify(ageLabels)}`
    );

    getElement('generation-sort').value = 'female_desc';
    context.renderGenerationChart();
    assertDescending(genChart.children.map(getFemaleRatio), 'Generation all female_desc');

    // 3. 出身地別チャートテスト (geo+nonzero / all=48行 / mono / female_desc / 議院フィルタ)
    const bpChart = getElement('birthplace-chart');
    const bpLegend = getElement('birthplace-legend');
    assert(bpLegend.style.display === 'flex', 'Birthplace legend should be flex in color mode');

    const defaultLabels = bpChart.children.map(getLabel);
    assert(defaultLabels[0] === '北海道', `Expected first region 北海道, got ${defaultLabels[0]}`);
    assert(defaultLabels[defaultLabels.length - 1] === '日本国外', `Expected last region 日本国外, got ${defaultLabels[defaultLabels.length - 1]}`);
    assert(!defaultLabels.includes('外国') && !defaultLabels.includes('不明'), 'Default chart must not contain 外国 or 不明');
    bpChart.children.slice(0, 5).forEach(row => {
        assert(row.innerHTML.includes('bar-female-badge'), 'Birthplace female badge missing');
        assert(row.innerHTML.includes('bar-fill male') || row.innerHTML.includes('bar-fill female'), 'Birthplace stacked bar fill missing');
    });

    getElement('birthplace-display-mode').value = 'all';
    context.renderBirthplaceChart();
    const allLabels = bpChart.children.map(getLabel);
    assert(allLabels.length === 48, `Expected 48 rows in all mode, got ${allLabels.length}`);
    assert(allLabels[allLabels.length - 1] === '日本国外', `Expected last row 日本国外 in all mode, got ${allLabels[allLabels.length - 1]}`);
    assert(!allLabels.includes('外国') && !allLabels.includes('不明'), 'All mode chart must not contain 外国 or 不明');

    getElement('birthplace-display-mode').value = 'top20';
    getElement('birthplace-sort').value = 'count_desc';
    getElement('birthplace-gender-mode').value = 'mono';
    context.renderBirthplaceChart();
    assert(bpLegend.style.display === 'none', 'Birthplace legend should be none in mono mode');
    assert(bpChart.children.length === 20, `Expected 20 rows in top20 mode, got ${bpChart.children.length}`);
    assertDescending(bpChart.children.map(getCount), 'Birthplace top20 count_desc');

    getElement('birthplace-gender-mode').value = 'color';
    getElement('birthplace-sort').value = 'female_desc';
    context.renderBirthplaceChart();
    assertDescending(bpChart.children.map(getFemaleRatio), 'Birthplace female_desc');

    getElement('birthplace-house-filter').value = '参議院';
    context.renderBirthplaceChart();
    assert(getElement('birthplace-chart-summary').textContent.includes('参議院'), 'Birthplace summary should include 参議院');
    assertDescending(bpChart.children.map(getFemaleRatio), 'Birthplace Sangiin female_desc');

    console.log('ALL CHARTS AND DATE TESTS PASSED SUCCESSFULLY!');
}).catch(err => {
    console.error('Test failed:', err);
    process.exit(1);
});
