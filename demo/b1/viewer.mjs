import {Keys} from "./keys.mjs"

const mode = location.search.slice(1)
const token = location.hash.slice(1)
if(mode==="observe") document.querySelector("#trial").textContent="VIEW ONLY"
history.replaceState(null, "", location.pathname + location.search)
const canvas = document.querySelector("canvas")
const output = document.querySelector("output")
const views = [...document.querySelectorAll("section > div canvas")]
const map = document.querySelector("#map")
const status = document.querySelector("#status")
const retryButton=document.querySelector("#retry")
const restartButton=document.querySelector("#restart")
restartButton.hidden=mode!=="loaded"
let endSession, busy=false
function lockButtons(value) {
  busy=value
  retryButton.disabled=restartButton.disabled=value
}
function reconnect(restart){
  if(busy)return
  lockButtons(true)
  endSession?.("reconnect")
  startSession(restart,true)
}
retryButton.onclick=()=>reconnect(false)
restartButton.onclick=()=>reconnect(true)
document.querySelector("section").onclick=()=>canvas.focus()
startSession(false,false)

async function startSession(restart,retry){
lockButtons(true)
const controller=new AbortController()
const options={signal:controller.signal}
let timer,limit=false
endSession=stop
const telemetry = new Map()
let nav
const offsets = [[0,0,2],[2,0,1],[2,1,1],[0,2,1],[1,2,1],[2,2,1]]

const keys = new Keys()
const pending = new Map()
const clock = () => performance.now()
let linked = false, stage = "connection"
let decoder, echo, video, sid, lease, seq = 0, frame = 0, stopped = false
let lastLease = clock(), lastPaint = clock(), lastSend = 0
const mock = mode === "mock"
output.hidden = !mock
if (!["mock","loaded","observe"].includes(mode) || !/^[a-f0-9]{64}$/.test(token))
  {status.textContent="REOPEN VIA LAUNCH COMMAND";throw Error("Invalid launch parameters")}

function stop(reason) {
  if (stopped) return
  stopped = true
  clearInterval(timer)
  controller.abort()
  lockButtons(false)
  keys.clear()
  for (const c of [...views,map]) c.getContext("2d").clearRect(0,0,c.width,c.height)
  status.textContent = "DISCONNECTED · " + (frame ? reason : stage).toUpperCase()
  status.className = ""
  document.querySelector("#speed").textContent = "—"
  showControls()
  document.querySelector("#focus").textContent = ""
  document.querySelectorAll("kbd").forEach(k=>k.className="")
  if (mock) output.value = "Disconnected"
  console.info(JSON.stringify({reason,sid,at:clock(),unmatched:[...pending.keys()]}))
  echo?.close()
  if (decoder && decoder.state !== "closed") decoder.close()
  video?.close()
}

function ready() {
  return !stopped && lease && (mock || linked)
}

function send(event,key="",at=clock()) {
  if (!ready()) return
  const sent = clock()
  if (sent-lastLease > 600 || (!mock && sent-lastPaint > 1000) ||
      echo.readyState !== 1 || echo.bufferedAmount > 16384 || pending.size >= 64)
    return stop("stale")
  lastSend = sent
  pending.set(++seq,sent)
  echo.send(JSON.stringify({sid,lease,seq,keys:keys.state(),event,key,at,sent}))
}

function reset(reason) {
  keys.clear()
  send(reason)
}

function keyboard(e) {
  if (limit || !ready() || document.activeElement !== canvas || !document.hasFocus()) return
  const key = e.code === "Space" ? "Space" : /^Key[WASDXR]$/.test(e.code) ? e.code.slice(-1) : ""
  if (key) e.preventDefault()
  if (keys.expire(clock())) send("expired")
  const event = keys.event(e.code,e.type==="keydown",e.repeat,clock())
  send(event,key,e.timeStamp)
}

if (mode !== "observe") {
  canvas.addEventListener("keydown",keyboard,options)
  canvas.addEventListener("keyup",keyboard,options)
  canvas.addEventListener("blur",()=>reset("blur"),options)
  canvas.addEventListener("focus",()=>reset("focus"),options)
  window.addEventListener("blur",()=>reset("blur"),options)
  document.addEventListener("visibilitychange",()=>{if (document.hidden) reset("hidden")},options)
}
window.addEventListener("pagehide",()=>{
  if (sid && echo.readyState === 1) echo.send(JSON.stringify({end:sid}))
  stop("pagehide")
},options)

function socket(path,port) {
  const ws = new WebSocket("ws://127.0.0.1:"+port+path)
  ws.onopen = ()=>ws.send(JSON.stringify({token,mode,sid,retry,restart}))
  ws.onclose = ws.onerror = ()=>stop(path)
  return ws
}

const refresh = ()=>new Promise(resolve=>requestAnimationFrame(resolve))
async function present(image,id,w,h) {
  stage = "drawing"
  try {
    await refresh()
    if (stopped) return
    const dash = telemetry.get(id)
    if (!dash) throw Error("Missing dashboard")
    telemetry.delete(id)
    views.forEach((c,i)=>{
      const [x,y,size] = offsets[i], cw=w/3*size, ch=h/3*size
      if(c.width!==cw || c.height!==ch){c.width=cw;c.height=ch}
      c.getContext("2d").drawImage(image,x*w/3,y*h/3,cw,ch,0,0,cw,ch)
    })
    drawDashboard(...dash)
  } finally { image.close() }
  await refresh()
  if (stopped) return
  if (id !== frame+1) return stop("frame order")
  frame = id
  lastPaint = clock()
  video.send(JSON.stringify({frame,w,h,paint:lastPaint,wall:Date.now()}))
  if (frame === 1 && mode === "observe") canvas.focus()
}

function startVideo() {
  video = socket("/video",Number(location.port)+1)
  video.binaryType = "arraybuffer"
  video.onmessage = async ({data})=>{
    if(stopped)return
    try {
      if (typeof data === "string") {
        const msg = JSON.parse(data)
        if(msg.navigation){nav=prepareMap(msg.navigation);return}
        if(msg.dash){telemetry.set(msg.id,msg.dash);return}
        const {w,h,codec} = msg
        stage = "decoder setup"
        const opts = {codec,codedWidth:w,codedHeight:h,optimizeForLatency:true,
                      hardwareAcceleration:"prefer-software"}
        if (!(await VideoDecoder.isConfigSupported(opts)).supported) throw Error("codec")
        if (stopped) return
        decoder = new VideoDecoder({
          error:()=>stop("decoder"),
          output:image=>present(image,image.timestamp,image.displayWidth,image.displayHeight)
            .catch(()=>stop("display"))
        })
        decoder.configure(opts)
        status.textContent = "WAITING FOR VIDEO"
        stage = "receiving video"
        video.send(JSON.stringify({ready:h}))
      } else if (decoder) {
        const view = new DataView(data)
        stage = "decoding packet "+view.getUint32(0)
        decoder.decode(new EncodedVideoChunk({timestamp:view.getUint32(0),
          type:view.getUint8(4) ? "key" : "delta",data:new Uint8Array(data,5)}))
      } else {
        const bitmap = await createImageBitmap(new Blob([data],{type:"image/jpeg"}))
        await present(bitmap,frame+1,bitmap.width,bitmap.height)
      }
    } catch { stop("decode") }
  }
}

while (document.hidden) {
  status.textContent = "WAITING FOR VISIBLE TAB"
  await new Promise(resolve=>document.addEventListener("visibilitychange",resolve,{once:true}))
}
lastLease = lastPaint = clock()
status.textContent = restart ? "RESETTING VEHICLE" : "CONNECTING"
if (mode === "observe") startVideo()
else {
  echo = socket("/echo",location.port)
  echo.onmessage = ({data})=>{
    if(stopped)return
    const msg = JSON.parse(data)
    if(msg.trial)document.querySelector("#trial").textContent="TRIAL "+msg.trial
    limit=!!msg.limit
    if (msg.lease) {
      lease = msg.lease
      lastLease = clock()
      if (msg.ready && !linked) { linked = true; canvas.focus() }
      if (!sid) {
        sid = msg.sid
        if (mock) { output.value = "Ready"; canvas.focus() }
        else startVideo()
      }
      return
    }
    if (msg.sid !== sid || !pending.delete(msg.seq) || msg.status !== "ok")
      return stop("invalid echo")
    echo.send(JSON.stringify({receipt:msg.seq,received:clock()}))
    if (mock) output.value = (keys.state() || "Idle")+" · ACK "+msg.seq
  }
}

timer=setInterval(()=>{
  if (stopped) return
  const t = clock()
  if ((!mock && t-lastPaint > (frame ? 1000 : 12000)) ||
      (echo && t-lastLease > (lease ? 600 : 10000)) ||
      t-pending.values().next().value > 1000) return stop("timeout")
  if (!ready()) return
  if (keys.expire(t)) send("expired")
  else if (t-lastSend >= 150) send(keys.state() ? "state" : "idle")
},50)

function drawDashboard(x,y,yaw,speed,gas,brake,steer,pedal,wheel,left,phase) {
  const active = phase === "active"
  const stopped = {emergency:"Emergency stop",timeout:"Timed out",speed:"Speed limit"}[phase]
  const direction = wheel < 0 ? "L " : wheel > 0 ? "R " : ""
  document.querySelector("#target").textContent = active ? (left == null ? "Target · Hold" : `Target · ${left.toFixed(1)} s`) : stopped || "Parked"
  document.querySelector("#detail").textContent = active
    ? `${pedal < 0 ? "B" : "T"} ${Math.abs(pedal)}% · ${direction || "Steer "}${Math.abs(wheel)}%`
    : stopped ? "Restart trial" : mode === "observe" ? "View only" : "Tap W to start"
  if(busy)lockButtons(false)
  status.className = limit ? "limit" : "live"
  status.textContent = limit ? "SPEED LIMIT · RESTART TRIAL" : mode==="observe" ? "● OBSERVE" : "● LIVE"
  document.querySelector("#speed").textContent = speed.toFixed(1)
  showControls(gas,brake,steer)
  document.querySelector("#focus").textContent = mode==="observe" ? "View only" :
    ready() && document.hasFocus() && document.activeElement===canvas ? "Keyboard active" : "Click to focus"
  document.querySelectorAll("kbd").forEach(k=>k.classList.toggle("on",keys.state().includes(k.textContent)))
  drawMap(map,nav,x,y,yaw)
}
}

