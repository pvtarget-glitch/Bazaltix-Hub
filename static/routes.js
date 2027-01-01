'use strict'
const notifyEvents={
  crm:[['crm.order.created.v1','Новый заказ'],['crm.order.stage.v1','Смена этапа заказа']],
  desk:[['ticket.created','Новое обращение']],
  monitor:[['service.down','Сервис недоступен'],['service.up','Работа восстановлена'],
    ['service.tls','Скоро истекает сертификат'],['service.test','Тест из Monitor']]
}
function routeResult(job){
  if(job.state==='done')return 'Маршрут настроен. Добавлено правил — '+(job.result.added||0)+'.'
  const code=job.result?.settings
  return ({missing:'Источник не найден. Проверьте ключ и адрес Notify в приложении.',
    occupiedSource:'Источник с таким именем уже есть. Укажите его ключ вручную в настройках отправителя.',
    disabled:'Источник или правило отключено. Проверьте настройки в Notify.'})[code]||configMessages[code]||'Проверьте журнал операций.'
}
async function notifyWizard(pair){
  const pid=pair.split(':')[0],panel=el('section','','routing')
  modal(routeName(pair),panel)
  const active=()=>panel.isConnected&&$('detail').open
  panel.append(el('p','Загружаем получателей Notify…'))
  let catalog
  try{catalog=await api('notify')}catch(e){
    panel.replaceChildren(el('p',e.message,'problem'),el('p',recipes[pair][1]),link('Инструкция',repo(pid)))
    return
  }
  if(!active())return
  const {revision,targets,crm}=catalog
  const events=new Set(),selected=new Set()
  let source=0,flowEvent='flow.run'
  function start(step,title){
    panel.replaceChildren(el('small','ШАГ '+step+' ИЗ 3'),el('h3',title))
    $('detail').scrollTop=0
  }
  function choice(key,label,detail,set){
    const row=el('label'),check=el('input'),body=el('span',label)
    check.type='checkbox';check.checked=set.has(key)
    check.onchange=()=>check.checked?set.add(key):set.delete(key)
    body.append(el('small',detail));row.append(check,body);panel.append(row)
  }
  function first(){
    start(1,'Какие события отправлять?')
    if(pid==='crm'){
      panel.append(el('p','Выберите источник компании с подписанным вебхуком. Регистрацией управляет владелец CRM.'))
      if(!crm.length){
        panel.append(el('p',recipes[pair][1]),link('Настроить вебхук',repo('crm')+'/blob/main/docs/INTEGRATIONS.md#notify'))
        return
      }
      const select=el('select')
      select.add(new Option('Выберите источник CRM','0'))
      for(const row of crm)select.add(new Option(row.name,row.id))
      select.value=String(source);select.onchange=()=>source=Number(select.value)
      panel.append(select)
    }
    if(pid==='flow'){
      const input=el('input');input.value=flowEvent;input.maxLength=63
      input.oninput=()=>flowEvent=input.value.trim()
      panel.append(el('p','Имя события должно совпадать с действием Notify в сценарии Flow.'),input)
    }else for(const [event,label] of notifyEvents[pid])choice(event,label,event,events)
    panel.append(button('К получателям',()=>{
      if(pid==='crm'&&!source)return notice('Выберите источник CRM')
      if(pid==='flow'){
        if(!/^[a-z0-9][a-z0-9._-]{0,62}$/.test(flowEvent))return notice('Проверьте имя события')
        events.clear();events.add(flowEvent)
      }
      if(!events.size)return notice('Отметьте хотя бы одно событие')
      second()
    },'primary'))
  }
  function second(){
    start(2,'Кому отправлять?')
    if(!targets.length){
      panel.append(el('p','В Notify добавьте подключение и получателя, затем обновите список.'),
        button('Обновить список',()=>notifyWizard(pair)))
      if(find('notify').url)panel.append(link('Открыть Notify',find('notify').url))
    }
    for(const t of targets)choice(t.id,t.name,t.channel+' · '+({email:'Почта',topic:'Тема',group:'Группа',private:'Личный чат',channel:'Канал'})[t.kind],selected)
    panel.append(button('Назад',first))
    if(targets.length)panel.append(button('Проверить настройки',()=>{
      if(!selected.size||selected.size>12)return notice('Выберите от 1 до 12 получателей')
      review()
    },'primary'))
  }
  const chosen=()=>targets.filter(t=>selected.has(t.id))
  function review(){
    start(3,'Проверьте маршрут')
    if(source)panel.append(el('strong',crm.find(r=>r.id===source).name))
    panel.append(el('p',[...events].join(', ')),el('strong','→ '+chosen().map(t=>t.name).join(', ')),
      el('p','Каждое событие пойдёт всем выбранным получателям. Новые правила работают круглосуточно. Ранее настроенные правила сохранятся.'))
    if(pid!=='crm')panel.append(el('p','При первом подключении агент сохранит копии .env и перезапустит '+(pid==='flow'?'Flow и Notify':name(pid))+'.'))
    panel.append(button('Назад',second),button('Применить маршрут',apply,'primary'))
  }
  async function apply(){
    panel.replaceChildren(el('p','Проверяем настройки и применяем маршрут…'))
    try{
      let {job}=await api('notify','POST',{product:pid,source,targets:[...selected],events:[...events],revision})
      while(active()&&job.state==='running'){
        await new Promise(resolve=>setTimeout(resolve,1300))
        if(!active())return
        job=(await api('agent')).jobs.find(j=>j.id===job.id)
        if(!job)throw Error('Проверьте журнал операций.')
      }
      if(!active())return
      panel.replaceChildren(el('h3',job.state==='done'?'Готово':'Проверьте подключение'),el('p',routeResult(job)))
      if(job.state==='done'){
        refreshRoutes(true)
        panel.append(el('p','Отдельный тест Notify проверяет только доставку получателю. Он отправляет реальное сообщение сразу, даже в тихие часы.'))
        for(const t of chosen())testControl(t)
      }else panel.append(button('Открыть заново',()=>notifyWizard(pair)))
    }catch(e){panel.replaceChildren(el('p',e.message,'problem'),el('p','Проверьте статус в разделе «Операции».'))}
  }
  function testControl(t){
    const result=el('small'),send=button('Проверить доставку · '+t.name,async()=>{
      if(!confirm('Сейчас отправить тестовое сообщение получателю «'+t.name+'»?'))return
      send.disabled=true;result.textContent='Ставим тест в очередь…'
      try{
        const {job}=await api('notify/test','POST',{target:t.id,confirm:true,revision})
        for(let i=0;i<20&&active();i++){
          await new Promise(resolve=>setTimeout(resolve,1800))
          if(!active())return
          const {state,tries}=await api('notify/test/'+job)
          if(state!=='pending'){
            result.textContent=state==='sent'?'Отправлено':'Ошибка отправки. Проверьте историю Notify.'
            return
          }
          result.textContent='В очереди · попыток '+tries
        }
        result.textContent='Доставка продолжается. Статус доступен в истории Notify.'
      }catch(e){result.textContent=e.message}
    })
    panel.append(send,result)
  }
  first()
}
