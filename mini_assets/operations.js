let tab='summary',period='1',start='',end='',filter='hot',offset=0,seq=0;
let api,el,$,legacy,box,labels,today;
const tabs={summary:'Воронка',niches:'Ниши',variants:'Приветствия',clients:'Горячие',ledger:'Финансы',quota:'Квоты',legacy:'Автопилот'};
const periods={'1':'Сегодня',yesterday:'Вчера',before:'Позавчера','7':'7 дней','30':'30 дней',all:'Всё время',custom:'Свои даты'};
const stages={interested:'Заинтересован',offered:'Получил предложение',thinking:'Думает',paid:'Оплатил',refused:'Отказался'};
const sources={outreach:'Рассылка',ad:'Реклама',other:'Другое'};
const button=(parent,label,fn,cls='')=>{let b=el('button',parent,cls,label);b.type='button';b.onclick=fn;return b};
const line=(p,label,value)=>{let row=el('div',p,'opLine');el('span',row,'',label);el('b',row,'',value??'—');return row};
const card=()=>el('div',box,'opBox');
const small=(p,t,cls='')=>el('small',p,cls,t);
const money=x=>x==null?'—':Number(x).toLocaleString('ru-RU',{maximumFractionDigits:2});
const pct=x=>x==null?'—':x+'%';
const day=d=>d?d.split('-').reverse().join('.'):'—';
const niche=n=>labels[n]||n;
const diff=(a,b)=>b==null?'':('  ·  '+(a>b?'+':'')+(a-b));
function bar(p,v,quota=false){
 const fill=el('div',el('div',p,'track'),'bar');
 fill.style.width=Math.min(100,v||0)+'%';
 if(quota&&v>=80)fill.style.background=v>=100?'#bf3835':'#e78a26';
}
function field(p,title,value='',type='text',options=null){
 const label=el('label',p,'',title);
 const node=el(options?'select':type==='textarea'?'textarea':'input',label);
 if(options){
  const keys=options===periods?['1','yesterday','before','7','30','all','custom']:Object.keys(options);
  for(const k of keys)node.add(new Option(options[k],k));
 }
 else if(type!=='textarea')node.type=type;
 node.value=value;return node;
}
function switches(p,choices,selected,fn){
 const row=el('div',p,'opTabs');
 for(const [key,value] of Object.entries(choices)){
  const b=button(row,value,()=>fn(key));b.setAttribute('aria-pressed',key===selected);
 }
}
export async function mount(context){({api,el,$,legacy}=context);await draw()}
async function draw(){
 const id=++seq;
 const root=$('opTabs');root.replaceChildren();
 for(const [k,v] of Object.entries(tabs)){
  const b=button(root,v,()=>{tab=k;offset=0;draw()});b.setAttribute('aria-pressed',tab===k);
 }
 box=$('opContent');box.replaceChildren();
 const dates=$('opDates');dates.replaceChildren();
 $('opLegacy').hidden=tab!=='legacy';
 if(tab==='legacy'){legacy();return}
 if(!['clients','quota'].includes(tab)){
  const row=el('div',dates,'opInline');
  field(row,'Период · Ташкент',period,'',periods).onchange=e=>{period=e.target.value;offset=0;draw()};
  if(period==='custom'){
   const d=el('div',dates,'opInline');
   const a=field(d,'С',start,'date'),b=field(d,'По',end,'date');
   button(d,'Показать',()=>{start=a.value;end=b.value;offset=0;draw()},'opMain');
   if(!start||!end)return;
  }
 }
 if(tab==='clients')switches(dates,{hot:'В работе',paid:'Оплатили',refused:'Отказы',all:'Все'},filter,k=>{filter=k;draw()});
 small(box,'Получаем данные…');
 try{
  const res=await api('operations',{op:['quota','clients','ledger'].includes(tab)?tab:'report',period,start,end,filter,offset:String(offset)});
  if(id!==seq)return;
  box.replaceChildren();labels=res.labels;today=res.today;
  if(tab==='quota')return quotas(res);
  if(tab==='clients')return clients(res);
  if(tab==='ledger')return ledger(res);
  const c=res.current,prev=res.previous;
  small(box,day(c.start)+' — '+day(c.end)+(prev?' · Сравнение с '+day(prev.start)+' — '+day(prev.end):''));
  if(tab==='summary')summary(c,prev,res.limits);
  else breakdown(c,prev);
 }catch(e){if(id===seq){box.replaceChildren();small(box,e.message,'warn')}}
}
function summary(c,prev,limits){
 const t=c.total,old=prev?.total;
 const hero=el('div',box,'opTile');
 small(hero,'Подтверждённые отправки');
 el('strong',hero,'',t.sent+diff(t.sent,old?.sent));
 small(hero,'Поставлено в очередь за период · '+t.scheduled);
 const p=card();
 const steps={found:'Найдено лидов',sent:'Отправлено',reply:'Ответили',interested:'Заинтересованы',offered:'Предложение',paid:'Оплаты из рассылки'};
 const max=Math.max(1,...Object.keys(steps).map(k=>t[k]));
 Object.entries(steps).forEach(([k,title],i)=>{
  line(p,title,t[k]+diff(t[k],old?.[k]));
  if(i)small(p,'К предыдущему этапу · '+pct(t.conversion[i-1]));
  bar(p,t[k]*100/max);
 });
 small(box,'Изменение указано относительно прошлого периода. Ответы и оплаты могут относиться к более ранним отправкам. Отношение событий за период может превышать 100%.');
 for(const [k,title] of Object.entries({inbound:'Входящие сообщения',refusal:'Отказы',stop:'Стоп',failed:'Ошибки отправки',error:'Другие ошибки',skipped:'Пропущено',restriction:'Ограничения аккаунта'}))
   line(box,title,t[k]+diff(t[k],old?.[k]));
 for(const x of limits){
  const item=card();el('b',item,'',x.account+' · '+day(x.date));small(item,x.reason);
  small(item,'Последние ниши до события · '+(x.previous.map(niche).join(', ')||'нет данных'));
 }
 small(box,'Ограничение Telegram не подтверждает блокировку со стороны клиента.');
 finance(c,prev);
}
function finance(c,prev){
 el('h2',box,'Окупаемость');
 if(!c.finance.length)small(box,'Добавьте оплаты и расходы в разделе «Финансы».');
 for(const m of c.finance){
  const old=prev?.finance.find(x=>x.currency===m.currency);
  const p=card();el('b',p,'',m.currency);
  for(const [k,v] of Object.entries({revenue:'Выручка',expense:'Расходы',profit:'Прибыль',average:'Средний чек',per100:'Рассылка · на 100 приветствий'})){
   const key=k==='expense'?'expenses':k;
   line(p,v,money(m[key]));
   if(old)small(p,'Было · '+money(old[key]));
  }
 }
}
function breakdown(c,prev){
 const byText=tab==='variants',list=byText?c.variants:c.niches;
 if(!list.length)return small(box,'За выбранный период записей нет.');
 small(box,'Доли рассчитаны по подтверждённым приветствиям периода и уже известным ответам на них.');
 const eligible=list.filter(x=>!x.small);
 if(!byText&&eligible.length>1){
  for(const [k,t] of [['replyRate','Ответы'],['interestRate','Интерес']]){
   eligible.sort((a,b)=>b[k]-a[k]);
   if(eligible[0][k]!==eligible.at(-1)[k])small(box,t+' · максимум — '+niche(eligible[0].niche)+', минимум — '+niche(eligible.at(-1).niche));
  }
 }
 list.sort((a,b)=>byText?a.niche.localeCompare(b.niche):b.sent-a.sent);
 for(const x of list){
  const prevRow=(byText?prev?.variants:prev?.niches)?.find(v=>v.niche===x.niche&&v.variant===x.variant);
  const p=card();el('b',p,'',niche(x.niche));
  if(byText)el('p',p,'','«'+x.variant+'»');
  if(x.small)small(p,'Мало данных · меньше 30 отправок','warn');
  const names=byText?{sent:'Отправлено',paid:'Оплаты'}:{found:'Найдено',sent:'Написали',inbound:'Входящие',refusal:'Отказы',stop:'Стоп',failed:'Ошибки отправки',error:'Другие ошибки',skipped:'Пропуски',paid:'Оплаты рассылки'};
  for(const [k,label] of Object.entries(names))line(p,label,x[k]+diff(x[k],prevRow?.[k]));
  for(const [k,t] of [['replyRate','Ответили'],['interestRate','Интерес']]){
   line(p,t,pct(x[k])+(prevRow?' · ранее '+pct(prevRow[k]):''));
   bar(p,x[k]);
  }
  for(const [cur,value] of Object.entries(x.revenue||{})){
   line(p,'Выручка',money(value.revenue)+' '+cur);
   line(p,'Средний чек',money(value.average)+' '+cur);
   line(p,'На 100 приветствий',money(value.per100)+' '+cur);
  }
 }
}
async function commit(p,value){
 const id=seq;
 for(const b of p.querySelectorAll('button'))b.disabled=true;
 try{
  await api('operations',value);
  if(id===seq)await draw();
 }catch(e){
  small(p,e.message,'warn');
  for(const b of p.querySelectorAll('button'))b.disabled=false;
 }
}
function clients(res){
 small(box,'Напоминания получает только владелец. Изменение статуса не отправляет клиенту сообщений.');
 if(!res.clients.length)small(box,'В этом списке пока нет клиентов.');
 for(const c of res.clients){
  const p=card();el('b',p,'',c.label);
  small(p,niche(c.niche)+' · '+stages[c.stage]);
  small(p,'Последний контакт · '+(c.last||'—'));
  if(c.stage==='refused')continue;
  const stage=field(p,'Статус',c.stage,'',stages);
  const follow=field(p,'Следующий контакт',c.follow,'date');
  const note=field(p,'Заметка',c.note,'textarea');
  note.maxLength=600;
  button(p,'Сохранить',()=>{
   if(stage.value==='refused'&&!window.confirm('Зафиксировать отказ и остановить автоматические ответы?'))return;
   commit(p,{op:'status',customer:c.customer,stage:stage.value,follow:follow.value,note:note.value});
  },'opMain');
 }
}
function ledger(res){
 const row=el('div',box,'opTabs'),form=el('div',box);
 button(row,'+ Оплата',()=>editor({kind:'income'}),'opMain');
 button(row,'+ Расход',()=>editor({kind:'expense'}));
 function editor(rec){
  form.replaceChildren();
  const p=el('div',form,'opBox');
  const income=rec.kind==='income',request=crypto.randomUUID();
  el('b',p,'',income?'Оплата':'Расход');
  const inputs={date:field(p,'Дата',rec.date||today,'date')};
  if(income){
   const names={'':'Ввести вручную'};
   for(const c of res.clients)names[c.customer]=c.label+' · '+niche(c.niche);
   if(rec.customer)names[rec.customer]=rec.label;
   inputs.customer=field(p,'Связать с контактом',rec.customer||'','',names);
   inputs.label=field(p,'Клиент',rec.label);
   inputs.niche=field(p,'Ниша',rec.niche||'unknown','',labels);
   inputs.source=field(p,'Источник',rec.source||'outreach','',sources);
   inputs.customer.onchange=()=>{for(const k of ['label','niche'])inputs[k].parentNode.hidden=!!inputs.customer.value};
   inputs.customer.onchange();
   small(p,'Выберите контакт, чтобы связать оплату с приветствием.');
  }
  inputs.service=field(p,income?'Услуга':'Статья расхода',rec.service);
  inputs.amount=field(p,'Сумма',rec.amount);
  inputs.amount.inputMode='decimal';
  inputs.currency=field(p,'Код валюты',rec.currency||'UZS');inputs.currency.maxLength=3;
  const buttons=el('div',p,'opTabs');
  button(buttons,'Сохранить',()=>commit(p,{op:'cash',id:rec.id||'',kind:rec.kind,request,
   ...Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]))}),'opMain');
  button(buttons,'Отменить',()=>form.replaceChildren());
  p.scrollIntoView({block:'nearest'});
 }
 if(!res.entries.length)small(box,'За период нет платежей или расходов.');
 for(const x of res.entries.slice(0,50)){
  const p=card();
  line(p,x.kind==='expense'?'Расход':x.label,(x.kind==='expense'?'−':'')+money(x.amount)+' '+x.currency);
  small(p,day(x.date)+' · '+x.service);
  if(x.kind==='income')small(p,niche(x.niche)+' · '+sources[x.source]);
  const actions=el('div',p,'opTabs');
  button(actions,'Изменить',()=>editor(x));
  button(actions,'Удалить',()=>{if(window.confirm('Удалить запись на '+x.amount+' '+x.currency+'?'))commit(p,{op:'delete',id:x.id})},'opRemove');
 }
 if(offset)button(box,'Назад',()=>{offset=Math.max(0,offset-50);draw()});
 if(res.entries.length>50)button(box,'Далее',()=>{offset+=50;draw()});
}
function quotas(res){
 if(res.disabled)return small(box,'Учёт запускается при включении облачного воркера.','warn');
 if(res.pause)small(box,'Neon приостановлен до '+new Date(Number(res.until)*1000).toLocaleString('ru-RU',{timeZone:'Asia/Tashkent'}),'warn');
 small(box,'Оценка проекта по локальным счётчикам. Общие лимиты Render делятся между сервисами. Сверяйте их с Dashboard.');
 for(const [k,title] of Object.entries({render:'Render',neon:'Neon',cu:'Neon Compute'})){
  const p=card(),x=res.resources[k],unit=k==='cu'?' CU-ч':' МБ';
  const val=n=>money(n/(k==='cu'?1:1e6));
  el('b',p,'',title);line(p,'Сегодня',val(x.day)+' / '+val(x.limit)+unit);
  bar(p,100*x.day/x.limit,true);
  line(p,'Месяц',val(x.month)+' / '+val(x.cap)+unit);
  bar(p,100*x.month/x.cap,true);
  small(p,x.days==null?'Недостаточно данных для прогноза':'При сегодняшнем темпе ещё ≈ '+x.days+' дн.');
 }
 small(box,'Compute рассчитан при 0,25 CU и засыпании за пять минут. Сетевой трафик включает служебные данные.');
 const p=card();el('b',p,'','Источники · МБ за день / месяц');
 for(const [k,t] of Object.entries({snapshot:'Восстановление',upload:'Загрузка в БД',reports:'Отчёты',video:'Видео из Neon',telegram:'Telegram MTProto',connections:'Подключения к БД',reads:'Чтение записей'}))
  line(p,t,money((res.today[k]||0)/1e6)+' / '+money((res.month[k]||0)/1e6));
 for(const [k,t] of [['rss','Пик памяти'],['tmp','Пик /tmp']])line(p,t,money((res.today[k]||0)/1e6)+' МБ');
}
