/**
 * Cloudflare Pages Functions 動的 OGP メタタグ書き換えミドルウェア
 *
 * SNSクローラ（Twitterbot / facebookexternalhit / note / Slackbot / Discordbot / LINE 等）が
 * クエリパラメータ付きURLでアクセスした際、HTMLRewriter を用いて <title>, og:title, og:description,
 * og:url, twitter:title, twitter:description を動的に書き換えて返却する。
 * 外部依存や日本語フォントバンドルを持たない軽量実装。
 */

const DEFAULT_SITE_TITLE = '日本の国会議員 属性データ可視化ダッシュボード';
const DEFAULT_TITLE = '国会議員 属性データ可視化ダッシュボード | Giin';
const DEFAULT_DESCRIPTION = '衆参全議員の年齢・会派・性別・出身地・出身校・政治資金収支報告書データを公的一次情報源とWikipedia/Wikidataから集約・可視化するダッシュボード。';

const CRAWLER_UA_RE = /Twitterbot|facebookexternalhit|Facebot|Slackbot|Discordbot|Line|LINE|note|Hatena|LinkedInBot|WhatsApp|TelegramBot|Pinterest|Embedly|Applebot|bingbot|Googlebot|DuckDuckBot/i;

export function isSocialCrawler(userAgent) {
    return CRAWLER_UA_RE.test(String(userAgent || ''));
}

export function parseMembersFromDataJs(rawText) {
    if (!rawText || typeof rawText !== 'string') return [];
    const match = rawText.match(/window\.DIET_DATA\s*=\s*(\{[\s\S]*\});?\s*$/);
    if (!match) return [];
    try {
        const parsed = JSON.parse(match[1]);
        return Array.isArray(parsed.members) ? parsed.members : [];
    } catch (e) {
        return [];
    }
}

export function buildDynamicOgpMeta(urlInput, members = []) {
    const urlObj = (urlInput instanceof URL) ? urlInput : new URL(String(urlInput));
    const params = urlObj.searchParams;
    const canonicalUrl = urlObj.toString();

    const memberId = params.get('member');
    if (memberId) {
        const target = (members || []).find(m => String(m.id) === String(memberId));
        if (target) {
            const cleanName = String(target.name || '').replace(/\s+/g, ' ').trim();
            const attrs = [target.house, target.party].filter(Boolean).join('・');
            const title = attrs
                ? `${cleanName}（${attrs}） | ${DEFAULT_SITE_TITLE}`
                : `${cleanName} | ${DEFAULT_SITE_TITLE}`;
            const details = [];
            if (target.elections) details.push(`当選${target.elections}回`);
            if (target.birthdate) details.push(`生年月日: ${target.birthdate}`);
            if (target.birthplace && target.birthplace !== '不明') details.push(`出身地: ${target.birthplace}`);
            if (target.school && target.school !== '不明') details.push(`出身校: ${target.school}`);
            const description = details.length > 0
                ? `${cleanName}（${attrs || '国会議員'}）の属性・政治資金収支データ。${details.join(' / ')}`
                : `${cleanName}（${attrs || '国会議員'}）の属性データ・政治資金収支報告書の詳細。`;
            return { title, description, url: canonicalUrl };
        }
    }

    const tab = params.get('tab') || 'summary';
    const party = params.get('party');
    const house = params.get('house');
    const birthplace = params.get('birthplace');
    const school = params.get('school');
    const fy = params.get('fy');

    if (tab === 'members') {
        const filters = [];
        if (house && house !== 'all') filters.push(house);
        if (party && party !== 'all') filters.push(party);
        if (birthplace && birthplace !== 'all') filters.push(`${birthplace}出身`);
        if (school && school !== 'all') filters.push(school);
        if (fy) filters.push(`${fy}分`);

        if (filters.length > 0) {
            const label = filters.join('・');
            return {
                title: `議員一覧（${label}） | ${DEFAULT_SITE_TITLE}`,
                description: `${label}に該当する国会議員の年齢・当選回数・出身地・出身校・政治資金収支データの一覧。`,
                url: canonicalUrl
            };
        }
        return {
            title: `議員 個別リスト | ${DEFAULT_SITE_TITLE}`,
            description: '衆参全議員の属性（年齢・会派・性別・出身地・出身校）および政治資金収支データを検索・比較できる個別一覧。',
            url: canonicalUrl
        };
    }

    if (tab === 'donor-analytics') {
        const scope = params.get('d_scope');
        const val = params.get('d_val');
        const metric = params.get('d_metric') === 'amount' ? '金額ベース' : '人数ベース';
        if (scope === 'party' && val && val !== 'all') {
            return {
                title: `寄附者分析（${val}） | ${DEFAULT_SITE_TITLE}`,
                description: `${val}に対する政治資金寄附者（個人・法人・政治団体）の職業別・都道府県別傾向（${metric}）。`,
                url: canonicalUrl
            };
        }
        if (scope === 'member' && val && val !== 'all') {
            const target = (members || []).find(m => String(m.id) === String(val));
            const mName = target ? String(target.name || '').replace(/\s+/g, ' ').trim() : `ID:${val}`;
            return {
                title: `寄附者分析（${mName}） | ${DEFAULT_SITE_TITLE}`,
                description: `${mName}の関係政治団体への寄附者内訳（職業別・都道府県別構成比・${metric}）。`,
                url: canonicalUrl
            };
        }
        return {
            title: `政治資金 寄附者分析 | ${DEFAULT_SITE_TITLE}`,
            description: `国会議員関係政治団体の寄附者（個人・法人・政治団体）における職業・都道府県・政党別傾向を${metric}で可視化。`,
            url: canonicalUrl
        };
    }

    const bpHouse = params.get('bp_house');
    const genHouse = params.get('gen_house');
    if ((bpHouse && bpHouse !== 'all') || (genHouse && genHouse !== 'all')) {
        const hLabel = (bpHouse && bpHouse !== 'all') ? bpHouse : genHouse;
        return {
            title: `${hLabel} 年齢・出身地・年代別サマリー | ${DEFAULT_SITE_TITLE}`,
            description: `${hLabel}の最新年齢統計・会派別構成・出身地別分布・年代別分布ダッシュボード。`,
            url: canonicalUrl
        };
    }

    return {
        title: DEFAULT_TITLE,
        description: DEFAULT_DESCRIPTION,
        url: canonicalUrl
    };
}

