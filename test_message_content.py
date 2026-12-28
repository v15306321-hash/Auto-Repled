"""Exercise owner edits without making Telegram or AI requests."""
import os
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch
from urllib.parse import urlparse,parse_qs
from aiogram.types import MessageEntity
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage
import message_content as mc

with patch.dict(os.environ, BOT_TOKEN="12345:dummy", BASE_URL="https://test.invalid",
                ADMIN_ID="123", CLIENT_STATS_EXCLUDE="123,456", GEMINI_API_KEY="dummy"):
    import bot as b


def incoming(text=None, **kw):
    msg=NS(text=text,caption=None,photo=None,video=None,media_group_id=None,
           entities=[],caption_entities=[],answer=AsyncMock())
    vars(msg).update(kw)
    return msg


class Editor(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot=AsyncMock()
        for field,value in (("bot",self.bot),("ADMIN_ID",123),("editing",{}),("admin_input",{}),
                            ("save_memory",AsyncMock()),("memory_dirty",False)):
            obj=patch.object(b,field,value)
            obj.start()
            self.addCleanup(obj.stop)
        tmp=patch.dict(b.memory,messages={},buttons={},menu_order=[])
        tmp.start()
        self.addCleanup(tmp.stop)

    def test_links(self):
        for lang in b.tx.LANGS:
            for key in b.tx.ITEMS:
                _,markup=b.shop_screen(lang,"item:"+key)
                for button,view in zip([row[0] for row in markup.inline_keyboard][1:3],["order","payment"]):
                    self.assertIsNone(button.callback_data)
                    q=parse_qs(urlparse(button.web_app.url).query)
                    self.assertEqual((q["view"],q["item"],q["lang"]),([view],[key],[lang]))
        b.memory["buttons"]["btn_order"]={"hidden":True}
        self.assertIsNone(b.ebtn("ru","btn_order","s:order:menu"))

    async def test_owner_menu(self):
        async def click(action):
            await b.on_content_button(NS(data="cms:"+action,answer=AsyncMock(),from_user=NS(id=123),
                                          message=NS(chat=NS(id=123))))
        await click("open:menu:ru")
        token=b.editing[123]["token"]
        await click("media:"+token)
        emoji=MessageEntity(type="custom_emoji",custom_emoji_id="234",offset=0,length=2)
        await b.on_admin_message(incoming(photo=[NS(file_id="img")],caption="🔥 <текст>",caption_entities=[emoji]))
        self.assertFalse(b.memory["messages"])
        await click("save:"+token)
        self.assertFalse(b.memory["messages"])
        await click("save:"+b.editing[123]["token"])
        b.save_memory.assert_awaited_once()
        json.dumps(b.memory["messages"])
        await b.show_shop(None,456,"ru","menu")
        call=self.bot.send_photo.await_args
        self.assertEqual(call.args,(456,"img"))
        self.assertEqual(call.kwargs["caption_entities"],[emoji])
        self.assertEqual(call.kwargs["caption"],"🔥 <текст>")
        self.assertIsNone(call.kwargs["parse_mode"])
        await b.show_shop(None,456,"uz","menu")
        self.assertEqual(self.bot.send_message.await_args.args[0],456)
        await click("open:menu:ru")
        await click("reset:"+b.editing[123]["token"])
        await click("save:"+b.editing[123]["token"])
        self.assertNotIn("ru:menu",b.memory["messages"])

    async def test_access(self):
        q=NS(data="cms:open:menu:ru",answer=AsyncMock(),from_user=NS(id=456),message=NS(chat=NS(id=456)))
        await b.on_content_button(q)
        self.assertFalse(b.editing)
        self.bot.send_message.assert_not_awaited()

    def test_attachments_and_limits(self):
        doc=mc.capture(incoming("🔥"),{},case=True)
        changed=mc.capture(incoming(video=NS(file_id="film")),doc,case=True)
        self.assertEqual(changed["text"],"🔥")
        self.assertEqual(changed["kind"],"video")
        self.assertNotIn("file",doc)
        with self.assertRaises(ValueError):
            mc.capture(incoming("🔥"*501),{},case=True)
        with self.assertRaises(ValueError):
            mc.capture(incoming(media_group_id="group"),{})

    async def test_emoji_fallback_only_on_rejection(self):
        doc=dict(text="🔥 hi",entities=[dict(type="custom_emoji",offset=0,length=2,custom_emoji_id="42"),
                                       dict(type="bold",offset=3,length=2)])
        self.bot.send_message.side_effect=[TelegramBadRequest(SendMessage(chat_id=1,text="a"),"CUSTOM_EMOJI_INVALID"),None]
        await mc.send(self.bot,1,doc,"")
        self.assertEqual(self.bot.send_message.await_args.kwargs["entities"][0].type,"bold")
        self.bot.send_message.reset_mock()
        self.bot.send_message.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):
            await mc.send(self.bot,1,doc,"")
        self.bot.send_message.assert_awaited_once()

    def test_dynamic_payment_details(self):
        b.memory["payment"]="123 <A>"
        view=b.menu_doc("ru","pay",{"text":"Оплата"})
        self.assertIn("123 <A>",view["text"])
        self.assertIn(b.pricing.service("landing","ru")["monthly"],
                      b.menu_doc("ru","item_landing",{"text":"Сайт"})["text"])

    async def test_per_language_attachments(self):
        async def click(action):
            await b.on_content_button(NS(data="cms:"+action,answer=AsyncMock(),from_user=NS(id=123),
                                         message=NS(chat=NS(id=123))))
        async def tool(action):
            await click(action+":"+b.editing[123]["token"])
        async def attach(language, msg):
            await click("open:menu:"+language)
            await tool("media")
            self.assertIn(b.tx.LANGS[language][1],self.bot.send_message.await_args.args[1])
            await b.on_admin_message(msg)
            await tool("save")

        await attach("ru",incoming(photo=[NS(file_id="ru-picture")],caption="Привет"))
        await attach("uz",incoming(video=NS(file_id="uz-film"),caption="Salom"))
        self.assertIn("Фото",b.language_rows("menu")[0][0].text)
        self.assertIn("Видео",b.language_rows("menu")[1][0].text)
        self.assertTrue(all("Без вложения" in row[0].text for row in b.language_rows("prices")))

        # Round-trip through the same pinned JSON read by startup.
        data=json.dumps(b.memory,ensure_ascii=False).encode()
        b.memory["messages"]={}
        self.bot.get_chat.return_value=NS(pinned_message=NS(document=NS(file_name="memory.json"),message_id=9))
        self.bot.download.side_effect=lambda document,destination:destination.write(data)
        with patch.object(b,"memory_msg_id",0):
            await b.load_memory()
        self.bot.reset_mock()
        await b.show_shop(None,456,"ru","menu")
        await b.show_shop(None,457,"uz","menu")
        await b.show_shop(None,458,"kk","menu")
        self.assertEqual(self.bot.send_photo.await_args.args,(456,"ru-picture"))
        self.assertEqual(self.bot.send_photo.await_args.kwargs["caption"],"Привет")
        self.assertEqual(self.bot.send_video.await_args.args,(457,"uz-film"))
        self.assertEqual(self.bot.send_video.await_args.kwargs["caption"],"Salom")
        self.assertEqual(self.bot.send_message.await_args.args,(458,b.t("kk","welcome")))
        await attach("ru",incoming(video=NS(file_id="ru-replacement")))
        self.assertEqual(b.memory["messages"]["ru:menu"]["text"],"Привет")
        self.assertEqual(b.memory["messages"]["ru:menu"]["file"],"ru-replacement")
        await click("open:menu:ru")
        await tool("detach")
        await tool("save")
        self.assertNotIn("file",b.memory["messages"]["ru:menu"])
        self.assertEqual(b.memory["messages"]["uz:menu"]["file"],"uz-film")
        await click("open:menu:ru")
        await tool("reset")
        await tool("save")
        self.assertEqual(list(b.memory["messages"]),["uz:menu"])

    async def test_stale_language_reply(self):
        async def click(action):
            await b.on_content_button(NS(data="cms:"+action,answer=AsyncMock(),from_user=NS(id=123),
                                         message=NS(chat=NS(id=123))))
        for index,lang in enumerate(b.tx.LANGS,1):
            await click("open:menu:"+lang)
            self.bot.send_message.return_value=NS(message_id=index)
            await click("media:"+b.editing[123]["token"])
        stale=incoming(photo=[NS(file_id="old")],reply_to_message=NS(message_id=1))
        await b.on_admin_message(stale)
        stale.answer.assert_awaited_once()
        self.assertFalse(b.editing[123]["doc"])
        self.assertFalse(b.memory["messages"])
        self.assertIn(123,b.admin_input)