// CARLA XY is y-down. Rotate the initial heading to the top of the map.
function prepareMap({roads,route,turns,exits}) {
  const distance=[0]
  for(let i=1;i<route.length;i++){
    const [x,y]=route[i], [a,b]=route[i-1]
    distance.push(distance[i-1]+Math.hypot(x-a,y-b))
  }
  function heading(i,j) {
    return Math.atan2(route[j][1]-route[i][1],route[j][0]-route[i][0])
  }
  const rotation=-Math.PI/2-heading(0,Math.min(5,route.length-1))
  const c=Math.cos(rotation),s=Math.sin(rotation)
  const rotate=([x,y])=>[x*c-y*s,x*s+y*c]
  const xy=route.map(rotate),xs=xy.map(p=>p[0]),ys=xy.map(p=>p[1])
  const cx=(Math.max(...xs)+Math.min(...xs))/2,cy=(Math.max(...ys)+Math.min(...ys))/2
  const scale=Math.min(270/Math.max(1,Math.max(...ys)-Math.min(...ys)),1000/Math.max(1,Math.max(...xs)-Math.min(...xs)))
  const project=p=>{const [x,y]=rotate(p);return [960+(x-cx)*scale,200+(y-cy)*scale]}
  const road=new Path2D()
  for(const path of roads){
    road.moveTo(...project(path[0]))
    for(const p of path)road.lineTo(...project(p))
  }
  const bends=turns.map((i,k)=>{
    const j=exits[k]
    const incoming=heading(Math.max(0,i-5),i)
    const outgoing=heading(j,Math.min(j+5,route.length-1))
    const delta=outgoing-incoming
    const angle=Math.atan2(Math.sin(delta),Math.cos(delta))
    return [distance[i],distance[j],Math.sign(angle)]
  })
  return {distance,route,bends,project,scale,road,rotation}
}

