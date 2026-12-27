"""No Telegram credentials here. Hosted runner -> signed preview-only intake."""
import html
import json
import os
from pathlib import Path
import random
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request

BASE=Path(__file__).resolve().parent
API="https://avenue-bot-c39b.onrender.com/daily-cases/"
GENRES={"restaurant":"restaurant","coffee":"coffee","fitness":"fitness","hotel":"hotel",
        "realty":"real-estate","beauty":"beauty","clothes":"fashion","clinic":"health",
        "bakery":"food","travel":"travel","home":"interior-design","auto":"automotive"}


def call(action,doc,video=None):
    url=os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]+"&audience=avenue-cases"
    auth={"Authorization":"Bearer "+os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]}
    with urllib.request.urlopen(urllib.request.Request(url,headers=auth),timeout=12) as r:
        token=json.load(r)["value"]
    raw=json.dumps(doc,ensure_ascii=False).encode()
    if video:
        raw=len(raw).to_bytes(4,"big")+raw+video.read_bytes()
    headers={"Authorization":"Bearer "+token,
             "Content-Type":"application/octet-stream" if video else "application/json"}
    req=urllib.request.Request(API+action,data=raw,headers=headers)
    with urllib.request.urlopen(req,timeout=160) as resp:
        return json.load(resp)


def gallery(niche):
    if niche not in GENRES:
        return []
    try:
        req=urllib.request.Request("https://onepagelove.com/genre/"+GENRES[niche],
                                   headers={"User-Agent":"AvenueDesignReview/1.0"})
        with urllib.request.urlopen(req,timeout=8) as response:
            data=response.read(1200000).decode(errors="ignore")
        sites=re.findall(r'<a href="https://([^"?#]+)\?ref=onepagelove"[^>]+aria-label="Launch website"',data)
        return [html.unescape(s) for s in sites if re.fullmatch("[a-zA-Z0-9./_-]+",s)]
    except Exception:
        return []


def host(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")


def options(plan):
    catalog=json.loads((BASE/"catalog.json").read_text("utf8"))
    groups=list(catalog)
    random.shuffle(groups)
    groups.sort(key=lambda k:k in plan["recent"])
    if not plan["hosts"]:
        groups=["fitness","coffee"]+[g for g in groups if g not in ("fitness","coffee")]
    for niche in groups:
        if niche in plan["niches"] or niche=="hookah":
            continue
        pool=list(catalog[niche])
        first=pool.pop(0) if not plan["hosts"] and niche in ("coffee","fitness") else None
        random.shuffle(pool)
        fresh=gallery(niche)
        random.shuffle(fresh)
        choices=([first] if first else [])+fresh[:2]+pool
        used=0
        for name in dict.fromkeys(choices):
            url="https://"+name
            if host(url) in plan["hosts"] or niche in plan["niches"]:
                continue
            yield niche,url
            used+=1
            if used>=3:
                break


CLEAN="""() => {
 document.querySelectorAll('[id*="onetrust"],[id*="cookie" i],[class*="cookie-banner" i],[class*="consent" i], [class*="klaviyo-form"],[aria-modal="true"],[class*="newsletter-popup"],[class*="popup" i],iframe[title*=chat i]').forEach(e=>e.style.setProperty('display','none','important'));
 for(const im of document.images) im.loading='eager';
 for(const v of document.querySelectorAll('video')){v.muted=true;v.play().catch(()=>{})}
 document.documentElement.style.cssText+=';scroll-behavior:auto!important;overflow:visible!important';
 document.body.style.overflow='visible';
 return document.documentElement.scrollHeight;
}"""

WORDS="""() => {
 const nodes=[],walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);
 while(walker.nextNode()){
  const n=walker.currentNode,p=n.parentElement;
  if(!p||p.closest('script,noscript,style,svg,path,template,textarea,[hidden]')||!p.getClientRects().length)continue;
  if(getComputedStyle(p).visibility=='hidden')continue;
  const s=n.textContent.trim();
  if(/[a-zA-Z]{2}/.test(s)&& !/[А-Яа-яЁё]/.test(s) && !s.includes('@') && !s.includes('://'))nodes.push([s,n]);
 }
 window.avenueNodes=nodes;
 return [...new Set(nodes.map(x=>x[0]))];
}"""


def route_request(route):
    from ipaddress import ip_address
    import socket
    req=route.request
    parsed=urllib.parse.urlsplit(req.url)
    if (parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.port not in (None,443) or
        req.method not in ("GET","HEAD") or req.resource_type in ("eventsource","websocket") or
        re.search(r"googletagmanager|google-analytics|doubleclick|hotjar|facebook\.net|clarity\.ms",req.url)):
        return route.abort()
    try:
        addresses=socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ip_address(x[4][0]).is_global for x in addresses):
            return route.abort()
    except OSError:
        return route.abort()
    return route.continue_()


def visit(context,url):
    page=context.new_page()
    page.set_default_timeout(14000)
    page.on("dialog",lambda d:d.dismiss())
    page.route("**/*",route_request)
    resp=page.goto(url,wait_until="domcontentloaded",timeout=22000)
    if not resp or resp.status>=400:
        raise ValueError("Unavailable")
    page.wait_for_timeout(1400)
    height=page.evaluate(CLEAN)
    for y in range(0,min(height,15400),650):
        page.evaluate("y=>scrollTo(0,y)",y)
        page.wait_for_timeout(230)
    page.evaluate("scrollTo(0,0)")
    page.wait_for_timeout(1200)
    page.evaluate(CLEAN)
    text=page.locator("body").inner_text()
    if len(text)<220 or re.search("captcha|access denied|cloudflare|just a moment|page not found|checking your browser|403 forbidden",text[:600]+page.title(),re.I):
        raise ValueError("Unusable")
    return page,text,page.evaluate(WORDS)


