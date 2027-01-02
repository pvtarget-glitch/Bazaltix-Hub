'use strict'
const kits=[
  ['Своя сборка',[]],
  ['Заявки и уведомления',['forms','flow','crm','docs','notify','portal']],
  ['Сервисный центр',['crm','docs','desk','portal']],
  ['Малый бизнес',['crm','forms','docs']],
  ['Техподдержка',['desk','monitor','portal']],
  ['Сайт компании',['cms','forms','analytics','desk']],
  ['Все приложения',['crm','forms','docs','desk','portal','analytics','monitor','flow','notify','cms']]
]
const wizardKeys=['monitor:desk','flow:desk','flow:forms','flow:notify','flow:portal']
const wizardLinks=[...wizardKeys,'forms:crm','docs:crm','docs:forms','portal:docs','portal:desk']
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
    line.append(icon(step.product),el('span',jobTitle(step)+(step.version?' · '+step.version:'')),el('small',captions[state],'push'))
    box.append(line)
    if(state==='error')box.append(el('p',step.action==='health'?'Не удалось подтвердить версию и готовность контейнера.':configMessages[step.code]||pairingNotes[step.code]||(step.code==='health'?
      'Контейнер не подтвердил готовность. Проверьте его журналы и состояние Docker.':
      'Проверьте Git, Docker, свободное место и настройки проекта.'),'problem'))
  }
  if(job.state==='running')box.append(el('p','Установку выполняет агент. Вкладку можно закрыть.'))
  else{
    const plan=JSON.parse(job.subject||'{}')
    const good=steps.filter(s=>s.state==='done')
    if(job.state!=='done')box.append(el('p','Выполненные шаги сохранены. Проверьте незавершённые операции.'),button('Открыть мастер',openWizard))
    if(good.some(s=>s.action==='install'&&s.product==='crm')&&find('crm')?.url)box.append(link('Создать владельца CRM',find('crm').url))
    if(good.some(s=>s.action==='pair'))box.append(button('Назначить доступ',async()=>{
      try{editUser((await api('users')).users.find(u=>u.id==='admin'))}catch(e){notice(e.message)}
    }))
    if(plan.follow?.length&&job.state==='done'){
      box.append(el('h3','Действия владельца'),el('p','Откройте нужные настройки. Маршруты и разрешения требуют отдельного подтверждения.'))
      for(const pair of plan.follow){
        const notify=pair.endsWith(':notify')
        box.append(button((notify?'Получатели · ':'Настроить · ')+routeName(pair),()=>notify?notifyWizard(pair):managedRoutes[pair]?bindingPanel(pair):connectPair(pair)))
      }
    }
    if(plan.verify?.includes('flow'))box.append(button('Проверить сценарий',scenarioWizard))
    if(plan.verify?.length||good.some(s=>s.action==='connect'))box.append(button('Проверить интеграции',async()=>{page='links';await load(true)}))
  }
  row.append(box)
}
function openWizard(bundle=null){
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
  const follow=new Set(),desktop=new Set(agent.desktop?['linux']:[])
  const plan=()=>({install:selected().filter(id=>local[id]==='absent'),links:[...links],sso:[...sso],
    verify:selected(),follow:[...follow],desktop:desktop.has('linux')===!!agent.desktop?[]:[desktop.has('linux')?'enable':'disable']})
  if(bundle?.copies){
    for(const id of Object.keys(bundle.copies))if(local[id]&&local[id]!=='blocked')chosen.add(id)
    for(const pair of bundle.links){
      if(!pair.split(':').every(id=>chosen.has(id)))continue
      if(wizardLinks.includes(pair))links.add(pair)
      if(['flow:crm','portal:crm','desk:crm','forms:analytics','flow:notify','monitor:notify','desk:notify','crm:notify'].includes(pair))follow.add(pair)
    }
  }
  function suggest(){
    links.clear();follow.clear();sso.clear()
    for(const pair of [...wizardLinks,'crm:docs','flow:crm','portal:crm','desk:crm','forms:analytics']){
      const [a,b]=pair.split(':')
      if(!chosen.has(a)||!chosen.has(b))continue
      if(!wizardLinks.includes(pair))follow.add(pair)
      else if(pair!=='forms:crm'&&local[a]==='absent'&&data.networks?.[pair]!=='shared')links.add(pair)
    }
    if(links.has('flow:notify'))follow.add('flow:notify')
  }
  function option(title,hint,id,set,key,disabled=false){
    const row=el('label','','row wiz-option'),check=el('input'),copy=el('span')
    check.type='checkbox';check.name=key;check.checked=set.has(key);check.disabled=disabled
    check.onchange=()=>{
      if(check.checked)set.add(key);else set.delete(key)
      if(set===chosen){suggest();kit=0;draw()}
      if(key==='flow:notify'&&set===links){
        if(check.checked)follow.add(key);else follow.delete(key)
      }
    }
    copy.append(el('strong',title),el('small',hint))
    row.append(check,icon(id),copy)
    return row
  }
  function draw(){
    const box=el('div','','wizard'),error=el('p','','problem')
    const titles=['Приложения','Интеграции','Единый вход','Уведомления','План и проверка']
    const dots=el('div','','wiz-steps')
    titles.forEach((_,i)=>dots.append(el('span','',i<=step?'filled':'')))
    modal('Шаг '+(step+1)+' из 5 · '+titles[step],dots,box,error)
    if(step===0){
      box.append(el('p','Владелец Hub · '+profile.username+'. Установленные приложения можно включить в набор без переустановки.'))
      const presets=el('div','','wiz-kits')
      kits.forEach(([title,items],i)=>{
        const btn=button(title,()=>{
          kit=i;chosen.clear();links.clear();sso.clear()
          for(const id of items)if(local[id]&&local[id]!=='blocked')chosen.add(id)
          suggest()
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
      box.append(el('p','Для новых приложений предложены связи. Снимите ненужные отметки. Агент сохранит настройки перед перезапуском. Связи с правами владельца откроются после установки.'))
      const pairs=[...Object.keys(recipes),'crm:docs'].filter(p=>p.split(':').every(id=>chosen.has(id)))
      if(!pairs.length)box.append(el('p','Для этого набора нет предложенных связей. Можно продолжить.'))
      for(const key of pairs){
        const [from,to]=key.split(':'),shared=!wizardKeys.includes(key)&&data.networks?.[key]==='shared'
        if(['crm:docs','flow:crm','desk:crm','portal:crm','forms:analytics'].includes(key)){
          box.append(option(routeName(key),(managedRoutes[key]||recipes[key][0])+' · завершить в интерфейсе',from,follow,key))
          continue
        }
        if(key.endsWith(':notify')&&from!=='flow')continue
        const manual=!wizardLinks.includes(key)
        const note=shared?'Сеть уже подключена':manual?'Отдельно в «Интеграциях»':wizardKeys.includes(key)?'Настроить ключ и проверить доступ':key==='forms:crm'?'После установки укажите ключ в Forms':'Подключить сеть'
        if(shared||manual)links.delete(key)
        box.append(option(name(from)+' → '+name(to),recipes[key][0]+' · '+note,from,links,key,manual||shared))
      }
    }else if(step===2){
      box.append(el('p','Выберите приложения для входа через Hub. Новые права назначаются отдельно. Существующие назначения станут активны.'))
      box.append(button('Выбрать новые приложения без назначений',()=>{
        for(const id of selected())if(local[id]==='absent'&&!users.some(u=>u.grants[id]))sso.add(id)
        draw()
      }))
      for(const id of selected()){
        const state=local[id]==='absent'&&states.loaded&&states[id]==='missing'&&find(id)?.url?'off':states[id]
        const assigned=users.filter(u=>u.grants[id]).map(u=>u.username)
        const hint=state==='on'?'Уже подключено':state!=='off'?'Проверьте приложение и адрес в Hub':
          assigned.length?'Назначено · '+assigned.join(', '):'Назначений пока нет'
        if(state!=='off')sso.delete(id)
        box.append(option(name(id),hint,id,sso,id,state!=='off'))
      }
      if(!states.loaded)box.append(el('p','Не удалось проверить контейнер Hub. Единый вход можно подключить позднее.','problem'))
    }else if(step===3){
      if(agent.canNotify||agent.desktop)box.append(option('Уведомления Linux','Ошибки операций и предупреждения Hub','hub',desktop,'linux'))
      if(!chosen.has('notify')){
        box.append(el('p','Для Telegram и почты добавьте Notify. Остальные приложения работают и без него.'))
        if(local.notify&&local.notify!=='blocked')box.append(button('Добавить Notify',()=>{
          chosen.add('notify')
          if(chosen.has('flow')&&local.notify==='absent'){links.add('flow:notify');follow.add('flow:notify')}
          kit=0;step=1;draw()
        }))
      }else{
        box.append(el('p','Выберите источники. После установки укажите каналы и получателей в действиях владельца. Тестовые сообщения автоматически не отправляются.'))
        for(const id of ['monitor','desk','crm','flow'])if(chosen.has(id)){
          box.append(option(name(id),recipes[id+':notify'][0]+' · настроить получателей',id,follow,id+':notify'))
        }
        if(!selected().some(id=>['monitor','desk','crm','flow'].includes(id)))box.append(el('p','Notify будет работать как самостоятельный сервис.'))
      }
    }else{
      const payload=plan()
      for(const [title,values] of [['Установить',payload.install.map(name)],['Связи и ключи',payload.links.map(routeName)],['Единый вход',payload.sso.map(name)],['После установки',payload.follow.map(routeName)],['Проверить запуск',payload.verify.map(name)]]){
        box.append(el('h3',title),el('p',values.join(', ')||'Без изменений'))
      }
      if(payload.desktop.length)box.append(el('p','Уведомления Linux · '+(desktop.size?'включить':'отключить')))
      if(payload.install.length)box.append(el('p','Агент скачает main с GitHub и запустит Docker Compose в соседних каталогах Bazaltix. Пароли появятся в .env приложений.'))
      if(links.size)box.append(el('p','Проверьте права и обмен данными в разделе «Интеграции» после установки.'))
      if(chosen.has('cms'))box.append(el('p','CMS устанавливается отдельно.'))
      if(sso.size)box.append(el('p','Сервисы и Hub перезапустятся. Потребуется повторный вход.'))
      box.append(el('p','При ошибке мастер остановится. Выполненные шаги сохранятся.'))
      if(!Object.values(payload).some(a=>a.length))error.textContent='Изменений нет. Выберите приложение, сеть или единый вход.'
    }
    const footer=el('div','','row wiz-actions')
    if(step)footer.append(button('Назад',()=>{if(!loading){step--;draw()}}))
    const next=button(step===4?'Применить план':'Далее',async()=>{
      if(loading)return
      loading=true;next.disabled=true
      try{
        if(step===1){
          next.textContent='Проверяем…'
          users=(await api('users')).users
          try{states={...(await api('agent/pairings')).states,loaded:true}}catch{states={};sso.clear()}
          if(!$('detail').open||!box.isConnected)return
        }
        if(step===4){
          const {job}=await api('agent/wizard','POST',plan())
          sessionStorage.setItem('pairingJob',String(job.id))
          agent.jobs.unshift(job)
          $('detail').close();page='operations';render();return
        }
        step++;draw()
      }catch(e){error.textContent=e.message;next.disabled=false;next.textContent=step===4?'Применить план':'Далее'}
      finally{loading=false}
    },'primary push')
    next.disabled=!selected().length||step===4&&!!error.textContent
    footer.append(next);$('body').append(footer);$('detail').scrollTop=0
  }
  draw()
}
