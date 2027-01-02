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
          const row=button('',()=>launchApp(pid,'#'+(kind==='request'?'cms':kind)+'='+obj))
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
      if(!['ArrowDown','ArrowUp'].includes(e.key)||!list.children.length||e.target===scope)return
      e.preventDefault()
      const items=[input,...list.children],i=items.indexOf(e.target)
      items[(i+(e.key==='ArrowDown'?1:-1)+items.length)%items.length].focus()
    }
    dialog.addEventListener('keydown',navigate)
    dialog.addEventListener('close',()=>{
      revision++
      input.value=''
      list.replaceChildren()
      dialog.removeEventListener('keydown',navigate)
    },{once:true})
    modal('Поиск по приложениям',form,status,list)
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
