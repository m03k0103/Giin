# -*- coding: utf-8 -*-
"""
member_name_db.py - 国会議員 名寄せマスターデータベース構築・検索モジュール

data.js に登録されている全衆参国会議員のID・公式表記名・ふりがな・異体字表記・
名寄せ用通称名/ひらがな（aliases）を一元管理するデータベース（member_name_db.json）を
生成・更新・検索する。
"""

import argparse
import itertools
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta

# Windows環境におけるコンソール文字化け（CP932 / UTF-8）対策
if sys.platform == 'win32':
    if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    if sys.stderr and hasattr(sys.stderr, 'reconfigure'):
        try:
            sys.stderr.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_JS_PATH = os.path.join(_REPO_ROOT, 'data.js')
DEFAULT_DB_PATH = os.path.join(_REPO_ROOT, 'data', 'giin', 'member_name_db.json')

# 単文字の異体字・旧字体双方向マップを構築
_VARIANT_GROUPS_SINGLE = [
    ('﨑', '崎'),
    ('髙', '高'),
    ('齋', '斎', '斉', '齊'),
    ('澤', '沢'),
    ('邊', '邉', '辺'),
    ('廣', '広'),
    ('櫻', '桜'),
    ('國', '国'),
    ('嶋', '島', '嶌'),
    ('濱', '浜', '濵'),
    ('澁', '渋'),
    ('條', '条'),
    ('眞', '真'),
    ('榮', '栄'),
    ('惠', '恵'),
    ('實', '実'),
    ('學', '学'),
    ('萬', '万'),
    ('與', '与'),
    ('德', '徳'),
    ('栁', '柳'),
    ('冨', '富'),
    ('吉', '𠮷'),
    ('塚', '塚'),
    ('藏', '蔵'),
    ('龍', '竜'),
    ('關', '関'),
    ('亞', '亜'),
    ('壽', '寿'),
    ('瀨', '瀬'),
    ('彌', '弥'),
    ('禮', '礼'),
    ('鐵', '鉄'),
    ('黑', '黒'),
    ('福', '福'),
    ('神', '神'),
    ('祥', '祥'),
    ('羽', '羽'),
    ('鷗', '鴎'),
    ('堯', '尭'),
    ('遙', '遥'),
    ('朗', '朗'),
    ('隆', '隆'),
    ('郎', '郎'),
    ('都', '都'),
    ('響', '響'),
    ('海', '海'),
    ('渚', '渚'),
    ('琢', '琢'),
    ('社', '社'),
    ('視', '視'),
    ('祖', '祖'),
    ('祝', '祝'),
    ('道', '辶'),
    ('飯', '飯'),
    ('飼', '飼'),
    ('館', '館'),
    ('鶴', '鶴'),
    ('増', '增'),
    ('寛', '寬'),
    ('慎', '愼'),
    ('恒', '恆'),
    ('教', '敎'),
    ('晴', '晴'),
    ('曽', '曾'),
    ('横', '橫'),
    ('歩', '步'),
    ('清', '淸'),
    ('渉', '涉'),
    ('温', '溫'),
    ('緑', '綠'),
    ('緒', '緖'),
    ('縁', '緣'),
    ('繁', '繁'),
    ('薫', '薰'),
    ('賴', '頼'),
    ('青', '靑'),
    ('靖', '靖'),
    ('靜', '静'),
    ('類', '類'),
    ('難', '難'),
    ('彦', '彥'),
    ('敏', '敏'),
    ('梅', '梅'),
    ('精', '精'),
    ('宅', '宅'),
    ('檜', '桧'),
    ('聰', '聡'),
    ('峯', '峰'),
    ('巖', '巌'),
    ('晃', '晄'),
    ('祐', '祐'),
]

CHAR_VARIANTS = {}
for group in _VARIANT_GROUPS_SINGLE:
    merged = set(group)
    for ch in group:
        if ch in CHAR_VARIANTS:
            merged |= set(CHAR_VARIANTS[ch])
    ordered = tuple(sorted(merged))
    for ch in ordered:
        CHAR_VARIANTS[ch] = ordered

