'use strict'
const transferBlock=192*1024
function showTransfer(){
  $('info').textContent='Перенос между двумя установками Hub. Используйте локальный доступ или защищённое соединение.'
  const box=el('section','','bz-card storage recovery')
  $('cards').append(box)
  if(!agent.connected||agent.version!==data.version){
    box.append(el('p','Нужен локальный агент версии '+data.version));return
  }
  box.append(el('h2','Экспорт'),el('p','Соберите один архив с паролем. В него попадут копии приложений и выбранные связи. Лимит 256 МиБ. На обоих хостах нужен GnuPG.'))
  const fresh=button('Новые копии',()=>transferDialog('fresh'),'primary')
  const existing=button('Из набора · '+recoverySet.size,()=>transferDialog('existing'))
  existing.disabled=!recoverySet.size
  const actions=el('div','','row')
  actions.append(fresh,existing,button('Выбрать копии',()=>{page='recovery';render()}))
  box.append(actions,el('h2','Импорт'),el('p','Загрузите свой архив. После проверки копии появятся в хранилище отдельно от рабочих данных. Установка и восстановление потребуют подтверждения.'),
    button('Загрузить архив',()=>transferDialog('import')))
  const last=agent.jobs.find(j=>j.action==='transfer')
  if(last){box.append(el('h3',jobTitle(last)+' · '+outcomes[last.state]));transferProgress(box,last)}
}
async function uploadSet(file,progress){
  if(!file?.size||file.size>256*1024**2)throw Error('Выберите архив до 256 МиБ.')
  let key=''
  for(let offset=0;offset<file.size;offset+=transferBlock){
    if(!progress.isConnected||!$('detail').open)throw Error('Загрузка отменена.')
    const bytes=new Uint8Array(await file.slice(offset,offset+transferBlock).arrayBuffer())
    let raw=''
    for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192))
    key=(await api('agent/transfer/chunk','POST',{key,offset,data:btoa(raw)})).key
    progress.textContent='Загружено · '+sizeLabel(offset+bytes.length)
  }
  return key
}
async function downloadSet(result){
  const progress=el('p','Загрузка…')
  modal('Зашифрованный архив',progress)
  try{
    const chunks=[]
    for(let offset=0;offset<result.size;offset+=transferBlock){
      if(!progress.isConnected||!$('detail').open)return
      const {data}=await api('agent/transfer/chunk','POST',{key:result.key,offset,data:null})
      const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0))
      if(bytes.length!==Math.min(transferBlock,result.size-offset))throw Error('Архив недоступен.')
      chunks.push(bytes)
      progress.textContent='Получено · '+sizeLabel(offset+bytes.length)
    }
    const a=el('a')
    a.href=URL.createObjectURL(new Blob(chunks,{type:'application/octet-stream'}))
    a.download='bazaltix-'+result.key.slice(0,10)+'.zip.gpg'
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),60000)
    $('detail').close()
  }catch(e){progress.textContent=e.message+' Проверьте срок хранения архива.'}
}
function transferDialog(mode){
  const importing=mode==='import',fresh=mode==='fresh',items={},routes=new Set()
  const box=el('div','','recovery'),links=el('div','','recovery'),error=el('p','','problem')
  const field=(title,type)=>{
    const label=el('label',title),input=el('input')
    input.type=type;input.autocomplete='new-password';label.append(input);box.append(label)
    return input
  }
  const input=importing?field('Архив .zip.gpg','file'):null
  function redraw(){
    links.replaceChildren()
    const pairs=data.pairs.filter(p=>p.split(':').every(id=>id in items))
    if(pairs.length)links.append(el('strong','Связи для мастера установки'))
    for(const p of pairs){
      const label=el('label','','row'),check=el('input')
      check.type='checkbox';check.checked=routes.has(p)
      check.onchange=()=>check.checked?routes.add(p):routes.delete(p)
      label.append(check,el('span',routeName(p)));links.append(label)
    }
  }
  if(!importing){
    box.append(el('p',fresh?'SQLite-приложения ненадолго остановятся по очереди. Новые копии останутся в хранилище.':'Проверьте выбранные копии и даты.'))
    for(const id of Object.keys(agent.projects)){
      if(fresh){
        if(agent.projects[id]!=='local')continue
        const label=el('label','','row'),check=el('input')
        check.type='checkbox';check.name=id
        check.onchange=()=>{if(check.checked)items[id]=[];else delete items[id];redraw()}
        label.append(check,el('span',name(id)));box.append(label)
      }else if(recoverySet.has(id)){
        const c=recoverySet.get(id)
        items[id]=[c.name,c.revision];box.append(el('code',c.name))
      }
    }
    for(const pair of data.pairs)if(data.links.includes(pair)||data.networks?.[pair]==='shared')routes.add(pair)
    box.append(links);redraw()
    box.append(el('p','SQLite включает настройки и секреты. CRM переносится в виде дампа без файлов хоста. Сохраните пароль отдельно, восстановить его нельзя.'))
  }
  if(fresh&&!Object.values(agent.projects).includes('local'))box.append(el('p','Локальных установок нет. Выберите сохранённые копии в разделе «Восстановление».'))
  const pass=field('Пароль архива · от 12 до 128 символов','password')
  const again=importing?null:field('Повторите пароль','password')
  const trust=importing?field('Использую собственный доверенный архив','checkbox'):null
  const submit=button(importing?'Проверить и импортировать':'Создать архив',async()=>{
    submit.disabled=true
    try{
      if(!importing&&!Object.keys(items).length)throw Error('Выберите приложения.')
      if(trust&&!trust.checked)throw Error('Подтвердите источник архива.')
      const password=pass.value
      if(password.length<12||password.length>128||again&&again.value!==password)throw Error('Проверьте длину и совпадение паролей.')
      const selected=[...routes].filter(p=>p.split(':').every(id=>id in items))
      const key=input?await uploadSet(input.files[0],error):''
      if(!box.isConnected||!$('detail').open)return
      const {job}=await api('agent/transfer','POST',{key,password,items,links:selected})
      pass.value='';if(again)again.value=''
      agent.jobs.unshift(job);$('detail').close();page='operations';render();await load()
    }catch(e){error.textContent=e.message;submit.disabled=false}
  },'primary')
  box.append(submit,error)
  modal(importing?'Импорт копий':'Экспорт приложений',box)
}
function transferProgress(row,job){
  const box=el('div','','plan-progress recovery'),result=job.result
  row.append(box)
  if(job.state==='running'){box.append(el('p','Агент обрабатывает архив…'));return}
  if(job.state!=='done'){
    box.append(el('p',job.subject==='import'?'Проверьте пароль, целостность архива и место на диске.':'Проверьте приложения, доступность копий и лимит 256 МиБ.','problem'));return
  }
  if(job.subject==='export'){
    box.append(el('p',result.products.map(name).join(', ')+' · '+sizeLabel(result.size)+' · Скачайте в течение суток.'),
      button('Скачать архив',()=>downloadSet(result),'primary'));return
  }
  const copies=result.copies,links=result.links.filter(p=>data.pairs.includes(p))
  for(const [id,c] of Object.entries(copies))box.append(el('code',name(id)+' · '+c.source+' → '+c.name))
  box.append(el('p','Связи · '+(links.map(routeName).join(', ')||'не выбраны')),
    el('p','Мастер настроит установку и связи. После проверки выберите отдельное восстановление или замену рабочих данных.'),
    button('Установка и связи',()=>openWizard({copies,links})),
    button('Открыть в восстановлении',()=>{
      recoverySet.clear()
      for(const [id,c] of Object.entries(copies))recoverySet.set(id,c)
      page='recovery';render()
    },'primary'))
  if(links.length)box.append(button('Включить наблюдение за связями',async()=>{
    for(const p of links)await api('links/'+p+'?enabled=true','PUT')
    page='links';await load(true)
  }))
}
