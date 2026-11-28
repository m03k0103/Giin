# -*- coding: utf-8 -*-
"""
update_seijishikin_year.py - 総務省 政治資金収支報告書 次年度データ一括更新 CLI

総務省ホームページの「国会議員関係政治団体の収支報告書一覧」URL
(https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SSYYYYMMDD/SG/index.html)
と対象年度（例: 令和7年）を指定するだけで、以下を一気通貫で実行する:

  1. 公開ID (SSYYYYMMDD) 抽出 & PDF 全件ダウンロード (download_seijishikin.py)
  2. PDF 1枚目 WinRT OCR & 国会議員 ID 名寄せ紐づけ (map_seijishikin_members.py)
  3. PDF 2ページ目「収支の総括表」OCR 抽出・会計恒等式検算 & 年度別オーバーライド適用 (extract_seijishikin_finance.py)
  4. 既存年度（例: 令和6年）を保持したまま seijishikin_summary.js へ非破壊マルチ年度マージ
  5. 未確定 (partial / unverified) がある場合、review_pending.json と確認用コンタクトシート PNG を自動生成

使用例:
  # 次年度公開時の初回一括実行
  python update_seijishikin_year.py --url "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html" --fiscal-year "令和7年"

  # seijishikin_overrides/SS20261127.json へ目視確定値を追記した後の即時再反映
  python update_seijishikin_year.py --url "https://www.soumu.go.jp/senkyo/seiji_s/seijishikin/reports/SS20261127/SG/index.html" --fiscal-year "令和7年" --rebuild-only
"""

import argparse
import json
import os
import sys
import time

from download_seijishikin import DEFAULT_DELAY, extract_release_id_from_url, run_crawler, validate_delay
from extract_seijishikin_finance import (
    DEFAULT_OVERRIDES_DIR,
    DEFAULT_SUMMARY_JS,
    extract_all_finance,
)
from map_seijishikin_members import (
    DEFAULT_DB_PATH,
    DEFAULT_OUT_CSV,
    DEFAULT_OUT_JSON,
    map_all_reports,
)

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

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _atomic_copy_file(src_path, dst_path):
    """ファイルを一時ファイル経由でアトミックに複製する。"""
    if os.path.abspath(src_path) == os.path.abspath(dst_path):
        return
    with open(src_path, 'rb') as f:
        data = f.read()
    tmp_path = dst_path + '.tmp'
    with open(tmp_path, 'wb') as f:
        f.write(data)
    last_err = None
    for attempt in range(5):
        try:
            os.replace(tmp_path, dst_path)
            return
        except (PermissionError, OSError) as e:
            last_err = e
            time.sleep(0.1 * (attempt + 1))
    if last_err:
        raise last_err


