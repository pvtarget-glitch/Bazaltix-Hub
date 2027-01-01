'use strict'
const kits=[
  ['Своя сборка',[]],
  ['Сервисный центр',['crm','docs','desk','portal']],
  ['Малый бизнес',['crm','forms','docs']],
  ['Техподдержка',['desk','monitor','portal']],
  ['Сайт компании',['cms','forms','analytics','desk']],
  ['Все приложения',['crm','forms','docs','desk','portal','analytics','monitor','flow','notify','cms']]
]
const wizardLinks=['forms:crm','docs:crm','docs:forms','portal:docs','portal:desk']
function welcome(cards){
  if(!agent.connected||agent.jobs.length||Object.values(agent.projects).includes('local'))return
  const box=el('section','','bz-card row welcome'),copy=el('div')
  copy.append(el('h2','Соберите свою рабочую среду'),el('p','Владелец admin создан. Выберите готовый набор или отдельные приложения.'))
  box.append(copy,button('Выбрать приложения',openWizard,'primary push'));cards.append(box)
}
function wizardProgress(row,job){
  const box=el('div','','plan-progress')
  const steps=job.result?.steps||[]
  const captions={...outcomes,skipped:'Пропущено',waiting:'В очереди'}
  const done=steps.filter(s=>s.state==='done').length
  if(steps.length){
    const meter=el('progress')
    meter.max=steps.length;meter.value=done;meter.setAttribute('aria-label','Выполнено шагов')
    box.append(el('small','Выполнено '+done+' из '+steps.length),meter)
  }
  for(const step of steps){
    const line=el('div','','row')
    const state=job.state==='interrupted'&&['running','waiting'].includes(step.state)?'interrupted':step.state
    line.append(icon(step.product),el('span',jobTitle(step)),el('small',captions[state],'push'))
    box.append(line)
    if(state==='error')box.append(el('p',pairingNotes[step.code]||(step.code==='health'?
      'Контейнер не подтвердил готовность. Проверьте его журналы и состояние Docker.':
      'Проверьте Git, Docker, свободное место и настройки проекта.'),'problem'))
  }
  if(job.state==='running')box.append(el('p','Установку выполняет агент. Вкладку можно закрыть.'))
  else if(job.state==='done'){
    box.append(el('p','Пароли приложений сохранены в их файлах .env. В новой CRM создайте владельца при первом входе.'))
    if(steps.some(s=>s.action==='pair'))box.append(button('Назначить доступ',()=>{page='users';render()}))
    if(steps.some(s=>s.action==='connect'))box.append(button('Проверить интеграции',()=>{page='links';render()}))
  }else box.append(el('p','Готовые приложения сохранены. Проверьте незавершённый шаг перед повторной установкой.'),button('Открыть мастер',openWizard))
  row.append(box)
}
function openWizard(){
  const local={...agent.projects}
  if(!agent.connected||agent.version!==data.version){
    modal('Мастер установки',el('p','Нужен локальный агент версии '+data.version+'. Запустите в каталоге обновлённого Hub'),command('./setup.sh --service'))
    return
  }
  if(location.origin!==profile.origin){
    modal('Мастер установки',el('p','Откройте Hub по адресу '+profile.origin));return
  }
  if(agent.jobs[0]?.state==='running'){
    modal('Мастер установки',el('p','Дождитесь окончания операции агента.'));return
  }
  const ids=Object.keys(local),chosen=new Set(),links=new Set(),sso=new Set()
  let kit=0,step=0,users=[],states={},loading=false
  const selected=()=>ids.filter(id=>chosen.has(id))
  const plan=()=>({install:selected().filter(id=>local[id]==='absent'),links:[...links],sso:[...sso]})
  function option(title,hint,id,set,key,disabled=false){
    const row=el('label','','row wiz-option'),check=el('input'),copy=el('span')
    check.type='checkbox';check.name=key;check.checked=set.has(key);check.disabled=disabled
    check.onchange=()=>{
      if(check.checked)set.add(key);else set.delete(key)
      if(set===chosen){links.clear();sso.clear();kit=0;draw()}
    }
    copy.append(el('strong',title),el('small',hint))
    row.append(check,icon(id),copy)
    return row
  }
  function draw(){
    const box=el('div','','wizard'),error=el('p','','problem')
    const titles=['Приложения','Интеграции','Единый вход','План установки']
    const dots=el('div','','wiz-steps')
    titles.forEach((_,i)=>dots.append(el('span','',i<=step?'filled':'')))
    modal('Шаг '+(step+1)+' из 4 · '+titles[step],dots,box,error)
    if(step===0){
      box.append(el('p','Владелец Hub · '+profile.username+'. Установленные приложения можно включить в набор без переустановки.'))
      const presets=el('div','','wiz-kits')
      kits.forEach(([title,items],i)=>{
        const btn=button(title,()=>{
          kit=i;chosen.clear();links.clear();sso.clear()
          for(const id of items)if(local[id]!=='blocked')chosen.add(id)
          draw()
        },kit===i?'primary':'')
        btn.setAttribute('aria-pressed',String(kit===i));presets.append(btn)
      })
      box.append(presets)
      for(const id of ids){
        const note={local:'Есть локальная папка',absent:'Установить',blocked:'Проверьте папку'}[local[id]]
        box.append(option(name(id),products[id][2]+' · '+note,id,chosen,id,local[id]==='blocked'))
      }
      if(chosen.has('cms'))box.append(el('p','CMS устанавливается отдельно на PHP-хостинге.'),link('Установка CMS',repo('cms')))
    }else if(step===1){
      box.append(el('p','Выберите общие сети Docker. Перед изменением агент сохранит копию и перезапустит приложение-источник.'))
      const pairs=Object.keys(recipes).filter(p=>p.split(':').every(id=>chosen.has(id)))
      if(!pairs.length)box.append(el('p','Для этого набора нет предложенных связей. Можно продолжить.'))
      for(const key of pairs){
        const [from,to]=key.split(':'),shared=data.networks?.[key]==='shared'
        const manual=!wizardLinks.includes(key)
        const note=shared?'Сеть уже подключена':manual?'Отдельно в «Интеграциях»':key==='forms:crm'?'После установки укажите ключ в Forms':'Подключить сеть'
        if(shared||manual)links.delete(key)
        box.append(option(name(from)+' → '+name(to),recipes[key][0]+' · '+note,from,links,key,manual||shared))
      }
    }else if(step===2){
      box.append(el('p','Выберите приложения для входа через Hub. Новые права назначаются отдельно. Существующие назначения станут активны.'))
      for(const id of selected()){
        const state=local[id]==='absent'&&states.loaded&&states[id]==='missing'&&find(id)?.url?'off':states[id]
        const assigned=users.filter(u=>u.grants[id]).map(u=>u.username)
        const hint=state==='on'?'Уже подключено':state!=='off'?'Проверьте приложение и адрес в Hub':
          assigned.length?'Назначено · '+assigned.join(', '):'Назначений пока нет'
        if(state!=='off')sso.delete(id)
        box.append(option(name(id),hint,id,sso,id,state!=='off'))
      }
      if(!states.loaded)box.append(el('p','Не удалось проверить контейнер Hub. Единый вход можно подключить позднее.','problem'))
    }else{
      const payload=plan()
      for(const [title,values] of [['Установить',payload.install.map(name)],['Подключить сети',payload.links.map(p=>p.split(':').map(name).join(' → '))],['Единый вход',payload.sso.map(name)]]){
        box.append(el('h3',title),el('p',values.join(', ')||'Без изменений'))
      }
      if(payload.install.length)box.append(el('p','Агент скачает main с GitHub и запустит Docker Compose в соседних каталогах Bazaltix. Пароли появятся в .env приложений.'))
      if(links.size)box.append(el('p','Проверьте права и обмен данными в разделе «Интеграции» после установки.'))
      if(chosen.has('cms'))box.append(el('p','CMS устанавливается отдельно.'))
      if(sso.size)box.append(el('p','Сервисы и Hub перезапустятся. Потребуется повторный вход.'))
      box.append(el('p','При ошибке мастер остановится. Выполненные шаги сохранятся.'))
      if(!Object.values(payload).some(a=>a.length))error.textContent='Изменений нет. Выберите приложение, сеть или единый вход.'
    }
    const footer=el('div','','row wiz-actions')
    if(step)footer.append(button('Назад',()=>{if(!loading){step--;draw()}}))
    const next=button(step===3?'Установить':'Далее',async()=>{
      if(loading)return
      loading=true;next.disabled=true
      try{
        if(step===1){
          next.textContent='Проверяем…'
          users=(await api('users')).users
          try{states={...(await api('agent/pairings')).states,loaded:true}}catch{states={};sso.clear()}
          if(!$('detail').open||!box.isConnected)return
        }
        if(step===3){
          const {job}=await api('agent/wizard','POST',plan())
          sessionStorage.setItem('pairingJob',String(job.id))
          agent.jobs.unshift(job)
          $('detail').close();page='operations';render();return
        }
        step++;draw()
      }catch(e){error.textContent=e.message;next.disabled=false;next.textContent=step===3?'Установить':'Далее'}
      finally{loading=false}
    },'primary push')
    next.disabled=!selected().length||step===3&&!!error.textContent
    footer.append(next);$('body').append(footer);$('detail').scrollTop=0
  }
  draw()
}
