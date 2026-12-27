'use strict';
const $=id=>document.getElementById(id);
let key=new URLSearchParams(location.hash.slice(1)).get('key')||sessionStorage.getItem('access')||'';
history.replaceState(null,'',location.pathname);
let chosen, busy=false, latest='', loading=false;
const auth=()=>({'Authorization':'Bearer '+key});
const labels={upload:'Загрузка',queued:'В очереди',running:'Анализ',done:'Готово',error:'Ошибка'};
const mb=n=>(n/1048576).toLocaleString('ru-RU',{maximumFractionDigits:2})+' МБ';
const seconds=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:2})+' с';
const percent=(n,total)=>total?Math.round(n*100/total)+' %':'—';
const local=['127.0.0.1','localhost'].includes(location.hostname);
const renderHost=location.hostname.endsWith('.onrender.com');
$('mode').textContent=local?'Локальный режим':renderHost?'Render':'Yandex Cloud';
if(renderHost){
  document.querySelector('.foot').textContent='Видео удаляется после обработки. История на Render временная. Сохраните нужный отчёт в PDF или JSON.';
  $('login').querySelector('p').textContent='Отсканируйте QR-код на рабочей станции или введите ключ панели.';
}
function el(tag,content,cls){
  const node=document.createElement(tag);
  if(cls) node.className=cls;
  if(content!=null) node.textContent=content;
  return node;
}
function icon(name,cls=''){
  const node=document.createElementNS('http://www.w3.org/2000/svg','svg');
  const use=document.createElementNS(node.namespaceURI,'use');
  use.setAttribute('href','#'+name);
  node.setAttribute('class',cls);
  node.append(use);
  return node;
}
function message(text=''){
  $('message').textContent=text;
  $('message').hidden=!text;
}
function login(reason=''){
  key='';
  sessionStorage.removeItem('access');
  $('space').hidden=$('leave').hidden=$('server').hidden=true;
  $('login').hidden=false;
  $('loginMessage').textContent=reason;
}
async function api(path,method='GET',body){
  const res=await fetch('/api/'+path,{method,headers:{...auth(),'Content-Type':'application/json'},
    body:body?JSON.stringify(body):undefined,cache:'no-store',signal:AbortSignal.timeout(90000)});
  if(res.status===401) login('Проверьте ключ доступа.');
  const result=await res.json().catch(()=>{throw Error('Сервер запускается или недоступен. Повторите через минуту.')});
  if(!res.ok) throw Error(result.error||'Ошибка сервера.');
  return result;
}
function render(jobs){
  const content=JSON.stringify(jobs);
  if(latest===content) return;
  latest=content;
  $('list').replaceChildren();
  $('count').textContent=jobs.length;
  if(!jobs.length){
    const row=el('div',null,'empty'), text=el('div');
    text.append(el('b','Здесь появятся ваши отчёты'),el('p','Выберите первый файл для анализа.'));
    row.append(icon('video'),text);
    $('list').append(row);
  }
  for(const j of jobs){
    const row=el('div',null,'row'), info=el('div',null,'name');
    const date=new Date(j.created*1000).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});
    info.append(el('strong',j.name),el('p',date+' · '+mb(j.size)+(j.count!=null?' · Событий: '+j.count:'')));
    if(j.error) info.append(el('p',j.error,'error'));
    const status=labels[j.status]+(j.status==='running'?' · '+(j.progress?j.progress+' %':seconds(j.seconds)):'');
    row.append(icon('video','fileIcon'),info,el('span',status,'badge '+j.status));
    if(j.status==='done'){
      const view=el('button','Открыть отчёт','link');
      view.onclick=()=>report(j).catch(e=>message(e.message));
      row.append(view);
    }
    const del=el('button',null,'link remove');
    del.append(icon('bin'));
    del.title='Удалить задание';
    del.setAttribute('aria-label','Удалить '+j.name);
    del.disabled=j.status==='running'||(busy&&j.status==='upload');
    del.onclick=async()=>{
      if(!confirm('Удалить «'+j.name+'» и связанные данные?'))return;
      try{await api('jobs/'+j.id,'DELETE');message();refresh()}catch(e){message(e.message)}
    };
    row.append(del);
    $('list').append(row);
  }
}
async function refresh(){
  if(!key||loading)return;
  loading=true;
  try{
    const {jobs,online}=await api('jobs');
    sessionStorage.setItem('access',key);
    $('space').hidden=$('server').hidden=$('leave').hidden=false;
    $('login').hidden=true;
    $('server').textContent=online?'Сервер в сети':'Сервер не в сети';
    $('server').classList.toggle('on',online);
    render(jobs);
  }catch(e){
    $('server').textContent='Нет связи';
    $('server').classList.remove('on');
    if($('space').hidden && key){$('login').hidden=false;$('loginMessage').textContent='Нет связи с сервером.'}
  }finally{loading=false}
}
function select(file){
  if(busy)return;
  message();
  if(file&&(!/\.(mp4|mov|webm|avi|mkv)$/i.test(file.name)||file.size>200*1048576||!file.size)){
    message('Выберите непустое видео поддерживаемого формата до 200 МБ.');
    file=null;
  }
  chosen=file;
  $('file').value='';
  $('filename').textContent=file?file.name:'Перетащите видео сюда';
  $('size').textContent=file?mb(file.size):'MP4, MOV, WebM, MKV, AVI · до 200 МБ и 5 минут';
  $('choose').textContent=file?'Заменить видео':'Выбрать видео';
  $('choose').classList.toggle('link',!!file);
  $('submit').hidden=!file;
}
function transfer(url,file){
  return new Promise((resolve,reject)=>{
    const x=new XMLHttpRequest();
    x.open('PUT',url);
    if(url.startsWith('/media/'))x.setRequestHeader('Authorization',auth().Authorization);
    x.timeout=900000;
    x.setRequestHeader('Content-Type','application/octet-stream');
    x.upload.onprogress=e=>{
      if(e.lengthComputable){
        $('transfer').value=100*e.loaded/e.total;
        $('size').textContent='Передача · '+percent(e.loaded,e.total);
      }
    };
    x.onload=()=>x.status>=200&&x.status<300?resolve():reject(Error('Ошибка загрузки · '+x.status));
    x.onerror=x.ontimeout=x.onabort=()=>reject(Error('Не удалось передать файл. Проверьте соединение.'));
    x.send(file);
  });
}
$('submit').onclick=async()=>{
  if(!chosen||busy)return;
  busy=$('choose').disabled=$('submit').disabled=$('leave').disabled=true;
  $('transfer').value=0;
  $('transfer').hidden=false;
  let id,uploaded=false;
  try{
    message();
    const {job,upload}=await api('jobs','POST',{name:chosen.name,size:chosen.size});
    id=job.id;
    await transfer(upload,chosen);
    uploaded=true;
    await api('jobs/'+id+'/ready','POST');
    chosen=null;
  }catch(e){
    if(id&&!uploaded)await api('jobs/'+id,'DELETE').catch(()=>{});
    message(e.message);
  }finally{
    busy=$('choose').disabled=$('submit').disabled=$('leave').disabled=false;
    $('transfer').hidden=true;
    const err=$('message').textContent;
    select(chosen);message(err);
    latest='';refresh();
  }
};
async function report(job){
  const r=await api('reports/'+job.id), box=$('report');
  box.replaceChildren(el('p',job.name+' · '+seconds(r.duration)+' · '+r.frames+' кадров'));
  const stats=el('div',null,'stats');
  for(const [name,value] of [['События',r.alerts.length],['Оценка взгляда',percent(r.gaze,r.measured)],['Оценка век',percent(r.eyes,r.measured)]]){
    const item=el('div',name);
    item.append(el('b',value));
    stats.append(item);
  }
  box.append(stats,el('b','Доступность оценки взгляда по секундам'));
  const chart=el('div',null,'chart');
  r.timeline.forEach((s,i)=>{
    const col=el('i');
    col.style.height=s.n?100*s.gaze/s.n+'%':'100%';
    if(!s.n)col.style.background='#d8dde5';
    col.title=i+' с · '+(s.n?percent(s.gaze,s.n):'нет измерений');
    chart.append(col);
  });
  const axis=el('div',null,'axis');
  axis.append(el('span','0 с'),el('span',seconds(r.duration)));
  box.append(chart,axis,el('p','Первые 2 с отведены на калибровку. Из '+r.measured+' последующих кадров взгляд оценён на '+r.gaze+', состояние век — на '+r.eyes+'. Кадров с телефоном в зоне водителя — '+r.phone+'.','caption'),el('b','Предупреждения'));
  for(const kind of ['B','eyes','mouth']){
    const group=r.alerts.filter(a=>a.kind===kind);
    if(!group.length)continue;
    const track=el('div',null,'track');
    track.setAttribute('aria-label',group[0].label);
    for(const a of group){
      const segment=el('i');
      segment.title=a.label+' · '+seconds(a.start)+' – '+seconds(a.end);
      segment.style.left=100*a.start/r.duration+'%';
      segment.style.width=100*(a.end-a.start)/r.duration+'%';
      track.append(segment);
    }
    box.append(el('p',group[0].label,'caption'),track);
  }
  for(const a of r.alerts){
    const line=el('div',null,'event');
    line.append(el('span',a.label+(a.phone?' · возможен телефон':'')+(a.partial?' (неполный эпизод)':'')),el('b',seconds(a.start)+' – '+seconds(a.end)));
    box.append(line);
  }
  if(!r.alerts.length)box.append(el('p','По доступным данным пороги предупреждений не достигнуты.','caption'));
  box.append(el('p','Обработка на '+r.provider+' · '+seconds(r.elapsed)+'. Пропуски измерений не исключают событие. Результат не является диагнозом.','caption'));
  $('save').onclick=()=>{
    const a=el('a');
    a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}));
    a.download='driverlab-'+job.id+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
  };
  $('details').showModal();
}
$('print').onclick=()=>window.print();
$('close').onclick=()=>$('details').close();
$('refresh').onclick=refresh;
$('choose').onclick=()=>$('file').click();
$('file').onchange=e=>select(e.target.files[0]);
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('hover')};
$('drop').ondragleave=()=>$('drop').classList.remove('hover');
$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('hover');select(e.dataTransfer.files[0])};
$('leave').onclick=()=>{sessionStorage.removeItem('access');location.reload()};
document.querySelector('form').onsubmit=e=>{e.preventDefault();key=$('key').value.trim();$('key').value='';refresh()};
if(key)refresh();else login();
setInterval(()=>{if(!document.hidden)refresh()},3500);
