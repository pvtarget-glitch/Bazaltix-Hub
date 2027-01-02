'use strict'
const configLabels={
  MONITOR_AGENT:'Логин исполнителя инцидентов Monitor',
  FLOW_DOCS_TEMPLATE:'Шаблон Docs для Flow · ID:версия',
  ALLOW_REGISTRATION:'Регистрация организаций',TZ:'Часовой пояс',
  WIDGET_ORIGIN:'Адрес сайта для виджета',RESPONSE_HOURS:'Срок первого ответа, ч',
  CRM_DOCS_TEMPLATES:'Шаблоны, доступные CRM'
}
const registration={first:'Только первая организация',false:'Закрыта',true:'Открыта для всех'}
const configTitle=k=>configLabels[k]||'Локальный порт'
const configValue=(k,v)=>k==='ALLOW_REGISTRATION'?registration[v]:v||'Не задано'
const configMessages={
  linked:'Порт используется интеграцией Monitor или Flow. Сохраните прежний порт или сначала отключите связь.',
  verified:'Настройки применены и проверены.',
  occupied:'Порт занят или недоступен. Выберите другой порт.',
  changed:'Файл или состояние контейнера изменились. Откройте настройки заново.',
  override:'Параметр переопределён в окружении агента. Проверьте запуск службы.',
  restored:'Изменения не прошли проверку. Прежние настройки восстановлены.',
  manual:'Откат не подтверждён. Проверьте контейнеры и копию в .agent/settings по номеру операции.',
  preflight:'Проверьте доступ к Docker, состояние контейнеров, файлы Compose и .env.'
}
function settingsResult(row,job){
  const summary=job.subject.split(',').map(configTitle).join(', ')
  const state=job.state==='running'?'Применяем настройки…':configMessages[job.result?.settings]||'Операция прервана. Проверьте конфигурацию.'
  row.append(el('p','#'+job.id+' · '+summary+' · '+state))
}
function settingsList(){
  const cards=$('cards')
  $('info').textContent='Локальные приложения на этом компьютере. Пароли, ключи и токены скрыты.'
  if(!agent.connected||agent.version!==data.version){
    cards.append(el('p','Запустите локальный агент версии '+data.version+' в каталоге обновлённого Hub.'),command('./setup.sh --service'))
    return
  }
  const hub=el('section','','bz-card row listrow')
  hub.append(icon('hub'),el('strong','Hub · '+data.version),button('Обновление Hub',checkHub,'push'))
  cards.append(hub,button('Ключи интеграций',()=>bindingPanel()))
  for(const [id,state] of Object.entries(agent.projects)){
    const row=el('section','','bz-card row listrow'),text=el('div','','config-summary')
    const extra={crm:'Регистрация, шаблон Docs и часовой пояс',desk:'Срок ответа и виджет',docs:'Шаблоны CRM и часовой пояс'}
    text.append(el('strong',name(id)),el('small',(extra[id]?extra[id]+' · ':'')+'Локальный порт'))
    row.append(icon(id),text)
    if(state==='local'){
      const edit=button('Настроить',()=>configureApp(id),'push')
      edit.disabled=agent.jobs[0]?.state==='running'
      row.append(edit)
    }else row.append(el('small',state==='absent'?'Нет локальной установки':'Проверьте папку','push'))
    cards.append(row)
  }
  cards.append(el('p','CMS настраивается отдельно в панели сайта. Для единого входа откройте «Пользователи».'))
}
async function configureApp(id,pin=''){
  const heading='Настройки · '+name(id),status=el('p','Загружаем настройки…')
  modal(heading,status)
  if(location.origin!==profile.origin){status.textContent='Откройте Hub по адресу '+profile.origin;return}
  let model
  try{model=await api('agent/settings/'+id)}
  catch(e){status.textContent=e.message;status.className='problem';return}
  if(!status.isConnected)return
  const form=el('form','','config-form'),fields={},error=el('p','','problem')
  for(const [key,value] of Object.entries(model.values)){
    const label=el('label',configTitle(key))
    const input=el(key==='ALLOW_REGISTRATION'?'select':'input')
    fields[key]=input;input.name=key;input.required=!['WIDGET_ORIGIN','FLOW_DOCS_TEMPLATE'].includes(key)
    if(key==='ALLOW_REGISTRATION'){
      for(const [v,title] of Object.entries(registration))input.append(new Option(title,v))
    }else if(key.endsWith('_PORT')||key==='RESPONSE_HOURS'){
      input.type='number';input.min=key==='RESPONSE_HOURS'?1:1024;input.max=key==='RESPONSE_HOURS'?720:65535
    }else{
      input.maxLength=200
      if(key==='WIDGET_ORIGIN'){input.placeholder='https://example.org';input.type='url';input.pattern='https?://[a-zA-Z0-9.\\-]+(:[0-9]{1,5})?'}
      if(key==='FLOW_DOCS_TEMPLATE'){input.placeholder='1:1';input.pattern='[1-9][0-9]{0,8}:[1-9][0-9]{0,8}'}
      if(key==='CRM_DOCS_TEMPLATES')input.pattern='[1-9][0-9]*(,[1-9][0-9]*)*'
    }
    input.value=key==='FLOW_DOCS_TEMPLATE'&&pin?pin:value
    label.append(input)
    const hint={FLOW_DOCS_TEMPLATE:'Оставьте пустым для отключения. Выбрать разрешённый шаблон можно в мастере сценариев.',MONITOR_AGENT:'Desk 0.6.0 и новее. Если сотрудник недоступен, обращение получит admin.',TZ:'Название зоны IANA, например Europe/Moscow или UTC.',WIDGET_ORIGIN:'Только адрес с протоколом, без пути и завершающего слеша. Очистите поле, чтобы запретить внешнее встраивание.',CRM_DOCS_TEMPLATES:'ID через запятую без пробелов. Проверьте содержимое шаблонов.'}
    if(hint[key])label.append(el('small',hint[key]))
    form.append(label)
  }
  form.append(el('p',model.sync?'При смене порта Hub обновит локальный адрес приложения.':'При смене порта текущий адрес в Hub сохранится. Проверьте его вручную.'),el('button','Проверить изменения','primary'),error)
  form.onsubmit=e=>{
    e.preventDefault()
    const changes={},preview=el('div','','config-preview')
    for(const [key,input] of Object.entries(fields)){
      const v=input.value.trim()
      if(v===model.values[key])continue
      changes[key]=v
      preview.append(el('strong',configTitle(key)),el('p',configValue(key,model.values[key])+' → '+configValue(key,v)))
    }
    if(!Object.keys(changes).length){error.textContent='Значения не изменились.';return}
    const moved=Object.keys(changes).some(k=>k.endsWith('_PORT'))
    if(moved)preview.append(el('p','Проверьте адреса в закладках, прокси и других приложениях.'))
    if(changes.ALLOW_REGISTRATION==='true')preview.append(el('p','Любой посетитель CRM сможет зарегистрировать организацию.','problem'))
    const message=el('p','','problem'),actions=el('div','','row')
    const back=button('Назад',()=>modal(heading,form))
    const apply=button('Применить',async()=>{
      back.disabled=apply.disabled=true
      try{
        const {job}=await api('agent/settings/'+id,'PUT',{revision:model.revision,changes})
        sessionStorage.setItem('pairingJob',String(job.id))
        agent.jobs.unshift(job);$('detail').close();page='operations';render()
      }catch(e){back.disabled=apply.disabled=false;message.textContent=e.message}
    },'primary push')
    actions.append(back,apply)
    modal('Применить настройки · '+name(id),preview,
      el('p','Агент сохранит копию .env и перезапустит приложение.'+(moved&&model.sync?' Hub также перезапустится. Войдите повторно.':'')),actions,message)
  }
  modal(heading,form)
}

