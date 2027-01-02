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
const tabs={map:'Карта',catalog:'Приложения',fleet:'Обслуживание',links:'Интеграции',backups:'Копии',recovery:'Восстановление',transfer:'Перенос',schedule:'Расписание',resources:'Ресурсы',operations:'Операции',history:'Журнал',alerts:'Уведомления',users:'Пользователи',settings:'Настройки'}
const pill=s=>el('span',labels[s],'pill '+s)
let token=sessionStorage.getItem('hub'),page='map',products,data,timer,busy=false
const name=id=>products[id][0]
const repo=id=>'https://github.com/pvtarget-glitch/Bazaltix-'+name(id)
const find=id=>data.items.find(s=>s.id===id)
const online=s=>['ok','partial'].includes(s.status)
function notice(text){
  $('notice').textContent=text;$('notice').hidden=false
  clearTimeout(timer);timer=setTimeout(()=>$('notice').hidden=true,3600)
}
window.onunhandledrejection=e=>{
  if(sessionStorage.getItem('pairingJob')&&e.reason instanceof TypeError){
    e.preventDefault();notice('Ожидаем перезапуска Hub…')
  }else notice(e.reason?.message||'Ошибка запроса')
}
function theme(light){
  document.documentElement.dataset.theme=light?'light':'dark'
  $('theme').replaceChildren(light?'☾':'☀',el('span',light?' Тёмная':' Светлая'))
  $('theme').setAttribute('aria-label',light?'Тёмная тема':'Светлая тема')
  localStorage.setItem('hub.theme',light?'light':'dark')
}
theme(localStorage.getItem('hub.theme')==='light')
$('theme').onclick=()=>theme(document.documentElement.dataset.theme!=='light')
async function api(url,method='GET',body){
  const response=await fetch('/api/'+url,{method,headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:JSON.stringify(body)})
  if(response.status===401){
    sessionStorage.removeItem('hubView');sessionStorage.removeItem('hub')
    if(token)location.reload()
    throw Error('Неверный логин или пароль')
  }
  if(!response.ok){
    const error=await response.json().catch(()=>({}))
    throw Error(response.status===429?'Повторите через минуту':typeof error.detail==='string'?error.detail:'Ошибка HTTP '+response.status)
  }
  return response.json()
}
$('login').onsubmit=async e=>{
  e.preventDefault()
  const form=e.target
  token=(await api('login','POST',{username:form.elements.username.value.trim(),password:form.elements.password.value})).token
  sessionStorage.setItem('hub',token);form.reset();await load()
}
$('logout').onclick=async()=>{
  try{await api('logout','POST')}finally{sessionStorage.removeItem('hubView');sessionStorage.removeItem('hub');location.reload()}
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
    if(agent.connected){
      const actions=el('div','','row')
      if(agent.projects[id]==='local'){
        actions.append(button('Настроить',()=>configureApp(id)))
        for(const op of ['check','backup'])actions.append(button(verbs[op],()=>confirmJob(op,id)))
        if(r.approval&&r.compatible&&r.head!==r.tip)actions.append(button(verbs.update,()=>confirmJob('update',id),'primary'))
        if(agent.space)actions.append(button('Все копии',()=>openStorage(id)))
      }else if(agent.projects[id]==='absent'&&!online(s)){
        actions.append(button('Установить',()=>confirmJob('install',id),'primary'))
      }else actions.append(el('p','Проверьте папку проекта рядом с Hub.'))
      body.append(el('h3','Локальный агент'),actions)
    }else{
    body.append(el('h3','Управление с ноутбука'),el('p','Выполните нужную команду из каталога Bazaltix-Hub. Обновление сначала создаёт копию. Сервис с SQLite ненадолго останавливается.'))
    if(!online(s))body.append(el('p','Если проекта ещё нет на диске'),command('python3 agent.py install '+id))
    body.append(el('p','Проверка main, копирование и обновление'),...['check','backup','update'].map(op=>command('python3 agent.py '+op+' '+id)))
    }
    if(r.checked)body.append(auditText(id,r))
    if(r.backup){
      const path='~/bazaltix-backups/'+r.name
      body.append(el('h3','Проверенная копия · '+stamp(r.backup)),el('p','Восстановление создаёт отдельную копию. Рабочие данные сохраняются.'))
      if(/^[a-z0-9.-]+$/.test(r.name))for(const op of ['verify','restore'])body.append(command('python3 agent.py '+op+' '+id+' '+path))
    }
  }
  if(!$('detail').open)$('detail').showModal()
}
function card(s){
  const id=s.id,r=data.reports[id],box=el('article','','bz-card')
  const top=el('div','','row'),title=el('div'),line=el('div','','line'),actions=el('div','','row')
  const space=el('span','','push')
  top.append(icon(id),space,pill(s.status))
  title.append(el('h2','Bazaltix '+name(id)),el('p',products[id][2]))
  line.append(el('b',s.version?'v'+s.version:'Версия неизвестна'),el('small',online(s)?s.ms+' мс':s.reason))
  actions.append(button('Подробнее',()=>details(s)))
  const access=profile.apps.find(item=>item.id===id)
  if(access?.ready&&access.account)actions.append(button('Войти через Hub',()=>launchApp(id),'primary'))
  if(online(s))actions.append(link(access?.ready&&access.account?'Локальный вход':'Открыть',s.url+(id==='cms'?'/admin':'')))
  if(agent.connected&&agent.projects[id]==='absent'&&!online(s))
    actions.append(button('Установить',()=>confirmJob('install',id),'primary'))
  else if(agent.connected&&agent.projects[id]==='local'&&r?.approval&&r.tip!==r.head&&r.compatible)
    actions.append(button('Обновить',()=>confirmJob('update',id),'primary'))
  box.append(top,title,line)
  if(r?.checked&&r.tip!==r.head)box.append(el('small','Есть изменения в main · '+stamp(r.checked)))
  box.append(actions)
  return box
}
function render(){
  disconnectMap()
  agentBar()
  const cards=$('cards'),items=data.items,active=items.filter(online)
  $('version').textContent='v'+data.version
  $('subtitle').textContent=data.time?'Проверено '+stamp(data.time)+' · каждые 60 секунд':'Ошибка проверки. Данные устарели'
  $('metrics').replaceChildren()
  for(const [text,value] of [['Доступно',active.length+' / '+items.filter(x=>x.url).length],['Манифесты 1.0',items.filter(s=>s.manifest).length],['Требуют проверки',items.filter(s=>s.url&&!online(s)).length],['Копии проверены',Object.values(data.reports).filter(r=>r.backup).length]]){
    const box=el('section','','bz-card');box.append(el('small',text),el('b',value));$('metrics').append(box)
  }
  $('tabs').replaceChildren(...Object.entries(tabs).map(([id,title])=>{
    const tab=button(title,()=>{page=id;render()},page===id?'active':'')
    if(id==='alerts'){
      const unread=data.alerts.filter(event=>!event.seen).length
      if(unread)tab.append(el('span',String(unread),'counter'))
    }
    return tab
  }))
  $('tabs').insertBefore(button('Автоматизации',openAutomation),$('tabs').children[3])
  $('info').textContent=''
  cards.replaceChildren();cards.className=page==='catalog'?'':'list'
  if(page==='map'){
    welcome(cards);showMap(cards)
  }else if(page==='catalog'){
    welcome(cards)
    for(const s of [...items].sort((a,b)=>Number(online(b))-Number(online(a))))cards.append(card(s))
  }else if(page==='transfer'){
    showTransfer()
  }else if(page==='recovery'){
    showRecovery()
  }else if(page==='backups'&&agent.space){
    showStorage()
  }else if(page==='settings'){
    settingsList()
  }else if(page==='users'){
    showUsers()
  }else if(page==='schedule'){
    scheduleList()
  }else if(page==='alerts'){
    alertList()
  }else if(page==='operations'){
    operationList()
  }else if(page==='fleet'){
    showFleet()
  }else if(page==='resources'){
    resources()
  }else if(page==='history'){
    $('info').textContent='Последние изменения доступности, адресов и версий'
    for(const h of data.history){
      const row=el('div','','row listrow bz-card')
      row.append(icon(h.id),el('strong',name(h.id)),el('small',h.url),el('code',h.version),pill(h.status),el('small',stamp(h.at),'push'));cards.append(row)
    }
  }else if(page==='links'){
    showLinks()
  }else{
    $('info').textContent='Показаны сохранённые отчёты. Для управления копиями запустите агент 0.31.0 и проверьте доступ к ~/bazaltix-backups.'
    for(const s of items.filter(x=>x.id!=='cms')){
      const row=el('div','','row listrow bz-card'),r=data.reports[s.id]
      row.append(icon(s.id),el('strong',name(s.id)),el('small',r?.backup?stamp(r.backup):'Нет отчёта'),el('code',r?.name||''),button('Подробнее',()=>details(s),'push'))
      if(agent.projects[s.id]==='local')row.append(button('Создать копию',()=>confirmJob('backup',s.id)))
      cards.append(row)
    }
  }
}
async function load(force=false){
  if(busy)return
  busy=true;$('refresh').disabled=true
  try{
    if(!products)products=await (await fetch('/static/products.json')).json()
    profile=await api('me')
    $('search').hidden=false
    refreshInbox(force)
    $('who').hidden=false
    $('who').textContent=profile.username
    $('login').hidden=true
    $('logout').hidden=false
    $('version').textContent='v'+profile.version
    home.show(force)
    if(!profile.owner)return
    if(force)await api('refresh','POST')
    data=await api('dashboard')
    agent=data.agent
    if($('workspace').hidden&&(page==='map'||page==='links'))refreshRoutes(force)
    const pending=sessionStorage.getItem('pairingJob')
    if(pending){
      const job=agent.jobs.find(j=>String(j.id)===pending)
      if(job&&$('dash').hidden)page='operations'
      if(agent.connected&&job?.state!=='running')sessionStorage.removeItem('pairingJob')
    }
    if($('workspace').hidden){$('dash').hidden=false;render()}
  }finally{busy=false;$('refresh').disabled=false}
}
$('wizard').onclick=openWizard
$('refresh').onclick=()=>load(true)