def run_annual_update(
    url,
    fiscal_year,
    delay=DEFAULT_DELAY,
    limit=None,
    rebuild_only=False,
    use_cache=True,
    db_path=DEFAULT_DB_PATH,
    summary_js_path=DEFAULT_SUMMARY_JS,
    root_map_json=DEFAULT_OUT_JSON,
    root_map_csv=DEFAULT_OUT_CSV,
):
    """指定された総務省 SG 一覧 URL・年度のデータ取得〜OCR〜収支抽出〜複数年度マージを実行する。"""
    delay = validate_delay(delay)
    release_id = extract_release_id_from_url(url)
    reports_dir = os.path.join(BASE_DIR, 'seijishikin_reports', release_id)
    year_map_json = os.path.join(reports_dir, 'member_map.json')
    year_map_csv = os.path.join(reports_dir, 'member_map.csv')
    finance_cache = os.path.join(reports_dir, 'finance_ocr_cache.json')
    overrides_json = os.path.join(DEFAULT_OVERRIDES_DIR, f'{release_id}.json')

    print(f"============================================================")
    print(f"[年次更新開始] 年度={fiscal_year} / 公開ID={release_id}")
    print(f"  出典URL     : {url}")
    print(f"  作業領域    : {reports_dir}")
    print(f"  補正ファイル: {overrides_json}")
    print(f"============================================================")

    if not rebuild_only:
        print("\n--- [1/3] 収支報告書 PDF ダウンロード ---")
        crawl_res = run_crawler(
            out_dir=reports_dir,
            index_url=url,
            delay=delay,
            limit=limit,
            index_only=False,
        )
        if crawl_res.get('failed', 0) > 0:
            print(
                f"[警告] {crawl_res['failed']} 件の PDF ダウンロードに失敗しました。再実行で未取得分のみリトライできます。",
                file=sys.stderr,
            )

    if not (rebuild_only and os.path.exists(year_map_json)):
        print("\n--- [2/3] PDF 1枚目 OCR & 国会議員 ID 紐づけ ---")
        map_all_reports(
            reports_dir=reports_dir,
            db_path=db_path,
            out_json=year_map_json,
            out_csv=year_map_csv,
            limit=limit,
            use_cache=use_cache,
            fiscal_year=fiscal_year,
        )
    else:
        print(f"\n--- [2/3] rebuild-only: 既存の {year_map_json} を再利用 ---")

    print("\n--- [3/3] 収支総額 (2ページ目) OCR 抽出・検算 & 複数年度統合 ---")
    fin_res = extract_all_finance(
        map_json_path=year_map_json,
        map_csv_path=year_map_csv,
        cache_path=finance_cache,
        summary_js_path=summary_js_path,
        reports_dir=reports_dir,
        limit=limit,
        use_cache=use_cache,
        fiscal_year=fiscal_year,
        release_id=release_id,
        source_url=url,
        overrides_path=overrides_json,
        merge_existing_summary=True,
        rebuild_only=rebuild_only,
    )

    if limit is None:
        default_year = fin_res['summary_payload'].get('default_year')
        if default_year == fiscal_year:
            _atomic_copy_file(year_map_json, root_map_json)
            _atomic_copy_file(year_map_csv, root_map_csv)
            print(f"[最新年度ルート同期] {root_map_json} / {root_map_csv} を {fiscal_year} で更新しました。")

    unverified = fin_res.get('unverified') or []
    print("\n============================================================")
    print(f"[年次更新結果] 年度={fiscal_year} ({release_id})")
    print(f"  検算サマリー: {json.dumps(fin_res.get('verification_counts', {}), ensure_ascii=False)}")
    print(f"  収載年度一覧: {fin_res['summary_payload'].get('available_years', [])}")
    if unverified:
        bundle = fin_res.get('review_bundle') or {}
        print(f"  [要確認] 自動検算未確定 PDF が {len(unverified)} 件残っています。")
        if bundle.get('json_path'):
            print(f"    確認リスト : {bundle['json_path']}")
        for sp in bundle.get('sheet_paths', []):
            print(f"    確認シート : {sp}")
        print(f"    次の操作   : 上記画像を目視確認し {overrides_json} へ登録後、以下を再実行してください:")
        print(f'      python update_seijishikin_year.py --url "{url}" --fiscal-year "{fiscal_year}" --rebuild-only')
    else:
        print("  [完了] 全紐づけ団体の検算が 100% 確定し、サイト表示用データへの反映が完了しました。")
    print("============================================================")
    return fin_res


def main():
    parser = argparse.ArgumentParser(
        description='総務省 国会議員関係政治団体 収支報告書 次年度一括更新 CLI'
    )
    parser.add_argument(
        '--url',
        required=True,
        help='総務省 国会議員関係政治団体一覧 URL (例: https://www.soumu.go.jp/.../SS202611XX/SG/index.html)',
    )
    parser.add_argument(
        '--fiscal-year',
        required=True,
        help='対象収支年度表記 (例: 令和7年)',
    )
    parser.add_argument(
        '--delay',
        type=float,
        default=DEFAULT_DELAY,
        help=f'ダウンロード間隔（秒、最小 {0.35}）',
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=None,
        help='テスト用件数上限（指定時は本体ファイルやルート地図を上書きしません）',
    )
    parser.add_argument(
        '--rebuild-only',
        action='store_true',
        help='ダウンロードと新規OCRをスキップし、キャッシュと年度別オーバーライドから再生成のみ行う',
    )
    parser.add_argument(
        '--no-cache',
        action='store_true',
        help='OCR キャッシュを使用せず再実行する',
    )
    args = parser.parse_args()

    run_annual_update(
        url=args.url,
        fiscal_year=args.fiscal_year,
        delay=args.delay,
        limit=args.limit,
        rebuild_only=args.rebuild_only,
        use_cache=not args.no_cache,
    )


if __name__ == '__main__':
    main()
