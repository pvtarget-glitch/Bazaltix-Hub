'use strict'
let storageProduct='',storageOffset=0,storageRequest=0
function sizeLabel(bytes){
  if(bytes==null)return '—'
  const units=['Б','КиБ','МиБ','ГиБ','ТиБ']
  let unit=0
  while(bytes>=1024&&unit<units.length-1){bytes/=1024;unit++}
  return bytes.toLocaleString('ru',{maximumFractionDigits:1})+' '+units[unit]
}
function auditText(id,r){
  const block=el('div','','audit')
  if(r.reason==='git'&&!r.approval)return el('p','Проверка Git не завершилась. Проверьте сеть и состояние ветки main.','problem')
  const reasons={
    version:'Сменилась основная версия или предложена более старая версия.',
    metadata:'Не удалось подтвердить продукт, его версию или формат манифеста.',
    api:'В новой версии отсутствует ранее доступный API или событие.',
    migrations:'Проверьте состав, порядок и неизменность прошлых миграций PostgreSQL.',
    schema:'Изменились существующие таблицы SQLite или не удалось прочитать схему.'
  }
  block.append(el('small',stamp(r.checked)+' · Git '+r.head+' → '+r.tip))
  if(!r.approval){block.append(el('p','Запустите новую проверку совместимости.'));return block}
  if(r.previous)block.append(el('strong','v'+r.previous+' → v'+r.candidate))
  if(!r.compatible)block.append(el('p','Обновление остановлено. '+(reasons[r.reason]||'Проверьте изменения.'),'problem'))
  else{
    const label=id==='crm'?'Новых миграций PostgreSQL':'Новых таблиц SQLite'
    block.append(el('p',(r.head===r.tip?'Установлена последняя версия. ':'Статическая проверка пройдена. ')+label+' — '+r.additions+'.'))
  }
  return block
}
function jobError(job){
  if(job.action==='trial')return 'Пробный запуск не завершён. Проверьте копию, свободное место, Docker и чистоту локальной main.'
  if(job.action==='verify')return 'Копия не прошла проверку. Проверьте целостность файлов и доступ к Docker для CRM.'
  if(job.action==='restore')return 'Не удалось восстановить копию. Проверьте свободное место и выполните проверку повторно.'
  if(job.action==='clean')return 'Очистка прервана. Обновите список и проверьте состояние оставшихся копий.'
  if(agent.space?.low&&['backup','connect','update'].includes(job.action))return 'Мало места на разделе с копиями.'
  if(job.action==='update')return 'Проверьте состояние приложения и повторите проверку версии. Ветка main могла измениться после подтверждения.'
  return agent.background?'Проверьте папку проекта, доступ к Docker и Git. Для диагностики используйте CLI в терминале.':'Проверьте причину в терминале агента перед повтором.'
}
function openStorage(product=''){
  $('detail').close()
  storageProduct=product;storageOffset=0;page='backups';render()
}
function modal(title,...children){
  $('heading').textContent=title
  $('body').replaceChildren(...children)
  if(!$('detail').open)$('detail').showModal()
}
function numberField(form,label,value,min,max){
  const wrap=el('label',label),input=el('input')
  input.type='number';input.required=true;input.min=min;input.max=max;input.value=value
  wrap.append(input);form.append(wrap)
  return input
}
function setting(title,action,form,values){
  const save=el('button','Сохранить','primary'),error=el('p','','problem')
  form.append(save,error)
  form.onsubmit=async e=>{
    e.preventDefault();save.disabled=true
    try{
      await api('agent/'+action,'PUT',values())
      $('detail').close();notice('Настройки сохранены')
      await load()
      if(page==='backups')showStorage()
    }catch(err){error.textContent=err.message;save.disabled=false}
  }
  modal(title,form)
}
function editReserve(space){
  const form=el('form')
  form.append(el('p','Настройка общая для всех приложений. Если на разделе с копиями свободно меньше резерва, агент сообщит об этом и приостановит создание копий. Размер новой копии заранее неизвестен.'))
  const reserve=numberField(form,'Резерв в ГиБ · от 1 до 1024',space.reserve,1,1024)
  setting('Свободное место','reserve',form,()=>({reserve:reserve.valueAsNumber}))
}
function editRetention(snapshot){
  const {product,policy}=snapshot
  const form=el('form'),fields=el('div','','plan-fields')
  const keep=numberField(fields,'Минимум копий',policy.keep,2,365)
  const days=numberField(fields,'Минимум дней',policy.days,1,3650)
  const auto=el('input'),label=el('label','','consent')
  auto.type='checkbox';auto.checked=policy.enabled
  label.append(auto,el('span','Автоматически удалять подходящие копии после успешного резервного копирования'))
  form.append(el('p','Hub удалит копию, только если она старше указанного срока и у вас останется достаточно более свежих проверенных копий.'),fields,
    el('p','Защищённые и изменённые копии, а также копии, созданные до версии 0.4.0 или вне Hub, хранятся отдельно от этого лимита.'),
    label,el('p','Сохранение меняет правила. Список для ручной очистки появится в хранилище. Удалённые данные нельзя вернуть.'))
  setting(name(product)+' · Правила хранения','retention',form,()=>({product,enabled:auto.checked,keep:keep.valueAsNumber,days:days.valueAsNumber}))
}
async function showStorage(){
  const cards=$('cards'),request=++storageRequest
  const productsHere=Object.keys(agent.projects)
  if(!storageProduct)storageProduct=productsHere.find(id=>data.reports[id]?.backup)||productsHere.find(id=>agent.projects[id]==='local')||'crm'
  const product=storageProduct
  $('info').textContent='Локальные копии в ~/bazaltix-backups. Здесь восстановление создаёт отдельную копию. Для замены данных откройте «Восстановление».'
  cards.replaceChildren(el('p','Проверяем содержимое хранилища…'))
  let snapshot
  try{snapshot=await api('agent/backups/'+product+'?offset='+storageOffset)}
  catch(e){
    if(request===storageRequest&&page==='backups')cards.replaceChildren(el('p',e.message,'problem'),button('Повторить',showStorage))
    return
  }
  if(request!==storageRequest||page!=='backups'||!agent.space)return
  const {count,bytes,space,preview,policy,items,pageSize}=snapshot
  if(!items.length&&storageOffset){storageOffset=0;return showStorage()}
  const usage=el('section','','bz-card storage'),top=el('div','','row')
  const meter=el('progress')
  meter.max=space.total;meter.value=space.total-space.free
  meter.setAttribute('aria-label','Занято на разделе с копиями')
  top.append(el('strong','Свободно '+sizeLabel(space.free)+' из '+sizeLabel(space.total)),button('Резерв · '+space.reserve+' ГиБ',()=>editReserve(space),'push'))
  usage.append(top,meter)
  if(space.low)usage.append(el('p','Свободного места меньше резерва. Новые копии приостановлены.','problem'))
  const tools=el('div','','row vault-tools'),selector=el('select')
  selector.setAttribute('aria-label','Приложение')
  for(const id of productsHere)selector.add(new Option(name(id),id))
  selector.value=product
  selector.onchange=()=>openStorage(selector.value)
  tools.append(icon(product),selector,el('small','Копий · '+count+'   /   '+sizeLabel(bytes)),button('Обновить список',showStorage,'push'))
  if(agent.projects[product]==='local')tools.append(button('Создать копию',()=>confirmJob('backup',product),'primary'))
  const summary=el('section','','row listrow bz-card'),policyLabel=el('div')
  policyLabel.append(el('strong','Автоочистка '+(policy.enabled?'включена':'выключена')),
    el('small','Минимум копий · '+policy.keep+'   /   Срок хранения от '+policy.days+' дн.'))
  summary.append(policyLabel,button('Правила хранения',()=>editRetention(snapshot),'push'))
  if(preview.count)summary.append(button('Очистить · '+preview.count+' / '+sizeLabel(preview.bytes),()=>cleanDialog(snapshot),'danger'))
  cards.replaceChildren(usage,tools,summary)
  if(!items.length)cards.append(el('p','Копий '+name(product)+' в этом каталоге пока нет.'))
  for(const copy of items){
    const row=el('article','','bz-card copy-row')
    const title=el('div','','row'),actions=el('div','','row')
    title.append(el('strong',new Date(copy.created*1000).toLocaleString('ru',{dateStyle:'medium',timeStyle:'short'})),el('small',sizeLabel(copy.size)))
    if(copy.size==null)title.append(el('span','Неполная копия','pill warning'))
    else{
      title.append(el('span',copy.verified?'Проверена · '+stamp(copy.verified):'Нужна проверка','pill '+(copy.verified?'ok':'partial')))
      if(copy.pinned)title.append(el('span','Защищена','pill'))
      else if(copy.eligible)title.append(el('span','К очистке','pill warning'))
      else if(!copy.managed)title.append(el('small','Вне автоочистки'))
      actions.append(button(copy.pinned?'Снять защиту':'Защитить',async e=>{
        e.target.disabled=true
        try{
          await api('agent/pin','PUT',{name:copy.name,product,enabled:!copy.pinned})
          if(page==='backups')await showStorage()
        }finally{e.target.disabled=false}
      }),button('Проверить',()=>archiveDialog(product,copy,false)),button('Восстановить',()=>archiveDialog(product,copy,true)))
      if(agent.version==='0.31.0')actions.append(button('Пробный запуск',()=>trialDialog(product,copy)),button('В набор',()=>selectRecovery(product,copy)))
    }
    const meta=el('div');meta.append(title,el('code',copy.name))
    row.append(meta,actions);cards.append(row)
  }
  if(count>pageSize){
    const pager=el('div','','row')
    if(storageOffset)pager.append(button('Назад',()=>{storageOffset-=pageSize;showStorage()}))
    pager.append(el('small',(storageOffset+1)+'–'+(storageOffset+items.length)+' из '+count))
    if(storageOffset+items.length<count)pager.append(button('Дальше',()=>{storageOffset+=pageSize;showStorage()}))
    cards.append(pager)
  }
}
function confirmArchive(product,action,subject,label,message){
  const form=el('form'),error=el('p','','problem'),check=el('input'),row=el('label','','consent')
  check.type='checkbox';check.required=true
  row.append(check,el('span',message))
  const submit=el('button',label,action==='clean'?'danger':'primary')
  submit.disabled=true
  check.onchange=()=>submit.disabled=!check.checked
  form.append(row,submit,error)
  form.onsubmit=async e=>{
    e.preventDefault();submit.disabled=check.disabled=true
    try{
      const answer=await api('agent/archive','POST',{product,action,subject,confirm:true})
      agent.jobs.unshift(answer.job)
      $('detail').close();page='operations';render();await load()
    }catch(err){error.textContent=err.message;submit.disabled=check.disabled=false}
  }
  return form
}
function cleanDialog(snapshot){
  const {product,preview,policy}=snapshot
  modal(name(product)+' · Удаление старых копий',
    el('p','Будет удалено копий · '+preview.count+' ('+sizeLabel(preview.bytes)+'). Включены все страницы списка.'),
    el('p','Останутся минимум '+policy.keep+' последних копий, все защищённые и все копии за последние '+policy.days+' дн. Если список изменится, Hub остановит очистку.'),
    confirmArchive(product,'clean',preview.token,'Удалить выбранные правилами копии','Понимаю, что удаление необратимо'))
}
function archiveDialog(product,copy,restore){
  const crm=product==='crm',info=el('p'),start=button('Проверить копию',verify,'primary')
  modal(name(product)+(restore?' · 1 из 2 · Проверка':' · Проверка копии'),el('code',copy.name),
    el('p',crm?'Агент проверит контрольную сумму и развернёт дамп во временной базе PostgreSQL. Нужны Docker и свободное место.':'Агент сверит состав файлов, контрольные суммы и целостность SQLite.'),
    el('p','Используйте только собственные доверенные копии.'),start,info)
  async function verify(){
    start.disabled=true;info.textContent='Проверяем… Окно можно закрыть, результат сохранится в операциях.'
    try{
      const {job}=await api('agent/archive','POST',{product,action:'verify',subject:copy.name,confirm:false})
      while(info.isConnected&&$('detail').open){
        const status=await api('agent')
        if(!info.isConnected||!$('detail').open)return
        const work=status.jobs.find(j=>j.id===job.id)
        if(!work||work.state==='error'||work.state==='interrupted')throw Error(jobError(job))
        if(work.state==='done')break
        await new Promise(resolve=>setTimeout(resolve,900))
      }
      if(!info.isConnected||!$('detail').open)return
      if(!restore){
        $('detail').close();notice('Копия прошла проверку');await load();return
      }
      modal(name(product)+' · 2 из 2 · Восстановление',el('code',copy.name),
        el('p','Проверка пройдена. Размер копии · '+sizeLabel(copy.size)+'.'),
        el('p',crm?'Будет создан отдельный проект Docker Compose с базой PostgreSQL. Рабочая CRM продолжит работать. В копии отключаются интеграции.':'Будет создан отдельный каталог recovery в ~/bazaltix-backups с данными и настройками. Приложение не запустится. В каталоге могут быть секреты.'),
        confirmArchive(product,'restore',copy.name,'Восстановить отдельно','Создать отдельную копию без замены рабочих данных'))
    }catch(e){info.className='problem';info.textContent=e.message;start.disabled=false}
  }
}
function trialSummary(product,result){
  const label=product==='crm'?'PostgreSQL · применено миграций':'API и SQLite · изменено таблиц'
  return el('p','Проверено на копии · v'+result.version+' · '+result.commit+' · '+label+' · '+result.changes)
}
function trialDialog(product,copy){
  modal(name(product)+' · Пробный запуск',el('code',copy.name),
    el('p',product==='crm'?'Временный PostgreSQL восстановит дамп. Hub выполнит миграции TypeORM и сверит количество организаций, сотрудников и заказов.':
      'Hub запустит API на отдельной копии базы, проверит ответ сервиса, связи таблиц и количество основных записей. Файлы вложений в контейнер не передаются.'),
    el('p','Сборка использует текущий локальный коммит main и может загружать зависимости. Временные контейнеры работают без внешней сети и опубликованных портов. После проверки агент удалит их.'),
    confirmArchive(product,'trial',copy.name,'Запустить проверку','Собрать образ и проверить копию в Docker'))
}
function archiveResult(row,job){
  if(job.action!=='clean')row.append(el('code',job.subject))
  if(job.state==='done'){
    const result=job.result||{}
    if(job.action==='trial')row.append(trialSummary(job.product,result))
    if(result.directory)row.append(command('cd ~/bazaltix-backups/'+result.directory+'/payload'))
    if(result.project){
      row.append(el('p','Отдельная база PostgreSQL запущена. Выполняйте команды из каталога Bazaltix-CRM.'))
      row.append(command('docker compose -p '+result.project+' -f compose.yaml ps'),el('p','Остановить проект с сохранением томов'),command('docker compose -p '+result.project+' -f compose.yaml down'))
    }
    if(job.action==='clean')row.append(el('small','Удалено копий · '+result.removed))
  }
  row.append(button('К хранилищу',()=>openStorage(job.product)))
}