# member_id ごとの既知の戸籍名・通称名・ひらがな/漢字表記エイリアス
DEFAULT_KNOWN_ALIASES = {
    '018': ['阿部俊子', 'あべとしこ'],
    '021': ['安藤高夫', 'あんどうたかお'],
    '070': ['井之上智子', 'うきしまともこ'],
    '080': ['英利アリフェヤー'],
    '131': ['川崎秀人', 'かわさきひでと'],
    '392': ['大塚珠代', 'まるかわたまよ'],
    '420': ['森千里', 'もりしたちさと'],
    '424': ['保岡広武'],
    '504': ['犬童周作', 'いんどうしゅうさく'],
    '507': ['上野蛍', 'うえのほたる'],
    '537': ['釜萢敏', 'かまやちさとし'],
    '555': ['郡山玲', 'こおりやまりょう'],
    '565': ['小鑓隆史', 'こやりたかし'],
    '586': ['橋本英子', '自見英子', 'じみはなこ'],
    '608': ['田村麻美', 'たむらまみ'],
    '617': ['土肥理緒', 'とものうりお'],
    '619': ['下村清', 'なかじょうきよし'],
    '624': ['永江孝子', 'ながえたかこ'],
    '635': ['石﨑聖子', '石崎聖子', 'はしもとせいこ'],
    '653': ['福島瑞穂', 'ふくしまみずほ'],
    '679': ['三原順子', 'みはらじゅんこ'],
    '687': ['三好雅子', '森雅子', 'もりまさこ'],
    '688': ['森裕子', 'もりゆうこ'],
    '694': ['小川惠里子', '小川恵里子', 'やまたにえりこ'],
}


def atomic_write_json(filepath, data):
    """一時ファイル経由で JSON をアトミック保存する（Windows ファイルロックリトライ付き）。"""
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    tmp_path = filepath + '.tmp'
    content = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    with open(tmp_path, 'w', encoding='utf-8') as f:
        f.write(content)

    last_err = None
    for attempt in range(5):
        try:
            os.replace(tmp_path, filepath)
            return True
        except PermissionError as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))
        except OSError as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))

    if os.path.exists(tmp_path):
        try:
            os.remove(tmp_path)
        except Exception:
            pass
    if last_err:
        raise last_err
    return False


def load_diet_members(data_js_path=DEFAULT_DATA_JS_PATH):
    """data.js から国会議員一覧を読み込む。"""
    with open(data_js_path, 'r', encoding='utf-8') as f:
        content = f.read().strip()
    prefix = 'window.DIET_DATA = '
    if content.startswith(prefix):
        content = content[len(prefix):].strip()
    if content.endswith(';'):
        content = content[:-1].strip()
    data = json.loads(content)
    return data.get('members', [])


def normalize_name(name):
    """NFKC 正規化を行い、全角・半角空白および不可分空白を除去する。"""
    if not name:
        return ''
    text = unicodedata.normalize('NFKC', str(name))
    text = re.sub(r'[\s\u3000\xa0]+', '', text)
    return text.strip()


def normalize_furigana(furigana):
    """ふりがなを NFKC 正規化し、カタカナをひらがなへ統一し、空白を除去する。"""
    text = normalize_name(furigana)
    # カタカナ（ァ-ヶ）をひらがな（ぁ-ゖ）に変換
    chars = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            chars.append(chr(code - 0x60))
        else:
            chars.append(ch)
    return ''.join(chars)


def generate_variant_names(name, max_variants=64):
    """
    異体字・旧字体マップを用いて表記ゆれ候補リストを生成する。
    元の正規化文字列自身は除き、ユニークな候補リストを返す。
    """
    base = normalize_name(name)
    if not base:
        return []

    positions = []
    for idx, ch in enumerate(base):
        alts = CHAR_VARIANTS.get(ch)
        if alts and len(alts) > 1:
            positions.append((idx, [c for c in alts if c != ch]))

    if not positions:
        return []

    variants = set()
    # 1文字ずつ置換
    for idx, alt_chars in positions:
        for alt_ch in alt_chars:
            v = base[:idx] + alt_ch + base[idx + 1:]
            if v != base:
                variants.add(v)

    # 複数文字の組み合わせ置換（組合せ数が大きくなりすぎない範囲）
    if len(positions) > 1:
        options_per_pos = [[base[idx]] + alts for idx, alts in positions]
        total_comb = 1
        for opt in options_per_pos:
            total_comb *= len(opt)
        if total_comb <= max_variants:
            for combo in itertools.product(*options_per_pos):
                chars = list(base)
                for (idx, _), chosen in zip(positions, combo):
                    chars[idx] = chosen
                v = ''.join(chars)
                if v != base:
                    variants.add(v)
        else:
            # すべてを最初の代表異体字に一括寄せた形を追加
            chars = list(base)
            for idx, alts in positions:
                chars[idx] = alts[0]
            v = ''.join(chars)
            if v != base:
                variants.add(v)

    # 辺 <-> 邊 <-> 邉 かつ 渡邊 <-> 渡辺 など自然に出る
    return sorted(variants)


def _match_priority(match_type):
    order = {
        'official_name': 0,
        'alias': 1,
        'variant_name': 2,
        'alias_variant': 3,
        'furigana': 4,
    }
    return order.get(match_type, 99)


