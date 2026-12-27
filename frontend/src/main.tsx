import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import "./style.css";

type Message={role:string;text:string;created_at:number};
type Shipment={awb:string;conversation_id:string;state:string;language:string;updated_at:number};
type Detail={awb:string;state:string;messages:Message[];timeline:{event:string;detail:string;created_at:number}[];operations:{kind:string;status:string}[];notifications?:{status:string;created_at:number;fetched_at:number|null}[]};
async function api(path:string, token:string, method="GET", body?:unknown) {
 const response=await fetch(path,{method,headers:{"Authorization":`Bearer ${token}`,"Content-Type":"application/json"},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok) throw new Error(`Request failed (${response.status})`);
 return response.json();
}
export function App(){
 const [view,setView]=useState<{mode:"ops"|"chat";version:number}>({mode:"ops",version:0});
 return <Session key={view.version} mode={view.mode} switchMode={mode=>setView(v=>({mode,version:v.version+1}))}/>;
}
function Session({mode,switchMode}:{mode:"ops"|"chat";switchMode:(mode:"ops"|"chat")=>void}){
 const [token,setToken]=useState(""),[credential,setCredential]=useState(""),[cid,setCid]=useState(""),[selected,setSelected]=useState(""),[text,setText]=useState(""),[items,setItems]=useState<Shipment[]>([]),[total,setTotal]=useState(0),[query,setQuery]=useState(""),[state,setState]=useState(""),[detail,setDetail]=useState<Detail|null>(null),[messages,setMessages]=useState<Message[]>([]),[error,setError]=useState(""),[busy,setBusy]=useState(false),[customerToken,setCustomerTokenRaw]=useState("");
 const selectedRef=useRef("");const viewVersion=useRef(0);const selectedVersion=viewVersion.current;
 const setCustomerToken=(value:string)=>{if(!value||(selectedRef.current===selected&&viewVersion.current===selectedVersion))setCustomerTokenRaw(value)};
 const [metrics,setMetrics]=useState<{total:number;contacted:number;customer_visits:number;resolved:number;pending_writeback:number;human_takeover:number;confirmed_reattempts:number;confirmed_rto:number;observed_shipments:number;delivered:number;rescued:number;rescued_percent:number|null;avg_resolution_seconds:number|null}|null>(null);
 const [language,setLanguage]=useState(""),[reason,setReason]=useState(""),[page,setPage]=useState(0);
 const act=async(fn:()=>Promise<void>)=>{setBusy(true);setError("");try{await fn()}catch(e){setError(e instanceof Error?e.message:"Request failed")}finally{setBusy(false)}};
 const load=async()=>{const [x,m]=await Promise.all([api(`/api/shipments?q=${encodeURIComponent(query)}&state=${encodeURIComponent(state)}&language=${encodeURIComponent(language)}&reason=${encodeURIComponent(reason)}&offset=${page*50}`,token),api('/api/metrics',token)]);setItems(x.items);setTotal(x.total);setMetrics(m)};
 const view=async(id:string)=>{const version=++viewVersion.current;selectedRef.current=id;setSelected(id);setCustomerToken("");setDetail(null);const result=await api(`/api/conversations/${encodeURIComponent(id)}`,token);if(viewVersion.current===version)setDetail(result)};
 const loadChat=async()=>{const x=await api(`/api/chat/${encodeURIComponent(cid)}`,token);setMessages(x.messages)};
 useEffect(()=>{if(!token||mode!=="ops")return;void act(load);const timer=setInterval(()=>void load().catch(()=>setError("Could not refresh cases.")),15000);return()=>clearInterval(timer)},[token,mode,language,reason,page,state,query]);
 useEffect(()=>{if(!token||mode!=="ops"||!selected)return;let active=true;const timer=setInterval(()=>void api(`/api/conversations/${encodeURIComponent(selected)}`,token).then(result=>{if(active&&selectedRef.current===selected)setDetail(result)}).catch(()=>{if(active)setError("Could not refresh shipment details.")}),15000);return()=>{active=false;clearInterval(timer)}},[token,mode,selected]);
 useEffect(()=>{if(!token||mode!=="chat"||!cid)return;void act(loadChat);const timer=setInterval(()=>void loadChat().catch(()=>setError("Could not refresh conversation.")),5000);return()=>clearInterval(timer)},[token,mode,cid]);
 return <main>
 <header><h1>Dellivery NDR Rescue</h1><p>Delivery support and operations</p></header>
 <nav><button onClick={()=>switchMode("ops")}>Operations</button><button onClick={()=>switchMode("chat")}>Customer chat</button></nav>
 {token&&mode==="ops"&&metrics&&<div className="metrics">
 <span>Cases: {metrics.total}</span><span>Chat openings recorded: {metrics.contacted}</span><span>Chat visits: {metrics.customer_visits||0}</span>
 <span>Resolved: {metrics.resolved||0}</span><span>Confirmed re-attempts: {metrics.confirmed_reattempts||0}</span><span>Confirmed RTO: {metrics.confirmed_rto||0}</span>
 <span>Pending write: {metrics.pending_writeback||0}</span><span>Takeover: {metrics.human_takeover||0}</span><span>Mean resolution: {metrics.avg_resolution_seconds==null?"—":`${Math.round(metrics.avg_resolution_seconds/60)} min`}</span>
 <span>Shipment statuses checked: {metrics.observed_shipments||0}/{metrics.total}</span><span>Observed DELIVERED: {metrics.delivered||0}</span>
 <span>DELIVERED observed after a verified intervention: {metrics.rescued||0}</span><span>Delivery-after-intervention proxy: {metrics.rescued_percent==null?"unavailable until all statuses checked":`${metrics.rescued_percent}%`}</span>
 <span>Statuses reflect their last manual refresh; the proxy is not proof of causality. Cost savings: unavailable.</span></div>}
 {token&&mode==="ops"&&<section className="controls"><select aria-label="Language filter" value={language} onChange={e=>{setPage(0);setLanguage(e.target.value)}}><option value="">All languages</option>{["en","hi","hinglish","ta"].map(x=><option key={x}>{x}</option>)}</select><select aria-label="Reason filter" value={reason} onChange={e=>{setPage(0);setReason(e.target.value)}}><option value="">All reasons</option>{["CUSTOMER_NOT_REACHABLE","ADDRESS_ISSUE","CUSTOMER_REFUSED","COD_NOT_READY","FUTURE_DELIVERY_REQUESTED"].map(x=><option key={x}>{x}</option>)}</select><button disabled={page===0} onClick={()=>setPage(page-1)}>Previous</button><span>Page {page+1}</span><button disabled={(page+1)*50>=total} onClick={()=>setPage(page+1)}>Next</button></section>}
 {token&&mode==="ops"&&detail&&<button onClick={()=>void act(async()=>{await api(`/api/conversations/${selected}/refresh-tms`,token,"POST");await view(selected);await load()})}>Refresh TMS status and timeline</button>}
 {token&&mode==="ops"&&detail&&<p>Chat notifications: {(detail.notifications||[]).filter(n=>n.status==="available").length} available, {(detail.notifications||[]).filter(n=>n.status==="fetched").length} fetched by chat, {(detail.notifications||[]).filter(n=>n.status==="legacy_unknown").length} older with unknown status. Fetching does not prove a person read them.</p>}
 {!token?<section><h2>{mode==="ops"?"Operator access":"Open your conversation"}</h2>{mode==="chat"&&<input aria-label="Conversation ID" placeholder="Conversation ID" value={cid} onChange={e=>setCid(e.target.value)}/>}<input type="password" aria-label="Access token" placeholder="Access token" value={credential} onChange={e=>setCredential(e.target.value)}/><button
  disabled={
    !credential.trim() ||
    (mode === "chat" && !cid.trim())
  }
  onClick={() => {
    setCid(cid.trim());
    setToken(credential.trim());
    setCredential("");
  }}
>
  Continue
</button></section>:mode==="ops"?<><section className="controls"><input aria-label="AWB search" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Search AWB"/><select value={state} onChange={e=>setState(e.target.value)}><option value="">All statuses</option>{["awaiting_response","collecting_information","awaiting_confirmation","writeback_pending","resolved","human_takeover","opted_out"].map(s=><option key={s}>{s}</option>)}</select><button onClick={()=>void act(load)}>Search</button></section><p>Matching cases: {total}. Scheduled re-attempts are not confirmed deliveries.</p><table><thead><tr><th>AWB</th><th>Status</th><th>Language</th></tr></thead><tbody>{items.map(x=><tr key={x.conversation_id} onClick={()=>void act(()=>view(x.conversation_id))}><td><button>{x.awb}</button></td><td>{x.state}</td><td>{x.language}</td></tr>)}</tbody></table>{detail&&<section><h2>{detail.awb} · {detail.state}</h2><div className="controls"><button onClick={()=>void act(async()=>{await api(`/api/conversations/${selected}/takeover`,token,"POST");await view(selected)})}>Take over</button><button onClick={()=>void act(async()=>{await api(`/api/conversations/${selected}/resume`,token,"POST");await view(selected)})}>Resume</button><button onClick={()=>void act(async()=>{await api(`/api/conversations/${selected}/reconcile`,token,"POST");await view(selected)})}>Check write-back</button><button onClick={()=>void act(async()=>setCustomerToken((await api(`/api/conversations/${selected}/customer-token`,token,"POST")).token))}>Create customer access</button></div>{customerToken&&<p>Share securely: conversation ID {selected}, access token <code>{customerToken}</code></p>}<Chat messages={detail.messages}/>{detail.state==="human_takeover"&&<form onSubmit={e=>{e.preventDefault();void act(async()=>{await api(`/api/conversations/${selected}/manual-message`,token,"POST",{text});setText("");await view(selected)})}}><input value={text} onChange={e=>setText(e.target.value)} placeholder="Operator message"/><button disabled={busy||!text.trim()}>Send</button></form>}<h3>Write-back</h3>{detail.operations.map((o,i)=><p key={i}>{o.kind}: {o.status}</p>)}<h3>Timeline</h3>{detail.timeline.map((e,i)=><p key={i}>{new Date(e.created_at*1000).toLocaleString()} · {e.event} · {e.detail}</p>)}</section>}</>:<section><button onClick={()=>void act(loadChat)}>Load conversation</button><Chat messages={messages}/><form onSubmit={e=>{e.preventDefault();void act(async()=>{await api(`/api/chat/${encodeURIComponent(cid)}/messages`,token,"POST",{text});setText("");await loadChat()})}}><input value={text} onChange={e=>setText(e.target.value)} placeholder="Type a message"/><button disabled={busy||!text.trim()}>Send</button></form></section>}{error&&<p className="error" role="alert">{error}</p>}{busy&&<p>Working…</p>}</main>
}
function Chat({messages}:{messages:Message[]}){return <div className="chat">{messages.map((m,i)=><div className={`bubble ${m.role}`} key={i}><small>{m.role} · {new Date(m.created_at*1000).toLocaleString()}</small><p>{m.text}</p></div>)}</div>}
const root=document.getElementById("root");
if(root)createRoot(root).render(<App/>);
