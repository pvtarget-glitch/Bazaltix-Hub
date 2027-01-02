'use strict'
async function openAutomation(){
  const dialog=$('detail')
  const title='Автоматизации · Flow'
  if(!profile.apps.some(a=>a.id==='flow'&&a.ready&&a.account)){
    modal(title,el('p','Подключите единый вход в Flow и назначьте аккаунт Flow в разделе «Пользователи». Для работы без Hub откройте Flow отдельно.'))
    return
  }
  const status=el('p','Подключаем редактор…')
  const frame=el('iframe')
  frame.title='Редактор сценариев Flow'
  frame.name='flow-'+crypto.randomUUID()
  frame.hidden=true
  frame.allow='clipboard-write'
  const fallback=button('Открыть Flow отдельно',()=>launchApp('flow'))
  fallback.hidden=true
  modal(title,status,fallback,frame)
  dialog.classList.add('flow-dialog')
  let timer,origin
  function ready(e){
    if(e.source!==frame.contentWindow||e.origin!==origin||e.data!=='flow-ready')return
    clearTimeout(timer)
    frame.contentWindow.postMessage({type:'flow-theme',light:document.documentElement.dataset.theme==='light'},origin)
    frame.hidden=false
    status.hidden=fallback.hidden=true
  }
  window.addEventListener('message',ready)
  dialog.addEventListener('close',()=>{
    dialog.classList.remove('flow-dialog')
    clearTimeout(timer)
    window.removeEventListener('message',ready)
  },{once:true})
  try{
    const reply=await api('automation','POST')
    if(!frame.isConnected||!dialog.open)return
    origin=new URL(reply.url).origin
    const form=el('form'),input=el('input')
    form.method='post';form.target=frame.name;form.action=reply.url
    input.type='hidden';input.name='ticket';input.value=reply.ticket
    form.append(input);document.body.append(form)
    try{form.submit()}finally{form.remove()}
    timer=setTimeout(()=>{
      status.textContent='Редактор не ответил. Проверьте адрес, единый вход и версию Flow (от 0.7.0).'
      fallback.hidden=false
    },7000)
  }catch(e){status.textContent=e.message;fallback.hidden=false}
}
