#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
testing/run_test_suite.py - 国会議員ダッシュボード 統合テストスイート
Design.md（統合デザインハーネス）第3層 Design Quality Gate および各種回帰テストを一括実行する。
"""

import argparse
import os
import sys
import re
import json
import py_compile
import subprocess

# Windows環境コンソール文字化け対策 (GLOBAL_RULES.md §2-2)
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

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTING_DIR = os.path.join(ROOT_DIR, 'testing')
GIIN_TEST_DIR = os.path.join(TESTING_DIR, 'giin')
DP_TEST_DIR = os.path.join(TESTING_DIR, 'dp')

GIIN_ROOT_SCRIPTS = (
    'scraper.py',
    'update_seijishikin_year.py',
    os.path.join('scripts', 'build_pages_dist.py'),
    os.path.join('scripts', 'generate_ogp_image.py'),
)


def print_gate_header(title):
    print(f"\n{'='*70}\n[Design Quality Gate] {title}\n{'='*70}")


def run_gate1_static_checks():
    """Gate 1: 静的ルール・DOM構造・CSSトークン・セキュリティ検査 (Design.md §3 Gate 1)"""
    print_gate_header("Gate 1: 静的CSS / DOM構造 / セキュリティ検査")
    errors = []

    # 1. index.html 検査
    html_path = os.path.join(ROOT_DIR, 'index.html')
    if not os.path.exists(html_path):
        errors.append("index.html が存在しません")
    else:
        with open(html_path, 'r', encoding='utf-8') as f:
            html = f.read()

        # BAN-09: インライン <style> タグ禁止
        inline_styles = re.findall(r'<style\b[^>]*>([\s\S]*?)</style>', html, re.IGNORECASE)
        if inline_styles:
            errors.append(f"[BAN-09] index.html にインライン <style> が検出されました ({len(inline_styles)} 件)")
        else:
            print("  ✓ [BAN-09] インライン <style> タグ 0件")

        # 必須要素の存在確認
        required_elements = [
            ('theme-toggle', 'テーマ切替ボタン'),
            ('status-bar', '件数ステータスバー (テーブル直上)'),
            ('pagination-info', '件数情報表示スパン'),
            ('members-table', '議員一覧テーブル'),
            ('sort-id', 'IDソートヘッダー'),
            ('member-detail-modal', '議員詳細ポップアップモーダル')
        ]
        for elem_id, label in required_elements:
            if f'id="{elem_id}"' not in html and f"id='{elem_id}'" not in html:
                errors.append(f"index.html に必須要素 '{elem_id}' ({label}) が見つかりません")
            else:
                print(f"  ✓ 必須UI要素 '{elem_id}' ({label}) 存在確認")

        # 一覧から学部名列が削除されていることの確認 (Drop 25)
        if 'id="sort-faculty"' in html or "id='sort-faculty'" in html:
            errors.append("index.html の一覧テーブルに削除対象の 'sort-faculty' が残っています")
        else:
            print("  ✓ 一覧テーブル学部名列の非表示化 (sort-faculty 非存在) 確認")

        # 初期ソートインジケーター確認
        if 'id="sort-id">ID ▲</th>' not in html:
            errors.append("index.html の IDソートヘッダー初期マークアップが 'ID ▲' となっていません")
        else:
            print("  ✓ IDソートヘッダー初期表示 'ID ▲' 整合確認")

        # OGP / Twitter Card / 共有ボタン / フッター導線確認 (Drop 52 / Drop 65)
        required_snippets = [
            ('rel="canonical" href="https://giin.sibw.dev/"', 'canonical URL (giin.sibw.dev)'),
            ('property="og:title"', 'OGP og:title'),
            ('property="og:description"', 'OGP og:description'),
            ('property="og:url" content="https://giin.sibw.dev/"', 'OGP og:url (giin.sibw.dev)'),
            ('property="og:image" content="https://giin.sibw.dev/ogp.png"', 'OGP og:image (giin.sibw.dev)'),
            ('name="twitter:card" content="summary_large_image"', 'Twitter Card summary_large_image'),
            ('id="share-url-btn"', 'URL共有コピーボタン'),
            ('id="share-toast"', '共有トースト通知要素'),
            ('id="site-footer"', 'フッター要素'),
            ('https://sibw.dev', 'ポータル sibw.dev リンク'),
            ('https://github.com/m03k0103', '制作者ポートフォリオリンク'),
            ('https://pmhub.sibw.dev/', '姉妹ツール PMHub リンク'),
            ('https://blocs.sibw.dev/', '姉妹ツール World Blocs リンク'),
            ('https://fundmesh.sibw.dev/', '姉妹ツール FundMesh リンク'),
        ]
        for snippet, label in required_snippets:
            if snippet not in html:
                errors.append(f"index.html に '{label}' ({snippet}) が見つかりません")
            else:
                print(f"  ✓ {label} 存在確認")

        # 寄附者別 寄附先参照タブの非表示化確認 (Drop 65)
        if not re.search(r'<button[^>]*id="tab-btn-donor-lookup"[^>]*\bhidden\b', html):
            errors.append("index.html の tab-btn-donor-lookup ボタンに hidden 属性がありません")
        else:
            print("  ✓ 寄附者別 寄附先参照タブ (tab-btn-donor-lookup) 非表示確認")

    # 1.4. _headers 検査 (pages.dev 検索インデックス防止)
    headers_path = os.path.join(ROOT_DIR, '_headers')
    if not os.path.exists(headers_path):
        errors.append("_headers が存在しません")
    else:
        with open(headers_path, 'r', encoding='utf-8') as f:
            headers_txt = f.read()
        if 'https://:project.pages.dev/*' not in headers_txt or 'X-Robots-Tag: noindex, nofollow' not in headers_txt:
            errors.append("_headers に https://:project.pages.dev/* の X-Robots-Tag: noindex, nofollow がありません")
        else:
            print("  ✓ _headers (:project.pages.dev noindex, nofollow) 存在確認")

    # 1.5. 静的 OGP 画像 (ogp.png) および dist/ ビルド (25 MiB 上限) 検査
    ogp_path = os.path.join(ROOT_DIR, 'ogp.png')
    if not os.path.exists(ogp_path):
        errors.append("静的OGP画像 ogp.png が存在しません")
    else:
        try:
            from PIL import Image
            with Image.open(ogp_path) as im:
                if im.size != (1200, 630):
                    errors.append(f"ogp.png のサイズが 1200x630 ではありません: {im.size}")
                else:
                    print("  ✓ 静的OGP画像 ogp.png (1200x630) 確認")
        except Exception as e:
            errors.append(f"ogp.png の検証に失敗しました: {e}")

    build_script = os.path.join(ROOT_DIR, 'scripts', 'build_pages_dist.py')
    if not os.path.exists(build_script):
        errors.append("scripts/build_pages_dist.py が存在しません")
    else:
        build_res = subprocess.run(
            [sys.executable, build_script],
            capture_output=True, text=True, encoding='utf-8', errors='replace', cwd=ROOT_DIR
        )
        if build_res.returncode != 0:
            errors.append(f"build_pages_dist.py 実行失敗: {build_res.stderr or build_res.stdout}")
        else:
            dist_dir = os.path.join(ROOT_DIR, 'dist')
            max_limit = 25 * 1024 * 1024
            oversized = []
            dist_count = 0
            for dp, _dn, fns in os.walk(dist_dir):
                for fn in fns:
                    dist_count += 1
                    fp = os.path.join(dp, fn)
                    sz = os.path.getsize(fp)
                    if sz >= max_limit:
                        oversized.append(f"{os.path.relpath(fp, dist_dir)} ({sz} bytes)")
            if oversized:
                errors.append(f"dist/ 内に 25 MiB 以上のファイルがあります: {', '.join(oversized)}")
            elif dist_count == 0:
                errors.append("dist/ 内に公開ファイルが出力されていません")
            else:
                print(f"  ✓ Cloudflare Pages dist/ ビルド検証 ({dist_count} ファイル全件 < 25 MiB) 合格")

    # 2. style.css 検査
    css_path = os.path.join(ROOT_DIR, 'style.css')
    if not os.path.exists(css_path):
        errors.append("style.css が存在しません")
    else:
        with open(css_path, 'r', encoding='utf-8') as f:
            css = f.read()

        # 標準 Slate & Blue トークン体系 (Design.md §1.1)
        required_tokens = [
            '--bg-primary', '--bg-secondary', '--bg-card', '--bg-glass',
            '--border-color', '--text-primary', '--text-secondary',
            '--accent-primary', '--color-wiki'
        ]
        for token in required_tokens:
            if token not in css:
                errors.append(f"style.css に標準デザイントークン '{token}' が定義されていません")
            else:
                print(f"  ✓ 標準デザイントークン '{token}' 存在確認")

        # ダークテーマ [data-theme="dark"] 定義確認
        if '[data-theme="dark"]' not in css:
            errors.append("style.css に [data-theme=\"dark\"] セレクタが定義されていません")
        else:
            print("  ✓ [data-theme=\"dark\"] セレクタおよびダークトークン定義確認")

        # Sticky グラスモーフィズムヘッダー (Design.md §1.4-1)
        if 'position: sticky' not in css or 'backdrop-filter' not in css:
            errors.append("style.css に Sticky グラスモーフィズムヘッダー定義が見つかりません")
        else:
            print("  ✓ Sticky グラスモーフィズムヘッダー定義確認")

    # 3. app.js 検査
    app_path = os.path.join(ROOT_DIR, 'app.js')
    if not os.path.exists(app_path):
        errors.append("app.js が存在しません")
    else:
        with open(app_path, 'r', encoding='utf-8') as f:
            js = f.read()

        # BAN-10: escapeHtml 定義および呼び出し確認
        if 'function escapeHtml(' not in js:
            errors.append("[BAN-10] app.js に escapeHtml 関数が定義されていません")
        else:
            escape_calls = len(re.findall(r'escapeHtml\(', js))
            if escape_calls < 5:
                errors.append(f"[BAN-10] escapeHtml の呼び出し箇所が不足しています ({escape_calls} 回)")
            else:
                print(f"  ✓ [BAN-10] escapeHtml 関数定義および呼出網羅確認 ({escape_calls} 箇所)")

        # DocumentFragment 一括描画確認
        if 'createDocumentFragment' not in js:
            errors.append("app.js に DocumentFragment 一括描画処理が見つかりません")
        else:
            print("  ✓ DocumentFragment 一括描画処理確認")

        # テーマ切替ロジック確認
        if 'initTheme' not in js or 'applyTheme' not in js:
            errors.append("app.js にテーマ切替ロジック (initTheme / applyTheme) が見つかりません")
        else:
            print("  ✓ テーマ切替および localStorage 永続化ロジック確認")

    if errors:
        for err in errors:
            print(f"  ✗ {err}", file=sys.stderr)
        return False
    print(">>> Gate 1 ALL CHECKS PASSED")
    return True


def _collect_active_python_files(scope='all'):
    """スコープ ('all' | 'giin' | 'dp') に応じたアクティブな Python ファイルを収集する。"""
    excluded_dirs = {'.git', '.venv', '__pycache__', 'Reports', 'seijishikin_reports', 'data', 'scratch', 'dist'}
    if scope == 'giin':
        py_files = []
        for fn in GIIN_ROOT_SCRIPTS:
            fp = os.path.join(ROOT_DIR, fn)
            if os.path.isfile(fp):
                py_files.append(fp)
        for sub_dir in (os.path.join(ROOT_DIR, 'giin'), GIIN_TEST_DIR):
            if os.path.isdir(sub_dir):
                for dirpath, dirnames, filenames in os.walk(sub_dir):
                    dirnames[:] = sorted([d for d in dirnames if d not in excluded_dirs])
                    for fn in sorted(filenames):
                        if fn.endswith('.py'):
                            py_files.append(os.path.join(dirpath, fn))
        return sorted(set(py_files))

    if scope == 'dp':
        py_files = []
        rb = os.path.join(ROOT_DIR, 'run_batch.py')
        if os.path.isfile(rb):
            py_files.append(rb)
        giin_script_basenames = {'build_pages_dist.py', 'generate_ogp_image.py'}
        scripts_dir = os.path.join(ROOT_DIR, 'scripts')
        if os.path.isdir(scripts_dir):
            for fn in sorted(os.listdir(scripts_dir)):
                if fn.endswith('.py') and fn not in giin_script_basenames:
                    py_files.append(os.path.join(scripts_dir, fn))
        for sub_dir in (os.path.join(ROOT_DIR, 'pipeline'), DP_TEST_DIR):
            if os.path.isdir(sub_dir):
                for dirpath, dirnames, filenames in os.walk(sub_dir):
                    dirnames[:] = sorted([d for d in dirnames if d not in excluded_dirs])
                    for fn in sorted(filenames):
                        if fn.endswith('.py'):
                            py_files.append(os.path.join(dirpath, fn))
        return sorted(set(py_files))

    py_files = []
    for dirpath, dirnames, filenames in os.walk(ROOT_DIR):
        dirnames[:] = sorted([d for d in dirnames if d not in excluded_dirs])
        for fn in sorted(filenames):
            if fn.endswith('.py'):
                py_files.append(os.path.join(dirpath, fn))
    return py_files


def _resolve_venv_python():
    """`.venv` 内の Python 実行パスが存在すれば返す。"""
    candidates = [
        os.path.join(ROOT_DIR, '.venv', 'Scripts', 'python.exe'),
        os.path.join(ROOT_DIR, '.venv', 'bin', 'python'),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def _run_unittest_file(python_exe, test_path):
    """指定された Python インタプリタで単体テストファイルを実行する。"""
    rel_name = os.path.relpath(test_path, ROOT_DIR)
    res = subprocess.run(
        [python_exe, '-m', 'unittest', test_path],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        cwd=ROOT_DIR,
    )
    if res.returncode != 0:
        print(f"  ✗ {rel_name} 失敗:\n{res.stderr}\n{res.stdout}", file=sys.stderr)
        return False
    combined = (res.stderr or '') + '\n' + (res.stdout or '')
    ran_match = re.search(r'Ran (\d+) tests? in [\d.]+s', combined)
    cnt_str = f" ({ran_match.group(1)}件)" if ran_match else ""
    print(f"  ✓ {rel_name}{cnt_str}: 合格 (OK)")
    return True


def run_gate2_backend_and_parser_tests(scope='all'):
    """Gate 2: バックエンド構文コンパイル & 全単体・回帰テスト (Design.md §3 Gate 2)"""
    print_gate_header(f"Gate 2: バックエンド構文コンパイル & 全単体・回帰テスト (scope={scope})")

    # 1. スコープ対象 Python ファイルの構文コンパイル検査
    py_files = _collect_active_python_files(scope=scope)
    for path in py_files:
        rel_path = os.path.relpath(path, ROOT_DIR)
        try:
            py_compile.compile(path, doraise=True)
        except py_compile.PyCompileError as e:
            print(f"  ✗ py_compile 構文エラー ({rel_path}): {e}", file=sys.stderr)
            return False
    print(f"  ✓ py_compile: 全 {len(py_files)} 件の Python ファイル構文正常 (scope={scope})")

    # 2. スコープに応じた単体・回帰テスト収集
    test_paths = []
    if scope in ('all', 'giin') and os.path.isdir(GIIN_TEST_DIR):
        test_paths.extend(
            sorted(
                os.path.join(GIIN_TEST_DIR, fn)
                for fn in os.listdir(GIIN_TEST_DIR)
                if fn.startswith('test_') and fn.endswith('.py')
            )
        )
    if scope in ('all', 'dp') and os.path.isdir(DP_TEST_DIR):
        test_paths.extend(
            sorted(
                os.path.join(DP_TEST_DIR, fn)
                for fn in os.listdir(DP_TEST_DIR)
                if fn.startswith('test_') and fn.endswith('.py')
            )
        )

    venv_python = _resolve_venv_python()
    dp_runtime_python = venv_python or sys.executable

    for test_path in test_paths:
        is_dp_test = os.path.commonpath([os.path.abspath(test_path), os.path.abspath(DP_TEST_DIR)]) == os.path.abspath(DP_TEST_DIR)
        py_exe = dp_runtime_python if is_dp_test else sys.executable
        if not _run_unittest_file(py_exe, test_path):
            return False

    print(">>> Gate 2 ALL CHECKS PASSED")
    return True


def run_gate3_data_integrity():
    """Gate 3: データ整合性検査 (Design.md §3 Gate 2)"""
    print_gate_header("Gate 3: 国会議員データ整合性検査 (data.js)")
    data_path = os.path.join(ROOT_DIR, 'data.js')
    if not os.path.exists(data_path):
        print("  ✗ data.js が存在しません", file=sys.stderr)
        return False

    with open(data_path, 'r', encoding='utf-8') as f:
        content = f.read().strip()

    # window.DIET_DATA = { ... }; から JSON 部分を抽出
    m = re.search(r'window\.DIET_DATA\s*=\s*(\{[\s\S]*\});?\s*$', content)
    if not m:
        print("  ✗ data.js の window.DIET_DATA 宣言をパースできません", file=sys.stderr)
        return False

    try:
        data = json.loads(m.group(1))
    except Exception as e:
        print(f"  ✗ data.js の JSON パースに失敗しました: {e}", file=sys.stderr)
        return False

    members = data.get('members', [])
    member_count = len(members)
    print(f"  ✓ 総議員レコード数: {member_count} 名")

    if member_count < 700:
        print(f"  ✗ 議員レコード数が規定 (700名超) を下回っています ({member_count} 名)", file=sys.stderr)
        return False

    # 必須フィールドの検査
    required_keys = ['id', 'name', 'house', 'party', 'birthdate']
    missing_counts = {k: 0 for k in required_keys}
    for m in members:
        for k in required_keys:
            if not m.get(k):
                missing_counts[k] += 1

    for k, cnt in missing_counts.items():
        if cnt > 0:
            print(f"  ✗ 必須属性 '{k}' の欠損が {cnt} 件検出されました", file=sys.stderr)
            return False
        print(f"  ✓ 必須属性 '{k}' 欠損 0件 (100% 充足)")

    print(">>> Gate 3 ALL CHECKS PASSED")
    return True


def run_gate4_frontend_runtime_tests():
    """Gate 4: フロントエンド描画・計算回帰テスト (Node.js)"""
    print_gate_header("Gate 4: フロントエンド描画・計算回帰テスト (Node.js)")

    test_scripts = [
        os.path.join(GIIN_TEST_DIR, 'test_render_runtime.js'),
        os.path.join(GIIN_TEST_DIR, 'test_charts_and_date.js'),
        os.path.join(GIIN_TEST_DIR, 'test_ogp_middleware.js'),
    ]

    for script in test_scripts:
        if not os.path.exists(script):
            continue
        rel_name = os.path.basename(script)
        cmd = ['node', script]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', cwd=ROOT_DIR)
        if res.returncode != 0:
            print(f"  ✗ {rel_name} 実行時エラー:\n{res.stderr}\n{res.stdout}", file=sys.stderr)
            return False
        print(f"  ✓ {rel_name}: 実行時描画・回帰検証 合格")

    print(">>> Gate 4 ALL CHECKS PASSED")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Giin / DataPipeline 統合テストスイート")
    parser.add_argument(
        '--scope',
        choices=('all', 'giin', 'dp'),
        default='all',
        help='実行スコープ (all: Gate 1〜4 全件, giin: Giin のみ, dp: DataPipeline のみ)',
    )
    args = parser.parse_args(argv)

    print("\n======================================================================")
    print(f"  国会議員ダッシュボード (Giin) Design Quality Gate 統合テストスイート (scope={args.scope})")
    print("======================================================================")

    results = []
    if args.scope in ('all', 'giin'):
        results.append(run_gate1_static_checks())
    results.append(run_gate2_backend_and_parser_tests(scope=args.scope))
    if args.scope in ('all', 'giin'):
        results.append(run_gate3_data_integrity())
        results.append(run_gate4_frontend_runtime_tests())

    if all(results):
        print(f"\n{'#'*70}")
        print(f"  [PASS] Design Quality Gate (scope={args.scope}) に合格しました。")
        print(f"{'#'*70}\n")
        return 0
    print(f"\n{'!'*70}")
    print(f"  [FAIL] Design Quality Gate (scope={args.scope}) でエラーが検出されました。")
    print(f"{'!'*70}\n", file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
