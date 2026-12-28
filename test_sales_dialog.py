"""All Telegram and model traffic is mocked."""
import unittest
import os
from unittest.mock import AsyncMock, patch
from collections import defaultdict, deque
from types import SimpleNamespace as NS
import sales_dialog as sales


class Dialogue(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(os.environ, BOT_TOKEN="11111:dummy", GEMINI_API_KEY="dummy",
                        BASE_URL="https://example.org", ADMIN_ID="123", CLIENT_STATS_EXCLUDE="123,456"):
            import bot
        self.b = bot
        self.cid = 3456
        self.api = AsyncMock()
        self.api.id = 45890
        bot.demo_library._cache.clear()
        self.api.send_media_group.return_value = [NS(video=NS(file_id=str(i))) for i in range(3)]
        no_database=patch.object(bot.demo_library,"lookup",return_value=("test",None))
        no_database.start()
        self.addCleanup(no_database.stop)
        no_write=patch.object(bot.demo_library,"persist")
        no_write.start()
        self.addCleanup(no_write.stop)
        files=[bot.demo_library.BufferedInputFile(str(n).encode(),filename=f"{n}.mp4") for n in range(3)]
        self.loader = patch.object(bot.demo_library,"load",return_value=files)
        self.mock_load = self.loader.start()
        self.addCleanup(self.loader.stop)
        fixtures = dict(memory={}, history=defaultdict(lambda:deque(maxlen=20)), bot=self.api,
                        owner_id=AsyncMock(return_value=123), ask_model=AsyncMock(),
                        entry_role=AsyncMock(return_value="greeting"),managed=AsyncMock(return_value=True),active_connection={},last_client_msg={},
                        mark_read=AsyncMock(), save_memory=AsyncMock(), handed_off=set(),
                        awaiting_example=set(), notified_leads=set(), paused_until={}, leads={},
                        waiting_owner={}, client_chats=set(), pending={}, client_names={}, client_labels={}, PORTFOLIO={})
        for k,v in fixtures.items():
            p = patch.object(bot,k,v)
            p.start()
            self.addCleanup(p.stop)
        bot.ensure_memory()
        self.h = bot.history[self.cid]

    async def say(self, message, *answers):
        self.h.append(dict(role="user",content=message))
        self.b.ask_model.side_effect = list(answers)
        start = len(self.api.send_message.await_args_list)
        old = self.api.send_media_group.await_count
        await self.b.reply(self.cid,"biz")
        if self.api.send_media_group.await_count > old:
            group = self.api.send_media_group.await_args.kwargs
            self.assertEqual(len(group["media"]),3)
            self.assertEqual(group["business_connection_id"],"biz")
            self.assertEqual(group["chat_id"],self.cid)
            self.assertTrue(all(m.supports_streaming for m in group["media"]))
            return [group["media"][0].caption]
        return [x.args[1] for x in self.api.send_message.await_args_list[start:] if x.args[0]==self.cid]

    async def test_album_invalid_id_retries_only_explicit_rejection(self):
        from aiogram.exceptions import TelegramBadRequest
        from aiogram.methods import SendMediaGroup
        demo=self.b.demo_library
        bad=TelegramBadRequest(method=SendMediaGroup.model_construct(),message="wrong file identifier")
        demo._cache[(self.api.id,demo.VERSION,"food")]=["a","b","c"]
        self.api.send_media_group.side_effect=[bad,self.api.send_media_group.return_value]
        self.assertTrue(await demo.send(self.api,"biz",self.cid,"food","Видео",lambda:True))
        self.assertEqual(self.api.send_media_group.await_count,2)
        self.mock_load.assert_called_once()
        self.api.send_media_group.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):
            await demo.send(self.api,"biz",self.cid,"food","Видео",lambda:True)
        self.assertEqual(self.api.send_media_group.await_count,3)

    async def test_inspection_only_owner_in_private(self):
        from leadfinder import inspections
        chat=NS(type="private",id=123)
        cb=NS(message=NS(chat=chat),from_user=NS(id=456),data="audit:review:0",answer=AsyncMock())
        item=("a"*32,dict(company="<Кафе>",source="testcafe",target="testcafebot",kind="bot",
                           issue="Проверить приём заявок"),inspections.datetime.now())
        with patch.object(self.b,"ADMIN_ID",123),patch.object(self.b.store,"enabled",return_value=True), \
                patch.object(inspections,"dashboard",return_value=({},[item])) as db, \
                patch.object(self.b,"show",new_callable=AsyncMock) as show:
            await self.b.on_inspections(cb)
            cb.from_user.id=123
            chat.type="group"
            await self.b.on_inspections(cb)
            db.assert_not_called()
            chat.type="private"
            await self.b.on_inspections(cb)
            args=show.await_args.args
            self.assertIn("&lt;Кафе&gt;",args[2])
            for row in args[3].inline_keyboard:
                for btn in row:
                    self.assertLessEqual(len((btn.callback_data or "").encode()),64)
            self.api.send_message.assert_not_called()

    async def test_name_does_not_imply_location(self):
        self.h.append(dict(role="assistant",content="Здравствуйте"))
        await self.say("Добрый день","Как могу к вам обращаться? [NAME]")
        msg, = await self.say("Арман", "Делаю сайты для заведений Ташкента. Вам интересно?",
                             "Я Влад, занимаюсь сайтами. Чем вы занимаетесь? [DETAIL]")
        self.assertNotIn("Ташкент", msg)
        self.assertNotIn("заведений", msg)
        self.assertEqual(msg.count("?"),1)
        msg, = await self.say("У нас производство мебели","Я делаю сайты. В каталоге можно показать варианты отделки. Как клиенты выбирают материал? [DETAIL]")
        self.assertIn("отделки",msg)
        self.assert_open()

    def assert_open(self):
        self.assertNotIn(self.cid,self.b.handed_off)
        self.assertNotIn(self.cid,self.b.waiting_owner)
        self.assertEqual(self.b.memory["leads_log"],[])
        self.assertFalse(any(x.args[0]==123 for x in self.api.send_message.await_args_list if x.args))

    async def test_hookah_offer_show_handoff(self):
        await self.say("Я Антон, у нас кальянная", "Показать вариант с бронированием столиков? [OFFER]")
        self.h.clear()  # no transcript after restart
        msg, = await self.say("Да", "Можно адаптировать бронь или сделать свой дизайн. Вам важнее бронь или афиша? [DETAIL]")
        self.mock_load.assert_called_once_with("hookah")
        self.assertNotIn("http",msg)
        self.assertNotIn("t.me",msg)
        self.assertNotIn("наша работа",msg.lower())
        self.assert_open()
        self.assertEqual(await self.say("Бронь и выбор зала"),[])
        self.assertIn(self.cid,self.b.handed_off)
        self.assertNotIn(self.cid,self.b.leads)
        self.assertEqual(len(self.b.memory["leads_log"]),1)
        self.assertEqual(len([x for x in self.api.send_message.await_args_list if x.args[0]==123]),1)

    async def test_untrusted_output_never_sent(self):
        result=await self.say("Покажите пример для кальянной","Наш проект https://bad.example? [LEAD:food]",
                              "Наша работа пользуется хорошим спросом. Подойдёт?")
        self.assertEqual(result,[])
        self.assert_open()

    async def test_exact_portfolio_on_clarification(self):
        await self.say("Покажите пример сайта", "В какой сфере вы работаете? [DETAIL]")
        msg, = await self.say("Магазин одежды", "Для вещей можно добавить фильтр по размерам. Какие фильтры нужны вам?")
        self.mock_load.assert_called_once_with("clothes")
        self.assertNotIn("http",msg)
        self.assertNotIn("AvenueDigital/45",msg)
        answer, = await self.say("Хочу по размеру. Сколько стоит?")
        self.assertIn("дизайн",answer)
        self.assertNotIn("$",answer)
        self.assertNotIn(self.cid,self.b.handed_off)

    async def test_refusal(self):
        self.assertEqual(await self.say("Спасибо, не надо"),[])
        self.b.ask_model.assert_not_awaited()
        self.api.send_message.assert_not_awaited()
        self.assertIn(self.cid,self.b.handed_off)

    async def test_approval_and_unknown(self):
        result=await self.say("У меня кальянная, я директор", "Как насчёт сайта? [LEAD:food]",
                              "Хотите, чтобы гости могли бронировать места? [DETAIL]")
        self.assertEqual(len(result),1)
        self.assertNotIn("https",result[0])
        self.assertNotIn("[",result[0])

    async def test_race(self):
        async def interrupt(*args):
            self.b.memory["paused"] = True
            return "Какой сайт нужен?"
        self.b.ask_model=interrupt
        # Use a business detail so the model callback can simulate an owner intervention.
        self.h.append(dict(role="user",content="Делаем мебель на заказ"))
        await self.b.reply(self.cid,"biz")
        self.api.send_message.assert_not_awaited()

    async def test_request_bot_not_website(self):
        msg, = await self.say("У нас кондитерская, покажите пример бота",
                              "В Mini App заказ можно передавать сразу на кухню. Как принимаете заказы сейчас?")
        self.assertIn("AvenueDigital/45",msg)

    async def test_external_uz(self):
        msg, = await self.say("Stomatologiya uchun sayt namunasini ko'rsating",
                              "Sizga ham onlayn yozilish kerakmi? [DETAIL] [UZ]")
        self.mock_load.assert_called_once_with("dental")
        self.assertNotIn("http",msg)
        self.assertNotIn("наша работа",msg.lower())
        self.assertIn("uchta",msg)

    def test_selection(self):
        for text,expected in [("Кальянная с кафе","hookah"),("Стоматологическая клиника","dental"),
                              ("Врач в клинике","clinic"),("Кофейня","coffee"),("кальянная и отель","unclear"),
                              ("Мы не кальянная","unclear"),("Номер телефона",""),("Магазин телефонов","phones")]:
            self.assertEqual(sales.sector(text),expected)
        self.assertIsNone(sales.example("other","site",{"other":"https://example.org"}))
        self.assertIsNone(sales.example("hookah","bot",{}))
        self.assertFalse(sales.example("bakery","site",{}).own)
        self.assertFalse(sales.example("hookah","site",{"hookah_site":"https://t.me/AvenueDigital/45"}).own)
        self.assertFalse(sales.wants_demo("пришлите прайс"))
        self.assertNotIn("Ташкента",self.b.customer_prompt("ru"))

    async def test_only_own(self):
        msg, = await self.say("У нас кальянная. Покажите только ваши работы","Такого кейса для показа пока нет. Вам было бы интересно обсудить свой дизайн?")
        self.assertNotIn("http",msg)
        self.api.send_media_group.assert_not_awaited()
        self.assert_open()

    async def test_missing_example(self):
        msg, = await self.say("Покажите пример бота для стоматологии",
                              "Готового примера под такую задачу пока нет. Что ближе, свой дизайн или адаптация знакомого решения? [DETAIL]")
        self.assertNotIn("https",msg)
        self.assertEqual(await self.say("Свой дизайн, запись по врачам"),[])
        self.assertIn(self.cid,self.b.handed_off)

    async def test_template_only_after_choice(self):
        self.h.append(dict(role="assistant",content="Здравствуйте"))
        m, = await self.say("Сколько стоит лендинг?")
        self.assertEqual(m.count("?"),1)
        self.assertNotRegex(m, r"[0-9$]")
        self.h.clear()
        next_msg, = await self.say("Авторский дизайн мне не важен, подойдёт шаблон")
        self.assertIn(self.b.pricing.service("landing","ru")["once"],next_msg)
        self.assertNotIn("390",next_msg)
        self.b.ask_model.assert_not_awaited()
        self.assertEqual(await self.say("Форма обратной связи"),[])
        self.assertIn(self.cid,self.b.handed_off)

    async def test_customer_reference_and_manual_price(self):
        await self.say("Какой у вас прайс на сайты?")
        reply, = await self.say("Как вот здесь https://example.com")
        self.assertIn("позже",reply)
        self.assertNotRegex(reply,r"[0-9$]")
        self.assertIn(self.cid,self.b.handed_off)
        self.assertIn("стоимость",self.api.send_message.await_args.args[1])

    async def test_custom_estimate(self):
        await self.say("Сколько стоит сайт?")
        reply, = await self.say("Доверяю вам, придумайте сами")
        self.assertIn("позже",reply)
        self.assertIn(self.cid,self.b.memory["handed_off"])

    async def test_no_unasked_numbers(self):
        self.h.append(dict(role="assistant",content="Здравствуйте"))
        reply, = await self.say("Я Иван","Лендинг от $130. Хотите?", "Каким бизнесом вы занимаетесь?")
        self.assertNotIn("130",reply)
        self.b.ask_model.assert_not_awaited()
        self.assertIn("Иван",reply)

    async def test_only_ours_correct(self):
        msg, = await self.say("Покажите только ваши работы для магазина одежды","У нас есть каталог. А какие фильтры нужны вам?")
        self.assertIn("AvenueDigital/36",msg)
        self.api.send_media_group.assert_not_awaited()

    async def test_no_partial_video(self):
        self.mock_load.side_effect = ValueError("absent")
        self.assertEqual(await self.say("Покажите примеры для кальянной","Что вам ближе?"),[])
        self.api.send_media_group.assert_not_awaited()
        self.assert_open()


    async def test_short_answers(self):
        await self.say("Сколько стоит сайт?")
        msg, = await self.say("Готовый")
        self.assertIn("одна страница",msg)
        msg, = await self.say("Одна страница")
        self.assertIn(self.b.pricing.service("landing","ru")["once"],msg)
        self.b.ask_model.assert_not_awaited()

    async def test_client_has_example(self):
        await self.say("А сколько стоит лендинг?")
        msg, = await self.say("У меня есть пример")
        self.assertIn("скриншот",msg)
        self.assertIn(self.cid,self.b.handed_off)
        self.api.send_media_group.assert_not_awaited()

    async def test_refusal_overrides_design(self):
        self.assertEqual(await self.say("Не надо шаблон, больше не пишите"),[])
        self.assertIn(self.cid,self.b.handed_off)
        self.api.send_message.assert_not_awaited()

    def test_scope(self):
        self.assertEqual(len(sales.VIDEO_NICHES),15)
        q = self.b.quote
        for text in ("давайте свой вариант","придумайте сами","второй","по моему макету"):
            self.assertEqual(q.decision(text,{"design":"choose"},"site"),"custom")
        self.assertEqual(q.decision("Из чего состоит сайт?",{},"site"),"")
        self.assertEqual(q.decision("Шаблон или авторский дизайн?",{},"site"),"choose")
        self.assertEqual(q.decision("Второй",{"shown":True},"site"),"custom")

    async def test_album_price_combined(self):
        msg, = await self.say("У нас отель. Покажите видео и сколько стоит лендинг?", "Какой стиль вам ближе? [DETAIL]")
        self.mock_load.assert_called_once_with("hotel")
        self.assertNotRegex(msg,r"[$0-9]|http")
        self.assertIn("дизайн",msg)
        msg, = await self.say("готовый")
        self.assertIn(self.b.pricing.service("landing","ru")["once"],msg)

    async def test_design_question_is_not_choice(self):
        msg, = await self.say("Сколько стоит лендинг и что такое шаблон?")
        self.assertNotRegex(msg,r"[$0-9]")
        self.assertEqual(self.b.memory["sales_state"][str(self.cid)]["stage"],"design")

    async def test_old_detail_is_not_a_project(self):
        self.b.memory["sales_state"][str(self.cid)]={"stage":"detail","cold":True}
        msg, = await self.say("У нас та же сфера деятельности", "[READY]")
        self.assertIn("сайт",msg)
        self.assert_open()

    async def test_seller_in_english(self):
        await self.say("James", "What do you do? [DETAIL] [EN]")
        self.assertEqual(self.b.memory["sales_state"][str(self.cid)]["stage"],"discovery")
        self.h.clear()
        msg, = await self.say("I sell phones","[READY]")
        self.assertIn("phones", msg)
        self.assertIn("storage",msg)
        self.assert_open()
        await self.say("Yes","Which layout works for you? [EN]")
        self.mock_load.assert_called_once_with("phones")
        self.assert_open()

    async def test_existing_bot(self):
        self.b.memory["sales_state"][str(self.cid)]={"stage":"detail","cold":True}
        msg, = await self.say("У меня уже есть бот, что ты можешь для меня сделать?", "[OWNER: уже есть бот]")
        self.assertIn("сайт",msg)
        self.assertIn("бот",msg)
        self.assert_open()
        self.assertEqual(self.b.memory["sales_state"][str(self.cid)]["product"],"site")

    async def test_incoming_price_sheet(self):
        self.h.extend([dict(role="assistant",content="Добрый день"),dict(role="user",content="Остатки. Прайс 1000 сум https://example.com")])
        msg, = await self.say("Здравствуйте", "[OWNER: Принял за покупателя]")
        self.assertIn("сайт",msg)
        self.assertNotIn("прайс",msg)
        self.assert_open()

    async def test_repeated_auto_reply(self):
        await self.say("Наш прайс, обращайтесь","Я по поводу сайта. Как принимаете заявки?")
        self.assertEqual(await self.say("Наш прайс, обращайтесь"),[])
        self.assert_open()

    async def test_stop_before_owner(self):
        self.assertEqual(await self.say("Йўқ, манга кере мас, рахмат"),[])
        self.api.send_message.assert_not_awaited()
        self.b.ask_model.assert_not_awaited()
        self.assertIn(self.cid,self.b.handed_off)

    async def test_stop_in_model(self):
        self.assertEqual(await self.say("vobshe qimiman aka","[STOP]"),[])
        self.api.send_message.assert_not_awaited()
        self.assertIn(self.cid,self.b.handed_off)

    async def test_thanks_is_not_a_lead(self):
        await self.say("Покажите пример для отеля","Какой вариант вам ближе?")
        self.assertEqual(await self.say("Спасибо"),[])
        self.assert_open()

    async def test_first_real_request(self):
        self.assertEqual(await self.say("Нужен сайт с онлайн-записью"),[])
        self.assertIn(self.cid,self.b.handed_off)
        self.assertEqual(len(self.b.memory["leads_log"]),1)
        self.api.send_message.assert_awaited_once()
        self.assertEqual(self.api.send_message.await_args.args[0],123)

    def test_negative_and_positive(self):
        for text in ("Yo'q, rahmat","yoq manga kere mas","yuk keremas","Йук керакмас",
                     "керак эмас", "kerak emsa", "kgrak emas", "manga keremas",
                     "qziqmayman","безовта килманг","манга керемас", "kere mas", "kerakmas",
                     "Yo'q menga kerak emas","not interested", "FUCK YOU!", "fuck off","Пошёл нахуй","не нужно"):
            self.assertTrue(sales.refusal(text), text)
        for text in ("Sayt kerak","Yo‘q, sayt kerak","kerak","менга керак","Керакми?",
                     "Бот уже есть","Хочу сайт","не нужен авторский дизайн","нет, я продаю телефоны"):
            self.assertFalse(sales.refusal(text),text)

    async def test_current_process_not_request(self):
        self.b.memory["sales_state"][str(self.cid)]={"stage":"scope","cold":True}
        msg, = await self.say("У нас запись через телефон","Можно принимать заявки на сайте, когда все заняты. Показать пример? [OFFER]")
        self.assertIn("сайте",msg)
        self.assert_open()

    async def test_abuse_silent(self):
        self.assertEqual(await self.say("Fuck off!"),[])
        self.b.ask_model.assert_not_awaited()
        self.api.send_message.assert_not_awaited()
        self.assertIn(self.cid,self.b.handed_off)
        self.assertEqual(self.b.memory["leads_log"],[])

    def test_phone_trade(self):
        for phrase in ("Продаю телефоны","I sell phones","Продаю iPhone","telefon sotaman"):
            self.assertEqual(sales.sector(phrase),"phones")

    async def test_choosing_a_template_is_not_a_refusal(self):
        await self.say("Сколько стоит лендинг?")
        msg, = await self.say("Мне не нужен авторский дизайн")
        self.assertIn(self.b.pricing.service("landing","ru")["once"],msg)
        self.assert_open()

    async def test_delayed_greeting_after_restart(self):
        import json
        incoming = NS(sender_business_bot=None,chat=NS(id=self.cid),text="Приветствую",caption=None,
                      from_user=NS(id=123),business_connection_id="biz")
        await self.b.on_message(incoming)
        self.assertTrue(self.b.memory["sales_state"][str(self.cid)]["cold"])
        self.b.save_memory.assert_awaited_once()
        self.b.memory=json.loads(json.dumps(self.b.memory))
        self.b.client_chats.clear()
        self.h.clear()
        msg, = await self.say("Добрый день")
        self.b.ask_model.assert_not_awaited()
        self.assertEqual(msg,"Как к вам обращаться?")
        self.assertNotRegex(msg,r"задач|нужен|планируете")
        self.assertEqual(msg.count("?"),1)
        self.assert_open()
        self.h.clear()
        self.assertEqual(await self.say("Здравствуйте!"),[])
        self.b.ask_model.assert_not_awaited()

    async def test_unknown_initiator(self):
        msg, = await self.say("Добрый день! 👋","Нужен сайт или бот?")
        self.assertEqual(msg,"Как к вам обращаться?")
        self.assertNotIn("нужен",msg.lower())
        self.b.ask_model.assert_not_awaited()

    async def test_greeting_and_question(self):
        self.h.extend([dict(role="assistant",content="Приветствую"),dict(role="user",content="Добрый день")])
        msg, = await self.say("Сколько стоит лендинг?")
        self.assertIn("дизайн",msg)
        self.assertIn("Avenue Digital",msg)
        self.assertNotIn("обращаться",msg)

    async def test_english_intro(self):
        msg, = await self.say("Hello 👋")
        self.assertEqual(msg,"What should I call you?")
        self.assertEqual(msg.count("?"),1)
        self.b.ask_model.assert_not_awaited()

    async def test_intro_who(self):
        msg, = await self.say("Здравствуйте! Вы кто?")
        self.assertIn("Влад",msg)
        self.assertIn("Avenue Digital",msg)
        self.assertNotIn("нужен",msg)
        self.b.ask_model.assert_not_awaited()

    async def test_greeting_owner_intervenes(self):
        async def pause(*args):
            self.b.memory["paused"]=True
        self.b.mark_read.side_effect=pause
        self.assertEqual(await self.say("Добрый день"),[])
        self.api.send_message.assert_not_awaited()

    async def test_no_project_quiz_after_name(self):
        await self.say("Добрый день")
        msg, = await self.say("Сергей", "Какая задача перед вами стоит — нужен сайт, Telegram-бот или планируете другой проект?",
                              "Сергей, приятно познакомиться. Чем вы занимаетесь? [DISCOVERY]")
        self.assertIn("занимаетесь",msg)
        self.assertIn("Сергей, приятно",msg)
        self.assertIn("Avenue Digital",msg)
        self.assertNotIn("нужен",msg)
        self.assert_open()

    def test_multilingual_opening(self):
        from sales_intent import opening
        for value in ("Salom","Assalomu alaykum","Va alaykum assalom","Ассалому алайкум"):
            self.assertEqual(opening(value),("uz","hello"))
        for value in ("Здравствуйте, хочу заказать сайт","Добрый день, не надо","Hi, I sell phones"):
            self.assertIsNone(opening(value))

    async def test_owner_reply_cancels_greeting(self):
        async def owner_typed(*args):
            self.h.append(dict(role="assistant",content="Я уже сам ответил"))
        self.b.mark_read.side_effect=owner_typed
        self.assertEqual(await self.say("Добрый вечер"),[])
        self.api.send_message.assert_not_awaited()

    async def test_decline_with_greeting(self):
        self.assertEqual(await self.say("Добрый день, не нужно, спасибо"),[])
        self.api.send_message.assert_not_awaited()
        self.b.ask_model.assert_not_awaited()

    async def test_name_followed_by_two_bad_suggestions(self):
        await self.say("Здравствуйте")
        msg, = await self.say("Иван","Вам нужен сайт?", "Что вам нужно, бот или сайт?")
        self.assertIn("Иван, приятно",msg)
        self.assertIn("Влад",msg)
        self.assertNotIn("нужен",msg)
        self.assertEqual(msg.count("?"),1)
        self.assert_open()

    async def test_personal_never_downloaded(self):
        self.b.entry_role.return_value="skip"
        msg=NS(sender_business_bot=None,chat=NS(id=self.cid),text=None,caption=None,voice=NS(),
               from_user=NS(id=self.cid),business_connection_id="biz")
        await self.b.on_message(msg)
        self.api.download.assert_not_awaited()
        self.api.send_message.assert_not_awaited()
        self.b.ask_model.assert_not_awaited()
        self.assertFalse(self.h)

    async def test_sticker_greeting_end_to_end(self):
        self.b.entry_role.return_value="client"
        msg=NS(sender_business_bot=None,chat=NS(id=self.cid),text=None,caption=None,sticker=NS(emoji="👋"),
               from_user=NS(id=self.cid,username=None,full_name="Магазин"),business_connection_id="biz",message_id=32)
        with patch.object(self.b.media_input,"interpret",AsyncMock(return_value="Ассаляму алейкум")),patch.object(self.b,"DEBOUNCE_SECONDS",0):
            await self.b.on_message(msg)
            await self.b.pending[self.cid]
        self.assertEqual(self.api.send_message.await_args.args[1],"Sizga qanday murojaat qilay?")
        self.b.ask_model.assert_not_awaited()

    async def test_owner_takes_over(self):
        self.b.entry_role.return_value="manual"
        msg=NS(sender_business_bot=None,chat=NS(id=self.cid),text="Отвечу сам",caption=None,
               from_user=NS(id=123),business_connection_id="biz")
        await self.b.on_message(msg)
        self.assertFalse(self.h)
        self.api.send_message.assert_not_awaited()
        self.b.ask_model.assert_not_awaited()

    async def test_existing_bot_enqueued(self):
        self.b.last_client_msg[self.cid]=25
        self.b.client_labels[self.cid]="@verified"
        with patch.object(self.b.store,"enabled",return_value=True),patch.object(self.b.store,"customer",return_value=b"x"),patch.object(self.b.store,"safe",AsyncMock(side_effect=[[],True])) as call:
            self.assertEqual(await self.say("У меня есть бот, что можешь предложить?"),[])
            self.assertIs(call.await_args.args[0],self.b.store.enqueue)
            self.assertEqual(call.await_args.args[1]["username"],"verified")
        self.b.ask_model.assert_not_awaited()
