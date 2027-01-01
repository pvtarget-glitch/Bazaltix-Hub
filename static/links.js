'use strict'
let linkProduct='',linkMode='all'
const recipes={
  'forms:analytics':['Конверсии форм','Подготовьте ключ в Analytics → Счётчик и цели. Отправьте форму после перехода с отслеживаемой страницы и проверьте конверсию.'],
  'forms:crm':['Заявки в заказы','Мастер подключает сеть. В Forms → Интеграции укажите http://api:3000 и отдельный ключ orders:create. Включите создание заказов, опубликуйте форму с обязательными именем и телефоном. Проверьте ID заказа в ответах.'],
  'portal:desk':['Обращения клиентов','Создайте тестовое обращение из кабинета и ответьте из Desk. Проверьте ответ в Portal.'],
  'portal:docs':['Публикация документов','Выберите клиента в Portal, опубликуйте тестовый документ по номеру из Docs и проверьте скачивание из кабинета.'],
  'portal:crm':['Заказы и документы','В CRM → API и Webhooks создайте ключ только с orders:status. Для выдачи PDF можно добавить orders:documents. В Portal привяжите UUID тестового заказа и проверьте этап.'],
  'desk:forms':['Обращения из анкет','В Desk настройте FORMS_NETWORK, FORMS_ID и FORMS_PASSWORD по инструкции. В разделе «Обзор» получите ответы и проверьте импорт.'],
  'desk:crm':['Заказ из обращения','В CRM → API и Webhooks создайте отдельный ключ с orders:create и orders:status. Отправьте тестовое обращение в CRM и обновите статус в Desk.'],
  'docs:forms':['Заполнение по анкете','В Docs откройте «Импорт из CRM и Forms», войдите в Forms и проверьте поля тестового ответа.'],
  'docs:crm':['Заполнение по заказу','В Docs откройте импорт, войдите в CRM и выберите заказ. Сверьте реквизиты до выпуска. Для выпуска из CRM нужно отдельное подключение в Docs.'],
  'cms:forms':['Формы на сайте','В Forms → Поделиться скачайте каталог для CMS. Поместите bazaltix-forms.json в storage CMS, обновите редактор и выберите анкету в блоке «Форма заявки». Опубликуйте и отправьте тестовый ответ.'],
  'cms:analytics':['Статистика сайта','Задайте BZ_ANALYTICS_URL и BZ_ANALYTICS_SITE в окружении PHP. Проверьте посещение в Analytics после согласия на сайте.']
}
const networkLabels={shared:'Общая сеть',separate:'Разные сети',unknown:'Сеть не проверена'}
function networkTag(state){
  return el('span',networkLabels[state]||networkLabels.unknown,'pill '+({shared:'ok',separate:'partial'}[state]||'disabled'))
}
function endpoint(id){
  const node=button('',()=>{linkProduct=linkProduct===id?'':id;render()},'endpoint')
  node.title='Фильтр по '+name(id)
  node.append(icon(id),el('strong',name(id)),pill(find(id).status))
  return node
}
function linkDetail(pair){
  const [a,b]=pair.split(':'),body=$('body')
  modal(name(a)+' → '+name(b),el('p',recipes[pair][1]))
  for(const id of [a,b]){
    const s=find(id),row=el('div','','row service-check')
    row.append(icon(id),el('b',name(id)),pill(s.status),el('small',s.version||s.reason))
    if(s.url)row.append(link('Открыть',s.url))
    body.append(row)
  }
  body.append(link('Инструкция',repo(pair==='cms:analytics'?'analytics':a)+'/blob/main/'+(pair==='cms:analytics'?'INTEGRATIONS.md':'README.md')))
  body.append(el('h3','История проверок'))
  const history=data.changes.filter(x=>x.pair===pair)
  if(!history.length)body.append(el('p',data.links.includes(pair)?'Нажмите «Проверить сейчас» для первого замера.':'Включите наблюдение для записи изменений.'))
  for(const h of history){
    const row=el('div','','service-check')
    row.append(el('small',stamp(h.at)),el('p',name(a)+' '+h.sv+' · '+labels[h.src]+' → '+name(b)+' '+h.dv+' · '+labels[h.dst]))
    if(a!=='cms')row.append(networkTag(h.network))
    body.append(row)
  }
}
function connectPair(pair){
  const [a,b]=pair.split(':')
  if(agent.connected)return confirmJob('connect',a,b)
  modal(name(a)+' → '+name(b),el('p','Запустите команду из каталога Hub на хосте Docker. Агент сохранит копию и перезапустит '+name(a)+'. Ключи вводите только по запросу в терминале.'),
    command('python3 agent.py connect '+a+' '+b),el('p',recipes[pair][1]))
}
function showLinks(){
  $('info').textContent='Статусы показывают доступность по HTTP. Агент отдельно проверяет общую сеть локальных контейнеров. Права и доставку проверьте по инструкции каждой связи.'
  const cards=$('cards'),filters=el('div','','row link-filter')
  const review=p=>p.split(':').some(id=>!online(find(id)))||data.networks?.[p]==='separate'
  for(const [mode,label] of [['all','Все'],['watch','Наблюдаемые'],['review','Проверить']]){
    const count=data.pairs.filter(p=>mode==='all'||(mode==='watch'?data.links.includes(p):review(p))).length
    filters.append(button(label+' · '+count,()=>{linkMode=mode;render()},mode===linkMode?'primary':''))
  }
  const select=el('select','','push')
  select.setAttribute('aria-label','Приложение')
  select.append(new Option('Все приложения',''))
  for(const item of data.items)select.append(new Option(name(item.id),item.id))
  select.value=linkProduct
  select.onchange=()=>{linkProduct=select.value;render()}
  filters.append(select);cards.append(filters)
  for(const pair of data.pairs){
    const [a,b]=pair.split(':'),watch=data.links.includes(pair)
    if((linkProduct&&![a,b].includes(linkProduct))||(linkMode==='watch'&&!watch)||(linkMode==='review'&&!review(pair)))continue
    const box=el('section','','bz-card pair-card'),route=el('div','','pair-route'),actions=el('div','','row')
    route.append(endpoint(a),el('span',recipes[pair][0],'pair-path'),endpoint(b))
    const events=find(a).manifest?.publishes.filter(e=>find(b).manifest?.accepts.includes(e))||[]
    if(a!=='cms')actions.append(networkTag(data.networks?.[pair]))
    if(events.length)actions.append(el('code',events.join(', ')))
    actions.append(button(watch?'Снять с контроля':'Наблюдать',async()=>{
      await api('links/'+pair+'?enabled='+!watch,'PUT')
      await load(!watch)
    },'push'),button('Как проверить',()=>linkDetail(pair)))
    if(a!=='cms'&&pair!=='desk:forms')actions.append(button('Подключение',()=>connectPair(pair)))
    box.append(route,actions);cards.append(box)
  }
  if(cards.children.length===1)cards.append(el('p','По этому фильтру связей нет.'))
}