function withNoIndexIfPagesDev(response, isPagesDev) {
    if (!isPagesDev) return response;
    const wrapped = new Response(response.body, response);
    wrapped.headers.set('X-Robots-Tag', 'noindex, nofollow');
    return wrapped;
}

export async function onRequest(context) {
    const request = context.request;
    const url = new URL(request.url);
    const isPagesDev = url.hostname.endsWith('.pages.dev');
    const hasMeaningfulQuery = Array.from(url.searchParams.keys()).some(k => k !== '_og_preview');

    if (!hasMeaningfulQuery) {
        return withNoIndexIfPagesDev(await context.next(), isPagesDev);
    }

    const userAgent = request.headers.get('user-agent') || '';
    const isPreview = url.searchParams.has('_og_preview');
    if (!isSocialCrawler(userAgent) && !isPreview) {
        return withNoIndexIfPagesDev(await context.next(), isPagesDev);
    }

    const response = await context.next();
    const contentType = response.headers.get('content-type') || '';
    if (!contentType.includes('text/html') || typeof HTMLRewriter === 'undefined') {
        return withNoIndexIfPagesDev(response, isPagesDev);
    }

    let members = [];
    const needsMemberLookup = Boolean(
        url.searchParams.get('member') ||
        (url.searchParams.get('tab') === 'donor-analytics' && url.searchParams.get('d_scope') === 'member')
    );

    if (needsMemberLookup && context.env && context.env.ASSETS && typeof context.env.ASSETS.fetch === 'function') {
        try {
            const dataRes = await context.env.ASSETS.fetch(new URL('/data.js', url.origin));
            if (dataRes && dataRes.ok) {
                const rawText = await dataRes.text();
                members = parseMembersFromDataJs(rawText);
            }
        } catch (e) {
            members = [];
        }
    }

    const meta = buildDynamicOgpMeta(url, members);

    const transformed = await new HTMLRewriter()
        .on('title', {
            element(el) {
                el.setInnerContent(meta.title);
            }
        })
        .on('meta[name="description"]', {
            element(el) {
                el.setAttribute('content', meta.description);
            }
        })
        .on('meta[property="og:title"]', {
            element(el) {
                el.setAttribute('content', meta.title);
            }
        })
        .on('meta[property="og:description"]', {
            element(el) {
                el.setAttribute('content', meta.description);
            }
        })
        .on('meta[property="og:url"]', {
            element(el) {
                el.setAttribute('content', meta.url);
            }
        })
        .on('meta[name="twitter:title"]', {
            element(el) {
                el.setAttribute('content', meta.title);
            }
        })
        .on('meta[name="twitter:description"]', {
            element(el) {
                el.setAttribute('content', meta.description);
            }
        })
        .transform(response);

    return withNoIndexIfPagesDev(transformed, isPagesDev);
}
