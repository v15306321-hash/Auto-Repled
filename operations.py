"""Owner only. Read compact daily facts, never download Telegram history."""
from collections import Counter,defaultdict
from datetime import date,datetime,timedelta
from decimal import Decimal,InvalidOperation
import os
import re
import uuid
from leadfinder import metrics,quota,cloud_store as cloud,config

STAGES=("interested","offered","thinking","paid","refused")
SOURCES=("outreach","ad","other")
NICHES={k:v["label"] for k,v in config.NICHES.items() if "label" in v}
NICHES["unknown"]="Не определена"
FIELDS=("found","scheduled","sent","reply","interested","offered","inbound","refusal","stop","failed","skipped","error","restriction","cohort_reply","cohort_interested","cohort_offered")


def parse_date(s):
    try:
        return date.fromisoformat(s)
    except (ValueError,TypeError):
        raise ValueError("Проверьте дату.") from None


def period(p,today,first=None):
    mode=p.get("period","1")
    if mode=="custom":
        a,b=parse_date(p.get("start")),parse_date(p.get("end"))
    elif mode=="all":
        return first or today,today,None
    elif mode in ("yesterday","before"):
        a=b=today-timedelta(days=1 if mode=="yesterday" else 2)
    elif mode in ("1","7","30"):
        b=today
        a=b-timedelta(days=int(mode)-1)
    else:
        raise ValueError("Выберите период.")
    if b<a or b>today or a.year<2000:
        raise ValueError("Проверьте начало и конец периода.")
    return a,b,a-(b-a)-timedelta(days=1)


def text(p,k,limit=100,required=True):
    s=p.get(k,"").strip()
    if len(s)>limit or (required and not s) or "\x00" in s:
        raise ValueError("Проверьте обязательные поля и длину текста.")
    return s


def amount(s):
    try:
        n=Decimal(s.replace(",","."))
        if not n.is_finite() or n<=0 or n>=10**14 or n.as_tuple().exponent < -2:
            raise ValueError()
        return n
    except (InvalidOperation,ValueError):
        raise ValueError("Сумма должна быть положительной, до двух знаков после запятой.") from None


def customer(s):
    if not re.fullmatch("[0-9a-f]{64}",s):
        raise ValueError("Выберите клиента.")
    return bytes.fromhex(s)


