(() => {
'use strict';
const $=id=>document.getElementById(id), KEY='mousse-deskpet-v1', clamp=n=>Math.max(0,Math.min(100,n)), now=()=>Date.now();
const initial=()=>({name:'慕斯',hunger:85,joy:80,energy:90,bond:28,xp:0,focusCount:0,focusDate:new Date().toLocaleDateString('en-CA'),updated:now(),timer:{duration:25*60000,remaining:25*60000,end:null},last:{speech:'你好呀！今天也一起开心地成长吧。',emotion:'happy',motion:'nod',extras:{source:'mousse-companion-local-demo',event:'hello'}}});
let state=initial();
let key=sessionStorage.getItem('mousse-pair-key')||'', connected=false, busy=false;
const save=()=>{};
function setConnection(ok){connected=ok;$('connection').textContent=ok?'● Gateway 已连接':'○ 未连接';}
async function request(path, data){
  const res=await fetch('api/'+path,{method:data?'POST':'GET',headers:{Authorization:'Bearer '+key,...(data?{'Content-Type':'application/json'}:{})},...(data?{body:JSON.stringify(data)}:{})});
  const out=await res.json();if(!res.ok)throw Error(out.detail||'连接失败');return out;
}
async function sync(action,extra={}){
  if(busy&&!action)return false;while(busy)await new Promise(r=>setTimeout(r,50));busy=true;
  try{if(!key)throw Error('请先配对');const old=state.xp;state=await request(action?'action':'state',action?{action,...extra}:null);
    setConnection(true);if(action){transientUntil=now()+5000;toast(state.xp>old?'+'+(state.xp-old)+' XP':state.last.speech)}render();return true;
  }catch(e){if(!action||!key)setConnection(false);if(action)toast(e.message);return false}finally{busy=false}
}
async function connect(){
  if(!key&&['localhost','127.0.0.1','[::1]'].includes(location.hostname)){
    try{const r=await fetch('pair');if(r.ok)key=(await r.json()).key}catch(e){}
  }
  if(await sync()){sessionStorage.setItem('mousse-pair-key',key);return true}
  key='';sessionStorage.removeItem('mousse-pair-key');return false
}
const localDay=()=>new Date().toLocaleDateString('en-CA');
function refreshDaily(){if(state.focusDate!==localDay()){state.focusDate=localDay();state.focusCount=0}}
function decay(){let elapsed=Math.max(0,Math.min(86400000,now()-(+state.updated||now())))/3600000;state.hunger=clamp(state.hunger-elapsed*4.5);state.joy=clamp(state.joy-elapsed*2.5);state.energy=clamp(state.energy-elapsed*2);state.updated=now();refreshDaily()}
let toastTimer;function toast(s){$('toast').textContent=s;$('toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').classList.remove('show'),2000)}
const labels={happy:'开心',excited:'兴奋',sleepy:'困困',sad:'需要陪伴'};
let transientUntil=0;
function response(speech,emotion='happy',motion='nod',event='chat'){state.last={speech,emotion,motion,extras:{source:'mousse-companion-local-demo',event,level:1+Math.floor(state.xp/100),connected:false}};transientUntil=now()+5000;save();render()}
function gain(x){state.xp+=x;}
function mood(){if(now()<transientUntil)return state.last.emotion;if(state.energy<27)return 'sleepy';if(state.hunger<25||state.joy<25)return 'sad';if(state.joy>92)return 'excited';return 'happy'}
function render(){let level=1+Math.floor(state.xp/100);$('petName').textContent=state.name;$('level').textContent='Lv. '+level;$('coins').textContent=state.xp+' XP';$('xpProgress').textContent=(state.xp%100)+' / 100 XP';$('xpBar').style.width=state.xp%100+'%';for(const k of ['hunger','joy','energy','bond']){$(k+'Text').textContent=Math.round(state[k]);$(k+'Bar').style.width=state[k]+'%'}$('speech').textContent=state.last.speech;const m=mood();$('face').dataset.emotion=m;$('moodLabel').textContent=(labels[m]||'开心')+' · '+(state.timer.end?'陪伴专注中':'等待互动');const t=new Date();$('clock').textContent=t.toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false});const h=t.getHours();$('roomTime').textContent=h<6?'深夜':h<12?'上午':h<18?'下午':'晚上';$('room').classList.toggle('night',h>=19||h<6);renderTimer()}
function heart(){const e=$('floatHeart');e.classList.remove('pop');void e.offsetWidth;e.classList.add('pop')}
async function act(action){if(!connected){pairModal();return}if(await sync(action)&&action==='pet')heart()}
document.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',()=>act(b.dataset.action)));$('robot').addEventListener('click',()=>act('pet'));
$('speak').addEventListener('click',()=>{if(!('speechSynthesis' in window)){toast('当前浏览器没有可用的系统朗读');return}try{speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(state.last.speech);u.lang='zh-CN';u.rate=.95;const local=speechSynthesis.getVoices().find(v=>v.localService&&v.lang.toLowerCase().startsWith('zh'));if(!local){toast('未找到本地中文语音，已跳过朗读');return}u.voice=local;speechSynthesis.speak(u)}catch(e){toast('系统朗读不可用')}});
function fmt(ms){let sec=Math.max(0,Math.ceil(ms/1000));return String(Math.floor(sec/60)).padStart(2,'0')+':'+String(sec%60).padStart(2,'0')}
function renderTimer(){const tm=state.timer;const remaining=tm.end?Math.max(0,tm.end-now()):tm.remaining;$('timer').textContent=fmt(remaining);$('startTimer').textContent=tm.end?'暂停':tm.remaining<tm.duration&&tm.remaining>0?'继续专注':'开始专注';document.querySelectorAll('[data-min]').forEach(b=>{b.classList.toggle('selected',+b.dataset.min*60000===tm.duration);b.disabled=Boolean(tm.end)});$('focusState').textContent='今日完成：'+state.focusCount+' 次'}
function checkTimer(){renderTimer()}
$('startTimer').onclick=()=>connected?sync(state.timer.end?'focus-pause':'focus-start'):pairModal();
$('stopTimer').onclick=()=>connected?sync('focus-stop'):pairModal();
document.querySelectorAll('[data-min]').forEach(b=>b.onclick=()=>connected?sync('focus-select',{minutes:String(b.dataset.min)}):pairModal());
function reply(text){text=String(text||'').trim();if(!text)return;let r;if(/笑话|开心|好笑/.test(text))r=['为什么小电脑总是冷？因为它开着很多窗口！','excited'];else if(/累|困|休息|难过|压力|烦/.test(text))r=['别着急，先休息一下。喝口水，看看窗外，我陪你慢慢来。','sleepy'];else if(/任务|进度|工作|专注|学习/.test(text))r=['我们先选一个小目标吧！今天你已经完成了 '+state.focusCount+' 次专注。','happy'];else if(/名字|谁|你好|早安|晚安/.test(text))r=['你好！我是'+state.name+'，这里是我们的桌面小房间。','happy'];else if(/饿|吃|喂/.test(text))r=['我的饱腹度现在是 '+Math.round(state.hunger)+'%。可以点击喂食给我草莓。','happy'];else if(/开发|GitHub|仓库|代码/.test(text))r=['这个原型还没有读取 GitHub 或 Codex 的实时任务。你可以用专注计时记录自己的开发时间。','happy'];else if(/喜欢|爱|谢谢/.test(text))r=['收到你的心意啦！我们可以一起玩星星游戏。','excited'];else r=['我听见啦！当前是本地规则模式，可以陪你聊天、讲笑话和计时。','happy'];response(r[0],r[1],'nod','chat')}
$('chatForm').onsubmit=e=>{e.preventDefault();const v=$('chatInput').value;$('chatInput').value='';reply(v)};document.querySelectorAll('[data-ask]').forEach(b=>b.onclick=()=>reply(b.dataset.ask));
const dialog=$('modal');let onClose=null;function modal(html){$('modalBody').innerHTML='<button class="close" id="closeModal" aria-label="关闭">×</button>'+html;if(!dialog.open)dialog.showModal();$('closeModal').onclick=()=>dialog.close();}dialog.addEventListener('close',()=>{if(onClose){const f=onClose;onClose=null;f()}});dialog.onclick=e=>{if(e.target===dialog)dialog.close()};
$('rename').onclick=()=>{if(!connected){pairModal();return}modal('<span class="kicker">MY LITTLE FRIEND</span><h3 class="modal-title">给精灵起个名字</h3><p class="modal-text">名字会同步给实体机器人。</p><form id="renameForm"><input class="modal-input" id="newName" maxlength="18" required><div class="modal-actions"><button class="primary">保存名字</button></div></form>');$('newName').value=state.name;$('renameForm').onsubmit=async e=>{e.preventDefault();const n=$('newName').value.trim();if(n&&await sync('rename',{name:n}))dialog.close()}};
function pairModal(){
  modal('<span class="kicker">GATEWAY LINK</span><h3 class="modal-title">连接 Mac mini</h3><p class="modal-text">在 Mac mini 本机打开 http://127.0.0.1:8765/pet/，点击配对查看专用密钥。手机与 Mac 连接同一可信 Wi-Fi。原云端网页存档保持独立。</p><input id="pairKey" class="modal-input" type="password" placeholder="输入桌面精灵专用密钥"><div class="modal-actions"><button id="pairConnect" class="primary">连接</button><button id="pairForget" class="secondary">断开</button></div><p id="pairInfo" class="muted"></p>');
  if(['localhost','127.0.0.1','[::1]'].includes(location.hostname)&&key){$('pairKey').value=key;$('pairKey').type='text';$('pairInfo').textContent='此密钥仅可访问宠物存档。'}
  $('pairConnect').onclick=async()=>{key=$('pairKey').value.trim();if(await connect()){dialog.close();toast('共享存档已连接')}else $('pairInfo').textContent='配对失败，请检查密钥和网络。'};
  $('pairForget').onclick=()=>{key='';sessionStorage.removeItem('mousse-pair-key');setConnection(false);dialog.close()};
}
$('settings').onclick=pairModal;$('showPayload').onclick=pairModal;$('download').onclick=()=>sync();
$('play').onclick=()=>{if(!connected){pairModal();return}if(state.energy<8){response('我的电量有点低，先让我休息一会儿吧。','sleepy','nod','play-low-energy');toast('精力不足，请先休息');return}modal('<span class="kicker">STAR CATCHER</span><h3 class="modal-title">星星收集员</h3><p class="modal-text">在 15 秒内点击亮起来的金色星星。每次成功点到都会换位置，最多赢得 40 XP！</p><div class="game-info"><span>得分 <b id="gameScore">0</b></span><span>剩余 <b id="gameTime">15</b> 秒</span></div><div id="gameGrid" class="game-grid"></div><div class="modal-actions"><button class="primary" id="gameStart">开始挑战</button></div>');
let score=0,target=-1,deadline=0,interval=null,running=false,finished=false,cell=[];const grid=$('gameGrid');for(let i=0;i<12;i++){let b=document.createElement('button');b.className='game-cell';b.textContent='✧';b.setAttribute('aria-label','星星位置 '+(i+1));b.disabled=true;b.onclick=()=>{if(!running||now()>=deadline)return;if(i===target){score++;$('gameScore').textContent=score;setTarget()}else if(score>0){score--;$('gameScore').textContent=score}};grid.append(b);cell.push(b)}
function setTarget(){let old=target;do{target=Math.floor(Math.random()*cell.length)}while(target===old);cell.forEach((b,i)=>{b.classList.toggle('target',target===i);b.textContent=target===i?'★':'✧';b.disabled=false})}
async function finish(){if(finished)return;finished=true;running=false;clearInterval(interval);cell.forEach(b=>b.disabled=true);const ok=await sync('game',{score:String(Math.min(10,score))});if($('gameStart'))$('gameStart').outerHTML='<div class="game-done">'+(ok?'挑战完成 · '+score+' 颗星星':'未保存，请检查连接')+'</div>'}
$('gameStart').onclick=()=>{if(running)return;running=true;deadline=now()+15000;$('gameStart').disabled=true;$('gameStart').textContent='挑战中…';setTarget();interval=setInterval(()=>{const rem=Math.max(0,Math.ceil((deadline-now())/1000));$('gameTime').textContent=rem;if(!rem)finish()},100)};onClose=()=>{running=false;clearInterval(interval)};
};
let robotInfo=null, robotPending=false, remoteControlKey=sessionStorage.getItem('mousse-robot-key')||'';
const robotButtons=[...document.querySelectorAll('[data-robot]')];
const isMacLocal=['localhost','127.0.0.1','[::1]'].includes(location.hostname);
$('robotSetup').hidden=!isMacLocal;
$('robotRemote').hidden=isMacLocal;
$('robotKey').value=remoteControlKey;
function robotMessage(message,error=false){$('robotResult').textContent=message;$('robotResult').classList.toggle('error',error)}
async function robotRequest(path, data){
  const res=await fetch('robot/'+path,{method:data===undefined?'GET':'POST',headers:{Authorization:'Bearer '+key,'X-Pet-Remote-Control':remoteControlKey,...(data===undefined?{}:{'Content-Type':'application/json'})},...(data===undefined?{}:{body:JSON.stringify(data)})});
  const out=await res.json();if(!res.ok||out.ok===false)throw Error(out.detail||out.error||'蓝牙请求失败');return out;
}
function robotRender(){
  const info=robotInfo||{}, armed=Boolean(info.armed), remoteReady=isMacLocal||remoteControlKey.length>15;
  $('robotStatus').textContent=armed?'● 已授权 '+Math.ceil(info.expires_in/60)+' 分钟':info.helper===false?'助手未安装':'○ 未授权';
  const enabled=connected&&armed&&remoteReady&&!robotPending&&!info.busy;
  robotButtons.forEach(b=>b.disabled=!enabled);
  $('robotScan').disabled=!connected||robotPending||armed;
  $('robotArm').disabled=!connected||robotPending||armed||!$('robotConfirm').checked||!$('robotSelect').value;
  $('robotDisarm').disabled=!connected||!(armed||robotPending||info.busy);
  $('robotLocalKey').hidden=!(isMacLocal&&armed);
  if(!armed){$('robotKeyOutput').hidden=true;$('robotKeyOutput').value=''}
}
async function robotRefresh(){
  if(!key||!connected){robotInfo=null;robotRender();return}
  try{robotInfo=await robotRequest('status');robotRender()}catch(e){robotInfo=null;robotRender()}
}
async function robotWork(fn){
  if(robotPending)return;robotPending=true;robotRender();
  try{await fn()}catch(e){robotMessage(e.message,true)}finally{robotPending=false;await robotRefresh()}
}
$('robotScan').onclick=()=>robotWork(async()=>{
  robotMessage('正在搜索原厂 Dance 蓝牙服务…');
  const r=await robotRequest('scan',{}), select=$('robotSelect');
  select.replaceChildren(new Option('请选择自己的机器人',''));
  for(const d of r.devices||[]){select.add(new Option(d.name+' · 信号 '+d.rssi+' dBm · '+d.id.slice(-6),d.id))}
  $('robotConfirm').checked=false;
  robotMessage(r.devices?.length?'已发现 '+r.devices.length+' 台；请确认设备后选择。':'未发现机器人。请在实体端打开 Dance（跳舞），关闭可能占用蓝牙的官方 App 后重试。',!r.devices?.length)
});
$('robotConfirm').onchange=robotRender;$('robotSelect').onchange=robotRender;
$('robotArm').onclick=()=>robotWork(async()=>{
  if(!$('robotConfirm').checked)return;
  robotMessage('正在连接并核对动作、表情、RGB 特征，不会移动机器人…');
  const r=await robotRequest('arm',{device_id:$('robotSelect').value});
  robotInfo=r;robotMessage('已验证 '+r.device+'；控制授权有效 30 分钟。请先试单个动作，观察实际效果。');
});
$('robotShowKey').onclick=()=>{
  if(!robotInfo?.remote_key)return;$('robotKeyOutput').value=robotInfo.remote_key;$('robotKeyOutput').hidden=!$('robotKeyOutput').hidden;
  if(!$('robotKeyOutput').hidden){$('robotKeyOutput').focus();$('robotKeyOutput').select()}
};
$('robotKeySet').onclick=()=>{remoteControlKey=$('robotKey').value.trim();sessionStorage.setItem('mousse-robot-key',remoteControlKey);robotRender();robotMessage('密钥已录入。首次控制时将验证。')};
robotButtons.forEach(b=>b.onclick=()=>robotWork(async()=>{
 robotMessage('正在向实体机器人发送「'+b.textContent.trim()+'」…');
 const r=await robotRequest('action',{action:b.dataset.robot});
 robotMessage('蓝牙已确认 '+r.writes+' 次写入。实际动作请观察机器人。');
}));
$('robotDisarm').onclick=async()=>{
 try{await robotRequest('disarm',{});remoteControlKey='';sessionStorage.removeItem('mousse-robot-key');$('robotKey').value='';robotMessage('已解除授权，后续动作不再发送。')}catch(e){robotMessage(e.message,true)}finally{await robotRefresh()}
};
robotRender();setInterval(robotRefresh,2000);

document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'&&key)sync()});
render();connect().then(ok=>{if(!ok)pairModal()});
setInterval(()=>{renderTimer();if(key)sync()},1500);
})();