def _register_index_entry(index_dict, key, member_entry, match_type):
    """lookup_index へエントリを登録する。同姓同名衝突時は ambiguous 管理を行う。"""
    if not key:
        return
    item = {
        'id': member_entry['id'],
        'house': member_entry['house'],
        'official_name': member_entry['official_name'],
        'match_type': match_type,
    }
    existing = index_dict.get(key)
    if existing is None:
        index_dict[key] = item
        return

    if existing.get('ambiguous'):
        candidates = existing['candidates']
        for c in candidates:
            if c['id'] == item['id']:
                if _match_priority(match_type) < _match_priority(c['match_type']):
                    c['match_type'] = match_type
                return
        candidates.append(item)
    else:
        if existing['id'] == item['id']:
            if _match_priority(match_type) < _match_priority(existing['match_type']):
                existing['match_type'] = match_type
            return
        index_dict[key] = {
            'ambiguous': True,
            'candidates': [existing, item],
        }


def build_member_name_db_payload(
    members_raw,
    *,
    existing_aliases_by_id=None,
    extra_aliases=None,
    source_label='data.js',
    last_updated=None,
):
    """議員リストとエイリアス辞書から member_name_db 互換辞書（members + lookup_index）を構築する。"""
    existing_aliases_by_id = existing_aliases_by_id or {}
    db_members = []
    lookup_index = {}

    for m in members_raw:
        mid = str(m.get('id', ''))
        house = m.get('house', '')
        official_name = (m.get('name', '') or '').strip()
        furigana = (m.get('furigana', '') or '').strip()
        norm_name = normalize_name(official_name)
        norm_furi = normalize_furigana(furigana)
        variants = generate_variant_names(norm_name)

        # aliases を非破壊マージ（順序保持・重複除去）
        merged_aliases = []
        seen_alias_norm = {norm_name}

        def add_alias(a):
            if not a:
                return
            an = normalize_name(a)
            if not an or an in seen_alias_norm:
                return
            seen_alias_norm.add(an)
            merged_aliases.append(an)

        for a in existing_aliases_by_id.get(mid, []):
            add_alias(a)
        for a in DEFAULT_KNOWN_ALIASES.get(mid, []):
            add_alias(a)
        if extra_aliases and mid in extra_aliases:
            for a in extra_aliases[mid]:
                add_alias(a)

        entry = {
            'id': mid,
            'house': house,
            'official_name': official_name,
            'furigana': furigana,
            'normalized_name': norm_name,
            'normalized_furigana': norm_furi,
            'variant_names': variants,
            'aliases': merged_aliases,
        }
        db_members.append(entry)

        # lookup_index 登録（無印キー＋議院付きキー）
        def register_both(key_str, m_type):
            if not key_str:
                return
            _register_index_entry(lookup_index, key_str, entry, m_type)
            if house:
                _register_index_entry(lookup_index, f"{key_str}|{house}", entry, m_type)

        register_both(norm_name, 'official_name')
        for v in variants:
            register_both(v, 'variant_name')
        for a in merged_aliases:
            register_both(a, 'alias')
            for av in generate_variant_names(a):
                register_both(av, 'alias_variant')
        if norm_furi and norm_furi != norm_name:
            register_both(norm_furi, 'furigana')

    jst = timezone(timedelta(hours=9))
    return {
        'version': '1.0',
        'last_updated': last_updated or datetime.now(jst).isoformat(timespec='seconds'),
        'source': source_label,
        'total_members': len(db_members),
        'members': db_members,
        'lookup_index': lookup_index,
    }


def build_member_name_db(
    data_js_path=DEFAULT_DATA_JS_PATH,
    db_path=DEFAULT_DB_PATH,
    extra_aliases=None,
    preserve_existing=True,
):
    """
    data.js から全議員を読み込み、既存 member_name_db.json の aliases を非破壊で保持しつつ
    member_name_db.json を構築・アトミック保存する。

    Args:
        data_js_path: data.js のパス
        db_path: 出力 JSON パス
        extra_aliases: {member_id: [alias1, ...]} 形式で追加する通称名辞書
        preserve_existing: 既存の member_name_db.json にある aliases を引き継ぐか
    """
    members_raw = load_diet_members(data_js_path)

    existing_aliases_by_id = {}
    if preserve_existing and os.path.exists(db_path):
        try:
            with open(db_path, 'r', encoding='utf-8') as f:
                old_db = json.load(f)
            for rec in old_db.get('members', []):
                mid = str(rec.get('id', ''))
                if mid and rec.get('aliases'):
                    existing_aliases_by_id[mid] = list(rec['aliases'])
        except Exception as e:
            print(f"[警告] 既存DB ({db_path}) の読み込みをスキップしました: {e}", file=sys.stderr)

    db_obj = build_member_name_db_payload(
        members_raw,
        existing_aliases_by_id=existing_aliases_by_id,
        extra_aliases=extra_aliases,
        source_label=os.path.basename(data_js_path),
    )
    atomic_write_json(db_path, db_obj)
    return db_obj


