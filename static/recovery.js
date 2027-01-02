'use strict'
const recoverySet=new Map()
function selectRecovery(id,copy){
  recoverySet.set(id,copy)
  $('detail').close()
  page='recovery'
  render()
}
async function pickRecovery(id,offset=0){
  const box=el('div','Загрузка…','recovery')
  modal('Копии · '+name(id),box)
  try{
    const {items,pageSize,count}=await api('agent/backups/'+id+'?offset='+offset)
    box.replaceChildren()
    if(!items.length)box.append(el('p','Копии не найдены.'),button('К хранилищу',()=>{$('detail').close();openStorage(id)}))
    for(const copy of items){
      const choice=button(stamp(copy.created)+' · '+(copy.revision?sizeLabel(copy.size):'Неполная копия'),()=>selectRecovery(id,copy))
      choice.disabled=!copy.revision
      choice.append(el('code',copy.name))
      box.append(choice)
    }
    if(offset)box.append(button('Новее',()=>pickRecovery(id,offset-pageSize)))
    if(offset+pageSize<count)box.append(button('Старее',()=>pickRecovery(id,offset+pageSize)))
  }catch(e){box.textContent=e.message}
}
function showRecovery(){
  const cards=$('cards')
  $('info').textContent='Выберите по одной доверенной копии каждого нужного приложения. Даты могут различаться.'
  if(!agent.space||agent.version!==data.version){
    cards.append(el('p','Для восстановления подключите агент Hub версии '+data.version));return
  }
  const panel=el('section','','bz-card storage recovery')
  const last=agent.jobs[0]
  if(last?.action==='recovery'){
    panel.append(el('strong',jobTitle(last)+' · '+outcomes[last.state]))
    recoveryProgress(panel,last)
  }
  const total=[...recoverySet.values()].reduce((sum,c)=>sum+c.size,0)
  const low=agent.space.free-total<agent.space.reserve*1024**3
  const verify=button('Проверить набор',()=>submitRecovery(verify,0),'primary push')
  verify.disabled=low||!recoverySet.size||last?.state==='running'
  const top=el('div','','row')
  top.append(el('strong','1. Выбор копий · '+recoverySet.size),verify)
  panel.append(top,el('small','Размер набора · '+sizeLabel(total)+' · Свободно '+sizeLabel(agent.space.free)+' · Резерв '+agent.space.reserve+' ГиБ'))
  if(low)panel.append(el('p','Недостаточно места с учётом резерва. Уменьшите набор.','problem'))
  panel.append(el('p','Проверка сверит файлы и целостность SQLite. Дамп CRM будет проверен во временной базе PostgreSQL. Для неё понадобится дополнительное место в Docker.'))
  for(const id of Object.keys(agent.projects)){
    const row=el('div','','row'),copy=recoverySet.get(id)
    row.append(icon(id),el('strong',name(id)),button(copy?'Заменить':'Выбрать',()=>pickRecovery(id),'push'))
    if(copy){
      row.append(button('Убрать',()=>{recoverySet.delete(id);render()}),el('code',copy.name+' · '+sizeLabel(copy.size)))
    }
    panel.append(row)
  }
  cards.append(panel)
}
async function submitRecovery(btn,confirmation){
  btn.disabled=true
  const items=confirmation?{}:Object.fromEntries([...recoverySet].map(([id,c])=>[id,[c.name,c.revision]]))
  try{
    const {job}=await api('agent/recovery','POST',{items,confirmation})
    if(confirmation)recoverySet.clear()
    agent.jobs.unshift(job)
    $('detail').close();page='operations';render();await load()
  }catch(e){btn.disabled=false;btn.after(el('p',e.message,'problem'))}
}
function confirmRecovery(job){
  const box=el('div','','recovery')
  for(const s of job.result.steps){
    box.append(el('strong',name(s.product)+' · '+sizeLabel(s.size)),el('code',s.name),
      el('small',s.product==='crm'?'Отдельная база PostgreSQL в Docker. Нужна локальная CRM.':'Отдельный каталог в ~/bazaltix-backups с данными и секретами.'))
  }
  const label=el('label','','row'),accept=el('input')
  accept.type='checkbox'
  label.append(accept,el('span','Я доверяю этим копиям и подтверждаю восстановление отдельно от рабочих данных.'))
  const start=button('Восстановить набор',()=>submitRecovery(start,job.id),'primary')
  start.disabled=true
  accept.onchange=()=>start.disabled=!accept.checked
  box.append(el('p','Рабочие приложения не переключатся на копии. При ошибке уже созданные копии сохранятся.'),label,start)
  modal('3. Подтверждение восстановления',box)
}
function recoveryProgress(row,job){
  const box=el('div','','plan-progress recovery'),verify=job.subject==='verify'
  const messages={busy:'Агент занят.',space:'Проверьте резерв диска.',changed:'Копия изменилась или недоступна. Выберите её заново.',verify:'Проверьте целостность копии и доступ к Docker для CRM.',restore:'Проверьте место и журнал агента. Уже созданные копии сохранены.'}
  for(const s of job.result?.steps||[]){
    const state=job.state==='interrupted'&&['waiting','running'].includes(s.state)?'interrupted':s.state
    box.append(el('strong',name(s.product)+' · '+({waiting:'В очереди',skipped:'Пропущено',...outcomes})[state]),el('code',s.name))
    if(s.problem)box.append(el('p',messages[s.problem],'problem'))
    if(s.directory)box.append(command('cd ~/bazaltix-backups/'+s.directory+'/payload'))
    if(s.project)box.append(el('p','Отдельная база запущена. Из каталога CRM можно остановить её с сохранением томов.'),command('docker compose -p '+s.project+' -f compose.yaml down'))
  }
  if(verify&&job.state==='done'&&job.id===agent.jobs[0]?.id){
    if(Date.now()/1000-job.finished<=1800)box.append(el('small','Проверено. Подтверждение доступно 30 минут до следующей операции.'),button('2. Перейти к восстановлению',()=>confirmRecovery(job),'primary'))
    else box.append(el('p','Время подтверждения истекло. Повторите проверку.'))
  }
  if(!verify&&job.state==='done')box.append(el('p','Данные восстановлены отдельно. Рабочие приложения не изменены.'))
  if(page!=='recovery'&&job.state!=='running')box.append(button('К выбору копий',()=>{page='recovery';render()}))
  row.append(box)
}
