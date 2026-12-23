from datetime import date, timedelta
import unittest
import os
import tempfile
from fastapi.testclient import TestClient
from main import app


class VenueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["FOYER_DB"] = tmp.name + "/test.db"
        self.addCleanup(os.environ.pop, "FOYER_DB")
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.friday = date.today() + timedelta(days=14+(4-date.today().weekday())%7)
        self.data = dict(day=str(self.friday), guests=25, budget=2000, occasion="Birthday dinner")

    def quote(self, **changes):
        return self.client.post("/quote", json=self.data | changes)

    def test_minimum(self):
        self.assertEqual(self.quote().json()["options"], [dict(room="Garden Room",estimate=1500)])

    def test_per_guest(self):
        self.assertEqual(self.quote(guests=32).json()["options"][0]["estimate"],1760)

    def test_capacity(self):
        self.assertFalse(self.quote(guests=81,budget=9000).json()["options"])

    def test_budget(self):
        self.assertFalse(self.quote(budget=1499).json()["options"])

    def test_weekend(self):
        for offset in (1,2):
            self.assertFalse(self.quote(day=str(self.friday+timedelta(days=offset))).json()["options"])

    def test_open_budget_finds_lowest_price(self):
        self.assertEqual(self.quote(guests=5,budget=None).json()["options"][0], dict(room="The Library",estimate=750))
        self.assertEqual(self.client.post("/leads",json=self.data | dict(budget=None)).status_code,422)

    def test_alternatives(self):
        saturday=self.friday+timedelta(days=1)
        reply=self.quote(day=str(saturday)).json()
        self.assertFalse(reply["options"])
        self.assertEqual(reply["alternatives"][0], dict(room="The Hall",estimate=3600,day=str(saturday)))
        self.assertEqual(reply["alternatives"][1], dict(room="Garden Room",estimate=1500,day=str(self.friday)))
        self.assertIn("closest alternatives",reply["message"])
        self.assertIn("largest room holds 80",self.quote(guests=200,budget=90000).json()["message"])
        self.assertEqual(self.quote(day="9999-12-31",budget=1).status_code,200)

    def test_bad_input(self):
        for change in [dict(day="2020-01-01"),dict(guests=0),dict(budget=-1),dict(occasion=" ")]:
            self.assertEqual(self.quote(**change).status_code,422)

    def test_review(self):
        self.assertEqual(self.client.post("/leads",json=self.data).status_code,201)
        self.assertIn("Garden Room",self.client.get("/leads").json()[0]["draft"])
        edit=dict(status="approved",draft="Reviewed")
        self.assertEqual(self.client.patch("/leads/1",json=edit).status_code,200)
        self.assertEqual(self.client.get("/leads").json()[0]["draft"],"Reviewed")
        self.assertEqual(self.client.patch("/leads/1",json=edit).status_code,409)

    def test_no_match_decline(self):
        self.client.post("/leads",json=self.data | dict(budget=1))
        draft=self.client.get("/leads").json()[0]["draft"]
        self.assertIn("couldn't find",draft)
        self.assertEqual(self.client.patch("/leads/1",json=dict(status="declined",draft=draft)).status_code,200)


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.origin = {"origin":"http://127.0.0.1:8000"}

    def test_require_origin(self):
        self.assertEqual(self.client.post("/voice/session").status_code,403)

    def test_no_keys(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"ELEVENLABS_API_KEY":""}):
            self.assertFalse(self.client.get("/voice/status").json()["ready"])
            self.assertEqual(self.client.post("/voice/session",headers=self.origin).status_code,503)

    def test_mock_agent(self):
        import httpx
        from unittest.mock import patch
        env = {"ELEVENLABS_AGENT_ID":"fake", "ELEVENLABS_API_KEY":"fake-secret"}
        with patch.dict(os.environ,env,clear=True), patch('main.httpx.AsyncClient.get') as get:
            for code in [200,401]:
                get.return_value=httpx.Response(code,json={"signed_url":"wss://example.org/session"},
                                               request=httpx.Request("GET","https://example.org"))
                response=self.client.post("/voice/session",headers=self.origin)
                self.assertEqual(response.status_code,200 if code==200 else 502)
                self.assertNotIn("fake-secret",response.text)
                if code==200:
                    self.assertEqual(response.json(),{"signedUrl":"wss://example.org/session"})
                    self.assertEqual(response.headers["cache-control"],"no-store")
