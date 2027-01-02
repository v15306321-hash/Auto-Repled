"""Offline tests only: synthetic 2GIS data; no secrets, Telegram or network."""
import io
import json
import os
import sys
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import source_2gis as source


def response(*urls):
    return {"meta": {"code": 200}, "result": {"items": [
        {"contact_groups": [{"contacts": [{"value": u} for u in urls]}]}]}}


class FakeResponse(io.BytesIO):
    def geturl(self):
        return source.ENDPOINT


class SourceTests(unittest.TestCase):
    def test_default_off_even_with_key(self):
        self.assertIsNone(source.settings({}))
        self.assertIsNone(source.settings({"LF_2GIS_API_KEY": "fake", "LF_2GIS_REGION_ID": "1",
                                          "LF_2GIS_ENABLED": "1"}))
        self.assertIsNone(source.settings({"LF_2GIS_LICENSED": "yes", "LF_2GIS_ENABLED": "1"}))
        self.assertEqual(source.settings({"LF_2GIS_API_KEY": "fake", "LF_2GIS_REGION_ID": "1",
                         "LF_2GIS_ENABLED": "1", "LF_2GIS_LICENSED": "yes"}), ("fake", "1", "tashkent"))

    def test_handles_are_strict_and_unique(self):
        data = response("https://t.me/BizOne", "https://telegram.me/bizone/",
                        "https://example.invalid/BizTwo", "https://t.me/+abcdef",
                        "https://t.me/joinchat", "https://t.me/BizTwo?start=abc",
                        "https://t.me/BizTwo/123", "https://t.me@evil.invalid/BizTwo",
                        "https://t.me/BizTwo")
        self.assertEqual(source.handles(data), ["bizone", "biztwo"])

    def test_existing_and_processed_handles_no_duplicates(self):
        self.assertEqual(source.unseen(["bizone","biztwo","bizthree","bizfour","bizfive","bizsix","bizseven"],
                         {"c1": {"username": "BizOne"}}, {"2gis:@biztwo"}),
                         ["bizthree","bizfour","bizfive"])

    def test_single_bounded_request(self):
        calls = []
        def fake(url, timeout):
            calls.append((url, timeout))
            return FakeResponse(json.dumps(response("https://t.me/BizOne")).encode())
        self.assertEqual(source.fetch("fake", "42", "кофе", fake), ["bizone"])
        self.assertEqual(len(calls), 1)
        url, timeout = calls[0]
        self.assertLessEqual(timeout, 12)
        self.assertEqual(urlsplit(url).netloc, "catalog.api.2gis.com")
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["page"], ["1"])
        self.assertEqual(query["page_size"], ["20"])
        self.assertEqual(query["fields"], ["items.contact_groups"])

    def test_error_not_treated_as_empty_result(self):
        with self.assertRaises(ValueError):
            source.handles({"meta": {"code": 429}})
        with self.assertRaises(ValueError):
            source.fetch("fake", "1", "cafe",
                         lambda url, timeout: FakeResponse(b"x" * (source.MAX_BYTES + 1)))

    def test_redirect_rejected(self):
        with self.assertRaises(ValueError):
            source.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid")

class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_never_calls_any_provider(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        with patch.dict(os.environ, {}, clear=True):
            state = SimpleNamespace(candidates={}, queries_done=set())
            batch = {"day": "2027-01-02"}
            await source.discover(None, state, batch, [], [], finder=None)
            self.assertNotIn("2gis", batch)

    async def test_ledger_blocks_retries_and_keeps_unknown_counts(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        calls = []
        reserved = set()

        class AlreadyReserved(Exception):
            pass

        def reserve(*key):
            if key in reserved:
                raise AlreadyReserved
            reserved.add(key)

        modules = dict(
            cloud_guard=SimpleNamespace(reserve=reserve, AlreadyReserved=AlreadyReserved),
            quota=SimpleNamespace(today=lambda: "2027-01-02", search_full=lambda _: False),
            config=SimpleNamespace(CITIES={"tashkent": {}}, NICHES={"food": {"words":["cafe"]}},
                                   EXCLUDED_NICHES=()),
            telethon=SimpleNamespace(errors=None, functions=None, types=None),
        )
        def fetch(*args):
            calls.append(args)
            return []
        env=dict(LF_EPOCH="test", LF_RUNTIME="test", LF_2GIS_ENABLED="1",
                 LF_2GIS_LICENSED="yes", LF_2GIS_API_KEY="fake", LF_2GIS_REGION_ID="1")
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, modules), patch.object(source,"fetch",fetch):
            state=SimpleNamespace(candidates={},queries_done=set())
            first={"day":"2027-01-02"}
            await source.discover(None,state,first,["tashkent"],["food"],finder=None)
            self.assertEqual(first["2gis"]["requests"],1)
            self.assertEqual(first["2gis"]["status"],"done")
            # New runtime, same day: ledger, not process memory, stops requests.
            second={"day":"2027-01-02"}
            await source.discover(None,state,second,["tashkent"],["food"],finder=None)
            self.assertEqual(second["2gis"]["status"],"already_reserved")
            self.assertNotIn("requests", second["2gis"])
            self.assertEqual(len(calls),1)

    async def test_budget_stops_before_reservation(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        def unexpected(*args):
            self.fail("A paused source must not reserve or call the API")
        modules=dict(cloud_guard=SimpleNamespace(reserve=unexpected),
                     quota=SimpleNamespace(today=lambda:"2027-01-02",search_full=lambda _:True),
                     config=SimpleNamespace(CITIES={"tashkent":{}},NICHES={"food":{"words":["cafe"]}},
                                            EXCLUDED_NICHES=()),
                     telethon=SimpleNamespace(errors=None,functions=None,types=None))
        env=dict(LF_EPOCH="test",LF_RUNTIME="test",LF_2GIS_ENABLED="1",LF_2GIS_LICENSED="yes",
                 LF_2GIS_API_KEY="fake",LF_2GIS_REGION_ID="1")
        with patch.dict(os.environ,env,clear=True), patch.dict(sys.modules,modules), patch.object(source,"fetch",unexpected):
            batch={"day":"2027-01-02"}
            await source.discover(None,SimpleNamespace(),batch,["tashkent"],["food"],finder=None)
            self.assertNotIn("2gis", batch)