def load_member_name_db(db_path=DEFAULT_DB_PATH):
    """member_name_db.json を読み込む。"""
    with open(db_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def _contains_kanji(text):
    return bool(re.search(r'[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]', text or ''))


def _resolve_index_hit(hit, house=None):
    """lookup_index のヒットエントリを house 条件で解決する。"""
    if hit is None:
        return None
    if hit.get('ambiguous'):
        candidates = hit.get('candidates', [])
        if house:
            house_matches = [c for c in candidates if c.get('house') == house]
            if len(house_matches) == 1:
                return dict(house_matches[0])
        return None
    if house and hit.get('house') != house:
        # 衆参で移籍・公職記載の差異があるケースを考慮するか、原則議院一致優先だが
        # 無印一致の場合はそのまま返すか、呼び出し元が判断できるよう返す
        return dict(hit)
    return dict(hit)


def lookup_member(name, house=None, db=None, allow_furigana=True):
    """
    member_name_db.json を参照して氏名から国会議員情報を検索する。

    Args:
        name: 検索対象の氏名
        house: '衆議院' または '参議院'（同姓同名の絞り込み用）
        db: ロード済み DB 辞書（省略時は DEFAULT_DB_PATH からロード）
        allow_furigana: かなのみの入力または aliases 登録かなの参照を許可するか
                        （入力に漢字が含まれる場合、偶然別人と読みが一致する誤認を防ぐため
                         自動の furigana マッチは抑制される）

    Returns:
        dict ({id, house, official_name, furigana, match_type}) または None
    """
    if db is None:
        db = load_member_name_db()
    lookup_index = db.get('lookup_index', {})
    members_by_id = {m['id']: m for m in db.get('members', [])}

    norm = normalize_name(name)
    if not norm:
        return None

    has_kanji = _contains_kanji(norm)
    candidates_keys = [norm] + generate_variant_names(norm)

    best_hit = None
    for idx, key in enumerate(candidates_keys):
        # house 指定がある場合はまず "|house" キーを優先
        hits_to_check = []
        if house:
            h_entry = lookup_index.get(f"{key}|{house}")
            if h_entry is not None:
                hits_to_check.append((h_entry, True))
        u_entry = lookup_index.get(key)
        if u_entry is not None:
            hits_to_check.append((u_entry, False))

        for raw_hit, is_house_specific in hits_to_check:
            resolved = _resolve_index_hit(raw_hit, house=house)
            if not resolved:
                continue
            m_type = resolved.get('match_type', '')
            if m_type == 'furigana':
                if not allow_furigana or has_kanji:
                    continue
            # 入力自身が異体字変換経由だった場合は match_type を反映
            if idx > 0 and m_type == 'official_name':
                resolved['match_type'] = 'variant_name'
            elif idx > 0 and m_type == 'alias':
                resolved['match_type'] = 'alias_variant'

            # house 指定時に他院しか一致しない場合でも、他に一致がなければ記録し、
            # 議院一致があれば即採用する
            if house and resolved.get('house') != house and not is_house_specific:
                if best_hit is None:
                    best_hit = resolved
                continue

            mem = members_by_id.get(resolved['id'], {})
            resolved['furigana'] = mem.get('furigana', '')
            return resolved

    if best_hit is not None:
        mem = members_by_id.get(best_hit['id'], {})
        best_hit['furigana'] = mem.get('furigana', '')
        return best_hit
    return None


def main():
    parser = argparse.ArgumentParser(description='国会議員 名寄せマスター DB (member_name_db.json) を構築・検索します')
    parser.add_argument('--data-js', default=DEFAULT_DATA_JS_PATH, help='入力 data.js パス')
    parser.add_argument('--db', default=DEFAULT_DB_PATH, help='出力 member_name_db.json パス')
    parser.add_argument('--lookup', help='指定した氏名を DB から検索して表示')
    parser.add_argument('--house', choices=['衆議院', '参議院'], help='検索時の議院指定')
    args = parser.parse_args()

    if args.lookup:
        db = load_member_name_db(args.db)
        res = lookup_member(args.lookup, house=args.house, db=db)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    db_obj = build_member_name_db(data_js_path=args.data_js, db_path=args.db)
    alias_members = sum(1 for m in db_obj['members'] if m['aliases'])
    ambiguous_keys = sum(1 for v in db_obj['lookup_index'].values() if isinstance(v, dict) and v.get('ambiguous'))
    print(f"[DB構築完了] 登録議員数: {db_obj['total_members']} 名 / aliases設定議員: {alias_members} 名 / "
          f"検索インデックスキー数: {len(db_obj['lookup_index'])} / 曖昧衝突キー数: {ambiguous_keys}")


if __name__ == '__main__':
    main()
