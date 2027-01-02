'use strict'
const refreshInbox=(()=>{
  const bell=document.getElementById('bell'),badge=document.getElementById('badge')
  const labels={ticket:'Сообщение клиента',urgent:'Срочное обращение',reply:'Новый ответ на форму',
    down:'Сервис недоступен',up:'Сервис восстановлен',tls:'Истекает сертификат',
    news:'Объявление',message:'Новое сообщение',file:'Получен файл',
    document:'Выпущен документ',template:'Сохранён шаблон',order:'Новый заказ',
    assignment:'Смена исполнителя',booking:'Новая запись клиента',request:'Заявка с сайта',
    integrity:'Нарушена целостность файлов',lock:'Блокировка панели',unlock:'Панель разблокирована',
    permissions:'Изменение прав',modules:'Изменение модулей сайта',
    goal:'За вчера достигнута цель',drop:'Посещаемость упала вдвое или сильнее',surge:'Посещаемость выросла вдвое или сильнее',
    done:'Сценарий выполнен',failed:'Ошибка запуска',invalid:'Ошибка настройки',
    disk_low:'Мало места для копий',disk_ok:'Снова достаточно места',offline:'Нет ответа',
    recovered:'Связь восстановлена',update:'Доступно обновление',missed:'Копия пропущена',
    error:'Ошибка операции',interrupted:'Операция прервана'}
  const fragments={desk:'ticket',monitor:'monitor',forms:'reply',flow:'run',notify:'job',portal:'activity',analytics:'site',crm:'order',cms:'cms'}
  const levels=['Обычные','Важные','Критические']
  let state,last=0,serial=0,view,failed=false
  const allowed=e=>e.level>=state.minimum&&!state.muted.includes(e.pid)
  refresh.preview=()=>({
    rows:(state?.events||[]).filter(allowed).slice(0,5).map(e=>({...e,
      title:e.obj&&e.pid==='notify'?'Ошибка доставки':labels[e.kind]||'Событие',open:()=>open(e)})),
    unavailable:state?.unavailable,message:failed?'Лента недоступна':!state?'Загрузка…':''
  })
  function count(){
    home.recent()
    const n=state?.events.filter(e=>allowed(e)&&!e.seen).length||0
    badge.hidden=!n&&!failed
    badge.textContent=failed?'!':n>99?'99+':n
    bell.title=failed?'Лента недоступна':'Непрочитанных событий · '+n
    bell.setAttribute('aria-label','Центр уведомлений. '+bell.title)
  }
  async function refresh(force=false){
    bell.hidden=false
    if(!force&&Date.now()-last<20000)return
    last=Date.now()
    const id=++serial
    try{
      const result=await api('inbox')
      if(id!==serial)return
      state=result;failed=false
    }catch{
      if(id!==serial)return
      failed=true;state=null
    }
    count()
    if(view?.isConnected&&$('detail').open)view.update()
  }
  function select(title,options){
    const s=el('select')
    s.setAttribute('aria-label',title)
    s.append(new Option(title,''))
    for(const [id,label] of options)s.append(new Option(label,id))
    return s
  }
  async function mark(items){
    const ids=items.filter(e=>!e.seen).map(e=>e.id)
    if(!ids.length)return
    try{
      await api('inbox/read','POST',{ids})
      ++serial
      for(const e of state?.events||[])if(ids.includes(e.id))e.seen=true
      for(const e of data?.alerts||[])if(ids.includes('h:'+e.id))e.seen=1
      if(data&&page==='alerts'&&$('workspace').hidden)render()
      count();view?.update()
    }catch(e){notice(e.message)}
  }
  function open(e){
    if(e.obj)launchApp(e.pid,'#'+(e.pid==='docs'?e.kind:fragments[e.pid])+'='+e.obj)
    else if(data)e.pid==='hub'?openStorage():details(find(e.pid))
    if(e.obj||data)mark([e])
  }
  bell.onclick=()=>{
    const root=el('section','','personal'),bar=el('div','','row'),list=el('div')
    view=root
    const product=select('Все продукты',[]),level=select('Любая важность',Object.entries(levels))
    const unread=el('input'),label=el('label','Только новые','row')
    unread.type='checkbox';label.prepend(unread)
    const prefs=el('details'),settings=el('div','','row')
    prefs.append(el('summary','Личные настройки'),settings)
    bar.append(product,level,label,button('Обновить',()=>refresh(true),'push'))
    root.append(bar,prefs,list)
    function draw(){
      list.replaceChildren()
      if(!state){
        list.append(el('p',failed?'Не удалось получить события. Повторите обновление.':'Загрузка…'))
        return
      }
      if(!state.sources.length)list.append(el('p','Для событий приложений нужен единый вход и назначенная локальная учётная запись.'))
      if(state.unavailable.length)list.append(el('p','Проверьте подключение и версии приложений · '+state.unavailable.map(name).join(', '),'warn'))
      const items=state.events.filter(e=>allowed(e)&&(!product.value||e.pid===product.value)&&
        (!level.value||e.level===Number(level.value))&&(!unread.checked||!e.seen))
      const top=el('div','','row')
      top.append(el('small','Показано · '+items.length))
      if(items.some(e=>!e.seen))top.append(button('Прочитать показанные',()=>mark(items),'push'))
      list.append(top)
      if(!items.length)list.append(el('p','Нет событий с такими настройками'))
      for(const e of items){
        const row=el('article','','row bz-card'+(e.seen?'':' unread'))
        const text=e.obj&&e.pid==='notify'?'Ошибка доставки':labels[e.kind]||'Событие'
        const title=el('div','','event-title')
        title.append(el('strong',text+(e.obj&&/^\d+$/.test(e.obj)?' №'+e.obj:'')),el('small',name(e.pid)+' · '+stamp(e.at)))
        row.append(icon(e.pid),title,el('span',levels[e.level],'pill '+['','partial','warning'][e.level]))
        if(!e.seen)row.append(button('Прочитано',()=>mark([e])))
        row.append(button('Открыть',()=>open(e)))
        list.append(row)
      }
    }
    root.update=()=>{
      prefs.hidden=!state
      if(state){
        const ids=profile.owner?Object.keys(products):state.sources
        const current=product.value
        product.length=1
        for(const pid of ids)product.append(new Option(name(pid),pid))
        if(ids.includes(current))product.value=current
        if(!prefs.open){
          settings.replaceChildren()
          const min=select('Все события',[[1,'Важные и критические'],[2,'Только критические']])
          min.value=state.minimum||''
          settings.append(el('p','Выберите продукты для ленты и счётчика. Настройки не влияют на отправку в Telegram.'),min)
          const boxes=ids.map(pid=>{
            const box=el('input'),label=el('label',name(pid),'row')
            box.type='checkbox';box.value=pid;box.checked=!state.muted.includes(pid)
            label.prepend(box);settings.append(label)
            return box
          })
          settings.append(button('Сохранить настройки',async()=>{
            try{
              await api('inbox/preferences','POST',{minimum:Number(min.value),muted:boxes.filter(b=>!b.checked).map(b=>b.value)})
              prefs.open=false;await refresh(true)
            }catch(e){notice(e.message)}
          },'primary'))
        }
      }
      draw()
    }
    product.onchange=level.onchange=unread.onchange=draw
    modal('Центр уведомлений',root)
    root.update();refresh(true)
  }
  return refresh
})()
