'use strict'
;(()=>{
  const trigger=document.getElementById('search')
  const labels={client:'Клиент',order:'Заказ',ticket:'Обращение',document:'Документ',reply:'Ответ',request:'Заявка'}
  function openSearch(){
    const dialog=$('detail')
    if(trigger.hidden||dialog.open)return
    const sources=['crm','desk','docs','forms','cms'].filter(id=>profile.apps.some(a=>a.id===id&&a.ready&&a.account))
    if(!sources.length){
      modal('Поиск',el('p','Для поиска нужен единый вход хотя бы в одно приложение — CRM, Desk, Docs, Forms или CMS.'))
      return
    }
    const form=el('form','','finder'),input=el('input'),scope=el('select'),submit=el('button','Найти','primary')
    input.placeholder='Имя, номер или название'
    input.setAttribute('aria-label','Поисковый запрос')
    input.autocomplete='off'
    input.maxLength=100
    input.required=true
    scope.setAttribute('aria-label','Где искать')
    scope.add(new Option('Все приложения',''))
    for(const id of sources)scope.add(new Option(name(id),id))
    const status=el('p'),list=el('div','','matches')
    status.setAttribute('role','status')
    let revision=0
    const panel=el('section','','client-panel')
    panel.hidden=true
    const stages={new:'Новый',active:'В работе',done:'Выполнен',cancelled:'Отменён'}
    async function showClient(item,origin,offset=0){
      const current=++revision
      form.hidden=list.hidden=status.hidden=true
      panel.hidden=false
      $('heading').textContent='Карточка клиента'
      const back=button('К результатам',()=>{
        revision++
        panel.hidden=true
        panel.replaceChildren()
        form.hidden=list.hidden=status.hidden=false
        $('heading').textContent='Поиск по приложениям'
        origin.focus()
      })
      const bar=el('div','','row')
      bar.append(back,button('Открыть в CRM',()=>launchApp('crm','#client='+item.obj),'primary push'))
      const message=el('p','Загружаем заказы и связанные записи…')
      message.setAttribute('role','status')
      panel.replaceChildren(bar,message)
      back.focus()
      dialog.scrollTop=0
      try{
        const data=await api('client','POST',{client:item.obj,offset})
        if(current!==revision)return
        const title=el('h3',data.name||'Клиент')
        message.before(title)
        message.textContent='Источники · '+['crm',...data.sources].map(name).join(', ')
        if(data.unavailable.length)panel.append(el('p','Не ответили или нет доступа · '+data.unavailable.map(name).join(', '),'card-warning'))
        if(data.limited.length)panel.append(el('p','Показаны только последние 20 связанных записей · '+data.limited.map(name).join(', '),'card-warning'))
        if(!data.orders.length)panel.append(el('p',offset?'На этой странице больше нет заказов':'Заказов пока нет'))
        for(const order of data.orders){
          const block=el('article')
          const heading=el('div','','row')
          heading.append(el('small',new Date(order.at*1000).toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'})),el('span',stages[order.stage],'pill push'))
          block.append(heading)
          const entry=(pid,kind,id,text)=>{
            const b=button('',()=>launchApp(pid,'#'+(kind==='request'?'cms':kind)+'='+id))
            const body=el('div')
            body.append(el('small',labels[kind]+' · '+name(pid)),el('strong',text||id))
            b.append(icon(pid),body,el('span','','push'))
            block.append(b)
          }
          entry('crm','order',order.id,order.title)
          for(const link of order.links)entry(link.pid,link.kind,link.obj,link.title)
          panel.append(block)
        }
        if(offset||data.more){
          const footer=el('div','','row')
          if(offset)footer.append(button('Назад',()=>showClient(item,origin,offset-10)))
          footer.append(el('small','Страница '+(offset/10+1)))
          if(data.more)footer.append(button('Дальше',()=>showClient(item,origin,offset+10),'push'))
          panel.append(footer)
        }
      }catch(e){
        if(current===revision){
          message.textContent=e.message
          panel.append(button('Повторить',()=>showClient(item,origin,offset)))
        }
      }
    }
    function reset(){
      revision++
      list.replaceChildren()
      submit.disabled=Array.from(input.value.trim()).length<2
      status.textContent='После нажатия «Найти» запрос получат · '+(scope.value?name(scope.value):sources.map(name).join(', '))
    }
    form.append(input,scope,submit)
    input.oninput=scope.onchange=reset
    reset()
    form.onsubmit=async e=>{
      e.preventDefault()
      if(submit.disabled)return
      const current=++revision
      submit.disabled=true
      list.replaceChildren()
      status.textContent='Ищем…'
      try{
        const r=await api('search','POST',{query:input.value.trim(),source:scope.value})
        if(current!==revision)return
        status.textContent=(r.results.length?'Показано совпадений · '+r.results.length:'Совпадений нет')+
          (r.unavailable.length?' · Недоступны: '+r.unavailable.map(name).join(', '):'')
        for(const item of r.results){
          const {pid,obj,kind,title}=item
          const row=button('',()=>kind==='client'?showClient(item,row):launchApp(pid,'#'+(kind==='request'?'cms':kind)+'='+obj))
          const info=el('div')
          info.append(el('strong',title||labels[kind]),el('small',name(pid)+' · '+labels[kind]+' · '+obj.slice(0,8)))
          row.append(icon(pid),info,el('span','','push'))
          list.append(row)
        }
        if(list.firstChild)list.firstChild.focus({preventScroll:true})
      }catch(err){if(current===revision)status.textContent=err.message}
      finally{if(current===revision)submit.disabled=false}
    }
    function navigate(e){
      if(!panel.hidden||!['ArrowDown','ArrowUp'].includes(e.key)||!list.children.length||e.target===scope)return
      e.preventDefault()
      const items=[input,...list.children],i=items.indexOf(e.target)
      items[(i+(e.key==='ArrowDown'?1:-1)+items.length)%items.length].focus()
    }
    dialog.addEventListener('keydown',navigate)
    dialog.addEventListener('close',()=>{
      revision++
      panel.replaceChildren()
      input.value=''
      list.replaceChildren()
      dialog.removeEventListener('keydown',navigate)
    },{once:true})
    modal('Поиск по приложениям',form,status,list,panel)
    input.focus()
  }
  trigger.onclick=openSearch
  window.addEventListener('keydown',e=>{
    if(!trigger.hidden&&(e.ctrlKey||e.metaKey)&&e.code==='KeyK'&&!e.altKey){
      e.preventDefault()
      openSearch()
    }
  })
})()
