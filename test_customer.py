"""Offline regression scenarios. Telegram, the model and writes are mocked."""
import asyncio
import unittest
import os
import time
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch

import bot_check as check
import managed_threads as threads
import client_dialog as dialogue
import media_input as media
from telethon import types


class Customer(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.when=datetime.now(timezone.utc).replace(hour=12)
        self.entity=types.User(id=1515,username="store_manager")
        self.bot_peer=types.User(id=1742,username="sales_shop_bot",bot=True)
        self.c=AsyncMock()
        self.c.get_entity.return_value=self.bot_peer
        self.data=dict(handle="sales_shop_bot",start_id=3,start_at=time.time()-650,bot_id=1742,owner=999,lang="ru")
        self.start=NS(id=3,out=True,message="/start",date=self.when)
        self.record=dict(at=(self.when-timedelta(days=40)).isoformat(),text="Приветствую")
        self.greeting=self.msg(1,"Приветствую",40)
        self.sample=self.msg(2,"Три сторонних сайта для ориентира",2.1)
        self.reminder=self.msg(3,threads.store.REMINDER,31,auto=False)
        self.control=dict(greeting=1,reminder=3,at=self.reminder.date)

    def msg(self,i,text,days=0,out=True,auto=True):
        return NS(id=i,message=text,date=self.when-timedelta(days=days),out=out,
                  via_business_bot_id=954 if auto and i!=1 else None,grouped_id=None,reactions=None)

    def test_names_and_niche(self):
        history=[dict(role="assistant",content="Как к вам обращаться?"),dict(role="user",content="Сергей"),
                 dict(role="user",content="Продаю телефоны")]
        self.assertEqual(dialogue.facts(history,{}),("Сергей","phones"))
        self.assertEqual(dialogue.extract_name("мы продаём",True),"")
        self.assertEqual(dialogue.extract_name("Добрый день",True),"")
        self.assertEqual(dialogue.check_request("У меня есть бот, что можешь предложить?",{}),[])

    def test_candidates(self):
        self.assertEqual(check.choose("","",["@abcdebot"],[])[0],"")
        self.assertEqual(check.choose("@abcdebot","",["@abcdebot","@abcdebot"],[]),("abcdebot",{"abcdebot":3}))
        self.assertEqual(check.choose("@abcdebot","@other_bot",[],[])[0],"")
        self.assertEqual(check.choose("@abcdebot","@other_bot",[],["other_bot"])[0],"other_bot")
        self.assertEqual(check.choose("@abcdebot","",[],["wrongbot"])[0],"")

    async def test_never_touch_existing(self):
        self.c.get_messages.return_value=[self.start]
        with patch.object(check,"evidence",AsyncMock(return_value="sales_shop_bot")):
            result=await check.start(self.c,1,b"key",self.data)
        self.assertEqual(result,"existing")
        self.c.send_message.assert_not_awaited()
        self.c.delete_dialog.assert_not_awaited()

    async def test_exact_start(self):
        self.c.get_messages.return_value=[]
        self.c.send_message.return_value=self.start
        with patch.object(check,"evidence",AsyncMock(return_value="sales_shop_bot")),patch.object(check.store,"current",return_value=True),patch.object(check.store,"update") as save,patch.object(check.cloud_guard,"reserve"),patch.object(check.cloud_guard,"guard"):
            result=await check.start(self.c,1,b"key",self.data)
        self.assertEqual(result,"waiting")
        self.c.send_message.assert_awaited_once_with(self.bot_peer,"/start")
        self.assertEqual(save.call_args.args[3],"waiting")

    async def test_wait_and_cleanup(self):
        self.c.get_messages.return_value=[self.start]
        self.data.update(start_at=time.time()-599)
        self.assertEqual(await check.review(self.c,self.data),"waiting")
        self.c.delete_dialog.assert_not_awaited()
        self.data.update(start_at=time.time()-601)
        self.c.get_messages.side_effect=[[self.start],[]]
        with patch.object(check.cloud_guard,"guard"):
            self.assertEqual(await check.review(self.c,self.data),"silent")
        self.c.delete_dialog.assert_awaited_once_with(self.bot_peer,revoke=False)
        self.assertIn("10 минут",dialogue.result_text(dict(self.data,result="silent")))

    async def test_keep_human_message(self):
        response=NS(id=4,out=False,message="Welcome",sender_id=1742,date=self.when)
        self.c.get_messages.return_value=[self.msg(5,"Проверяю сам"),response,self.start]
        self.assertEqual(await check.review(self.c,self.data),"answered")
        self.c.delete_dialog.assert_not_awaited()

    def test_cleanup_rules(self):
        rows=[self.greeting,self.reminder]
        self.assertTrue(threads.validate(rows,self.record,self.control))
        self.assertEqual(threads.decision(rows,self.control,self.entity,self.when),"delete")
        self.assertEqual(threads.decision(rows,self.control,self.entity,self.when-timedelta(days=2)),"")
        self.assertEqual(threads.decision(rows+[self.msg(4,"Ответ",out=False)],self.control,self.entity,self.when),"")
        self.assertEqual(threads.decision([self.greeting],{},self.entity,self.when),"")
        self.assertFalse(threads.validate(rows+[self.msg(4,"Сам",auto=False)],self.record,self.control))
        self.assertFalse(threads.validate(rows,self.record,dict(self.control,manual=True)))
        self.assertEqual(threads.decision([self.greeting],{"blocked":True},self.entity,self.when),"delete")
        self.entity.deleted=True
        self.assertEqual(threads.decision([self.greeting],{},self.entity,self.when),"delete")
        self.assertEqual(threads.decision([self.greeting],{"manual":True},self.entity,self.when),"")

    def test_album_and_folders(self):
        rows=[self.greeting,self.sample]
        self.assertEqual(threads.decision(rows,{},self.entity,self.when),"remind")
        self.assertEqual(threads.decision(rows,{"stopped":True},self.entity,self.when),"")
        self.assertEqual(threads.decision(rows+[self.msg(6,"Спасибо",out=False)],{},self.entity,self.when),"")
        self.assertEqual(threads.classify(rows,{}),"Не лиды")
        self.assertEqual(threads.classify(rows,{"qualified":True}),"Лиды")
        self.assertEqual(threads.classify(rows+[self.msg(5,"Нет, спасибо",out=False)],{"qualified":True}),"Не лиды")

    async def test_never_delete_after_new_reply(self):
        rows=[self.greeting,self.reminder]
        self.c.get_messages.return_value=list(reversed(rows+[self.msg(4,"Ответ",out=False)]))
        self.assertEqual(await threads.act(self.c,999,self.entity,self.record,b'k',self.control,rows,self.when,True),"")
        self.c.delete_dialog.assert_not_awaited()

    async def test_media(self):
        static=NS(file_size=777,is_video=False,is_animated=False,emoji="👋")
        self.assertEqual(media.attachment(NS(sticker=static))[1],"image/webp")
        self.assertEqual(media.attachment(NS(voice=NS()))[1],"audio/ogg")
        self.assertEqual(media.attachment(NS(video_note=NS()))[1],"video/mp4")
        self.assertEqual(media.meaning(dict(kind="decline",language="uz",text="keremas")),"Нет, спасибо")
        self.assertEqual(media.meaning(dict(kind="speech",text="Я Сергей")),"Я Сергей")
        self.assertEqual(media.meaning(dict(kind="greeting",language="ru",text="Ассаляму алейкум")),"Здравствуйте")
        self.assertEqual(await media.interpret(self.c,NS(sticker=static),None,[]),"Здравствуйте")
        self.assertEqual(await media.interpret(self.c,NS(video=NS(file_size=media.LIMIT+1)),None,[]),"[UNREADABLE]")

    async def test_long_history(self):
        rows=[dict(role="user",content="a"*1000+str(i)) for i in range(75)]
        ask=AsyncMock(return_value="продаёт телефоны")
        out=await dialogue.for_model(rows,{},ask)
        self.assertGreater(ask.await_count,1)
        self.assertEqual(out[-1],rows[-1])
        self.assertIn("телефоны",out[0]["content"])
