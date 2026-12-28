"""Bounded, public, read-only checks. No forms, screenshots, script execution or external redirects."""
import asyncio
import ipaddress
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit

import aiohttp
from aiohttp.resolver import ThreadedResolver

ACTION=re.compile(r"брон|заброни|запис|запиш|заказ|купить|корзин|меню|каталог|book|order|reserve|buyurtma|yozilish|menu",re.I)
UNSAFE=re.compile(r"logout|login|oauth|sign[-_]?out|delete|remove|add[-_]?to|unsubscribe|confirm|callback|admin|pay(?:ment)?/|token|checkout",re.I)


def public(ip):
    ip=ipaddress.ip_address(ip)
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved and
            not getattr(ip,"ipv4_mapped",None) and not getattr(ip,"sixtofour",None)
            and not getattr(ip,"teredo",None))


class PublicResolver(ThreadedResolver):
    async def resolve(self,host,port=0,family=socket.AF_INET):
        answers=await super().resolve(host,port,family)
        if not answers or not all(public(row["host"]) for row in answers):
            raise ValueError("Non-public destination")
        return answers


def safe(url,root):
    try:
        p=urlsplit(url)
        return bool(p.scheme in ("https","http") and p.hostname and not p.port and
             not p.username and not p.password and not p.query and not p.fragment and
             re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,24}",p.hostname) and
             p.hostname.removeprefix("www.")==root and len(url)<=320 and
             not any(c in url for c in ("@","\\","%",";")) and
             not UNSAFE.search(p.path))
    except ValueError:
        return False


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links=[]
        self.link=None
        self.mobile=False
        self.text=[]
        self.ignore=False
        self.phone=False
        self.images=0
        self.form=False

    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ("script","style","noscript","template"):
            self.ignore=True
        if self.ignore:
            return
        if tag=="a":
            href=a.get("href") or ""
            self.phone|=href.startswith(("tel:","tg:","https://t.me/","https://wa.me/"))
            self.link=[href,a.get("aria-label") or a.get("title") or ""]
        if tag=="meta" and (a.get("name") or "").lower()=="viewport":
            self.mobile=True
        if tag=="img":
            self.images+=1
        if tag=="form":
            self.form=True

    def handle_data(self,text):
        if not self.ignore:
            self.text.append(text.strip())
            if self.link:
                self.link[1]+=" "+text

    def handle_endtag(self,tag):
        if tag in ("script","style","noscript","template"):
            self.ignore=False
        if tag=="a" and self.link:
            self.links.append(self.link)
            self.link=None


async def fetch(session,url,root):
    for n in range(3):
        if not safe(url,root):
            return "unknown",url,None
        async with session.get(url,allow_redirects=False) as resp:
            if resp.status in (301,302,303,307,308):
                target=urljoin(url,resp.headers.get("Location",""))
                if target==url or (url.startswith("https:") and target.startswith("http:")):
                    return "unknown",url,None
                url=target
                continue
            if resp.status in (404,410,500,502,503,504):
                return str(resp.status),url,None
            if resp.status!=200 or resp.content_type!="text/html" or resp.headers.get("Content-Encoding","identity")!="identity":
                return "unknown",url,None
            buf=bytearray()
            async for chunk in resp.content.iter_chunked(8192):
                buf.extend(chunk)
                if len(buf)>=180000:
                    break
            html=buf.decode("utf8","replace")
            if re.search(r"captcha|access denied|just a moment|verify you are human|cf-chl-|проверка браузера",html,re.I):
                return "unknown",url,None
            page=Page()
            page.feed(html)
            if len(" ".join(page.text).strip())<35:
                return "unknown",url,None
            return "ok",url,page
    return "unknown",url,None


async def observe(url):
    host=urlsplit(url).hostname.removeprefix("www.")
    connector=aiohttp.TCPConnector(resolver=PublicResolver(),family=socket.AF_INET,limit=1)
    async with aiohttp.ClientSession(connector=connector,cookie_jar=aiohttp.DummyCookieJar(),
            auto_decompress=False,trust_env=False,timeout=aiohttp.ClientTimeout(total=7),
            headers={"User-Agent":"AvenueDigital/1.0 (public site availability check)",
                     "Accept-Encoding":"identity"}) as session:
        try:
            status,page_url,page=await fetch(session,url,host)
            if status!="ok":
                return status,page_url,"страница компании",[]
            notes=[]
            if not page.mobile:
                notes.append("не найден viewport")
            if not page.phone and not page.form:
                notes.append("в доступной разметке не найден прямой контакт")
            actions={}
            for href,title in page.links:
                link=urljoin(page_url,href)
                if ACTION.search(title) and safe(link,host) and link!=page_url:
                    actions.setdefault(link," ".join(title.split())[:48])
            for link,title in list(actions.items())[:2]:
                try:
                    status,final,_=await fetch(session,link,host)
                except (asyncio.TimeoutError,aiohttp.ClientError):
                    # An unverified secondary link must never mark the home page as down.
                    continue
                if status not in ("ok","unknown"):
                    return status,final,title,notes
            return "ok",page_url,"",notes
        except (aiohttp.ClientConnectorCertificateError,aiohttp.ClientSSLError):
            return "unknown",url,"",[]
        except (asyncio.TimeoutError,aiohttp.ClientConnectorError):
            # Connectivity from one region is evidence for private review only.
            return "connection",url,"доступность",[]


def verdict(d,result,now):
    status,page,action,notes=result
    if status in ("unknown","ok"):
        d["notes"]=notes
        return ("unchecked" if status=="unknown" else "reachable"),0
    if status not in ("connection","404","410","500","502","503","504"):
        return "unknown",0
    if d.get("page") and (d["page"]!=page or d["action"]!=action):
        return "unknown",0
    if d.get("errors") and (d["errors"][0]=="connection")!=(status=="connection"):
        return "unknown",0
    stamps=d.setdefault("times",[])
    if stamps and now-stamps[-1]<3*3600:
        return "waiting",3*3600-(now-stamps[-1])
    stamps.append(now)
    d.update(page=page,action=action,checks=len(stamps))
    d.setdefault("errors",[]).append(status)
    if len(stamps)==1:
        return "waiting",3*3600
    if len(stamps)<3 or now-stamps[0]<24*3600:
        return "waiting",max(3*3600,stamps[0]+24*3600-now)
    detail=", ".join(d["errors"][-3:]) if status!="connection" else "не удалось подключиться с сервера"
    d["issue"]=f"Три неудачные проверки за сутки или дольше · {action} · {detail}. Проверьте с телефона, доступен ли заказ."
    return "review",0


async def inspect_site(data):
    return verdict(data,await observe(data["target"]),time.time())