def capture(page,mapping,target):
    from PIL import Image,ImageStat
    page.evaluate("""pairs => {
      const t=new Map(pairs);
      for (const [key,node] of window.avenueNodes)
        if(t.has(key))node.nodeValue=node.nodeValue.replace(key,()=>t.get(key));
      scrollTo(0,0);
    }""",list(mapping.items()))
    page.wait_for_timeout(550)
    width,height,viewport=page.evaluate("()=>[innerWidth,document.documentElement.scrollHeight,innerHeight]")
    if height<viewport*1.5 or height>15500:
        raise ValueError("Unsupported length")
    page.screenshot(path=str(target),full_page=True,clip=dict(x=0,y=0,width=width,height=height),
                    animations="disabled",type="jpeg",quality=91,timeout=25000)
    with Image.open(target) as im:
        if im.height<height*.98 or im.width!=width:
            raise ValueError("Incomplete screenshot")
        contrast=[]
        for top in range(0,height-viewport+1,viewport):
            with im.crop((0,top,width,top+viewport)) as region:
                contrast.append(max(ImageStat.Stat(region).stddev))
        if contrast[0]<17 or sum(x>=18 for x in contrast)<len(contrast)*.70:
            raise ValueError("Blank page")


def produce(browser,niche,url,plan,folder):
    import movie
    contexts=[]
    try:
        views=[]
        for mobile in (False,True):
            w,h=(390,844) if mobile else (1366,790)
            ctx=browser.new_context(viewport={"width":w,"height":h},is_mobile=mobile,has_touch=mobile,
                 locale="ru-RU",accept_downloads=False,service_workers="block",permissions=[])
            contexts.append(ctx)
            views.append(visit(ctx,url))
        desktop,mobile=views
        site=host(desktop[0].url)
        if not site or site in plan["hosts"] or host(mobile[0].url)!=site:
            raise ValueError("Duplicate or different domain")
        english=list(dict.fromkeys(desktop[2]+mobile[2]))
        if len(english)>180 or sum(map(len,english))>7500:
            raise ValueError("Translation too long")
        result=call("copy",dict(host=site,title=desktop[0].title()[:160],niche=niche,
                      page=desktop[1][:5300],english=english))
        if result.get("reject"):
            raise ValueError("Rejected")
        mapped=dict(zip(english,result["translations"],strict=True))
        if any(not isinstance(v,str) or not v.strip() or len(v)>len(k)*3+45 for k,v in mapped.items()):
            raise ValueError("Invalid translation")
        for view,name in zip(views,("desktop","mobile")):
            capture(view[0],mapped,folder/(name+".jpg"))
    finally:
        for ctx in contexts:
            ctx.close()
    movie.frame(browser,folder)
    import base64
    slot=len(plan["niches"])
    library=plan.get("audio",{})
    track=movie.music.scheduled(plan["day"],slot,library.get("enabled"),plan.get("offset"))
    if str(slot) in library.get("files",{}) and "CASE_AUDIO_DIR" not in os.environ:
        track=folder/"owner.mp3"
        track.write_bytes(base64.b64decode(library["files"][str(slot)],validate=True))
    video,_=movie.encode(folder,site,plan["day"],niche,plan["niches"],soundtrack=track)
    if call("preview",dict(host=site,niche=niche,day=plan["day"],draft=result["draft"]),video)["ok"]:
        plan["hosts"].append(site)
        plan["niches"].append(niche)


def run():
    from playwright.sync_api import sync_playwright
    plan=call("plan",{})
    if not plan.get("ready",True):
        return
    try:
        audio=call("audio",{})
        if audio["day"]==plan["day"]:
            plan["audio"]=audio
    except Exception:
        print("Private library unavailable, using bundled tracks.")
    started=time.monotonic()
    with sync_playwright() as pw:
        clean={k:v for k,v in os.environ.items() if k in ("PATH","LANG","HOME","TEMP","TMP","TMPDIR","SystemRoot")}
        browser=pw.chromium.launch(headless=True,env=clean,args=["--mute-audio","--disable-notifications"],chromium_sandbox=True)
        try:
            for attempt,(niche,url) in enumerate(options(plan)):
                if len(plan["niches"])>=2 or attempt>=24 or time.monotonic()-started>1060:
                    break
                try:
                    with tempfile.TemporaryDirectory() as f:
                        produce(browser,niche,url,plan,Path(f))
                except Exception as exc:
                    print("Candidate skipped",type(exc).__name__,flush=True)
        finally:
            browser.close()
    print("Delivered for review:",len(plan["niches"]))
    if len(plan["niches"])<2:
        raise SystemExit("Not enough suitable candidates")


if __name__=="__main__":
    if sys.argv[1]=="ready":
        try:
            batch=call("plan",{})
            ready=batch.get("ready",True) and len(batch["niches"])<2
        except Exception:
            ready=False
            print("Intake unavailable. No recordings requested.")
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf8") as f:
            print("ready="+("yes" if ready else "no"),file=f)
    else:
        run()
