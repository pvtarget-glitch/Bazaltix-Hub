'use strict'
const manualNotify=pair=>pair.endsWith(':notify')&&pair!=='flow:notify'
let linkProduct='',linkMode='all'
const recipes={
  'monitor:notify':['Состояние сервисов','В Notify добавьте источник Monitor. В .env Monitor задайте NOTIFY_URL=http://127.0.0.1:8170 и NOTIFY_KEY. Перезапустите Monitor. Добавьте правило service.test и выполните проверку канала.'],
  'desk:notify':['Новые обращения','Добавьте источник Desk и правило ticket.created. Задайте NOTIFY_NETWORK=bazaltix-notify_default и NOTIFY_KEY в .env Desk. Запустите ./setup.sh в Desk и создайте обращение.'],
  'crm:notify':['Заказы и этапы','Разрешите HTTPS-адрес /api/v1/crm/CRM в WEBHOOK_TARGETS. Создайте вебхук в CRM. В Notify создайте подписанный источник CRM с его секретом и правилом crm.order.created.v1.'],
  'flow:notify':['Уведомления','В Notify добавьте получателя и правило для источника Flow. Укажите такое же событие в действии Notify сценария.'],
  'flow:portal':['Привязка заказа','Подключите Portal к той же CRM с правом orders:status. Клиент получает код в разделе «Заказы».'],
  'flow:forms':['Новые ответы','В Forms включите «Передавать новые ответы в Flow» и опубликуйте форму. В Flow выберите анкету и сопоставьте поля.'],
  'flow:crm':['Клиент и заказ','Выберите в Flow действие CRM, укажите название, имя и телефон. Для проверки создайте тестовый ответ.'],
  'flow:desk':['Чтение и создание обращений','В Flow создайте сценарий с источником «Desk · Новое обращение». Выберите условие и действие. После сохранения создайте новое обращение в Desk и проверьте журнал Flow.'],
  'monitor:desk':['Инциденты доступности','В Monitor откройте нужную проверку и отметьте создание обращения в Desk. После восстановления обращение закроется автоматически. Назначьте исполнителя в настройках Desk.'],
  'forms:analytics':['Конверсии форм','Подготовьте ключ в Analytics → Счётчик и цели. Отправьте форму после перехода с отслеживаемой страницы и проверьте конверсию.'],
  'forms:crm':['Заявки в заказы','Мастер подключает сеть. В Forms → Интеграции укажите http://api:3000 и отдельный ключ orders:create. Включите создание заказов, опубликуйте форму с обязательными именем и телефоном. Проверьте ID заказа в ответах.'],
  'portal:desk':['Обращения клиентов','Создайте тестовое обращение из кабинета и ответьте из Desk. Проверьте ответ в Portal.'],
  'portal:docs':['Публикация документов','Выберите клиента в Portal, опубликуйте тестовый документ по номеру из Docs и проверьте скачивание из кабинета.'],
  'portal:crm':['Заказы и документы','В CRM → API и Webhooks создайте ключ только с orders:status. Для выдачи PDF можно добавить orders:documents. В Portal привяжите UUID тестового заказа и проверьте этап.'],
  'desk:forms':['Обращения из анкет','В Desk настройте FORMS_NETWORK, FORMS_ID и FORMS_PASSWORD по инструкции. В разделе «Обзор» получите ответы и проверьте импорт.'],
  'desk:crm':['Заказ из обращения','В CRM → API и Webhooks создайте отдельный ключ с orders:create и orders:status. Отправьте тестовое обращение в CRM и обновите статус в Desk.'],
  'docs:forms':['Заполнение по анкете','В Docs откройте «Импорт из CRM и Forms», войдите в Forms и проверьте поля тестового ответа.'],
  'docs:crm':['Заполнение по заказу','В Docs откройте импорт, войдите в CRM и выберите заказ. Сверьте реквизиты до выпуска. Для выпуска из CRM нажмите «Выпуск из CRM» и выберите компанию.'],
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
    if(!manualNotify(pair)&&a!=='cms'&&a!=='monitor'&&a!=='flow')row.append(networkTag(h.network))
    body.append(row)
  }
}
function connectPair(pair){
  if(managedRoutes[pair]&&pair!=='flow:notify'&&agent.connected&&agent.version===data.version)return bindingPanel(pair)
  if(pair.endsWith(':notify')&&agent.connected&&agent.version===data.version)return notifyWizard(pair)
  if(manualNotify(pair))return modal(routeName(pair),el('p',recipes[pair][1]),link('Инструкция',repo(pair.split(':')[0])))
  const [a,b]=pair.split(':')
  if(agent.connected)return confirmJob('connect',a,b)
  if(a==='flow')return modal(routeName(pair),el('p','Запустите локальный агент Hub или настройте подключение по инструкции.'),link('Инструкция',repo('flow')))
  if(pair==='monitor:desk')return modal('Monitor → Desk',el('p','Запустите локальный агент Hub или настройте отдельный ключ по инструкции.'),link('Инструкция',repo('monitor')))
  modal(name(a)+' → '+name(b),el('p','Запустите команду из каталога Hub на хосте Docker. Агент сохранит копию и перезапустит '+name(a)+'. Ключи вводите только по запросу в терминале.'),
    command('python3 agent.py connect '+a+' '+b),el('p',recipes[pair][1]))
}
function showLinks(){
  $('info').textContent='Статусы показывают доступность по HTTP. Агент отдельно проверяет общую сеть локальных контейнеров. Права и доставку проверьте по инструкции каждой связи.'
  const cards=$('cards'),filters=el('div','','row link-filter')
  const review=p=>routeInfo(p)?.failed>0||lastChecks.has(p)&&!passed(lastChecks.get(p).code)||p.split(':').some(id=>!online(find(id)))||data.networks?.[p]==='separate'
  for(const [mode,label] of [['all','Все'],['watch','Наблюдаемые'],['review','Проверить']]){
    const count=data.pairs.filter(p=>mode==='all'||(mode==='watch'?data.links.includes(p):review(p))).length
    filters.append(button(label+' · '+count,()=>{linkMode=mode;render()},mode===linkMode?'primary':''))
  }
  const select=el('select','','push')
  select.setAttribute('aria-label','Приложение')
  select.append(new Option('Все приложения',''))
  for(const item of data.items.filter(s=>data.pairs.some(p=>p.split(':').includes(s.id))))select.append(new Option(name(item.id),item.id))
  select.value=linkProduct
  select.onchange=()=>{linkProduct=select.value;render()}
  filters.append(select);cards.append(filters,button('Ключи интеграций',()=>bindingPanel()))
  for(const pair of data.pairs){
    const [a,b]=pair.split(':'),watch=data.links.includes(pair)
    if((linkProduct&&![a,b].includes(linkProduct))||(linkMode==='watch'&&!watch)||(linkMode==='review'&&!review(pair)))continue
    const box=el('section','','bz-card pair-card'),route=el('div','','pair-route'),actions=el('div','','row')
    route.append(endpoint(a),el('span',recipes[pair][0],'pair-path'),endpoint(b))
    const events=find(a).manifest?.publishes.filter(e=>find(b).manifest?.accepts.includes(e))||[]
    if(!manualNotify(pair)&&a!=='cms'&&a!=='monitor'&&a!=='flow')actions.append(networkTag(data.networks?.[pair]))
    if(events.length)actions.append(el('code',events.join(', ')))
    actions.append(button(watch?'Снять с контроля':'Наблюдать',async()=>{
      await api('links/'+pair+'?enabled='+!watch,'PUT')
      await load(!watch)
    },'push'),button('Как проверить',()=>linkDetail(pair)))
    if(a!=='cms'&&!manualNotify(pair)){
      const last=lastChecks.get(pair)
      if(last)actions.append(el('small',(passed(last.code)?'API доступен':'Ошибка проверки')+' · '+stamp(last.at)))
      actions.append(button('Диагностика',()=>probeDialog(pair)))
    }
    if(a!=='cms'&&pair!=='desk:forms')actions.append(button('Подключение',()=>connectPair(pair)))
    if(pair==='docs:crm')actions.append(button('Выпуск из CRM',()=>bindingPanel('crm:docs')))
    routeManageButton(actions,pair)
    if(routeInfo(pair))actions.append(el("small",routeText(routeInfo(pair))))
    box.append(route,actions);cards.append(box)
  }
  if(cards.children.length===2)cards.append(el('p','По этому фильтру связей нет.'))
}

