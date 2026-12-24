"use client";
import {useEffect,useState} from "react";
import {API,approveResearch,createResearch,getResearch} from "@/lib/api";

type Ev={type?:string;node?:string;status?:string;message?:string;report?:string};
export default function Home(){
 const [question,setQuestion]=useState("Analyse the eligibility, financial requirements, deadlines and risks in this tender. Identify what needs independent verification.");
 const [scope,setScope]=useState("India");
 const [jobId,setJobId]=useState("");
 const [status,setStatus]=useState("idle");
 const [events,setEvents]=useState<Ev[]>([]);
 const [plan,setPlan]=useState<string[]>([]);
 const [report,setReport]=useState("");
 const [error,setError]=useState("");
 const [busy,setBusy]=useState(false);

 async function start(){
  setBusy(true);setError("");setEvents([]);setReport("");setPlan([]);
  try{const data=await createResearch(question,scope);setJobId(data.research_id);setStatus(data.status);}
  catch(e){setError(String(e));setBusy(false);}
 }
 useEffect(()=>{
  if(!jobId)return;
  let alive=true;
  const source=new EventSource(`${API}/api/research/${jobId}/events`);
  source.onmessage=(msg)=>{if(!alive)return;try{const ev=JSON.parse(msg.data) as Ev;setEvents(old=>[...old,ev]);if(ev.status)setStatus(ev.status);if(ev.report)setReport(ev.report);if(ev.status==="awaiting_approval"){getResearch(jobId).then(d=>{if(alive)setPlan(d.plan||[])});}if(ev.status==="completed"||ev.status==="failed"||ev.status==="cancelled"){getResearch(jobId).then(d=>{if(alive){setReport(d.report||"");setStatus(d.status);setBusy(false)}});source.close();}}catch{}};
  source.onerror=()=>{if(alive){getResearch(jobId).then(d=>{if(alive){setStatus(d.status);setReport(d.report||"");if(["completed","failed","cancelled"].includes(d.status)){source.close();setBusy(false)}}}).catch(()=>{});}};
  return()=>{alive=false;source.close()};
 },[jobId]);
 async function approve(){try{setBusy(true);await approveResearch(jobId,plan);setStatus("running");}catch(e){setError(String(e));setBusy(false)}}
 return <main className="shell">
  <div className="row"><span className="pill">AUTONOMOUS RESEARCH</span><span className="pill">EVIDENCE-FIRST AI</span></div>
  <h1 style={{fontSize:42,marginBottom:4}}>Evidentra</h1>
  <p className="muted">Investigate complex questions. Inspect evidence. Keep humans in control.</p>
  <div className="grid">
   <section className="panel">
    <h2>Start a research investigation</h2>
    <label>Research question</label>
    <textarea className="input" rows={6} value={question} onChange={e=>setQuestion(e.target.value)}/>
    <label>Geographic / policy scope</label>
    <input className="input" value={scope} onChange={e=>setScope(e.target.value)}/>
    <button className="btn" disabled={busy||question.trim().length<12} onClick={start}>{busy?"Research running…":"Start autonomous research"}</button>
    {error&&<p style={{color:"#ff9d9d"}}>{error}</p>}
    {jobId&&<p className="muted">Job: {jobId}</p>}
   </section>
   <section className="panel">
    <h2>Agent execution</h2><div className="row"><span className="pill">Status: {status}</span></div>
    {events.length===0?<p className="muted">Agent events will appear here.</p>:events.map((e,i)=><div className="event" key={i}><b>{e.node||e.type||"event"}</b><div className="muted">{e.message||e.status}</div></div>)}
   </section>
  </div>
  {status==="awaiting_approval"&&<section className="panel">
   <h2>Human approval required</h2><p className="muted">Review or edit the agent's research questions before allowing it to continue.</p>
   {plan.map((p,i)=><textarea className="input" rows={2} key={i} value={p} onChange={e=>setPlan(old=>old.map((v,j)=>j===i?e.target.value:v))}/>)}
   <div className="row"><button className="btn" onClick={()=>setPlan(old=>[...old,"Check the latest official primary-source publication and its effective date."])}>Add research question</button><button className="btn" onClick={approve}>Approve and continue</button></div>
  </section>}
  {report&&<section className="panel"><h2>Research report</h2><article className="report">{report}</article></section>}
  <p className="muted" style={{fontSize:12}}>Research output is a decision-support draft. Verify primary sources and obtain qualified professional review for legal, financial or procurement decisions.</p>
 </main>;
}
