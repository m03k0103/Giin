# -*- coding: utf-8 -*-
"""Unit & integration tests for ABR Geocoder, NTA Web-API v4, Hybrid Resolver, and Column Constraints."""

import json
import os
import tempfile
import unittest

from pipeline.cleansing import (
    AbrGeocoderResolver,
    clean_address,
    parse_abr_json_list,
    parse_abr_json_payload,
)
from pipeline.column_constraints import (
    apply_logit_mask_and_decode,
    build_allowed_indices,
    get_allowed_chars,
)
from pipeline.entity_id import (
    HybridCorporateResolver,
    LocalNtaCorporateResolver,
    NtaWebApiCorporateResolver,
    parse_nta_xml_response,
)


class AbrAndNtaWebApiTest(unittest.TestCase):
    """Covers offline/mocked ABR geocoding, NTA Web-API XML parsing & caching, and PARSEQ logit masks."""

    def test_abr_json_parsing_and_rest_cache_with_fallback(self):
        sample_json = json.dumps(
            [
                {
                    "query": {"input": "東京都千代田区紀尾井町1-3"},
                    "result": {
                        "output": "東京都千代田区紀尾井町1-3",
                        "match_level": 7,
                        "lat": 35.679107,
                        "lon": 139.736394,
                        "pref": "東京都",
                        "city": "千代田区",
                        "town": "紀尾井町",
                        "town_id": "0056000",
                        "lg_code": "131016",
                        "block": "1",
                        "addr1": "3",
                        "other": "",
                    },
                }
            ],
            ensure_ascii=False,
        )
        parsed = parse_abr_json_payload(sample_json)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.pref, "東京都")
        self.assertEqual(parsed.city, "千代田区")
        self.assertEqual(parsed.town, "紀尾井町")
        self.assertEqual(parsed.to_banchi(), "1-3")
        self.assertEqual(parsed.lg_code, "131016")

        calls = []

        def fake_http_get(url: str, timeout: float) -> str:
            calls.append(url)
            return sample_json

        with tempfile.TemporaryDirectory() as tmp:
            cache_db = os.path.join(tmp, "abr_cache.db")
            resolver = AbrGeocoderResolver(
                endpoint_url="http://localhost:3000/geocode",
                mode="rest",
                cache_db_path=cache_db,
                http_getter=fake_http_get,
            )
            try:
                res1 = clean_address("東京都千代田区紀尾井町一丁目三番", resolver=resolver)
                # Wait: since query input is normalized compact text, verify HTTP call was made once and cached!
                res2 = clean_address("東京都千代田区紀尾井町一丁目三番", resolver=resolver)
                self.assertEqual(res1.cleaned_text, "東京都千代田区紀尾井町1-3")
                self.assertEqual(res2.entity_key, "東京都千代田区紀尾井町1-3")
                self.assertEqual(len(calls), 1)
                self.assertIsNotNone(resolver.last_result)
                assert resolver.last_result is not None
                self.assertAlmostEqual(resolver.last_result.lat or 0.0, 35.679107, places=4)
            finally:
                resolver.close()

        # When ABR server is down / CLI unavailable, must gracefully fall back to DefaultAdminAddressResolver
        offline_resolver = AbrGeocoderResolver(
            endpoint_url="http://127.0.0.1:59999/geocode",
            cli_command="nonexistent_abrg_cmd_xyz",
            mode="auto",
            cache_db_path=None,
            timeout_sec=0.1,
        )
        fb = clean_address("新潟県新潟市西区五十嵐一の町7788-11", resolver=offline_resolver)
        self.assertEqual(fb.cleaned_text, "新潟県新潟市西区五十嵐一の町7788-11")
        self.assertEqual(fb.extra["town"], "五十嵐一の町")

    def test_abr_cli_batch_and_ndjson_parsing(self):
        ndjson = "\n".join(
            [
                json.dumps({"query": {"input": "A"}, "result": {"pref": "東京都", "city": "渋谷区", "town": "神南", "block": "1", "addr1": "2", "match_level": 7}}),
                json.dumps({"query": {"input": "B"}, "result": {"pref": "大阪府", "city": "大阪市中央区", "town": "大手前", "block": "2", "addr1": "1", "match_level": 7}}),
            ]
        )
        items = parse_abr_json_list(ndjson)
        self.assertEqual(len(items), 2)

        resolver = AbrGeocoderResolver(
            endpoint_url=None,
            mode="cli",
            cache_db_path=":memory:",
            cli_runner=lambda cmd, stdin, timeout: ndjson,
        )
        try:
            batch_out = resolver.geocode_batch(["A", "B"])
            self.assertEqual(len(batch_out), 2)
            self.assertEqual(batch_out[0].city, "渋谷区")
            self.assertEqual(batch_out[1].pref, "大阪府")
        finally:
            resolver.close()

    def test_nta_web_api_xml_parsing_cache_ambiguity_and_hybrid_resolver(self):
        # Unconfigured resolver returns None safely without network calls
        unconfigured = NtaWebApiCorporateResolver(app_id="", cache_db_path=None)
        self.assertFalse(unconfigured.is_configured())
        self.assertIsNone(unconfigured.resolve_corporate_number("トヨタ自動車株式会社"))

        xml_payload = """<?xml version="1.0" encoding="UTF-8"?>
        <corporations>
          <count>2</count>
          <corporation>
            <corporateNumber>1180301018771</corporateNumber>
            <name>トヨタ自動車株式会社</name>
            <kind>301</kind>
            <prefectureName>愛知県</prefectureName>
            <cityName>豊田市</cityName>
            <streetNumber>トヨタ町１番地</streetNumber>
            <postCode>4718571</postCode>
            <closeDate></closeDate>
          </corporation>
          <corporation>
            <corporateNumber>4010005002276</corporateNumber>
            <name>サンプル商事株式会社</name>
            <kind>301</kind>
            <prefectureName>東京都</prefectureName>
            <cityName>千代田区</cityName>
            <streetNumber>永田町１－１</streetNumber>
            <postCode>1000014</postCode>
            <closeDate></closeDate>
          </corporation>
        </corporations>
        """
        recs = parse_nta_xml_response(xml_payload)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0].corporate_number, "1180301018771")

        # Duplicate name across two cities must require address/city disambiguation
        ambig_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <corporations>
          <corporation>
            <corporateNumber>4010005002276</corporateNumber>
            <name>サンプル商事株式会社</name>
            <prefectureName>東京都</prefectureName>
            <cityName>千代田区</cityName>
            <closeDate></closeDate>
          </corporation>
          <corporation>
            <corporateNumber>8011105001478</corporateNumber>
            <name>サンプル商事株式会社</name>
            <prefectureName>東京都</prefectureName>
            <cityName>新宿区</cityName>
            <closeDate></closeDate>
          </corporation>
        </corporations>
        """
        urls_called = []

        def fake_api_get(url: str, timeout: float) -> str:
            urls_called.append(url)
            if "1180301018771" in url or "%E3%83%88%E3%83%A8%E3%82%BF" in url or "address=23" in url:
                return xml_payload
            return ambig_xml

        with tempfile.TemporaryDirectory() as tmp:
            cache_db = os.path.join(tmp, "webapi_cache.db")
            web = NtaWebApiCorporateResolver(
                app_id="TEST_APP_ID",
                cache_db_path=cache_db,
                min_interval_sec=0.0,
                http_getter=fake_api_get,
            )
            try:
                # 1. Exact resolution via prefix->suffix swap + cache hit on repeat
                num1 = web.resolve_corporate_number("(株)トヨタ自動車", prefecture="愛知県")
                num2 = web.resolve_corporate_number("(株)トヨタ自動車", prefecture="愛知県")
                self.assertEqual(num1, "1180301018771")
                self.assertEqual(num2, "1180301018771")
                calls_before = len(urls_called)
                self.assertGreaterEqual(calls_before, 1)
                self.assertEqual(web.resolve_corporate_number("(株)トヨタ自動車", prefecture="愛知県"), "1180301018771")
                self.assertEqual(len(urls_called), calls_before)  # Served strictly from cache

                # 2. Ambiguous across Tokyo wards -> None; with 新宿区 -> resolves unambiguously
                self.assertIsNone(web.resolve_corporate_number("サンプル商事株式会社", prefecture="東京都"))
                self.assertEqual(
                    web.resolve_corporate_number("サンプル商事株式会社", prefecture="東京都", address="東京都新宿区西新宿1-1"),
                    "8011105001478",
                )

                # 3. HybridCorporateResolver delegates to Web-API when local index is empty/absent
                local_empty = LocalNtaCorporateResolver(index_db_path=None)
                hybrid = HybridCorporateResolver(local_resolver=local_empty, web_resolver=web)
                self.assertEqual(hybrid.resolve_corporate_number("自由民主党"), "4010005002276")  # Local seed
                self.assertEqual(
                    hybrid.resolve_corporate_number("サンプル商事株式会社", prefecture="東京都", address="東京都新宿区西新宿1-1"),
                    "8011105001478",
                )
            finally:
                web.close()

    def test_column_constraints_profiles_and_logit_masking(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy not installed in this Python runtime")

        # Synthetic charlist: index 0 is EOS, charlist[0..N-1] maps to indices 1..N
        charlist = list("0123456789,円RS/会社役員無職ABC$")
        amt_idxs = build_allowed_indices(charlist, "amount")
        date_idxs = build_allowed_indices(charlist, "date")
        occ_idxs = build_allowed_indices(charlist, "occupation")
        self.assertIsNone(build_allowed_indices(charlist, "free"))

        assert amt_idxs is not None and date_idxs is not None and occ_idxs is not None
        self.assertIn(0, amt_idxs)
        self.assertNotIn(charlist.index("A") + 1, occ_idxs)
        self.assertNotIn(charlist.index("$") + 1, occ_idxs)
        self.assertIn(charlist.index("会") + 1, occ_idxs)
        self.assertIn(charlist.index("R") + 1, date_idxs)
        self.assertIsNotNone(get_allowed_chars("occupation"))

        # Simulate logits where step 0 slightly favors 'A' (hallucination) over '会',
        # steps 1-3 favor '社','役','員', step 4 favors EOS(0)
        vocab = len(charlist) + 1
        logits = np.full((6, vocab), -10.0, dtype=np.float32)
        logits[0, charlist.index("A") + 1] = 6.0
        logits[0, charlist.index("会") + 1] = 5.5
        logits[1, charlist.index("社") + 1] = 8.0
        logits[2, charlist.index("役") + 1] = 8.0
        logits[3, charlist.index("員") + 1] = 8.0
        logits[4, 0] = 9.0  # EOS
        logits[5, 0] = 9.0

        txt_free, _ = apply_logit_mask_and_decode(logits, charlist, "free")
        txt_occ, conf_occ = apply_logit_mask_and_decode(logits, charlist, "occupation")
        self.assertEqual(txt_free, "A社役員")
        self.assertEqual(txt_occ, "会社役員")
        self.assertGreater(conf_occ, 0.9)
