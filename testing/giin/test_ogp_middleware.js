const assert = require('assert');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

class MockHTMLRewriter {
    constructor() {
        this.handlers = [];
    }

    on(selector, handler) {
        this.handlers.push({ selector, handler });
        return this;
    }

    async transform(response) {
        let html = await response.text();
        for (const { selector, handler } of this.handlers) {
            if (selector === 'title' && handler.element) {
                let inner = '';
                handler.element({
                    setInnerContent(val) {
                        inner = String(val);
                    }
                });
                html = html.replace(/<title>[\s\S]*?<\/title>/i, `<title>${inner}</title>`);
            } else {
                const matchAttr = selector.match(/^meta\[(name|property)="([^"]+)"\]$/);
                if (matchAttr && handler.element) {
                    const attrKey = matchAttr[1];
                    const attrVal = matchAttr[2];
                    let newContent = '';
                    handler.element({
                        setAttribute(k, v) {
                            if (k === 'content') newContent = String(v);
                        }
                    });
                    const re = new RegExp(`(<meta\\s+${attrKey}="${attrVal}"\\s+content=")[^"]*("\\s*>)`, 'i');
                    html = html.replace(re, `$1${newContent}$2`);
                }
            }
        }
        return new Response(html, {
            status: response.status,
            headers: { 'content-type': 'text/html; charset=utf-8' }
        });
    }
}

async function run() {
    global.HTMLRewriter = MockHTMLRewriter;

    const middlewareUrl = pathToFileURL(path.join(__dirname, '..', '..', 'functions', '_middleware.js')).href;
    const mod = await import(middlewareUrl);

    // 1. Crawler UA detection
    assert.strictEqual(mod.isSocialCrawler('Twitterbot/1.0'), true);
    assert.strictEqual(mod.isSocialCrawler('facebookexternalhit/1.1'), true);
    assert.strictEqual(mod.isSocialCrawler('Mozilla/5.0 (compatible; note-crawler/1.0)'), true);
    assert.strictEqual(mod.isSocialCrawler('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/156.0.0.0'), false);

    // 2. parseMembersFromDataJs
    const dataJsText = fs.readFileSync(path.join(__dirname, '..', '..', 'data.js'), 'utf8');
    const members = mod.parseMembersFromDataJs(dataJsText);
    assert(members.length >= 700, 'Expected >= 700 members parsed from data.js');

    // 3. buildDynamicOgpMeta for member
    const memberMeta = mod.buildDynamicOgpMeta('https://example.pages.dev/?member=001', members);
    assert(memberMeta.title.includes('逢沢'), `Expected member name in title, got ${memberMeta.title}`);
    assert(memberMeta.description.includes('衆議院'), `Expected house in description, got ${memberMeta.description}`);

    // 4. buildDynamicOgpMeta for filtered list
    const listMeta = mod.buildDynamicOgpMeta('https://example.pages.dev/?tab=members&house=衆議院&party=自民', members);
    assert(listMeta.title.includes('衆議院・自民'), `Expected filter label in title, got ${listMeta.title}`);

    // 5. onRequest middleware end-to-end with Twitterbot + ?member=001
    const baseHtml = fs.readFileSync(path.join(__dirname, '..', '..', 'index.html'), 'utf8');
    const makeContext = (urlStr, ua) => ({
        request: new Request(urlStr, { headers: { 'user-agent': ua } }),
        env: {
            ASSETS: {
                fetch: async (assetUrl) => {
                    if (String(assetUrl).endsWith('/data.js')) {
                        return new Response(dataJsText, { status: 200, headers: { 'content-type': 'application/javascript' } });
                    }
                    return new Response('Not Found', { status: 404 });
                }
            }
        },
        next: async () => new Response(baseHtml, { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } })
    });

    const botRes = await mod.onRequest(makeContext('https://example.pages.dev/?member=001', 'Twitterbot/1.0'));
    const botHtml = await botRes.text();
    assert(botHtml.includes('<meta property="og:title" content="逢沢'), 'Expected rewritten og:title for Twitterbot');
    assert(botHtml.includes('<meta name="twitter:title" content="逢沢'), 'Expected rewritten twitter:title for Twitterbot');
    assert(botHtml.includes('<meta property="og:url" content="https://example.pages.dev/?member=001">'), 'Expected rewritten og:url');

    // 6. Regular browser pass-through & pages.dev X-Robots-Tag check
    const userRes = await mod.onRequest(makeContext('https://giin.sibw.dev/?member=001', 'Mozilla/5.0 Chrome/156.0.0.0'));
    const userHtml = await userRes.text();
    assert(userHtml.includes('<meta property="og:title" content="国会議員 属性データ可視化ダッシュボード | Giin">'), 'Expected static og:title for regular browser');
    assert.strictEqual(userRes.headers.get('X-Robots-Tag'), null, 'Custom domain must not receive noindex header');

    const pagesDevRes = await mod.onRequest(makeContext('https://giin-52u.pages.dev/', 'Mozilla/5.0 Chrome/156.0.0.0'));
    assert.strictEqual(pagesDevRes.headers.get('X-Robots-Tag'), 'noindex, nofollow', 'pages.dev must receive X-Robots-Tag: noindex, nofollow');

    const pagesDevBotRes = await mod.onRequest(makeContext('https://giin-52u.pages.dev/?member=001', 'Twitterbot/1.0'));
    assert.strictEqual(pagesDevBotRes.headers.get('X-Robots-Tag'), 'noindex, nofollow', 'pages.dev bot response must also receive X-Robots-Tag');

    console.log('ALL OGP MIDDLEWARE TESTS PASSED!');
}

run().catch((err) => {
    console.error(err);
    process.exit(1);
});