function drawMap(map,nav,x,y,yaw){
  const {distance,route,bends,project,scale,road}=nav
  let nearest=Infinity,index=0,along=0,foot
  for(let i=1;i<route.length;i++){
    const [a,b]=route[i-1],dx=route[i][0]-a,dy=route[i][1]-b
    const t=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)))
    const p=a+t*dx,q=b+t*dy,d=Math.hypot(x-p,y-q)
    if(d<nearest){
      nearest=d;index=i;foot=[p,q]
      along=distance[i-1]+t*(distance[i]-distance[i-1])
    }
  }
  const A=route[0],B=route.at(-1),remaining=distance.at(-1)-along
  const endDistance=Math.hypot(x-B[0],y-B[1])
  const bend=bends.find(([,end])=>end>along)
  const lost=nearest>5,near=endDistance<2.5
  const meter=n=>Math.max(1,Math.round(n))+" m"
  const g=map.getContext("2d")
  if(map.width!==1578){map.width=1578;map.height=400}
  g.save()
  g.fillStyle="#dfe9ed";g.fillRect(0,0,1578,400)
  g.lineJoin=g.lineCap="round"
  function stroke(path,color,width){
    g.strokeStyle=color;g.lineWidth=width;g.stroke(path)
  }
  function text(str,x,y,size,color,align="left"){
    g.textAlign=align;g.font="650 "+size+"px system-ui";g.fillStyle=color;g.fillText(str,x,y)
  }
  function dot(x,y,r,color){
    g.beginPath();g.arc(x,y,r,0,Math.PI*2);g.fillStyle=color;g.fill()
  }
  stroke(road,"#bfcfd9",5*scale)
  stroke(road,"#fcfdfd",4.1*scale)
  function trace(points,color,edge){
    const path=new Path2D()
    path.moveTo(...project(points[0]))
    for(const p of points)path.lineTo(...project(p))
    stroke(path,edge,20);stroke(path,color,13)
  }
  trace([...route.slice(0,index),foot],"#a4b6c8","#7c93ac")
  trace([foot,...route.slice(index)],"#388aff","#1557c5")
  for(const [p,label,color,side] of [[A,"A","#078267",-1],[B,"B","#d44143",project(B)[0]<project(A)[0]?-1:1]]){
    const [a,b]=project(p)
    dot(a,b,13,"white");dot(a,b,9,color)
    dot(a+side*58,b,29,"white");dot(a+side*58,b,25,color)
    text(label,a+side*58,b+11,32,"white","center")
  }
  const [vx,vy]=project([x,y])
  g.save()
  g.translate(vx,vy);g.rotate(yaw*Math.PI/180+nav.rotation)
  dot(0,0,40,"#287bfc35")
  g.beginPath();g.moveTo(29,0);g.lineTo(-21,20);g.lineTo(-12,0);g.lineTo(-21,-20);g.closePath()
  g.strokeStyle="white";g.lineWidth=10;g.stroke();g.fillStyle="#125ae3";g.fill()
  g.restore()
  g.fillStyle="#102b38";g.fillRect(0,0,342,400)
  g.fillStyle="#087963";g.beginPath();g.roundRect(20,78,302,190,23);g.fill()
  const turn=bend&&!lost&&!near
  if(turn){
    g.save()
    if(bend[2]<0){g.translate(181,0);g.scale(-1,1)}
    g.beginPath();g.moveTo(65,174);g.lineTo(65,146);g.quadraticCurveTo(65,129,82,129)
    g.lineTo(116,129);g.moveTo(97,110);g.lineTo(116,129);g.lineTo(97,148)
    g.strokeStyle="white";g.lineWidth=11;g.stroke();g.restore()
  }
  text(lost?"Off route":near?"Near B":turn?(along>=bend[0]?meter(bend[1]-along):meter(bend[0]-along)):meter(endDistance),
       turn?148:43,163,turn?51:47,"white")
  text(lost?"Check map":near?"Destination":turn?(along>=bend[0]?"To exit" : bend[2]<0?"Left turn":"Right turn"):"To B",43,235,39,"white")
  text(lost?"Route paused":near?"Within 3 m":meter(remaining)+" left",29,332,36,"#e5f4fa")
  g.fillStyle="#456372";g.fillRect(30,359,280,10)
  if(!lost){g.fillStyle="#61ebc6";g.fillRect(30,359,280*along/distance.at(-1),10)}
  g.restore()
}

function showControls(gas,brake,steer) {
  for(const [id,value] of Object.entries({gas,brake,steer})){
    const valid=Number.isFinite(value)
    const pct=valid ? Math.round(100*Math.abs(value)) : 0
    const bar=document.getElementById(id)
    const wheel=id==="steer"
    bar.style.width=(wheel ? pct/2 : pct)+"%"
    if(wheel)bar.style.left=(value<0 ? 50-pct/2 : 50)+"%"
    const side=wheel && pct ? (value<0 ? "L " : "R ") : ""
    document.getElementById(id+"Text").textContent=valid ? side+pct+"%" : "—"
  }
}
