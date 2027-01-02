'use strict'
const managedRoutes={
  'crm:docs':'Выпуск документов из заказов',
  'flow:forms':'Новые ответы на формы',
  'flow:crm':'Создание заказов',
  'flow:notify':'Уведомления команды',
  'flow:portal':'Привязка заказа к кабинету'
}
const changesLabel={enable:'Подключить',rotate:'Заменить ключ',disable:'Отключить'}
function bindingResult(row,job){
  const result=job.result?.settings
  const text=job.state==='running'?'Применяем настройки…':result==='dependent'?'Сначала проверьте зависимые сценарии.':configMessages[result]||'Проверьте состояние приложений.'
  row.append(el('p',changesLabel[job.subject]+' · '+text))
  if(job.state!=='running')row.append(button('Ключи интеграций',()=>bindingPanel(job.product+':'+job.target)),button('Мастер сценариев',scenarioWizard))
}
async function bindingPanel(route='crm:docs'){
  const box=el('div','','scenario-panel'),picker=el('select'),status=el('p','Проверяем контейнеры и версии…')
  const [a,b]=route.split(':')
  for(const [key,title] of Object.entries(managedRoutes)){
    picker.add(new Option(key.split(':').map(name).join(' → ')+' · '+title,key))
  }
  picker.value=route;picker.setAttribute('aria-label','Связь')
  picker.onchange=()=>bindingPanel(picker.value)
  box.append(picker,status)
  modal('Ключи интеграций',box)
  if(!agent.connected||agent.version!==data.version){
    status.textContent='Для управления нужен локальный агент Hub версии '+data.version+'.'
    box.append(link('Настройка агента',repo('hub')))
    return
  }
  if([a,b].some(id=>agent.projects[id]==='absent')){
    status.textContent='Сначала установите оба приложения на этом компьютере.'
    box.append(button('Мастер установки',openWizard))
    return
  }
  let view
  const url='agent/bindings/'+route
  try{view=await api(url)}catch(e){status.textContent=e.message;box.append(button('Повторить',()=>bindingPanel(route)));return}
  if(!box.isConnected)return
  const row=el('div','','row')
  row.append(icon(a),el('strong',name(a)+' '+view.versions[a]),el('span','→'),icon(b),el('strong',name(b)+' '+view.versions[b]))
  const badge=el('span',view.errors.length?'Проверить':view.enabled?'Ключ задан':'Нет ключа','push pill '+(view.errors.length?'warning':view.enabled?'ok':'partial'))
  row.append(badge);status.replaceWith(row)
  if(view.errors.length){
    for(const error of view.errors)box.append(el('p',error,'problem'))
    for(const id of [a,b])box.append(button('Проверить обновления · '+name(id),()=>confirmJob('check',id)))
    return
  }
  const docs=a==='crm',issued=b==='crm',org=el('select')
  if(docs){
    if(!view.enabled){
      const label=el('label','Организация CRM')
      if(view.organizations.length>1)org.add(new Option('Выберите компанию',''))
      for(const r of view.organizations)org.add(new Option(r.name+' · '+r.id.slice(0,8),r.id))
      label.append(org);box.append(label)
    }else box.append(el('p','Организация · '+(view.organizations.find(r=>r.id===view.org)?.name||'Недоступна')))
    box.append(el('small','При подключении или отключении выбор шаблона Flow сбросится. Отключение остановит выпуск из CRM. Архив Docs и сеть импорта сохранятся.'))
  }
  const impact=view.impact
  const blocked=impact&&(impact.active||impact.pending||impact.unknown)
  if(impact?.unknown)box.append(el('p','Для проверки зависимостей запустите локальный Flow 0.8.1 или новее. Отключение пока недоступно.','problem'))
  else if(impact){
    box.append(el('strong','Сценарии Flow · '+impact.total),el('small','Активных '+impact.active+' · Запусков в очереди '+impact.pending))
    for(const r of impact.rules)box.append(el('p','#'+r.id+' · '+r.name+' · '+(r.enabled?'Активен':'Пауза')))
    if(impact.total>impact.rules.length)box.append(el('small','Показаны первые '+impact.rules.length))
    if(blocked)box.append(el('p','Дождитесь завершения очереди и приостановите связанные сценарии.','problem'),button('Открыть Flow',()=>openAutomation()))
  }
  if(issued){
    box.append(el('p','Владелец CRM выдаёт ключ flow с единственным правом orders:create. Отключение удалит его из Flow. Отзыв ключа доступен в CRM.'))
    if(find('crm').url)box.append(link('Открыть CRM',find('crm').url))
    if(!view.enabled){box.append(button('Указать ключ CRM',()=>confirmJob('connect','flow','crm'),'primary'));return}
  }else box.append(el('small','Агент создаёт общий ключ на компьютере. Значение скрыто. При замене прежний ключ перестанет работать у всех его пользователей.'))
  if(docs&&view.enabled&&agent.projects.flow==='local')box.append(button('Выбрать шаблон для Flow',()=>scenarioCheck('service')))
  if(route==='flow:notify'&&view.enabled)box.append(button('Настроить маршрут',()=>notifyWizard(route)))
  const actions=el('div','','row'),error=el('p','','problem')
  error.setAttribute('role','alert')
  for(const change of view.enabled?(issued?['disable']:['rotate','disable']):['enable']){
    const btn=button(changesLabel[change],()=>{
      if(docs&&!view.enabled&&!org.value){error.textContent='Выберите организацию.';return}
      const confirm=button('Подтвердить',async()=>{
        confirm.disabled=true;cancel.disabled=true
        try{
          const {job}=await api(url,'PUT',{revision:view.revision,change,org:org.value})
          agent.jobs.unshift(job);$('detail').close();page='operations';render();await load()
        }catch(e){error.textContent=e.message;cancel.disabled=false}
      },'primary push')
      const cancel=button('Назад',()=>bindingPanel(route)),buttons=el('div','','row')
      buttons.append(cancel,confirm);error.textContent=''
      modal(changesLabel[change]+' · '+name(a)+' → '+name(b),
        el('p','Агент сохранит копию настроек и перезапустит '+(issued?'Flow':name(a)+' и '+name(b))+'. Во время перезапуска возможен перерыв в работе.'),
        el('p',change==='disable'?'Связь перестанет работать. Данные приложений останутся на месте.':docs?'Компания · '+(org.selectedOptions[0]?.textContent||view.organizations.find(r=>r.id===view.org)?.name):managedRoutes[route]),buttons,error)
    },change==='disable'?'':'primary')
    btn.disabled=change==='disable'&&!!blocked
    actions.append(btn)
  }
  actions.append(button('Проверить снова',()=>bindingPanel(route),'push'))
  box.append(actions,error)
}
