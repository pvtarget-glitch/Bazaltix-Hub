'use strict'
let profile, directoryRequest=0
const identities={crm:'Электронная почта сотрудника',desk:'Логин сотрудника',portal:'Логин клиента строчными буквами или admin',cms:'Логин сотрудника или owner'}
const fullAccess=(id,account)=>!identities[id]||account==='admin'&&['desk','portal'].includes(id)||id==='cms'&&account==='owner'
async function launchApp(id){
  // Open synchronously so popup blockers do not interrupt the authenticated POST.
  const tab=window.open('about:blank','_blank')
  if(!tab){notice('Разрешите открывать вкладки для Hub');return}
  tab.opener=null
  try{
    const reply=await api('sso/'+id,'POST')
    const form=tab.document.createElement('form'),input=tab.document.createElement('input')
    form.method='post';form.action=reply.url
    input.type='hidden';input.name='ticket';input.value=reply.ticket
    form.append(input);tab.document.body.append(form)
    form.submit();form.remove()
  }catch(e){tab.close();$('detail').close();notice(e.message)}
}
function launcher(container){
  container.replaceChildren()
  if(!profile.owner)container.append(el('h1','Мои приложения'))
  const apps=profile.apps.filter(x=>x.account)
  const list=el('div','','app-grid')
  if(!apps.length)container.append(el('p',profile.owner?'В разделе «Пользователи» выберите свои приложения и укажите локальные учётные записи.':'Приложения пока не назначены. Обратитесь к владельцу Hub.'))
  else container.append(el('p','Приложение откроется в отдельной вкладке на 15 минут. Для переключения вернитесь сюда.'))
  if(location.origin!==profile.origin)container.append(el('p','Откройте Hub по адресу '+profile.origin,'problem'))
  for(const item of apps){
    const row=el('div','','row bz-card'),label=el('div')
    label.append(el('strong',name(item.id)),el('small',item.account+(fullAccess(item.id,item.account)?' · Полный доступ':'')))
    row.append(icon(item.id),label)
    if(item.ready)row.append(button('Войти',()=>launchApp(item.id),'primary push'))
    else row.append(el('small','Не подключено','push'))
    list.append(row)
  }
  container.append(list)
  if(profile.owner)container.append(button('Настроить доступ',()=>{$('detail').close();page='users';render()}))
}
async function showUsers(){
  const request=++directoryRequest,cards=$('cards')
  $('info').textContent='Назначайте существующие учётные записи приложений. Только владелец видит настройки Hub, операции и резервные копии.'
  const current=await api('users')
  if(request!==directoryRequest||page!=='users')return
  const head=el('div','','row')
  head.append(button('Подключение приложений',instructions),button('Добавить пользователя',()=>editUser(),'primary push'))
  cards.replaceChildren(head)
  for(const user of current.users){
    const owner=user.id==='admin',row=el('section','','bz-card row listrow')
    row.append(el('strong',user.username),el('span',owner?'Владелец':user.enabled?'Сотрудник':'Отключён','pill '+(user.enabled?'ok':'disabled')))
    const assigned=Object.keys(user.grants)
    for(const id of assigned){
      const img=icon(id);img.title=name(id)+' · '+user.grants[id];img.alt=name(id);row.append(img)
    }
    if(!assigned.length)row.append(el('small','Нет приложений'))
    row.append(button(owner?'Мой доступ':'Изменить',()=>editUser(user),'push'))
    if(!owner)row.append(button('Удалить',()=>deleteUser(user),'danger'))
    cards.append(row)
  }
  if(current.history.length){
    cards.append(el('h3','Последние изменения и выдача билетов'))
    const events={edit:'Изменены права или профиль',create:'Создан пользователь',disable:'Отключён пользователь',delete:'Удалён пользователь',ticket:'Выдан билет'}
    for(const item of current.history){
      const row=el('div','','row event-line')
      row.append(el('small',stamp(item.at)),el('strong',item.actor),el('small',events[item.event]),el('span',item.event==='ticket'?name(item.target):item.target))
      cards.append(row)
    }
  }
}
function instructions(){
  const ready=profile.apps.filter(a=>a.ready).map(a=>name(a.id))
  modal('Подключение приложений',el('p',ready.length?'Настроены в Hub · '+ready.join(', '):'Единый вход пока не настроен.'),
    el('p','Обновите приложения. В терминале из каталога Hub выполните команду для нужных проектов. Пример для Desk и Docs'),
    command('python3 pair.py enable desk docs --apply'),
    el('p','Команда создаст отдельный ключ для каждого приложения и пересоберёт выбранные контейнеры и Hub. Войдите повторно, затем назначьте доступ. Для CMS нужна настройка на сервере.'),
    link('Инструкция по подключению','https://github.com/pvtarget-glitch/Bazaltix-Hub/blob/main/SSO.md'))
}
function editUser(user){
  const owner=user?.id==='admin',form=el('form'),grants={}
  function field(text,type,value){
    const label=el('label',text),input=el('input')
    input.type=type;input.value=value
    label.append(input);form.append(label);return input
  }
  const login=field('Логин Hub','text',user?.username||'')
  login.disabled=owner;login.required=true;login.autocomplete='off'
  login.pattern='[a-z0-9][a-z0-9._\\-]{0,39}'
  let password,enabled
  if(!owner){
    password=field(user?'Новый пароль · оставьте пустым, чтобы сохранить':'Пароль · от 12 символов','password','')
    password.required=!user;password.minLength=12;password.maxLength=256;password.autocomplete='new-password'
    enabled=el('input');enabled.type='checkbox';enabled.checked=user?.enabled??true
    const label=el('label','','consent');label.append(enabled,el('span','Разрешить вход в Hub'));form.append(label)
  }
  form.append(el('h3','Доступ к приложениям'),el('p','Выбирайте только доверенные учётные записи. В Forms, Docs и Analytics единственная роль даёт полный доступ.'))
  for(const {id,ready} of profile.apps){
    const current=user?.grants[id]||'',box=el('div','','grant'),label=el('label','','row')
    const check=el('input'),input=el('input')
    check.type='checkbox';check.checked=!!current;check.name=id
    label.append(check,icon(id),el('strong',name(id)))
    if(!ready)label.append(el('small','Не подключено','push'))
    box.append(label)
    const hint=el('small','','problem')
    input.value=identities[id]?current:'admin';input.placeholder=identities[id]||''
    input.setAttribute('aria-label',name(id)+' · '+input.placeholder)
    if(identities[id])box.append(input)
    function update(){
      input.hidden=!check.checked;input.required=check.checked&&!!identities[id]
      hint.textContent=check.checked&&fullAccess(id,input.value.trim())?'Полный доступ администратора':''
    }
    check.onchange=input.oninput=update;update()
    grants[id]={check,input};box.append(hint);form.append(box)
  }
  const error=el('p','','problem'),save=el('button','Сохранить','primary')
  form.append(el('p','Сохранение завершит сеансы сотрудника в Hub. Выданные сеансы приложений действуют до 15 минут.'),save,error)
  form.onsubmit=async e=>{
    e.preventDefault();save.disabled=true
    const body={username:login.value.trim(),password:password?.value||'',enabled:enabled?.checked??true,grants:{}}
    for(const [id,{check,input}] of Object.entries(grants))if(check.checked)body.grants[id]=input.value.trim()
    try{
      await api(user?'users/'+user.id+'?revision='+user.revision:'users',user?'PUT':'POST',body)
      $('detail').close();notice('Доступ сохранён');await load()
    }catch(err){error.textContent=err.message;save.disabled=false}
  }
  modal(owner?'Мой доступ':user?'Изменить пользователя':'Новый пользователь',form)
}
function deleteUser(user){
  modal('Удалить '+user.username+'?',el('p','Будет удалена только учётная запись Hub. Локальные учётные записи и данные приложений сохранятся.'),
    button('Удалить из Hub',async()=>{
      try{await api('users/'+user.id+'?revision='+user.revision,'DELETE');$('detail').close();await load()}
      catch(e){$('body').append(el('p',e.message,'problem'))}
    },'danger'))
}
