'use strict'
const fleetVerbs={start:'Запустить',stop:'Остановить',restart:'Перезапустить',check:'Проверить обновления',update:'Обновить выбранные'}
const fleetSelection=new Set()
function fleetTitle(job){
  const suffix=['check','update'].includes(job.subject)?'': ' · '+name(job.product)+(job.target?' / '+job.target:'')
  return fleetVerbs[job.subject]+suffix
}
function fleetProgress(row,job){
  const steps=job.result?.steps||[],box=el('div','','plan-progress')
  const problems={changed:'Состояние контейнеров изменилось. Повторите диагностику.',offline:'Запустите приложение и дождитесь готовности сервисов.',health:'Сервис не подтвердил готовность. Откройте его журнал в разделе обслуживания.'}
  for(const s of steps){
    const status=job.state==='interrupted'&&['waiting','running'].includes(s.state)?'interrupted':s.state
    const line=el('div','','row')
    line.append(icon(s.product),el('strong',name(s.product)),el('small',({waiting:'В очереди',skipped:'Пропущено',...outcomes})[status],'push'))
    box.append(line)
    if(s.state==='error')box.append(el('p',problems[s.code]||(['check','update'].includes(job.subject)?'Проверьте Git, свободное место и результат пробного запуска.':'Проверьте Docker и состояние проекта.'),'problem'))
    const report=data.reports[s.product]
    if(job.subject==='check'&&report?.checked>=job.started)box.append(auditText(s.product,report))
    if(job.subject==='update'&&report?.trial?.job===String(job.id)&&report.trial.state==='done')box.append(trialSummary(s.product,report.trial))
  }
  if(job.state!=='running')box.append(button('Обслуживание',()=>{page='fleet';render()}))
  row.append(box)
}
function fleetConfirm(mode,items,service=''){
  const ids=Object.keys(items),box=el('div','','scenario-panel'),error=el('p','','problem')
  const messages={
    check:'Агент проверит ветку main и совместимость каждого проекта. Работа приложений продолжится.',
    update:'Для каждого проекта агент повторно проверит коммит, создаст копию и выполнит пробный запуск. Во время обновления возможен перерыв. При ошибке очередь остановится. Уже применённые обновления сохранятся.',
    start:'Агент запустит существующие контейнеры в порядке зависимостей.',
    stop:'Пользователи и связанные приложения потеряют доступ. Дождитесь окончания работы с данными. Контейнеры и тома сохранятся.',
    restart:'Перезапуск временно прервёт работу. Сохраните изменения и дождитесь завершения активных операций.'
  }
  box.append(el('p',messages[mode]))
  for(const id of ids){
    const line=el('div','','row')
    line.append(icon(id),el('strong',name(id)+(service?' / '+service:'')))
    box.append(line)
    if(mode==='update')box.append(auditText(id,data.reports[id]))
  }
  const actions=el('div','','row'),cancel=button('Отмена',()=>$('detail').close())
  const apply=button('Подтвердить',async()=>{
    cancel.disabled=apply.disabled=true
    try{
      const answer=await api('agent/fleet','POST',{mode,items,service})
      agent.jobs.unshift(answer.job);$('detail').close();page='operations';render();await load()
    }catch(e){cancel.disabled=apply.disabled=false;error.textContent=e.message}
  },'primary push')
  actions.append(cancel,apply);box.append(actions,error)
  modal(fleetVerbs[mode],box)
}
function fleetHint(view,app,report){
  if(!view.services.length)return 'Контейнеры не найдены. Проверьте установку и каталог проекта.'
  if(!view.valid)return 'Неполный состав, дубликат или переходное состояние. Проверьте контейнеры Compose.'
  if(view.services.some(s=>s.state!=='running'))return 'Часть сервисов остановлена. Запустите приложение и проверьте доступность.'
  if(!view.ready)return 'Проверьте журнал сервиса и дождитесь готовности. При повторном сбое проверьте место на диске.'
  if(!online(app))return 'Контейнеры работают. Сверьте адрес и порт приложения в настройках Hub.'
  if(report?.trial?.state==='error')return 'Пробный запуск не прошёл. Проверьте резервную копию и миграции.'
  if(report?.compatible===false)return 'Откройте отчёт совместимости перед обновлением.'
  return ''
}
async function showFleet(){
  const cards=$('cards'),host=el('div','','fleet-host')
  cards.append(host)
  $('info').textContent='Локальные приложения Docker Compose. Hub и CMS обслуживаются отдельно.'
  if(!agent.connected||agent.version!==data.version){
    host.append(el('p','Запустите локальный агент Hub версии '+data.version+'.'),link('Инструкция',repo('hub')));return
  }
  const ids=Object.keys(agent.projects).filter(id=>agent.projects[id]==='local')
  if(!ids.length){host.append(el('p','Локальных приложений пока нет.'),button('Мастер установки',openWizard));return}
  host.append(el('p','Проверяем состояние контейнеров…'))
  let apps
  try{apps=(await api('agent/fleet')).apps}
  catch(e){host.replaceChildren(el('p',e.message+' Проверьте доступ агента к Docker.','problem'),button('Повторить',render));return}
  if(!host.isConnected)return
  const busyNow=agent.jobs[0]?.state==='running'
  const chosen=()=>ids.filter(id=>fleetSelection.has(id))
  const eligible=id=>{
    const r=data.reports[id]
    return apps[id]?.ready&&r?.compatible&&r.approval&&r.head!==r.tip
  }
  const bar=el('div','','row bz-card fleet-bar')
  const all=button('Выбрать все',()=>{
    const select=chosen().length!==ids.length
    for(const id of ids)if(select)fleetSelection.add(id);else fleetSelection.delete(id)
    host.querySelectorAll('input').forEach(input=>input.checked=select)
    sync()
  })
  const check=button('',()=>fleetConfirm('check',Object.fromEntries(chosen().map(id=>[id,'']))))
  const update=button('',()=>fleetConfirm('update',Object.fromEntries(chosen().filter(eligible).map(id=>[id,data.reports[id].approval]))),'primary')
  function sync(){
    const total=chosen().length,count=chosen().filter(eligible).length
    all.textContent=total===ids.length?'Снять выбор':'Выбрать все'
    check.textContent='Проверить версии · '+total
    update.textContent='Обновить · '+count
    check.disabled=busyNow||!total
    update.disabled=busyNow||!count||!!agent.space?.low
  }
  const warnings=ids.filter(id=>fleetHint(apps[id],find(id),data.reports[id]))
  bar.append(el('strong','Требуют внимания · '+warnings.length+' из '+ids.length),button('Диагностика',()=>load(true),'push'),all,check,update)
  host.replaceChildren(bar)
  if(agent.space?.low)host.append(el('p','Свободного места меньше резерва. Проверьте раздел «Копии». Обновления заблокированы.','problem'))
  host.append(el('small','Отметьте проекты для проверки. Обновить можно только работающие приложения с подтверждёнными изменениями.'))
  for(const id of ids){
    const app=find(id),view=apps[id],report=data.reports[id]
    const section=el('section','','bz-card fleet-card'),line=el('div','','row')
    const label=el('label','','row'),input=el('input')
    input.type='checkbox';input.checked=fleetSelection.has(id)
    input.onchange=()=>{if(input.checked)fleetSelection.add(id);else fleetSelection.delete(id);sync()}
    label.append(input,icon(id),el('strong',name(id)))
    const hint=fleetHint(view,app,report)
    line.append(label,el('small',app.version||''),el('span',hint?'Проверить':'Готово','pill '+(hint?'partial':'ok')))
    const control=(mode,service='')=>{
      const btn=button(fleetVerbs[mode],()=>fleetConfirm(mode,{[id]:view.revision},service))
      btn.disabled=busyNow||!view.valid
      return btn
    }
    const actions=el('div','','row push')
    if(view.services.some(s=>s.state!=='running'))actions.append(control('start'))
    if(view.services.length&&view.services.every(s=>s.state==='running'))actions.append(control('restart'))
    if(view.services.some(s=>s.state==='running'))actions.append(control('stop'))
    actions.append(button('Подробнее',()=>details(app)))
    line.append(actions);section.append(line)
    if(hint)section.append(el('p',hint,'problem'))
    if(eligible(id))section.append(el('small','Доступно обновление · '+(report.candidate||report.tip)))
    const fold=el('details'),title=el('summary','Сервисы и проверка версий · '+view.services.length)
    fold.append(title)
    for(const s of view.services){
      const row=el('div','','row')
      const status=s.state!=='running'?s.state:s.health==='none'?'running':s.health
      row.append(el('strong',s.name),el('small',({running:'Работает',healthy:'Готов',starting:'Запускается',exited:'Остановлен',created:'Создан',unhealthy:'Ошибка',duplicate:'Дубликат'})[status]||status),
        button('Журнал',()=>logView({id,service:s.name}),'push'))
      if(view.services.length>1&&s.state==='running')row.append(control('restart',s.name))
      fold.append(row)
    }
    if(report?.checked)fold.append(auditText(id,report))
    if(!online(app)&&view.ready)fold.append(button('Настроить порт',()=>configureApp(id)))
    section.append(fold);host.append(section)
  }
  sync()
}
