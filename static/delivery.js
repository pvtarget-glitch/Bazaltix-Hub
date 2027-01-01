'use strict'
let routeStats={},routeRead=0,routeRequest=0
const routeLabels={configured:'Правила включены',delivered:'Есть отправки за сутки',waiting:'В очереди',errors:'Ошибки доставки',paused:'Выключено',empty:'Нет правил',unlinked:'Нет привязки'}
function routeInfo(pair){
  return pair.endsWith(':notify')?routeStats[pair.split(':')[0]]:null
}
function routeText(info){
  if(!info)return ''
  if(info.state==='unlinked')return routeLabels.unlinked
  return routeLabels[info.state]+' · '+info.enabled+'/'+info.total+' правил · '+info.sent+' за сутки · в очереди '+info.pending+' · ошибок '+info.failed
}
async function refreshRoutes(force=false){
  if(!agent.connected||agent.version!==data.version||agent.projects.notify!=='local'){
    routeStats={};routeRead=0;routeRequest++;return
  }
  if(!force&&Date.now()-routeRead<55000)return
  routeRead=Date.now()
  const generation=++routeRequest
  let next={}
  try{next=(await api('notify/overview')).routes||{}}catch{}
  if(generation!==routeRequest)return
  const changed=JSON.stringify(routeStats)!==JSON.stringify(next)
  routeStats=next
  if(changed&&['map','links'].includes(page)&&profile?.owner)render()
}
function routeManageButton(actions,pair){
  if(pair.endsWith(':notify')&&agent.connected&&agent.version===data.version)
    actions.append(button('Правила и доставки',()=>manageRoute(pair)))
}
async function manageRoute(pair){
  const pid=pair.split(':')[0],url='notify/routes/'+pid
  const panel=el('div','','delivery'),status=el('p'),tabs=el('div','','row'),box=el('div')
  const active=()=>panel.isConnected&&$('detail').open
  let view,section='rules',cursor=0,pages=[],pending=false
  modal(routeName(pair),panel)
  panel.append(tabs,status,box)
  status.setAttribute('role','status')
  const targetName=id=>view.targets.find(t=>t.id===id)?.name||'—'
  const sourceName=id=>view.sources.find(t=>t.id===id)?.name||'—'
  function renderView(){
    tabs.replaceChildren()
    for(const [id,title] of [['rules','Правила'],['jobs','Доставки'],['failed','Ошибки']]){
      tabs.append(button(title,()=>{if(!pending){section=id;cursor=0;pages=[];reload()}},section===id?'primary':''))
    }
    tabs.append(button('↻',()=>reload(),'push'))
    tabs.lastChild.setAttribute('aria-label','Обновить список')
    box.replaceChildren()
    if(!view.sources.length){
      box.append(el('p','Привязка не найдена. Проверьте источник и локальные настройки приложения.'))
    }
    if(section==='rules'){
      for(const src of view.sources){
        const header=el('div','','row')
        header.append(el('strong',src.name),el('small',src.enabled?'Источник включён':'Источник выключен'),
          button(src.enabled?'Отключить источник':'Включить источник',()=>change(
            {action:'source',id:src.id,enabled:!src.enabled},src.enabled?
            'Отключить приём всех новых событий от '+src.name+'? Задания в очереди останутся. Отправитель получит HTTP 403.'+(pid==='crm'?' Вебхук придётся возобновить в CRM.':''):
            'Включить приём событий от '+src.name+'?'),'push'))
        box.append(header)
        const rules=view.rules.filter(r=>r.source===src.id)
        if(!rules.length)box.append(el('p','У этого источника пока нет правил.'))
        for(const r of rules){
          const card=el('article'),row=el('div','','row')
          row.append(el('code',r.event),el('strong','→ '+targetName(r.target)))
          const bar=el('div','','row')
          bar.append(el('small',r.enabled?'Включено':'Выключено',r.enabled?'ok':''),
            button('Изменить',()=>editor(card,r),'push'),
            button(r.enabled?'Выключить':'Включить',()=>change({...r,action:'rule',enabled:!r.enabled},
             (r.enabled?'Выключить':'Включить')+' правило '+r.event+' → '+targetName(r.target)+'? Другие правила, включая *, продолжат работать.')))
          card.append(row,bar);box.append(card)
        }
      }
      box.append(button('Добавить маршрут',()=>notifyWizard(pair),'primary'))
    }else{
      if(!view.jobs.length)box.append(el('p',section==='failed'?'Нет неудачных доставок.':'Доставок пока нет.'))
      for(const j of view.jobs){
        const card=el('article'),row=el('div','','row')
        row.append(el('strong',targetName(j.target)),el('span',({pending:'В очереди',sent:'Отправлено',failed:'Ошибка'})[j.state],
          'push pill '+({pending:'partial',sent:'ok',failed:'warning'})[j.state]))
        card.append(row,el('div',sourceName(j.source)+' · '+j.event+(j.copies>1?' × '+j.copies:'')),
          el('small','#'+j.id+' · '+stamp(j.created)+' · попыток '+j.tries))
        if(j.sent_at)card.append(el("small","Отправлено "+stamp(j.sent_at)))
        if(j.error)card.append(el('p',j.error,'problem'))
        if(j.state==='pending'&&j.due>Date.now()/1000)card.append(el('small','Не раньше '+stamp(j.due)))
        if(j.state==='failed')card.append(button('Повторить',()=>change({id:j.id,action:'retry',enabled:true},
           'Повторно поставить доставку №'+j.id+' для «'+targetName(j.target)+'» в очередь? Если провайдер не подтвердил отправку, возможен дубль.')))
        box.append(card)
      }
      if(pages.length)box.append(button('← Новее',()=>{if(!pending){cursor=pages.pop();reload()}}))
      if(view.more)box.append(button('Ранее →',()=>{if(!pending){pages.push(cursor);cursor=view.jobs.at(-1).id;reload()}}))
    }
    $('detail').scrollTop=0
  }
  function editor(card,r){
    if(pending)return
    const event=el(pid==='flow'?'input':'select'),target=el('select')
    if(pid!=='flow'){
      for(const [value,title] of [...notifyEvents[pid],['*','Все события']])event.add(new Option(title+' · '+value,value))
      if(![...event.options].some(o=>o.value===r.event))event.add(new Option(r.event,r.event))
    }
    event.value=r.event
    for(const t of view.targets)target.add(new Option(t.name+' · '+t.channel,t.id))
    target.value=String(r.target)
    const a=el('label','Событие'),b=el('label','Получатель')
    a.append(event);b.append(target)
    card.replaceChildren(a,b,el('small','Шаблон и расписание сохранятся. Изменения затронут только новые события.'),
      button('Сохранить',()=>change({action:'rule',id:r.id,event:event.value.trim(),target:Number(target.value),enabled:!!r.enabled},
        'Сохранить маршрут '+event.value+' → '+targetName(Number(target.value))+'?'),'primary'),
      button('Отмена',renderView))
  }
  async function change(values,question){
    if(pending||!confirm(question))return
    const {action,id,target,event,enabled}=values
    pending=true;status.textContent='Применяем…'
    try{
      await api(url,'POST',{action,id,target,event,enabled,revision:view.revision,confirm:true})
      pending=false
      refreshRoutes(true)
      await reload(action==='retry'?'Доставка возвращена в очередь.':'Сохранено')
    }catch(e){status.textContent=e.message;pending=false;$('detail').scrollTop=0}
  }
  async function reload(message=''){
    if(pending||!active())return
    pending=true;status.textContent='Загружаем…'
    try{
      view=await api(url+'?before='+cursor+'&failed='+(section==='failed'))
      if(active()){status.textContent=message;renderView()}
    }catch(e){status.textContent=e.message;box.replaceChildren(button('Обновить',()=>reload()))}
    finally{pending=false}
  }
  await reload()
}
