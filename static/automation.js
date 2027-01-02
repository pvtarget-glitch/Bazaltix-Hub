'use strict'
async function openAutomation(plan=null){
  const dialog=$('detail')
  const title='Автоматизации · Flow'
  if(!profile.apps.some(a=>a.id==='flow'&&a.ready&&a.account)){
    modal(title,el('p','Подключите единый вход в Flow и назначьте аккаунт Flow в разделе «Пользователи». Для работы без Hub откройте Flow отдельно.'))
    return
  }
  const status=el('p','Подключаем редактор…')
  const frame=el('iframe')
  frame.title='Редактор сценариев Flow'
  frame.name='flow-'+crypto.randomUUID()
  frame.hidden=true
  frame.allow='clipboard-write'
  const fallback=button('Открыть Flow отдельно',()=>launchApp('flow'))
  fallback.hidden=true
  modal(title,status,fallback,frame)
  dialog.classList.add('flow-dialog')
  let timer,origin
  function ready(e){
    if(e.source!==frame.contentWindow||e.origin!==origin||e.data!=='flow-ready')return
    clearTimeout(timer)
    frame.contentWindow.postMessage({type:'flow-theme',light:document.documentElement.dataset.theme==='light'},origin)
    if(plan?.preset)frame.contentWindow.postMessage({type:'flow-preset',preset:plan.preset,form:plan.form},origin)
    frame.hidden=false
    status.hidden=fallback.hidden=true
  }
  window.addEventListener('message',ready)
  dialog.addEventListener('close',()=>{
    dialog.classList.remove('flow-dialog')
    clearTimeout(timer)
    window.removeEventListener('message',ready)
  },{once:true})
  try{
    const reply=await api('automation','POST')
    if(!frame.isConnected||!dialog.open)return
    origin=new URL(reply.url).origin
    const form=el('form'),input=el('input')
    form.method='post';form.target=frame.name;form.action=reply.url
    input.type='hidden';input.name='ticket';input.value=reply.ticket
    form.append(input);document.body.append(form)
    try{form.submit()}finally{form.remove()}
    timer=setTimeout(()=>{
      status.textContent='Редактор не ответил. Проверьте адрес, единый вход и версию Flow (от 0.7.0).'
      fallback.hidden=false
    },7000)
  }catch(e){status.textContent=e.message;fallback.hidden=false}
}

const scenarios={
  order:['Крупный заказ','Записать в журнал событие webhook на сумму свыше 50 000 ₽.',['flow']],
  lead:['Новая заявка в CRM','Создать заказ из опубликованной формы.',['flow','forms','crm']],
  service:['Заявка на обслуживание','Создать заказ, выпустить документ, уведомить команду и открыть клиенту доступ к статусу.',['flow','forms','crm','docs','notify','portal']]
}
function scenarioWizard(){
  const panel=el('div','','scenario-panel')
  panel.append(el('small','01 / 02   ·   Выберите сценарий'))
  for(const [preset,[title,description,ids]] of Object.entries(scenarios)){
    const card=button('',()=>scenarioCheck(preset),'scenario-card')
    card.dataset.scenario=preset
    const row=el('span','','row')
    row.append(el('strong',title),el('span','','push'),...ids.map(icon))
    card.append(row,el('small',description))
    panel.append(card)
  }
  const last=sessionStorage.getItem('last-scenario')
  if(Object.hasOwn(scenarios,last))panel.append(button('Проверить снова · '+scenarios[last][0],()=>scenarioCheck(last)))
  modal('Мастер сценариев',panel)
}
document.getElementById('scenario').onclick=scenarioWizard

