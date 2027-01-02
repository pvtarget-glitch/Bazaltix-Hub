'use strict'
// The grid and perimeter paths keep every supported route clear of all other cards.
const grid=['hub','portal','monitor','flow','notify','docs','crm','desk','cms','forms','analytics']
const mapState={node:'',pair:'',mode:'all',pick:false}
let observer,routeScroll=0
function disconnectMap(){
  observer?.disconnect()
  routeScroll=document.querySelector('.map-panel')?.scrollTop||0
}
function edgeState(pair){
  const info=routeInfo(pair)
  if(info&&info.state!=="unlinked")return info.state
  const check=lastChecks.get(pair)
  if(check&&Date.now()/1000-check.at<300)return passed(check.code)?'verified':'failed'
  return data.networks?.[pair]==='shared'?'network':'possible'
}
const edgeLabels={verified:'API доступен',failed:'Ошибка проверки',network:'Общая сеть',possible:'Возможная связь'}
const routeName=p=>p.split(':').map(name).join(' → ')
function mapPairs(){
  return data.pairs.filter(p=>mapState.mode==='all'||(mapState.mode==='watch'?data.links.includes(p):
    ["failed","errors"].includes(edgeState(p))||data.networks?.[p]==='separate'||p.split(':').some(id=>!online(find(id)))))
}
function mapSelect(node='',pair='',pick=false){
  Object.assign(mapState,{node,pair,pick})
  render()
  const target=document.querySelector('.map-panel')
  target.scrollTop=0
  if(pick&&node)document.querySelector('.map-node[data-id="'+node+'"]').focus({preventScroll:true})
  else if(node||pair)target.focus({preventScroll:true})
  if(!pick&&target&&(node||pair)&&matchMedia('(max-width: 880px)').matches)target.scrollIntoView({block:'nearest'})
}
function mapNode(id){
  if(mapState.pick){
    if(!mapState.node)return mapSelect(id,'',true)
    const pair=data.pairs.find(p=>p===id+':'+mapState.node||p===mapState.node+':'+id)
    if(pair)return mapSelect('',pair)
    return mapSelect('','',true)
  }
  mapSelect(mapState.node===id?'':id)
}
function mapCard(id,pairs){
  const selected=mapState.node===id||mapState.pair.split(':').includes(id)
  const related=pairs.some(p=>p.split(':').includes(id))
  const item=id==='hub'?{status:'ok',version:data.version}:find(id)
  const b=button('',()=>mapNode(id),'map-node')
  b.dataset.id=id;b.style.setProperty('--product',products[id][1])
  b.setAttribute('aria-pressed',String(selected))
  b.setAttribute('aria-label',name(id)+' · '+labels[item.status])
  b.disabled=mapState.pick&&!related&&!selected
  if(!related&&!selected&&(mapState.node||mapState.pair||mapState.mode!=='all'))b.classList.add('muted')
  const copy=el('span'),status=el('small',labels[item.status],'map-status '+item.status)
  copy.append(el('strong',name(id)),status)
  b.append(icon(id),copy)
  b.title=name(id)+' · '+labels[item.status]+(item.version?' · v'+item.version:'')
  return b
}
function svgTag(tag,attrs){
  const n=document.createElementNS('http://www.w3.org/2000/svg',tag)
  for(const [key,value] of Object.entries(attrs))n.setAttribute(key,value)
  return n
}
function drawMap(surface,svg,pairs){
  const base=surface.getBoundingClientRect()
  if(!base.width)return
  const boxes={}
  for(const n of surface.querySelectorAll('.map-node')){
    const r=n.getBoundingClientRect()
    boxes[n.dataset.id]={x:r.left-base.left+r.width/2,y:r.top-base.top+r.height/2,w:r.width/2,h:r.height/2}
  }
  svg.replaceChildren()
  for(const pair of pairs){
    const [a,b]=pair.split(':'),s=boxes[a],t=boxes[b]
    if(!s||!t)continue
    const dx=Math.sign(t.x-s.x),dy=Math.sign(t.y-s.y)
    let d
    if(pair==='crm:notify'){
      d='M '+(s.x+s.w*.76)+' '+(s.y-s.h)+' v -11 H '+(t.x-t.w*.6)+' V '+(t.y+t.h)
    }else if(pair==='monitor:notify'){
      d='M '+s.x+' '+(s.y-s.h)+' V 10 H '+t.x+' V '+(t.y-t.h)
    }else if(pair==='flow:forms'){
      const x=base.width-6,y=t.y-t.h-16
      d='M '+(s.x+s.w*.95)+' '+(s.y+s.h)+' V '+(s.y+s.h+14)+' H '+x+' V '+y+' H '+(t.x+t.w*.82)+' V '+(t.y-t.h)
    }else if(pair==='cms:analytics'){
      const y=base.height-15
      d='M '+s.x+' '+(s.y+s.h)+' V '+(y-10)+' q 0 10 10 10 H '+(t.x-10)+' q 10 0 10 -10 V '+(t.y+t.h)
    }else if(!dy){
      d='M '+(s.x+dx*s.w)+' '+s.y+' H '+(t.x-dx*t.w)
    }else if(!dx){
      d='M '+s.x+' '+(s.y+s.h*dy)+' V '+(t.y-t.h*dy)
    }else{
      const y1=s.y+s.h*dy,y2=t.y-t.h*dy,mid=(y1+y2)/2
      const x1=pair==='flow:desk'?s.x:pair==='portal:crm'?s.x:s.x+s.w*.52*dx
      const x2=pair==='portal:crm'||pair==='monitor:desk'?t.x:t.x-t.w*.52*dx
      d='M '+x1+' '+y1+' C '+x1+' '+mid+' '+x2+' '+mid+' '+x2+' '+y2
    }
    const group=svgTag('g',{'class':'edge '+edgeState(pair),'data-pair':pair})
    const path=svgTag('path',{d,'class':'edge-stroke'})
    const hit=svgTag('path',{d,'class':'edge-hit'})
    if(pair==="flow:forms"||pair==='crm:notify')hit.setAttribute("style","stroke-width:6px")
    const title=svgTag('title',{})
    title.textContent=routeName(pair)+' · '+recipes[pair][0]
    group.append(title,path,hit);svg.append(group)
    const dist=path.getTotalLength()*(pair==='crm:notify' ? .30 : .5),pt=path.getPointAtLength(dist),next=path.getPointAtLength(dist+1)
    const angle=Math.atan2(next.y-pt.y,next.x-pt.x)*180/Math.PI
    const arrow=svgTag('path',{d:'M -4 -5 L 2 0 L -4 5',transform:'translate('+pt.x+' '+pt.y+') rotate('+angle+')','class':'edge-arrow'})
    group.append(arrow,svgTag('circle',{cx:pt.x,cy:pt.y,r:12,fill:'transparent',stroke:'none'}))
    group.onclick=()=>mapSelect('',pair)
    group.onmouseenter=()=>highlightPair(pair)
    group.onmouseleave=()=>highlightPair('')
  }
}
function highlightPair(pair){
  for(const n of document.querySelectorAll('.map-layout [data-pair]'))n.classList.toggle('highlight',n.dataset.pair===pair)
}
function routeButton(pair){
  const b=button('',()=>mapSelect('',pair),'map-route '+edgeState(pair))
  b.dataset.pair=pair
  if(routeInfo(pair))b.title=routeText(routeInfo(pair))
  b.append(el('strong',routeName(pair)),el('small',recipes[pair][0]))
  if(routeInfo(pair))b.append(el("small",routeText(routeInfo(pair))))
  b.setAttribute('aria-label',routeName(pair)+' · '+(edgeLabels[edgeState(pair)]||routeLabels[edgeState(pair)])+' · '+recipes[pair][0])
  b.onmouseenter=b.onfocus=()=>highlightPair(pair)
  b.onmouseleave=b.onblur=()=>highlightPair('')
  return b
}
function mapRoutePanel(panel,pair){
  const [a,b]=pair.split(':'),watch=data.links.includes(pair),last=lastChecks.get(pair)
  panel.append(el('h2',routeName(pair)),el('p',recipes[pair][0]))
  for(const id of [a,b]){
    const row=button('',()=>mapSelect(id),'map-endpoint row')
    row.append(icon(id),el('strong',name(id)),pill(find(id).status))
    panel.append(row)
  }
  if(!manualNotify(pair)&&a!=='cms'&&a!=='monitor'&&a!=='flow')panel.append(networkTag(data.networks?.[pair]))
  if(last)panel.append(el('p',(diagnosis[last.code]||diagnosis.invalid)+' · '+stamp(last.at)))
  const actions=el('div','','row')
  if(a!=='cms'&&pair!=='desk:forms')actions.append(button('Подключение',()=>connectPair(pair),'primary'))
  else panel.append(el('p','Настраивается вручную.'))
  if(pair==='docs:crm')actions.append(button('Выпуск из CRM',()=>bindingPanel('crm:docs')))
  if(a!=='cms'&&!manualNotify(pair))actions.append(button('Диагностика',()=>probeDialog(pair)))
  actions.append(button('Как проверить',()=>linkDetail(pair)),button(watch?'Снять с контроля':'Наблюдать',async e=>{
    e.currentTarget.disabled=true
    try{
      await api('links/'+pair+'?enabled='+!watch,'PUT')
      if(watch&&mapState.mode==='watch')mapState.pair=''
      await load(!watch)
    }finally{if(page==='map')render()}
  }))
  if(pair&&routeInfo(pair))panel.append(el("p",routeText(routeInfo(pair))))
  if(pair)routeManageButton(actions,pair)
  panel.append(actions)
}
function mapPanel(panel,pairs){
  const {node,pair,pick}=mapState
  if(node||pair||pick)panel.append(button('← Все связи',()=>{mapState.mode='all';mapSelect()},'map-back'))
  if(pair)return mapRoutePanel(panel,pair)
  if(pick){
    panel.append(el('h2',node?'Выберите второе приложение':'Выберите приложение'),
      el('p','Подсвечены доступные варианты. Перед подключением вы сможете проверить направление и условия.'))
  }else if(node==='hub'){
    panel.append(el('h2','Bazaltix Hub'),el('p','Управление приложениями · v'+data.version),
      button('Мастер установки',openWizard,'primary'),button('Единый вход',instructions))
    return
  }else if(node){
    const item=find(node),actions=el('div','','row')
    panel.append(el('h2',name(node)),el('p',products[node][2]),el('small',(item.version?'v'+item.version+' · ':'')+(online(item)?item.ms+' мс':item.reason)))
    actions.append(button('Подробнее',()=>details(item)))
    if(agent.projects[node]==='local')actions.append(button('Настроить',()=>configureApp(node)))
    if(agent.projects[node]==='absent'&&!online(item))actions.append(button('Установить',()=>confirmJob('install',node),'primary'))
    if(online(item))actions.append(link('Открыть',item.url+(node==='cms'?'/admin':'')))
    panel.append(actions)
    if(node==='monitor'){
      panel.append(el('p','Добавляйте проверки в Monitor через «Найти Bazaltix». Проверки доступности отображаются в самом Monitor.'))
    }
  }else panel.append(el('h2','Связи · '+pairs.length),el('p','Выберите линию или приложение. Стрелка указывает направление запроса.'))
  const list=el('div','','map-routes')
  for(const p of pairs)list.append(routeButton(p))
  if(!pairs.length)list.append(el('p','Нет связей по этому фильтру.'))
  panel.append(list)
}
function showMap(cards){
  const toolbar=el('div','','row map-tools')
  for(const [id,title] of [['all','Все'],['watch','Наблюдаемые'],['review','Проверить']]){
    toolbar.append(button(title,()=>{mapState.mode=id;mapSelect()},mapState.mode===id?'primary':''))
  }
  toolbar.append(button(mapState.pick?'Отмена':'+ Соединить',()=>{mapState.mode='all';mapSelect('','',!mapState.pick)},'push'))
  const layout=el('div','','map-layout'),panel=el('aside','','bz-card map-panel')
  const canvas=el('section','','bz-card map-canvas'),surface=el('div','','map-surface')
  const svg=svgTag('svg',{'aria-hidden':'true',width:'100%',height:'100%'})
  surface.append(svg)
  const {node,pair}=mapState
  const pairs=pair?[pair]:mapPairs().filter(p=>!node||p.split(':').includes(node))
  for(const id of grid)surface.append(mapCard(id,pairs))
  const legend=el('div','','row map-legend')
  for(const [state,title] of Object.entries(edgeLabels))legend.append(el('small',title,state))
  if(Object.keys(routeStats).length)for(const id of ["configured","delivered","waiting","errors","paused"])legend.append(el("small",routeLabels[id],id))
  legend.title='Результаты диагностики API выделяются на пять минут в текущей вкладке'
  canvas.append(surface,legend)
  panel.tabIndex=-1;panel.setAttribute('aria-label','Управление связями')
  mapPanel(panel,pairs)
  layout.append(canvas,panel)
  cards.append(toolbar,layout)
  panel.scrollTop=routeScroll
  observer=new ResizeObserver(()=>drawMap(surface,svg,pairs))
  observer.observe(surface)
}