def edit(db,p):
    op=p["op"]
    if op=="status":
        key=customer(p.get("customer",""))
        stage=p.get("stage")
        follow=parse_date(p["follow"]) if p.get("follow") else None
        if stage not in STAGES:
            raise ValueError("Укажите статус.")
        note=cloud.seal(key.hex(),"note",text(p,"note",600,False).encode())
        prior=db.execute("SELECT stage FROM lf_contact WHERE customer=%s FOR UPDATE",(key,)).fetchone()
        if not prior or prior[0]=="refused":
            raise ValueError("Карточка недоступна.")
        if stage=="refused":
            metrics.signal(db,key,"refusal")
            db.execute("UPDATE ad_check SET cancelled=true WHERE customer=%s AND status<>'done'",(key,))
        else:
            metrics.signal(db,key,"interested")
            if stage=="offered":
                metrics.signal(db,key,"offered")
        db.execute("""UPDATE lf_contact SET stage=%s,follow=%s,note=%s WHERE customer=%s""",
                   (stage,follow if stage not in ("refused","paid") else None,note,key))
        return
    ident=uuid.UUID(p["id"]) if p.get("id") else uuid.uuid4()
    if op=="delete":
        if not p.get("id") or not db.execute("DELETE FROM lf_cash WHERE id=%s RETURNING id",(ident,)).fetchone():
            raise ValueError("Запись уже удалена.")
        return
    if op!="cash":
        raise ValueError("Неизвестная операция.")
    day=parse_date(p.get("date"))
    if day>parse_date(quota.today()) or day.year<2000:
        raise ValueError("Проверьте дату.")
    kind=p.get("kind")
    income=kind=="income"
    currency=text(p,"currency").upper()
    source=p.get("source") if income else "other"
    if kind not in ("income","expense") or not re.fullmatch("[A-Z]{3}",currency) or source not in SOURCES:
        raise ValueError("Проверьте тип, валюту и источник.")
    key=customer(p["customer"]) if income and p.get("customer") else None
    n=p.get("niche","unknown") if income else "unknown"
    label=text(p,"label",120,False)
    if key:
        row=db.execute("SELECT label,niche FROM lf_contact WHERE customer=%s",(key,)).fetchone()
        if not row:
            raise ValueError("Клиент не найден.")
        label=cloud.unpack(key.hex(),"label",row[0]).decode()
        n=row[1]
    if (income and not label) or n not in NICHES:
        raise ValueError("Укажите клиента и нишу.")
    values=(day,kind,key,cloud.seal(ident,"label",label.encode()),n,
            cloud.seal(ident,"service",text(p,"service",150).encode()),amount(p.get("amount","")),currency,source)
    if p.get("id"):
        if not db.execute("""UPDATE lf_cash SET day=%s,kind=%s,customer=%s,label=%s,niche=%s,service=%s,
                  amount=%s,currency=%s,source=%s WHERE id=%s RETURNING id""",(*values,ident)).fetchone():
            raise ValueError("Запись уже удалена.")
    else:
        if p.get("request"):
            # Same id on a network retry, never a second payment.
            ident=uuid.UUID(p["request"])
            values=(*values[:3],cloud.seal(ident,"label",label.encode()),n,
                    cloud.seal(ident,"service",text(p,"service",150).encode()),*values[6:])
        db.execute("INSERT INTO lf_cash VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(ident,*values))


def percent(num,den):
    return round(num*100/den,1) if den else None


def pack(c):
    row={k:c[k] for k in FIELDS}
    row.update(paid=c["paid"],small=c["sent"]<30,replyRate=percent(c["cohort_reply"],c["sent"]),
               interestRate=percent(c["cohort_interested"],c["sent"]))
    keys=("found","sent","reply","interested","offered","paid")
    row["conversion"]=[percent(c[b],c[a]) for a,b in zip(keys,keys[1:])]
    return row


def totals(db,a,b):
    groups=defaultdict(Counter)
    variants=defaultdict(Counter)
    total=Counter()
    for n,v,k,count in db.execute("""SELECT niche,variant,kind,sum(n) FROM lf_day
              WHERE day BETWEEN %s AND %s GROUP BY 1,2,3""",(a,b)):
        total[k]+=int(count)
        groups[n][k]+=int(count)
        if v:
            variants[n,v][k]+=int(count)
    sums=defaultdict(Counter)
    revenue=defaultdict(dict)
    by_niche=defaultdict(Counter)
    for n,v,currency,kind,source,count,value in db.execute("""SELECT f.niche,
               CASE WHEN f.source='outreach' THEN c.variant END,f.currency,f.kind,f.source,count(*),sum(f.amount)
               FROM lf_cash f LEFT JOIN lf_contact c USING(customer)
               WHERE f.day BETWEEN %s AND %s GROUP BY 1,2,3,4,5""",(a,b)):
        money=sums[currency]
        money[kind]+=value
        if kind=="income":
            money["count"]+=count
            by_niche[n,currency]["count"]+=count
            if source=="outreach":
                money["direct"]+=value
                by_niche[n,currency]["direct"]+=value
                groups[n]["paid"]+=count
                total["paid"]+=count
                if v:
                    variants[n,v]["paid"]+=count
            revenue[n][currency]=revenue[n].get(currency,0)+value
            groups[n]["income"]+=count
    finance=[]
    for currency,m in sums.items():
        finance.append(dict(currency=currency,revenue=str(m["income"]),expenses=str(m["expense"]),
                count=m["count"],profit=str(m["income"]-m["expense"]),
                average=str(round(m["income"]/m["count"],2)) if m["count"] else None,
                per100=str(round(100*m["direct"]/total["sent"],2)) if total["sent"] else None))
    rows=[]
    for n,c in groups.items():
        money={}
        for cur,value in revenue[n].items():
            stats=by_niche[n,cur]
            money[cur]=dict(revenue=str(value),average=str(round(value/stats["count"],2)),
                            per100=str(round(100*stats["direct"]/c["sent"],2)) if c["sent"] else None)
        rows.append(dict(niche=n,**pack(c),revenue=money))
    by_variant=[dict(niche=n,variant=v,**pack(c)) for (n,v),c in variants.items() if c["sent"] or c["paid"]]
    return dict(start=str(a),end=str(b),total=pack(total),niches=rows,variants=by_variant,finance=finance)


def cards(db,filter_name="hot"):
    if filter_name not in ("hot","all","paid","refused"):
        raise ValueError("Проверьте фильтр клиентов.")
    rows=db.execute("""WITH clients AS (
        SELECT c.customer,c.label,c.niche,c.last_at,c.follow,c.note,
        CASE WHEN stage='refused' THEN stage WHEN EXISTS(SELECT FROM lf_cash f
          WHERE f.customer=c.customer AND kind='income') THEN 'paid' ELSE stage END AS state
        FROM lf_contact c WHERE stage<>'cold' OR EXISTS(SELECT FROM lf_cash f WHERE f.customer=c.customer))
        SELECT * FROM clients WHERE %s='all' OR state=%s OR
          (%s='hot' AND state IN ('interested','offered','thinking'))
        ORDER BY follow NULLS LAST,last_at DESC LIMIT 501""",(filter_name,)*3,binary=True)
    return [dict(customer=k.hex(),label=cloud.unpack(k.hex(),"label",label).decode(),niche=n,
           last=at.astimezone(quota.TZ).strftime("%d.%m.%Y %H:%M") if at else "",
           follow=str(follow or ""),stage=stage,note=cloud.unpack(k.hex(),"note",note).decode() if note else "")
           for k,label,n,at,follow,note,stage in rows]


def ledger(db,a,b,offset):
    rows=db.execute("""SELECT * FROM lf_cash WHERE day BETWEEN %s AND %s ORDER BY day DESC,id
                       LIMIT 51 OFFSET %s""",(a,b,offset),binary=True)
    return [dict(id=str(i),date=str(day),kind=k,customer=key.hex() if key else "",
                 label=cloud.unpack(i,"label",label).decode(),niche=n,
                 service=cloud.unpack(i,"service",s).decode(),amount=str(num),currency=c,source=source)
            for i,day,k,key,label,n,s,num,c,source in rows]


def request(p):
    if p.get("op")=="quota":
        return quota.view() if os.getenv("LF_RUNTIME") else dict(disabled=True)
    now=parse_date(quota.today())
    with cloud.connect() as db:
        if p.get("op") in ("status","delete","cash"):
            edit(db,p)
            return dict(ok=True)
        first=db.execute("SELECT least((SELECT min(day) FROM lf_day),(SELECT min(day) FROM lf_cash))").fetchone()[0]
        a,b,prev=period(p,now,first)
        common=dict(today=str(now),labels=NICHES)
        if p.get("op")=="clients":
            return dict(**common,clients=cards(db,p.get("filter","hot")))
        if p.get("op")=="ledger":
            offset=max(0,min(int(p.get("offset","0")),1000000))
            return dict(**common,entries=ledger(db,a,b,offset),clients=cards(db,"all"))
        limits=[dict(date=str(d),account=acc,reason=why,previous=prior)
                for d,acc,why,prior in db.execute("""SELECT day,account,reason,previous FROM lf_limits
                            WHERE day BETWEEN %s AND %s ORDER BY day DESC LIMIT 100""",(a,b))]
        return dict(**common,current=totals(db,a,b),
                previous=totals(db,prev,a-timedelta(days=1)) if prev else None,limits=limits)

def evening():
    import html
    day=parse_date(quota.today())
    with cloud.connect() as db:
        summary=totals(db,day,day)
        clients=db.execute("""SELECT customer,label,follow FROM lf_contact c
            WHERE stage IN ('interested','offered','thinking') AND follow<=%s
              AND NOT EXISTS(SELECT FROM lf_cash f WHERE f.customer=c.customer AND kind='income')
            ORDER BY follow LIMIT 51""",(day+timedelta(days=1),),binary=True).fetchall()
        if not db.execute("""INSERT INTO lf_notice VALUES(%s,'evening')
                  ON CONFLICT DO NOTHING RETURNING day""",(day,)).fetchone():
            return None
    row=summary["total"]
    pieces=["", "Рассылка · "+day.strftime("%d.%m"),
            f"Отправлено {row['sent']} · Ответили {row['reply']} · Интерес {row['interested']}",
            "Оплаты: "+(", ".join(f"{x['count']} на {x['revenue']} {x['currency']}" for x in summary["finance"] if x["count"]) or "нет")]
    for when,title in ((day,"Сегодня и ранее"),(day+timedelta(days=1),"На завтра")):
        names=[html.escape(cloud.unpack(k.hex(),"label",v).decode()[:34]) for k,v,d in clients
               if (d==when if when>day else d<=day)]
        pieces.append(title+" · "+(", ".join(names[:10]) or "нет контактов")+
                      (" … см. Mini App" if len(names)>10 else ""))
    if os.getenv("LF_RUNTIME"):
        q=quota.view()["resources"]
        pieces.append("Оценка за день · Render %.1f МБ · Neon %.1f МБ · %.2f CU-ч" %
                      (q["render"]["day"]/1e6,q["neon"]["day"]/1e6,q["cu"]["day"]))
    return "\n".join(pieces)
