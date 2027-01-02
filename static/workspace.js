'use strict'
const home=(()=>{
  const titles={quick:'Быстрые действия',today:'Сегодня',tasks:'Мои задачи',recent:'Уведомления',apps:'Мои приложения'}
  const status={new:'Новое',active:'В работе',waiting:'Ждём клиента'}
  const formatter=new Intl.DateTimeFormat('ru',{hour:'2-digit',minute:'2-digit'})
  const clock=t=>formatter.format(t*1000)
  let request=0,last='',expanded=false,adminMode=sessionStorage.hubView==='admin'
  const ready=id=>profile.apps.some(a=>a.id===id&&a.ready&&a.account)
  const hint=(target,text)=>target.append(el('p',text,'home-hint'))
  function changeMode(admin){
    adminMode=admin
    sessionStorage.hubView=admin?'admin':'home'
    show(true)
    if(admin&&data){render();if(page==='map'||page==='links')refreshRoutes(false)}
    else if(admin)load()
  }
  function options(){
    const layout=el('div','','layout-options'),order=[...profile.widgets,...Object.keys(titles).filter(k=>!profile.widgets.includes(k))]
    const enabled=new Set(profile.widgets)
    const save=button('Сохранить',async()=>{
      const widgets=order.filter(k=>enabled.has(k))
      save.disabled=true
      try{
        await api('workspace/layout','POST',{widgets})
        profile.widgets=widgets
        $('detail').close()
        show(true)
      }catch(e){error.textContent=e.message}
      finally{save.disabled=false}
    },'primary')
    const error=el('p','','problem')
    function draw(){
      layout.replaceChildren()
      order.forEach((key,i)=>{
        const row=el('div','','row'),label=el('label',titles[key],'row')
        const input=el('input')
        input.type='checkbox';input.checked=enabled.has(key);input.value=key
        input.onchange=()=>{
          if(input.checked)enabled.add(key)
          else enabled.delete(key)
          save.disabled=!enabled.size
          error.textContent=enabled.size?'':'Выберите хотя бы один виджет'
        }
        label.prepend(input);row.append(label)
        for(const shift of [-1,1]){
          const move=button(shift<0?'↑':'↓',()=>{
            order.splice(i,1);order.splice(i+shift,0,key);draw()
            layout.children[i+shift].querySelector('input').focus()
          })
          move.disabled=!order[i+shift]
          move.setAttribute('aria-label',titles[key]+(shift<0?' выше':' ниже'))
          row.append(move)
        }
        layout.append(row)
      })
    }
    draw()
    modal('Настроить рабочий стол',el('p','Выберите виджеты и задайте их порядок. Настройки сохранятся в вашей учётной записи.'),layout,error,save)
  }
  function tile(pid,title,sub,action){
    const row=button('',action,'home-line'),info=el('span')
    info.append(el('strong',title),el('small',sub))
    row.append(icon(pid),info)
    return row
  }
  function quick(node){
    const actions=el('div','','row')
    function add(pid,title,fn){
      const b=button(title,fn,'quick-action')
      b.prepend(icon(pid));actions.append(b)
    }
    if(ready('crm'))add('crm','Новый заказ',()=>launchApp('crm','#new-order'))
    if(ready('flow'))add('flow','Автоматизации',openAutomation)
    if(ready('docs'))add('docs','Создать документ',()=>launchApp('docs'))
    if(profile.deskWidget){
      const a=link('Оставить обращение',profile.deskWidget)
      a.className='quick-action';a.prepend(icon('desk'));actions.append(a)
    }
    if(actions.childElementCount)node.append(actions)
    else hint(node,'Здесь появятся действия для подключённых CRM, Flow, Docs и Desk.')
  }
  function apps(node){
    if(location.origin!==profile.origin)hint(node,'Для входа откройте '+profile.origin)
    const list=el('div','','home-apps')
    for(const a of profile.apps.filter(a=>a.account)){
      const card=el('div','','row bz-card'),info=el('div')
      const account=el('small',a.account)
      account.title=a.account
      info.append(el('strong',name(a.id)),account)
      card.append(icon(a.id),info)
      if(a.ready)card.append(button('Войти',()=>launchApp(a.id),'push'))
      else card.append(el('small','Отключено'))
      list.append(card)
    }
    if(!list.childElementCount)hint(node,profile.owner?'Назначьте себе учётные записи в разделе «Пользователи».':'Обратитесь к владельцу Hub для назначения приложений.')
    node.append(list)
  }
  function title(e){
    return e.pid==='desk'?'Обращение №'+e.obj:(e.booking?'Запись':'Заказ')+' · '+e.obj.slice(0,8)
  }
  function stage(e){
    return e.pid==='crm'&&e.status==='new'?(e.booking?'Новая':'Новый'):status[e.status]
  }
  function open(e){
    launchApp(e.pid,(e.pid==='desk'?'#ticket=':'#order=')+e.obj)
  }
  function agenda(node,items){
    const now=Date.now()/1000
    const list=items.filter(e=>e.kind==='schedule'&&(e.finish||e.start)>=now).sort((a,b)=>a.start-b.start)
    const today=list.filter(e=>new Date(e.start*1000).toDateString()===new Date().toDateString()||e.start<=now)
    if(!today.length)hint(node,'На сегодня больше нет записей.')
    for(const e of today){
      const row=tile('crm',title(e),e.start<=now?'Идёт сейчас':stage(e),()=>open(e))
      row.prepend(el('b',clock(e.start)+(e.finish?' – '+clock(e.finish):''),'home-time'))
      node.append(row)
    }
    const next=list.find(e=>!today.includes(e))
    if(next)node.append(tile('crm',title(next),'Далее · '+stamp(next.start),()=>open(next)))
  }
  function tasks(node,items){
    const rank={urgent:2,high:1}
    const rows=items.filter(e=>e.kind==='task').sort((a,b)=>(rank[b.priority]||0)-(rank[a.priority]||0)||b.at-a.at)
    node.replaceChildren()
    if(!rows.length)hint(node,'Открытых назначений нет.')
    for(const e of rows.slice(0,expanded?60:5)){
      const row=tile(e.pid,title(e),name(e.pid)+' · '+stage(e)+' · '+stamp(e.start||e.at),()=>open(e))
      if(rank[e.priority])row.append(el('span',e.priority==='urgent'?'Срочно':'Высокий','pill '+(e.priority==='urgent'?'warning':'partial')))
      node.append(row)
    }
    if(rows.length>5)node.append(button(expanded?'Свернуть':'Показать все · '+rows.length,()=>{expanded=!expanded;tasks(node,items)}))
  }
  async function assignments(){
    const id=++request
    const list=$('home-tasks'),today=$('home-today')
    if(!list&&!today)return
    let response={items:[],unavailable:[]}
    if(ready('crm')||(ready('desk')&&list)){
      try{response=await api('workspace')}
      catch{response.unavailable=['crm','desk']}
    }
    if(id!==request)return
    if(today){
      today.replaceChildren()
      if(!ready('crm'))hint(today,'Для расписания подключите CRM.')
      else if(response.unavailable.includes('crm'))hint(today,'Расписание CRM временно недоступно.')
      else agenda(today,response.items)
    }
    if(list){
      const sources=['crm','desk'].filter(ready),missing=sources.filter(p=>response.unavailable.includes(p))
      list.replaceChildren()
      if(!sources.length)hint(list,'Для назначений подключите CRM или Desk.')
      if(missing.length<sources.length)tasks(list,response.items)
      if(missing.length)hint(list,'Проверьте подключение и версии · '+missing.map(name).join(', '))
    }
  }
  function recent(){
    const node=$('home-recent')
    if(!node)return
    node.replaceChildren()
    const result=refreshInbox.preview()
    for(const e of result.rows){
      const ref=e.pid==='crm'&&e.obj?' · '+e.obj.slice(0,8):e.obj&&/^\d+$/.test(e.obj)?' №'+e.obj:''
      const row=tile(e.pid,e.title+ref,name(e.pid)+' · '+stamp(e.at),e.open)
      if(!e.seen)row.classList.add('home-new')
      node.append(row)
    }
    if(!result.rows.length)hint(node,result.message||'Уведомлений пока нет.')
    if(result.unavailable?.length)hint(node,'Нет связи · '+result.unavailable.map(name).join(', '))
  }
  function build(){
    const head=el('div','','row lead'),heading=el('div'),grid=el('div','','home-grid')
    heading.append(el('h1','Рабочий стол'),el('p','','home-date'))
    head.append(heading,button('Настроить виджеты',options,'push'),button('Обновить',()=>{refreshInbox(true);assignments()}))
    for(const key of profile.widgets){
      const box=el('section','','home-box home-'+key),top=el('div','','row'),content=el('div')
      top.append(el('h2',titles[key]))
      if(key==='recent')top.append(button('Вся лента',()=>$('bell').click(),'push'))
      if(key==='apps'&&profile.owner)top.append(button('Настроить доступ',()=>{page='users';changeMode(true)},'push'))
      content.id='home-'+key
      box.append(top,content)
      if(key==='apps')apps(content)
      if(key==='quick')quick(content)
      if(key==='tasks'||key==='today')hint(content,'Загрузка…')
      grid.append(box)
    }
    $('workspace').replaceChildren(head,grid)
    recent()
  }
  function show(force=false){
    const manage=profile.owner&&adminMode
    $('mode').hidden=!profile.owner
    $('mode').textContent=manage?'Рабочий стол':'Управление'
    $('mode').onclick=()=>changeMode(!manage)
    $('workspace').hidden=manage
    $('dash').hidden=!manage||!data
    if(manage){++request;return true}
    disconnectMap()
    const signature=JSON.stringify(profile)
    if(last!==signature||force){build();last=signature}
    const date=new Date()
    $('workspace').querySelector('.home-date').textContent=date.toLocaleDateString('ru',{weekday:'long',day:'numeric',month:'long'})+' · '+Intl.DateTimeFormat().resolvedOptions().timeZone
    assignments()
    return false
  }
  return {show,recent}
})()