function scenarioFix(id,code){
  const local=agent.connected&&agent.version===data.version&&agent.projects[id]
  if(code==='offline'&&local==='absent')return button('Установить',()=>confirmJob('install',id))
  if(code==='sso')return button('Единый вход',instructions)
  if(code==='assign')return button('Мой доступ',async()=>{
    try{editUser((await api('users')).users.find(x=>x.id==='admin'))}catch(e){notice(e.message)}
  })
  if(code==='template'&&local==='local')return button('Шаблоны Docs',()=>configureApp('docs'))
  if(code==='link')return button('Подключить Docs',()=>bindingPanel('crm:docs'))
  if(code==='status'||code==='tenant')return button('Portal → CRM',()=>connectPair('portal:crm'))
  if(['denied','missing','scope','name'].includes(code)&&managedRoutes['flow:'+id])return button('Настроить',()=>bindingPanel('flow:'+id))
  if(['denied','missing','scope','name','route'].includes(code))return button(code==='route'?'Настроить маршрут':'Подключить',()=>connectPair('flow:'+id))
  if(code==='unavailable'&&local==='local')return button('Проверить версию',()=>confirmJob('check',id))
  if(code==='offline')return button('Установка',()=>openWizard())
  if(find(id)?.url)return link('Открыть',find(id).url)
  return link('Инструкция',repo(id))
}
async function scenarioCheck(preset){
  sessionStorage.setItem('last-scenario',preset)
  const [title,,ids]=scenarios[preset],panel=el('div','','scenario-panel')
  const head=el('div','','row'),status=el('small','Проверяем подключения…','push')
  head.append(button('← Сценарии',scenarioWizard),status)
  panel.append(head,el('h2',title))
  modal('Мастер сценариев',panel)
  const retry=button('Проверить снова',()=>scenarioCheck(preset))
  let report
  try{report=await api('automation/check/'+preset,'POST',{})}
  catch(e){status.textContent='Ошибка проверки';panel.append(el('p',e.message,'problem'),retry);return}
  if(!panel.isConnected||!$('detail').open)return
  const hints={
    ok:'Готово',offline:'Проверьте установку и адрес в Hub.',sso:'Подключите единый вход в Flow.',
    assign:'Назначьте себе доступ администратора Flow.',unknown:'Сначала подключите Flow.',
    missing:'Подключите приложение к Flow.',denied:'Ключ подключения отклонён.',
    scope:'Нужен ключ CRM с правом orders:create.',name:'Нужен ключ flow только с правом orders:create.',
    form:'Опубликуйте форму для Flow без прямой отправки в CRM. Нужны имя и телефон'+(preset==='service'?', а также текстовое поле для кода Portal.':'.'),
    link:'Разрешите выпуск документов из CRM.',
    blocked:'Сначала проверьте подключение CRM.',template:'Разрешите CRM хотя бы один шаблон Docs.',
    pin:'Закрепите версию шаблона в CRM.',route:'Настройте маршрут для flow.run.',
    status:'Подключите CRM с правом orders:status.',tenant:'Выберите ту же организацию CRM, что и у Flow.',
    unavailable:'Проверьте адрес, доступ и версию приложения.'
  }
  const list=el('div','','scenario-list')
  let count=0
  for(const id of ids){
    const app=report.apps.find(a=>a.id===id)
    const code=app&&online(app)?report.checks[id]||'unknown':'offline'
    const row=el('div','','scenario-item'),copy=el('div')
    copy.append(el('strong',name(id)),el('small','  '+(app?.version||'')))
    row.append(icon(id),copy)
    if(code==='ok'){
      count++
      row.append(el('b','✓ Готово','scenario-ok'))
    }else{
      copy.append(el('p',hints[code]||hints.unavailable))
      if(code==='pin'){
        const pick=el('select')
        pick.setAttribute('aria-label','Шаблон Docs')
        for(const t of report.templates)pick.add(new Option(t.title+' · '+t.pin,t.pin))
        copy.append(pick)
        if(agent.connected&&agent.version===data.version&&agent.projects.crm==='local'){
          row.append(button('В настройки CRM',()=>configureApp('crm',pick.value)))
        }else copy.append(el('p','Чтобы выбрать шаблон в Hub, подключите локальный агент и обновите CRM.'))
      }else if(!['blocked','unknown'].includes(code))row.append(scenarioFix(id,code))
    }
    list.append(row)
  }
  status.textContent='02 / 02   ·   Готово '+count+' из '+ids.length
  panel.append(list)
  const form=el('select'),actions=el('div','','row')
  if(report.forms.length){
    const label=el('label','Форма заявки')
    for(const f of report.forms)form.add(new Option(f.title+' · '+f.id.slice(0,6),f.id))
    label.append(form);panel.append(label)
  }
  actions.append(retry)
  const ready=count===ids.length&&(preset==='order'||form.value)
  if(ready)actions.append(button('Открыть черновик',()=>openAutomation({preset,form:form.value}),'primary push'))
  panel.append(el('small',ready?'Проверьте поля и шаги в редакторе Flow. До сохранения сценарий не запустится.':'После настройки вернитесь в мастер и повторите проверку. Проверка не отправляет данные клиентов.'),actions)
}