let agent={connected:false,jobs:[],projects:{}},sample=null,measuring=false
const verbs={cutover:'Переключение данных',transfer:'Перенос',recovery:'Восстановление набора',fleet:'Обслуживание',health:'Проверка запуска',desktop:'Уведомления Linux',hubupdate:'Обновление',binding:'Ключ интеграции',settings:'Настройки',wizard:'Мастер установки',pair:'Подключение входа',unpair:'Отключение входа',install:'Установить',check:'Проверить обновления',backup:'Создать копию',update:'Обновить',connect:'Подключить',trial:'Пробный запуск',verify:'Проверить копию',restore:'Восстановить отдельно',clean:'Очистить хранилище'}
const outcomes={running:'Выполняется',done:'Готово',error:'Ошибка',missed:'Пропущено',interrupted:'Прервано'}
const jobTitle=j=>j.action==='cutover'?verbs.cutover:j.action==='transfer'?(j.subject==='import'?'Импорт архива':'Экспорт архива'):j.action==='recovery'?(j.subject==='verify'?'Проверка набора':'Восстановление набора'):j.action==='fleet'?fleetTitle(j):j.action==='wizard'?verbs.wizard:verbs[j.action]+' · '+(['pair','unpair'].includes(j.action)?j.subject.split(',').map(name).join(', '):name(j.product))+(j.target?' → '+name(j.target):'')
function agentBar(){
  const bar=$('agent'),last=agent.jobs[0]
  bar.replaceChildren(button(agent.connected?'Агент подключён':'Агент выключен',()=>{
    $('heading').textContent='Локальный агент'
    $('body').replaceChildren(el('p','Выполните команду в каталоге Bazaltix-Hub от имени владельца локальных проектов. Одновременно может работать только один агент.'),
      el('h3','Фоновый запуск при входе в Linux'),
      el('p','Сначала дождитесь окончания операций и остановите агент в терминале через Ctrl+C.'),
      command('python3 service.py install'),command('python3 service.py status'),command('python3 service.py stop'),
      el('h3','Запуск на время работы в терминале'),command('python3 bridge.py'),
      el('p','После запуска нажмите «Проверить сейчас». При остановке агента расписание приостанавливается. Мониторинг доступности продолжит работать.'))
    $('detail').showModal()
  },'pill '+(agent.connected?'ok':'disabled')))
  if(agent.connected)bar.append(el('small','v'+agent.version+' · '+(agent.background?'Служба systemd':'Терминал')))
  if(agent.space?.low)bar.append(button('Мало места для копий',()=>openStorage(),'warning'))
  if(last){
    bar.append(el('small',jobTitle(last)+' · '+outcomes[last.state]))
    bar.append(button('Все операции',()=>{page='operations';render()},'push'))
  }else bar.append(el('small',agent.connected?'Управление доступно в карточках приложений':'Для управления и метрик нажмите «Агент выключен»'))
}
function confirmJob(action,product,target=''){
  const job={action,product,target},body=$('body')
  $('heading').textContent=jobTitle(job)
  body.replaceChildren()
  if(!$('detail').open)$('detail').showModal()
  if(agent.jobs[0]?.state==='running'){
    body.append(el('p','Дождитесь завершения текущей операции.'))
    return
  }
  if(['connect','update','backup'].includes(action)&&agent.space?.low){
    body.append(el('p','Свободного места меньше заданного резерва. Проверьте раздел с копиями.','problem'),button('Открыть хранилище',()=>openStorage(product)))
    return
  }
  if(action==='update'){
    if(agent.version!=='0.31.0'){
      body.append(el('p','Перезапустите агент версии 0.31.0 для проверки миграций.','problem'))
      return
    }
    const report=data.reports[product]
    if(!report?.compatible||!report.approval||report.head===report.tip){
      body.append(button(verbs.check,()=>confirmJob('check',product)))
      return
    }
    job.approval=report.approval
    body.append(auditText(product,report))
  }
  if(action==='connect'){
    if(agent.version!==data.version){
      body.append(el('p','Обновите и перезапустите агент Hub.'))
      return
    }
    body.append(el('p',recipes[product+':'+target][1]),el('h3','1. Проверьте приложения'))
    for(const id of [product,target]){
      const row=el('p','','row')
      row.append(icon(id),el('strong',name(id)),pill(find(id).status))
      body.append(row)
    }
    if(product==='flow'){
      const help={portal:'Portal 0.6.1 и Flow 0.8.0. Агент создаст общий ключ. Для статусов понадобится связь Portal → CRM.',forms:'Forms 0.7.0. Разрешите передачу новых ответов в редакторе конкретной анкеты и опубликуйте её.',
        desk:'Для чтения нужен Desk 0.6.1. Для создания обращений нужен Desk 0.7.0 и отдельное разрешение ниже.',
        notify:'Агент настроит общий ключ. Затем в Notify создайте правило для источника Flow.',
        crm:'Создайте в CRM отдельный ключ flow с единственным правом orders:create. Агент проверит права через API.'}
      body.append(el('h3','2. Подключите Flow к '+name(target)),el('p',help[target]+' Агент сохранит настройки, перезапустит изменённые приложения и проверит доступ. Уже заданные ключи сохранятся.'))
    }
    else if(product==='monitor')body.append(el('h3','2. Подключите Monitor к Desk'),el('p','Нужны Monitor 0.2.0 и Desk 0.6.0 или новее. Агент сохранит копии настроек, создаст отдельный ключ, перезапустит оба приложения и проверит доступ. Уже заданные ключи сохранятся.'))
    else body.append(el('h3','2. Подключите локальную сеть'),el('p','Нужны стандартные сети Docker Compose. Агент проверит сеть назначения, сохранит копию, обновит .env и перезапустит '+name(product)+'. Существующее подключение сохранится без изменений.'))
    if([product,target].some(id=>agent.projects[id]!=='local')){
      body.append(el('p','Сначала установите оба приложения рядом с Hub.'))
      return
    }
  }else{
    const notes={
      install:'Агент скачает официальную ветку main с GitHub в соседний каталог Bazaltix-'+name(product)+' и запустит Docker Compose. Пароль новой установки ищите в её .env или терминале агента. В CRM создайте владельца при первом входе.',
      check:'Агент сравнит локальную ветку main с GitHub. Рабочие файлы и контейнеры не изменятся.',
      backup:'Агент создаст проверенную копию в ~/bazaltix-backups. В ней могут быть пароли и личные данные.',
      update:'Агент проверит main на GitHub. Если есть изменения, он создаст копию и проверит новую версию на ней в изоляции. Только после успешной проверки начнётся обновление установки. Возможен перерыв в работе. Автоматического отката нет.'
    }
    body.append(el('p',notes[action]))
  }
  if(!(action==='connect'&&['monitor','flow'].includes(product))&&['update','connect','backup'].includes(action))body.append(el('p',product==='crm'?'Для проверки дампа PostgreSQL нужен дополнительный диск для временной базы.':'Во время копирования контейнер будет ненадолго остановлен.'))
  body.append(el('p','Команда относится к локальному проекту Bazaltix-'+name(product)+' рядом с Hub. Адрес из настроек мониторинга не меняет цель операции.'))
  const form=el('form'),key=el('input')
  if(product==='flow'&&target==='desk'){
    const label=el('label','','consent')
    key.type='checkbox'
    label.append(key,el('span','Также разрешить создание обращений в Desk. Существующий ключ чтения сохранится.'))
    form.append(label)
  }
  if(target==='crm'&&['desk','portal','flow'].includes(product)){
    const label=el('label','Ключ CRM для '+name(product)+' · проверим права в локальной CRM и сохраним в .env приложения')
    key.type='password';key.required=true;key.autocomplete='off';key.pattern='bzk_[a-f0-9]{64}';key.maxLength=68
    label.append(key);form.append(label)
  }
  if(target==='analytics'){
    const label=el('label','Ключ из Analytics → Счётчик и цели → Подключить Bazaltix Forms и CRM')
    key.type='password';key.required=true;key.autocomplete='off';key.pattern='[a-f0-9]{64}';key.maxLength=64
    label.append(key);form.append(label)
  }
  const submit=el('button',verbs[action],'primary'),error=el('p','','problem')
  form.append(submit,error);body.append(form)
  form.onsubmit=async e=>{
    e.preventDefault()
    if(submit.disabled)return
    submit.disabled=true
    const secret=key.type==='checkbox'?(key.checked?'write':''):key.value;key.value=''
    try{
      const answer=await api('agent','POST',{...job,secret})
      agent.jobs.unshift(answer.job)
      $('detail').close();page='operations';render()
      await load()
    }catch(err){error.textContent=err.message;submit.disabled=false}
  }
}
$('detail').addEventListener('close',()=>{$('body').replaceChildren()})
function operationList(){
  $('info').textContent='Последние 20 операций агента. '+(agent.background?'В системный журнал попадают только название проекта, действие и результат.':'Подробный вывод доступен в терминале агента.')
  if(!agent.jobs.length)$('cards').append(el('p',agent.connected?'Операций пока нет':'Для управления запустите агент'))
  for(const job of agent.jobs){
    const row=el('div','','row listrow bz-card')
    row.append(icon(job.product),el('strong',jobTitle(job)),el('small',job.scheduled?'По расписанию · '+stamp(job.scheduled):'Вручную · '+stamp(job.started)),
      el('span',outcomes[job.state],'push pill '+({running:'partial',done:'ok'}[job.state]||'warning')))
    const trial=job.result?.trial
    if(job.action==='cutover')cutoverProgress(row,job)
    else if(job.action==='transfer')transferProgress(row,job)
    else if(job.action==='recovery')recoveryProgress(row,job)
    else if(job.action==='fleet')fleetProgress(row,job)
    else if(job.action==='hubupdate')hubResult(row,job)
    else if(job.action==='connect'&&job.target==='notify'&&job.state!=='running')row.append(el('p',routeResult(job)))
    else if(job.action==='connect'&&['monitor','flow'].includes(job.product)&&job.state==='error')row.append(el('p',configMessages[job.result?.settings]||'Проверьте версии приложений и настройки.'))
    else if(job.action==='binding')bindingResult(row,job)
    else if(job.action==='settings')settingsResult(row,job)
    else if(job.action==='wizard')wizardProgress(row,job)
    else if(['pair','unpair'].includes(job.action))row.append(el('p','#'+job.id+' · '+pairingResult(job)))
    else if(trial?.state==='done')row.append(trialSummary(job.product,trial))
    else if(trial?.state==='error')row.append(el('p','Пробный запуск не прошёл. Изменения не применены. Проверьте копию, сборку и миграции.','problem'))
    else if(job.state==='error')row.append(el('p',jobError(job)))
    if(['check','update'].includes(job.action)&&job===agent.jobs[0]&&job.state!=='running'){
      const report=data.reports[job.product]
      if(report?.checked>=job.started){
        row.append(auditText(job.product,report))
        if(report.compatible&&report.approval&&report.head!==report.tip&&job.state==='done')
          row.append(button('Обновить',()=>confirmJob('update',job.product),'primary'))
      }
    }
    if(['verify','restore','trial','clean'].includes(job.action))archiveResult(row,job)
    if(job.state==='missed')row.append(el('p','Опоздание больше 15 минут. Создайте копию вручную в удобное время.'))
    if(job.state==='interrupted')row.append(el('p','Агент перезапустился во время операции. Проверьте состояние приложения.'))
    if(job.state==='done'&&['connect','update'].includes(job.action)){
      if(job.action==='connect')row.append(el('p',recipes[job.product+':'+job.target]?.[1]||'Проверьте доставку.'))
      row.append(button('Проверить связи',async()=>{
        linkProduct=job.product;linkMode='all';page='links';render();await load(true)
      }))
    }
    if(job.state==='done'&&['update','install'].includes(job.action))row.append(el('p','Проверьте состояние и версию после запуска контейнеров.'))
    $('cards').append(row)
  }
}
const days=['Каждый день','Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье']
const tasks={backup:'Резервная копия',check:'Проверка обновлений'}
function scheduleList(){
  const cards=$('cards'),slots=agent.schedules
  if(!slots){
    $('info').textContent=agent.connected?'Обновите агент до версии 0.31.0 и перезапустите его.':'Чтобы работать с расписанием, запустите агент в каталоге Bazaltix-Hub.'
    cards.append(command('python3 service.py install'))
    return
  }
  $('info').textContent='Время на компьютере с агентом · '+agent.zone+'. Задачи выполняются по одной. Проверка GitHub не устанавливает обновления.'
  const selected=Object.keys(agent.projects).filter(id=>agent.projects[id]==='local'||slots.some(s=>s.product===id))
  if(!selected.length){
    cards.append(el('p','Установите хотя бы один проект рядом с Hub. Настроить расписание можно только для локальных приложений.'))
    return
  }
  if(!agent.background)cards.append(el('p','Агент работает в терминале. Для запуска по расписанию оставьте его открытым или подключите службу systemd.','hint'))
  for(const id of selected){
    const row=el('section','','bz-card plan'),title=el('div','','row')
    const local=agent.projects[id]==='local'
    title.append(icon(id),el('strong',name(id)))
    if(!local)title.append(el('small','Проверьте папку проекта','problem'))
    row.append(title)
    for(const [action,label] of Object.entries(tasks)){
      const slot=slots.find(s=>s.product===id&&s.action===action)
      const block=el('div','','plan-task'),copy=el('div')
      copy.append(el('small',label),el('b',slot?days[slot.day+1]+' · '+slot.clock:'Выключено',slot?'enabled':''))
      if(slot)copy.append(el('small','Ближайший запуск · '+stamp(slot.due)))
      block.append(copy)
      if(local||slot){
        const edit=button(slot?'Изменить':'Настроить',()=>editSchedule(id,action,slot,local),'push')
        edit.setAttribute('aria-label',edit.textContent+' · '+name(id)+' · '+label)
        block.append(edit)
      }
      row.append(block)
    }
    cards.append(row)
  }
}
function editSchedule(product,action,slot,local){
  const body=$('body'),backup=action==='backup'
  $('heading').textContent=name(product)+' · '+tasks[action]
  const form=el('form'),fields=el('div','','plan-fields')
  const select=el('select'),clock=el('input')
  days.forEach((text,i)=>select.add(new Option(text,String(i-1))))
  select.value=String(slot?.day??-1)
  clock.type='time';clock.required=true;clock.value=slot?.clock||(backup?'03:00':'10:00')
  const repeat=el('label','Повторять'),time=el('label','Время')
  repeat.append(select);time.append(clock);fields.append(repeat,time)
  body.replaceChildren(el('p','Часовой пояс агента · '+agent.zone))
  if(backup){
    body.append(el('p',product==='crm'?'Для проверки дампа PostgreSQL будет создана временная база. Проверьте свободное место.':'Во время копирования контейнер '+name(product)+' ненадолго остановится. Выберите время с низкой нагрузкой.'),
      el('p','Если опоздание превысит 15 минут, агент пропустит копию и сообщит об этом. Копии в ~/bazaltix-backups могут содержать секреты. Автоочистка настраивается во вкладке «Копии».'))
  }else{
    body.append(el('p','Агент сравнит локальную ветку main с GitHub и сообщит о новых изменениях. После сна пропущенная проверка выполнится один раз.'))
  }
  const save=el('button',slot?'Сохранить':'Включить расписание','primary'),error=el('p','','problem')
  const remove=button('Отключить',()=>submit(false))
  remove.type='button'
  if(local)form.append(fields,save)
  else form.append(el('p','Папка проекта недоступна. Можно отключить задание.'))
  if(slot)form.append(remove)
  form.append(error)
  body.append(form)
  async function submit(enabled){
    if(save.disabled)return
    remove.disabled=save.disabled=true
    try{
      const payload={product,action,day:enabled?Number(select.value):slot.day,clock:enabled?clock.value:slot.clock,enabled}
      const result=await api('agent/schedule','PUT',payload)
      agent.schedules=result.schedules
      $('detail').close();render()
      notice(enabled?'Расписание сохранено':'Задание отключено')
    }catch(err){error.textContent=err.message;remove.disabled=save.disabled=false}
  }
  form.onsubmit=e=>{e.preventDefault();submit(true)}
  $('detail').showModal()
}
function alertList(){
  const cards=$('cards'),events=data.alerts
  $('info').textContent='Последние 100 уведомлений. Hub сообщает о сбое после двух неудачных проверок ранее доступного приложения и отмечает восстановление.'
  const bar=el('div','','row alert-tools')
  if(agent.canNotify||agent.desktop){
    bar.append(button(agent.desktop?'Отключить уведомления Linux':'Включить уведомления Linux',async()=>{
      const result=await api('agent/desktop','PUT',{enabled:!agent.desktop})
      agent.desktop=result.desktop;render()
      notice(agent.desktop?'Уведомления Linux включены':'Оповещения останутся в Hub')
    }))
    bar.append(el('small','Для активного сеанса на компьютере с агентом'))
  }else{
    bar.append(el('small',agent.connected?'Для уведомлений Linux нужны агент и notify-send.':'Для уведомлений Linux подключите агент.'))
  }
  if(events.some(e=>!e.seen))bar.append(button('Отметить все прочитанными',async()=>{
    await api('alerts/read/'+events[0].id,'POST')
    for(const event of events)event.seen=1
    refreshInbox(true)
    render()
  },'push'))
  cards.append(bar)
  if(!events.length)cards.append(el('p','Уведомлений пока нет'))
  for(const e of events){
    const text={disk_low:'Мало места для копий',disk_ok:'Места для копий снова достаточно',offline:'Сервис недоступен',recovered:'Сервис снова доступен',update:'В main есть изменения',
      missed:'Копия пропущена из-за опоздания',error:'Ошибка операции',interrupted:'Операция прервана'}[e.kind]
    const row=el('div','','row listrow bz-card'+(e.seen?'':' unread'))
    row.append(icon(e.product),el('strong',name(e.product)),el('span',text,'pill '+({disk_ok:'ok',recovered:'ok',update:'partial'}[e.kind]||'warning')))
    if(e.action&&e.kind!=='missed')row.append(el('small',tasks[e.action]||verbs[e.action]))
    row.append(el('small',stamp(e.at),'push'),button('Подробнее',()=>e.product==='hub'?openStorage():details(find(e.product))))
    cards.append(row)
  }
}
async function logView(item){
  const body=$('body'),output=el('pre','Загрузка…')
  $('heading').textContent=name(item.id)+' · '+item.service
  async function request(){
    try{
      const res=await api('agent/logs/'+item.id+'/'+item.service)
      output.textContent=res.lines||'Нет записей'
      output.scrollTop=output.scrollHeight
    }catch(err){output.textContent=err.message}
  }
  body.replaceChildren(el('p','Последние 100 строк. Часть секретов скрыта, но журнал может содержать персональные данные.'),output,button('Обновить журнал',request))
  $('detail').showModal()
  await request()
}
async function measure(){
  if(measuring||!agent.connected)return
  measuring=true
  try{sample=await api('agent/metrics')}
  catch(e){sample={error:e.message}}
  finally{measuring=false;if(page==='resources')resources()}
}
function resources(){
  const cards=$('cards')
  cards.replaceChildren()
  if(!agent.connected){
    sample=null;$('info').textContent='Запустите локальный агент для доступа к метрикам и журналам.'
    cards.append(command('python3 bridge.py'));return
  }
  $('info').textContent='Рабочий слой показывает изменения файлов контейнера без образа и томов. RAM — текущее потребление.'
  if(!sample){cards.append(el('p','Сбор метрик…'));measure();return}
  const top=el('div','','row')
  if(sample.error)top.append(el('span',sample.error,'problem'))
  else top.append(el('strong','Диск Hub · свободно '+(sample.free/2**30).toFixed(1)+' из '+(sample.total/2**30).toFixed(1)+' ГиБ'),el('small',stamp(sample.at)))
  top.append(button('Обновить метрики',measure,'push'));cards.append(top)
  if(!sample.items?.length&&!sample.error)cards.append(el('p','Нет контейнеров стандартных проектов Bazaltix.'))
  for(const item of sample.items||[]){
    const row=el('div','','resource bz-card')
    const title=el('div','','row')
    title.append(icon(item.id),el('strong',name(item.id)+' / '+item.service),el('small',item.state))
    row.append(title)
    for(const [label,value] of [['CPU',item.cpu],['RAM',item.ram],['Рабочий слой',item.size]]){
      const metric=el('div')
      metric.append(el('small',label),el('strong',value));row.append(metric)
    }
    row.append(button('Журнал',()=>logView(item)));cards.append(row)
  }
}
$('switcher').onclick=()=>{modal('Войти через Hub');launcher($('body'))}
if(token)load()
else $('login').hidden=false
setInterval(async()=>{
  if(!token||busy||document.hidden||agent.jobs[0]?.state!=='running')return
  await load()
  if(agent.jobs[0]?.state!=='running'){
    sample=null
    if(agent.connected)await load(true)
  }
},2000)
setInterval(()=>{if(token&&!document.hidden){load();if(page==='resources')measure()}},30000)
