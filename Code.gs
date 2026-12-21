// Standalone Google Apps Script. Dedicated private Telegram bot only.
function props(){return PropertiesService.getScriptProperties()}
function api(method,payload){
  const token=props().getProperty("BOT_TOKEN");
  if(!token)throw Error("BOT_TOKEN 누락");
  let r;
  try{
    r=JSON.parse(UrlFetchApp.fetch("https://api.telegram.org/bot"+token+"/"+method,
      {method:"post",contentType:"application/json",payload:JSON.stringify(payload),muteHttpExceptions:true}).getContentText());
  }catch(e){throw Error("Telegram 연결 실패")}
  if(!r.ok)throw Error("Telegram 설정 또는 연결 오류");
  return r.result;
}
let sent=false;
function send(text){if(sent)Utilities.sleep(1100);sent=true;api("sendMessage",{chat_id:props().getProperty("OWNER"),text:text})}
function install(){
  const p=props();
  if(!p.getProperty("OWNER")){
    const pin=p.getProperty("PAIR_CODE");
    if(!pin||!/^[A-Za-z0-9]{16,64}$/.test(pin))throw Error("PAIR_CODE 영문·숫자 16~64자 설정");
    const a=api("getUpdates",{limit:100}).filter(x=>x.message&&x.message.chat.type==="private"&&x.message.text==="/pair "+pin);
    if(a.length!==1)throw Error("봇에 /pair 와 새 설정 코드를 한 번만 보내고 다시 실행하세요");
    p.setProperties({OWNER:String(a[0].message.chat.id),OFFSET:String(a[0].update_id+1)});
    p.deleteProperty("PAIR_CODE");
  }
  send("연결 테스트 성공 · /watch 명령으로 후보를 등록하세요. /status 확인 · /stop 해제");
  uninstall();
  ScriptApp.newTrigger("tick").timeBased().everyMinutes(5).create();
}
function uninstall(){
  ScriptApp.getProjectTriggers().filter(t=>t.getHandlerFunction()==="tick").forEach(t=>ScriptApp.deleteTrigger(t));
}
function clock(now){return Utilities.formatDate(new Date(now),"Asia/Seoul","yyyyMMdd HHmm").split(" ")}
function parseWatch(text,now){
  const [cmd,date,start,end,m,...rows]=text.trim().split(/\s+/);
  const [today,hm]=clock(now);
  const dt=Date.parse(date?.slice(0,4)+"-"+date?.slice(4,6)+"-"+date?.slice(6,8)+"T00:00:00+09:00");
  if(cmd!=="/watch"||!/^\d{8}$/.test(date)||!Number.isFinite(dt)||clock(dt)[0]!==date||date<today||dt>now+15*86400000||
     !/^(09|10)00$/.test(start)||!/^1[56]30$/.test(end)||date===today&&hm>=end||!(+m>=1&&+m<=4)||!rows.length||rows.length>30)throw Error("invalid");
  const names=new Set();
  const list=rows.map(r=>{
    const [code,name,p,v]=r.split(",");
    if(!/^[0-9][A-Z0-9]{5}$/.test(code)||!name||!/^[가-힣A-Za-z0-9]{1,16}$/.test(name)||names.has(code)||!(+p>0&&+p<1e10&&+v>0&&+v<1e13))throw Error("row");
    names.add(code);
    return {code,name,p:+p,v:+v};
  });
  return {date,start,end,m:+m,list};
}
function quote(s){
  try{
    const url="https://polling.finance.naver.com/api/realtime/domestic/stock/"+s.code;
    const r=UrlFetchApp.fetch(url,{muteHttpExceptions:true});
    if(r.getResponseCode()!==200)return null;
    return JSON.parse(r.getContentText()).datas[0];
  }catch(e){return null}
}
function evaluate(w,s,q,now){
  const time=Date.parse(q?.localTradedAt);
  const val=x=>Number(String(x).replace(/,/g,""));
  const px=val(q?.closePrice),vol=val(q?.accumulatedTradingVolume);
  if(!q||String(q.itemCode||q.stockCode||q.code)!==s.code||q.marketStatus!=="OPEN"||
     !Number.isFinite(time)||now-time>300000||time>now+15000||clock(time)[0]!==w.date||clock(time)[1]<w.start||
     !(px>0&&vol>0)||!Number.isFinite(px+vol))return null;
  const tags=[];
  if(px>s.p&&!s.failed){
    if(!s.hit){s.hit=true;tags.push("피벗 초과 관측")}
    if(!s.volume&&vol>=s.v*w.m){s.volume=true;tags.push("거래량 충족")}
  }else if(s.hit&&!s.failed&&px<=s.p){s.failed=true;tags.push("피벗 이하 복귀")}
  return tags.length?s.name+" "+s.code+" · "+tags.join(" / ")+"\n"+clock(time)[1]+" KST · "+px+"원 / 피벗 "+s.p+"원 · 누적 "+(vol/s.v).toFixed(2)+"배":"";
}
function inspect(w,now,fetchQuote){
  const [day,hm]=clock(now);
  if(day!==w.date||hm<w.start||hm>=w.end)return [];
  let failures=0;const alerts=[];
  for(const s of w.list){
    const msg=evaluate(w,s,fetchQuote(s),now);
    if(msg===null)failures++;
    else if(msg)alerts.push(msg);
  }
  w.last=hm;w.bad=failures;
  w.streak=failures?(w.streak||0)+1:0;
  if(w.streak>=2&&!w.warned){alerts.push("시세 지연·누락 "+failures+"/"+w.list.length+"개 · 신호 누락 가능");w.warned=true}
  if(!failures&&w.warned){alerts.push("시세 수신 복구");w.warned=false}
  return alerts;
}
function tick(){
  const lock=LockService.getScriptLock();
  if(!lock.tryLock(500))return;
  try{
    const p=props(),owner=p.getProperty("OWNER");
    if(!owner)throw Error("install 먼저 실행");
    let w=JSON.parse(p.getProperty("WATCH")||"null");
    const now=Date.now();
    for(const u of api("getUpdates",{offset:Number(p.getProperty("OFFSET")||0),limit:30,timeout:0})){
      const msg=u.message;
      if(msg&&msg.chat.type==="private"&&String(msg.chat.id)===owner){
        const t=(msg.text||"").trim();
        if(t==="/stop"){w=null;p.deleteProperty("WATCH");send("감시 해제 완료")}
        else if(t==="/check"){
          const s={code:"005930"},q=quote(s);
          if(!q||String(q.itemCode||q.stockCode||q.code)!==s.code||!q.localTradedAt||!q.closePrice)send("시세 연결 실패 또는 형식 변경 · 감시 작동을 보장할 수 없습니다.");
          else send("시세 연결 확인 · 삼성전자 005930 · "+q.closePrice+"원 · "+q.localTradedAt+" · "+q.marketStatus+" (연결 테스트)");
        }
        else if(t==="/status")send(w?w.date+" · "+w.list.length+"종목 · 마지막 확인 "+(w.last||"대기")+" · 누락 "+(w.bad||0):"감시 목록 없음");
        else if(t.startsWith("/watch ")){
          let next;
          try{next=parseWatch(t,now)}catch(e){send("등록 실패 · 날짜, 코드, 명령 전체 복사 여부 확인. 기존 목록 유지")}
          if(next){
            for(const s of next.list){
              const prev=w&&w.date===next.date&&w.list.find(x=>x.code===s.code&&x.p===s.p);
              if(prev)Object.assign(s,{hit:prev.hit,volume:prev.volume,failed:prev.failed});
            }
            w=next;p.setProperty("WATCH",JSON.stringify(w));
            send(w.date+" 감시 등록 완료 · "+w.list.length+"종목\n"+w.list.map(s=>s.name+" "+s.p).join(" / "));
          }
        }
      }
      p.setProperty("OFFSET",String(u.update_id+1));
    }
    if(!w)return;
    const [day,hm]=clock(now);
    if(day>w.date||day===w.date&&hm>=w.end){
      send(w.date+" 감시 종료 · 초과 관측 "+w.list.filter(s=>s.hit).length+" · 거래량 충족 "+w.list.filter(s=>s.volume).length+" · 복귀 "+w.list.filter(s=>s.failed).length+" · 다음 목록을 등록하세요.");
      p.deleteProperty("WATCH");return;
    }
    const alerts=inspect(w,now,quote);
    if(alerts.length)send("장중 잠정 · "+day+"\n"+alerts.join("\n\n"));
    p.setProperty("WATCH",JSON.stringify(w));
  }finally{lock.releaseLock()}
}
