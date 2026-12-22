import json
import unittest
from datetime import datetime

import audit_metrics as audit


class Audit(unittest.TestCase):
    def test_no_identifiers_and_no_stale_counters(self):
        now = datetime(2026,12,23,21,tzinfo=audit.mail.TZ)
        day = "2026-12-23"
        old = "2026-12-22"
        files = {"autopilot.json":{"day":day, "stages":{"search":{"status":"running"}}},
                 "outreach.json":{"sent":{"secret":{"recipient":"secret", "date":old}},
                     "failed":{"secret":{"date":day,"reason":"нет такого человека"}}},
                 "last_search.json":{"day":old, "rows":{"acc2":{"done":500}}},
                 "channel_delivery.json":{"day":old,"ids":["secret"]},
                 "funnel.json":{"day":old,"language":25}}
        files["outreach.json"]["cooldown"] = {"leadfinder":"2026-12-24"}
        files["outreach.json"]["skipped"] = {
            "secret":{"date":day,"reason":"уже есть переписка"},
            "secret2":{"date":day,"reason":"уже стоит в отложенных"}}
        result = audit.aggregate(files,{day:{"orders":3,"paid":"secret","secret":1}},now)
        self.assertEqual(result[old]["outreach"]["scheduled"],1)
        self.assertEqual(result[day]["outreach"]["missing"],1)
        self.assertEqual(result[day]["outreach"]["existing_dialog"],1)
        self.assertEqual(result[day]["outreach"]["duplicate"],1)
        self.assertTrue(result[day]["sender_paused"])
        self.assertNotIn("accounts",result[day])
        self.assertNotIn("funnel",result[day])
        self.assertNotIn("channel",result[day])
        self.assertEqual(result[day]["bot"],{"orders":3})
        self.assertNotIn("secret",json.dumps(result))
        files["last_search.json"]={"day":day,"rows":{"acc2":{"status":"wait","done":10,"planned":600,"secret":3}}}
        files["funnel.json"]={"day":day, "limit":30,"recipient":"secret"}
        r = audit.aggregate(files,{},now)[day]
        self.assertEqual(len(r["accounts"]),4)
        self.assertEqual(r["accounts"]["acc2"]["done"],10)
        self.assertEqual(r["funnel"]["limit"],30)
        self.assertNotIn("secret",json.dumps(r))