const diagnosis={
  container:'Не найден единственный работающий контейнер источника. Проверьте проект и имя сервиса в Docker Compose.',
  missing:'Подключение отключено или адрес не задан в приложении-источнике. Проверьте настройки интеграции.',
  external:'Задан нестандартный адрес. Автоматическая проверка доступна только внутри штатной сети Compose.',
  identity:'По адресу отвечает другой продукт. Проверьте имя сервиса и общие сети.',
  dns:'Имя сервиса не разрешается. Проверьте, что оба контейнера подключены к сети назначения.',
  refused:'Соединение отклонено. Проверьте запуск целевого API и внутренний порт.',
  timeout:'Ответ не получен вовремя. Проверьте нагрузку и повторите проверку.',
  http:'Неожиданный ответ HTTP. Проверьте журнал API и совместимость версий.',
  invalid:'Формат настроек или ответа не распознан. Проверьте версии приложений и агент.',
  unavailable:'Сервис или его база недоступны. Проверьте состояние контейнеров и журнал приложения.',
  absent:'Ключ отсутствует или имеет неверный формат. Сохраните отдельный ключ в приложении-источнике.',
  unauthorized:'Ключ отклонён. Проверьте, не отозван ли он, и обновите его в источнике.',
  forbidden:'У ключа нет доступа. Проверьте разрешения интеграции.',
  scope:'Не хватает прав CRM. Сверьте права ключа с инструкцией для этой пары.',
  legacy:'Приёмник диагностики не найден. Обновите CRM до 1.1.0-beta.7 или Analytics до 0.4.0.',
  limited:'Достигнут лимит запросов. Повторите проверку позже.',
  api:'API назначения отвечает из контейнера. Вход и права пользователя проверяются вручную.',
  authorized:'API доступен, ключ принят и необходимых прав достаточно.',
  receipt:'Доставка подтверждена. Получатель проверил тестовое событие и вернул его идентификатор.',
  mismatch:'Нет корректной квитанции. Проверьте версию и журнал получателя.'
}
const lastChecks=new Map()
const passed=code=>['api','authorized','receipt'].includes(code)
function probeDialog(pair){
  const [a,b]=pair.split(':'),route=name(a)+' → '+name(b)
  const result=el('div','','service-check'),actions=el('div','','row')
  result.setAttribute('role','status')
  modal('Диагностика · '+route,el('p','Запросы выполняются из локального контейнера '+name(a)+'. Проверяются стандартные адреса Docker Compose.'),result,actions,el('p',recipes[pair][1]))
  function draw(){
    const last=lastChecks.get(pair)
    result.replaceChildren()
    if(last){
      result.append(el('strong',passed(last.code)?'Проверка пройдена':'Нужна проверка'),el('small',' · '+stamp(last.at)),el('p',diagnosis[last.code]||diagnosis.invalid))
      if(last.receipt)result.append(el('code','ID · '+last.receipt))
    }
    actions.replaceChildren(button('Проверить API',()=>run(false),'primary'))
    if(['forms:crm','desk:crm','forms:analytics'].includes(pair)&&['authorized','receipt'].includes(last?.code)){
      actions.append(button('Тест доставки',()=>{
        const what=b==='crm'?'CRM получит синтетический заказ с именем Hub Test и номером 0000000000. Клиент и заказ не сохранятся.':'Analytics получит пробное событие отправки формы. Оно не попадёт в статистику.'
        actions.replaceChildren(el('p',what+' Проверяется тестовый приёмник, рабочая очередь не используется.'),
          button('Отправить тест',()=>run(true),'primary'),button('Отмена',draw))
      }))
    }
  }
  async function run(delivery){
    actions.replaceChildren(el('p','Проверяем связь…'))
    result.replaceChildren()
    try{
      const answer=await api('links/'+pair+'/diagnose','POST',delivery?{delivery:true,confirm:pair}:{})
      lastChecks.set(pair,answer)
      draw()
      if(page==='links'||page==='map')render()
    }catch(error){
      lastChecks.delete(pair)
      if(page==='map')render()
      draw()
      result.append(el('p',error.message,'problem'))
    }
  }
  draw()
  if(!lastChecks.has(pair))run(false)
}
