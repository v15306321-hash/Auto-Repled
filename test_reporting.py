import os
import unittest
from datetime import datetime
from unittest.mock import patch
import mailing_panel as mail


class Reporting(unittest.TestCase):
    def test_clients_only(self):
        with patch.dict(os.environ, BOT_TOKEN="11111:dummy", GEMINI_API_KEY="dummy",
                        BASE_URL="https://example.org", ADMIN_ID="123", CLIENT_STATS_EXCLUDE="123,456"):
            import bot
        with patch.object(bot,"memory",{}), patch.object(bot,"waiting_owner",{123:"test",456:"test",789:"ok"}):
            bot.ensure_memory()
            bot.memory["stats"][bot.today()]={"orders":100}
            for uid in (123,456,789):
                for key in ("orders","bot_messages","msg_in","replies","bot_users","paid","leads","pay_views"):
                    bot.bump(key,uid)
                bot.memory["receipts"][str(uid)]={"name":str(uid)}
                bot.memory["orders"].append({"name":str(uid),"uid":uid})
                bot.memory["leads_log"].append({"label":str(uid),"chat":uid})
            for days in (0,1,7,30):
                panel=bot.mini_dashboard(days)
                self.assertEqual(panel["questions"],1)
                self.assertEqual(panel["receipts"],1)
                self.assertEqual(panel["trend"][-1]["total"],1)
                self.assertEqual([r["name"] for r in panel["orders"]],["789"])
                self.assertEqual(set(bot.stats_sum(days).values()),{1})
            self.assertNotIn("456",bot.leads_screen()[0])
            self.assertNotIn("456",bot.orders_screen()[0])
            self.assertEqual(bot.memory["stats"][bot.today()]["orders"],100)

    def test_outreach_counts(self):
        now=datetime(2026,12,22,14,tzinfo=mail.TZ)
        files={"autopilot.json":{"day":"2026-12-22","stages":{}},
               "outreach.json":{"sent":{"1":{"date":"2026-12-22","at":"2026-12-22T10:00:00+00:00",
                                             "scheduled":True,"recipient":"private"},
                                        "2":{"date":"2026-12-21","account":"acc2"}}},
               "last_search.json":{"rows":{"acc2":{"done":14,"planned":20}}},
               "followups.json":{"chats":{"42":{"sent_at":"2026-12-21T22:00:00+00:00"}}}}
        files["funnel.json"]={"day":"2026-12-22","limit":30,"scheduled":19,"recipient":"private"}
        day=mail.summarize(files,1,now)
        self.assertEqual(day["funnel"],dict(limit=30,scheduled=1,reserve=0))
        files["funnel.json"]["day"]="2026-12-21"
        self.assertIsNone(mail.summarize(files,1,now)["funnel"])
        self.assertEqual((day["greetings"],day["pending"],day["followed"]),(1,1,1))
        self.assertEqual(day["rows"][1]["done"],14)
        self.assertNotIn("private",str(day))
        self.assertEqual(mail.summarize(files,7,now)["greetings"],2)

    def test_ai_numbers_only(self):
        import asyncio
        from unittest.mock import AsyncMock, MagicMock
        with patch.dict(os.environ, BOT_TOKEN="11111:dummy", GEMINI_API_KEY="dummy",
                        BASE_URL="https://example.org", ADMIN_ID="123", CLIENT_STATS_EXCLUDE="123,456"):
            import bot
        f=dict(limit=30,scheduled=5,reserve=1,missing=3,skipped=0,other_failures=0,language=8)
        client=MagicMock()
        answer=MagicMock()
        answer.choices[0].message.content="<example>"
        create=client.chat.completions.create=AsyncMock(return_value=answer)
        payload=dict(funnel=f,checkErrors=0,steps={},rows=["private"])
        with patch.object(mail,"report",AsyncMock(return_value=payload)), patch.object(bot,"openai_client",client), patch.object(bot,"openai_models",["mock"],create=True):
            note=asyncio.run(bot.daily_audit())
            self.assertIn("25",note)
            self.assertIn("&lt;example&gt;",note)
            self.assertNotIn("private",str(create.call_args))
            create.side_effect=TimeoutError
            self.assertIn("25",asyncio.run(bot.daily_audit()))
