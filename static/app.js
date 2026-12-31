'use strict'
const $=id=>document.getElementById(id)
function el(tag,text='',cls=''){
  const node=document.createElement(tag)
  node.className=cls;node.textContent=text;return node
}
function button(label,fn,cls=''){
  const b=el('button',label,cls);b.onclick=fn;return b
}
function link(text,url){
  const a=el('a',text);a.href=url;a.target='_blank';a.rel='noopener noreferrer';return a
}
function icon(id){
  const img=el('img');img.src='/assets/'+id+'.svg';img.alt='';return img
}
const stamp=t=>new Date(t*1000).toLocaleString('ru',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})
const labels={ok:'В сети',partial:'Частично',disabled:'Отключено',warning:'Проверить',offline:'Нет ответа'}
const tabs={catalog:'Приложения',links:'Интеграции',backups:'Копии',history:'Журнал'}
const pill=s=>el('span',labels[s],'pill '+s)
let token=sessionStorage.getItem('hub'),page='catalog',products,data,timer,busy=false
const name=id=>products[id][0]
const repo=id=>'https://github.com/pvtarget-glitch/Bazaltix-'+name(id)
const find=id=>data.items.find(s=>s.id===id)
const online=s=>['ok','partial'].includes(s.status)
function notice(text){
  $('notice').textContent=text;$('notice').hidden=false
  clearTimeout(timer);timer=setTimeout(()=>$('notice').hidden=true,3600)
}
window.onunhandledrejection=e=>notice(e.reason?.message||'Ошибка запроса')
function theme(light){
  document.documentElement.dataset.theme=light?'light':'dark'
  $('theme').textContent=light?'☾ Тёмная':'☀ Светлая'
  localStorage.setItem('hub.theme',light?'light':'dark')
}
theme(localStorage.getItem('hub.theme')==='light')
$('theme').onclick=()=>theme(document.documentElement.dataset.theme!=='light')
async function api(url,method='GET',body){
  const response=await fetch('/api/'+url,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(body)})
  if(response.status===401){
    sessionStorage.removeItem('hub')
    if(token)location.reload()
    throw Error('Неверный пароль')
  }
  if(!response.ok)throw Error(response.status===429?'Повторите через минуту':'Ошибка HTTP '+response.status)
  return response.json()
}
$('login').onsubmit=async e=>{
  e.preventDefault()
  const form=e.target
  token=(await api('login','POST',{password:form.elements.password.value})).token
  sessionStorage.setItem('hub',token);form.reset();await load()
}
$('logout').onclick=async()=>{
  try{await api('logout','POST')}finally{sessionStorage.removeItem('hub');location.reload()}
}
$('close').onclick=()=>$('detail').close()
function command(text){
  const row=el('div','','command row')
  row.append(el('code',text),button('Копировать',async()=>{
    try{await navigator.clipboard.writeText(text);row.lastChild.textContent='Готово'}
    catch{window.getSelection().selectAllChildren(row.firstChild)}
  }))
  return row
}
function details(s){
  const id=s.id,r=data.reports[id]||{},body=$('body')
  $('heading').textContent='Bazaltix '+name(id)
  body.replaceChildren(el('p',(s.url||'Укажите '+id.toUpperCase()+'_URL в .env')+' · '+s.reason),link('Репозиторий',repo(id)))
  if(s.manifest)for(const [k,v] of [['api','API'],['publishes','Публикует'],['accepts','Принимает']]){
    if(s.manifest[k].length)body.append(el('h3',v),el('code',s.manifest[k].join(', ')))
  }
  if(id==='cms'){
    body.append(el('p','Версия и резервные копии управляются в CMS. Для проверки страницы входа укажите CMS_URL и перезапустите Hub.'))
  }else{
    body.append(el('h3','Управление с ноутбука'),el('p','Выполните нужную команду из каталога Bazaltix-Hub. Обновление сначала создаёт копию. Сервис с SQLite ненадолго останавливается.'))
    if(!online(s))body.append(el('p','Если проекта ещё нет на диске'),command('python3 agent.py install '+id))
    body.append(el('p','Проверка main, копирование и обновление'),...['check','backup','update'].map(op=>command('python3 agent.py '+op+' '+id)))
    if(r.checked)body.append(el('p',stamp(r.checked)+' · Git '+r.head+' → '+r.tip+' · '+(r.compatible?'Базовая проверка пройдена':'Проверьте совместимость')))
    if(r.backup){
      const path='~/bazaltix-backups/'+r.name
      body.append(el('h3','Проверенная копия · '+stamp(r.backup)),el('p','Восстановление создаёт отдельную копию. Рабочие данные сохраняются.'))
      if(/^[a-z0-9.-]+$/.test(r.name))for(const op of ['verify','restore'])body.append(command('python3 agent.py '+op+' '+id+' '+path))
    }
  }
  $('detail').showModal()
}
function card(s){
  const id=s.id,r=data.reports[id],box=el('article','','bz-card')
  const top=el('div','','row'),title=el('div'),line=el('div','','line'),actions=el('div','','row')
  const space=el('span','','push')
  top.append(icon(id),space,pill(s.status))
  title.append(el('h2','Bazaltix '+name(id)),el('p',products[id][2]))
  line.append(el('b',s.version?'v'+s.version:'Версия неизвестна'),el('small',online(s)?s.ms+' мс':s.reason))
  actions.append(button('Подробнее',()=>details(s)))
  if(online(s))actions.append(link('Открыть',s.url))
  box.append(top,title,line)
  if(r?.checked&&r.tip!==r.head)box.append(el('small','Есть изменения в main · '+stamp(r.checked)))
  box.append(actions)
  return box
}
function render(){
  const cards=$('cards'),items=data.items,active=items.filter(online)
  $('version').textContent='v'+data.version
  $('subtitle').textContent=data.time?'Проверено '+stamp(data.time)+' · каждые 60 секунд':'Ошибка проверки. Данные устарели'
  $('metrics').replaceChildren()
  for(const [text,value] of [['Доступно',active.length+' / '+items.filter(x=>x.url).length],['Манифесты 1.0',items.filter(s=>s.manifest).length],['Требуют проверки',items.filter(s=>s.url&&!online(s)).length],['Копии проверены',Object.values(data.reports).filter(r=>r.backup).length]]){
    const box=el('section','','bz-card');box.append(el('small',text),el('b',value));$('metrics').append(box)
  }
  $('tabs').replaceChildren(...Object.entries(tabs).map(([id,title])=>button(title,()=>{page=id;render()},page===id?'active':'')))
  $('info').textContent=''
  cards.replaceChildren();cards.className=page==='catalog'?'':'list'
  if(page==='catalog'){
    for(const s of [...items].sort((a,b)=>Number(online(b))-Number(online(a))))cards.append(card(s))
    for(const id of ['monitor','flow']){
      const box=el('article','','bz-card'),row=el('div','','row')
      row.append(icon(id),el('small','В планах','push pill'))
      box.append(row,el('h2','Bazaltix '+name(id)),el('p',products[id][2]),link('Дорожная карта',repo(id)+'/blob/main/ROADMAP.md'))
      cards.append(box)
    }
  }else if(page==='history'){
    $('info').textContent='Последние изменения доступности, адресов и версий'
    for(const h of data.history){
      const row=el('div','','row listrow bz-card')
      row.append(icon(h.id),el('strong',name(h.id)),el('small',h.url),el('code',h.version),pill(h.status),el('small',stamp(h.at),'push'));cards.append(row)
    }
  }else if(page==='links'){
    $('info').textContent='Выберите связи для наблюдения. Hub проверяет доступность обеих сторон и общие события манифестов. Ключи и фактическую доставку проверяйте в приложениях.'
    for(const pair of data.pairs){
      const [a,b]=pair.split(':'),src=find(a),dst=find(b),watch=data.links.includes(pair)
      const row=el('div','','row listrow bz-card')
      const common=src.manifest?.publishes.filter(s=>dst.manifest?.accepts.includes(s))||[]
      row.append(icon(a),el('strong',name(a)+' → '+name(b)),icon(b),el('small',watch?(online(src)&&online(dst)?'Оба доступны':'Проверьте сервисы'):'Без наблюдения'),el('code',common.join(', ')))
      row.append(button(watch?'Снять с контроля':'Наблюдать',async()=>{await api('links/'+pair+'?enabled='+!watch,'PUT');await load()},'push'))
      if(['portal:docs','portal:desk','docs:forms','docs:crm','forms:analytics'].includes(pair)){
        row.append(button('Подключение',()=>{
          $('heading').textContent=name(a)+' → '+name(b)
          $('body').replaceChildren(el('p','Для стандартных Docker-сетей на одном компьютере. Команда из каталога Hub проверит сеть, создаст копию, обновит .env и перезапустит '+name(a)+'. Существующие настройки не заменяются.'),
            command('python3 agent.py connect '+a+' '+b))
          if(b==='analytics')$('body').append(el('p','Подготовьте ключ в разделе «Счётчик и цели». Введите его только в терминале.'))
          $('detail').showModal()
        }))
      }
      if(pair==='forms:analytics')row.append(link('Настройка',repo(b)+'/blob/main/INTEGRATIONS.md'))
      cards.append(row)
    }
  }else{
    $('info').textContent='Последняя успешная проверка локальным агентом. Наличие файла на диске повторно проверяется командой verify.'
    for(const s of items.filter(x=>x.id!=='cms')){
      const row=el('div','','row listrow bz-card'),r=data.reports[s.id]
      row.append(icon(s.id),el('strong',name(s.id)),el('small',r?.backup?stamp(r.backup):'Нет отчёта'),el('code',r?.name||''),button('Команды',()=>details(s),'push'))
      cards.append(row)
    }
  }
}
async function load(force=false){
  if(busy)return
  busy=true;$('refresh').disabled=true
  try{
    if(!products)products=await (await fetch('/static/products.json')).json()
    if(force)await api('refresh','POST')
    data=await api('dashboard')
    $('login').hidden=true;$('dash').hidden=$('logout').hidden=false;render()
  }finally{busy=false;$('refresh').disabled=false}
}
$('refresh').onclick=()=>load(true)
if(token)load()
else $('login').hidden=false
setInterval(()=>{if(token&&!document.hidden)load()},30000)