async function checkHub(){
  const panel=el('div','','scenario-panel')
  modal('Обновление Hub',panel)
  panel.append(el('p','Проверяем основную ветку на GitHub…'))
  try{
    const info=await api('agent/hub-update','POST',{})
    if(!panel.isConnected)return
    panel.replaceChildren(el('strong','Hub '+info.current+' → '+info.candidate),
      el('small',info.head.slice(0,10)+' → '+info.tip.slice(0,10)))
    if(info.head===info.tip){panel.append(el('p','Установлена последняя версия.'));return}
    panel.append(link('Посмотреть изменения',repo('hub')+'/compare/'+info.head+'...'+info.tip))
    if(info.manual){panel.append(el('p','Изменился способ развёртывания. Проверьте инструкцию перед ручным обновлением.'),link('Инструкция',repo('hub')));return}
    const apply=button('Создать копию и обновить',async()=>{
      apply.disabled=true
      try{
        const {job}=await api('agent/hub-update','POST',{approval:info.approval})
        sessionStorage.setItem('pairingJob',String(job.id))
        agent.jobs.unshift(job);$('detail').close();page='operations';render()
      }catch(e){apply.disabled=false;panel.append(el('p',e.message,'problem'))}
    },'primary')
    panel.append(el('p','Агент проверит выбранный коммит, соберёт образ и сохранит базу и настройки Hub. Панель и агент перезапустятся. Потребуется повторный вход. Приложения продолжат работать.'),apply)
  }catch(e){panel.replaceChildren(el('p',e.message,'problem'))}
}
function hubResult(row,job){
  const messages={verified:'Обновление завершено. Обновите страницу.',changed:'Ветка изменилась. Проверьте обновления заново.',
    restored:'Запуск не подтверждён. Возвращён прежний образ.',manual:'Проверьте развёртывание Hub и состояние контейнера.'}
  row.append(el('p','Коммит '+job.subject+' · '+(job.state==='running'?'Идёт обновление. Дождитесь перезапуска Hub.':
    messages[job.result?.upgrade]||'Обновление прервано. Проверьте Git, Docker и свободное место.')))
  if(job.state==='done')row.append(button('Перезагрузить страницу',()=>location.reload()))
}
