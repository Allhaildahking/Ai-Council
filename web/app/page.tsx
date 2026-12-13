"use client";

import { useEffect, useRef, useState } from "react";
import { authClient } from "../lib/auth/client";
import type { ReactNode } from "react";
import { Activity, ArrowDown, ArrowUpRight, Check, ChevronDown, Globe, Menu, MessageSquare, Pause, Plus, Scale, ShieldCheck, SendHorizontal, Sparkles, Square, Users, X } from "lucide-react";

type CouncilMessage = { type: string; model_name?: string; model_id?: string; content?: string; error?: string; round?: number; models?: string[]; served_model?: string; used_fallback?: boolean; usage?: {prompt_tokens?:number;completion_tokens?:number;total_tokens?:number;reasoning_tokens?:number}; transcript_truncated?: boolean; sources?: {title:string;url:string;snippet?:string}[] };
type Provider = { id: string; name: string; model: string; vendor?: string };
type BYOKProvider = { id: string; vendor: string; name: string; model: string; api_key: string; account_id?: string };
type SavedSession = { id: string; title: string; prompt: string; mode: string; updatedAt: string; messages: CouncilMessage[]; version?: number; rounds?: number; status?: string };

const STORED_EVENT_TYPES = new Set(["user_prompt","message","round_summary","synthesis","provider_error","summary_error","session_error","session_stopped","web_sources"]);
function toStoredTranscript(messages: CouncilMessage[]) {
  const allEvents=messages.filter(message => STORED_EVENT_TYPES.has(message.type));
  const stored=allEvents.slice(-100).map(message => {
    const { type, content, error, ...metadata } = message;
    const role = type === "user_prompt" ? "user" : "assistant";
    const storedContent = (content || error || (type === "web_sources" ? "Web sources" : type === "session_stopped" ? "Session stopped" : type)).trim();
    return { role, content: storedContent, type, metadata: { ...metadata, ...(error ? { error } : {}) } };
  });
  const encoder=new TextEncoder();
  while(stored.length>1 && encoder.encode(JSON.stringify(stored)).byteLength>220000) stored.shift();
  if(stored.length<allEvents.length && stored.length){
    stored[0]={...stored[0],metadata:{...stored[0].metadata,transcript_truncated:true}};
  }
  return stored;
}
function fromStoredTranscript(transcript: Array<{role:string;content:string;type?:string;metadata?:Record<string,unknown>}>, status?: string): CouncilMessage[] {
  const restored = transcript.map(item => ({
    ...(item.metadata || {}),
    type: item.type || (item.role === "user" ? "user_prompt" : "message"),
    content: item.content,
  })) as CouncilMessage[];
  if (restored.length && status === "completed" && restored[restored.length - 1]?.type !== "session_finished") restored.push({ type: "session_finished" });
  else if (restored.length && ["interrupted","active"].includes(status || "") && restored[restored.length - 1]?.type !== "session_stopped") restored.push({ type: "session_stopped" });
  return restored;
}

const STARTER_PROMPTS = ["Stress-test a SaaS business model", "Debate monolith vs. microservices", "Analyze structural risks across crypto markets"] as const;
const providerTone = (provider?: Pick<Provider, "id" | "name">) => { const key = `${provider?.id || ""} ${provider?.name || ""}`.toLowerCase(); if (key.includes("groq") || key.includes("gpt") || key.includes("openai")) return "tone-openai"; if (key.includes("gemini") || key.includes("google")) return "tone-google"; if (key.includes("llama") || key.includes("meta") || key.includes("cloudflare")) return "tone-meta"; if (key.includes("muse") || key.includes("openrouter")) return "tone-muse"; return "tone-default"; };
const modelLabel = (model?: string, fallback?: string) => { const value=(model||fallback||"").trim(); const known:Record<string,string>={"openai/gpt-oss-20b":"GPT OSS 20B","gemini-3.1-flash-lite":"Gemini 3.1 Flash-Lite","gemini-3.5-flash-lite":"Gemini 3.5 Flash-Lite","@cf/meta/llama-3.1-8b-instruct-fast":"Llama 3.1 8B","meta/muse-ember-1.1:free":"Muse Ember 1.1","openrouter/free":"OpenRouter Free"}; return known[value]||value.replace(/^@cf\//,"").replace(/[/:_-]+/g," ").replace(/\b\w/g,c=>c.toUpperCase())||fallback||"Council model"; };
const MODES = [
  ["debate", "Debate", "Challenge claims and expose weak assumptions."],
  ["open_council", "Open Council", "Independent views, then constructive replies."],
  ["research", "Research", "Evidence-first analysis with live web search when useful."],
  ["expert", "Expert", "Specialist analysis and technical trade-offs."],
  ["decision", "Decision", "Compare options and recommend a path."],
  ["autonomous", "Autonomous", "Structure the problem and propose next steps."],
  ["trading_council", "Trading Council", "Market structure, catalysts and risk."],
] as const;

function safeExternalUrl(value: string, allowMailto = false): string | null {
  try {
    const parsed = new URL(value);
    if (parsed.username || parsed.password) return null;
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.hostname ? parsed.href : null;
    }
    if (allowMailto && parsed.protocol === "mailto:" && parsed.pathname && !/[\r\n]/.test(value)) {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

function inline(text: string): ReactNode[] {
  const pattern = /(\[[^\]]+\]\((?:https?:\/\/|mailto:)[^)]+\)|\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|_[^_\n]+_|\x60[^\x60]+\x60)/g;
  return text.split(pattern).filter(Boolean).map((part, i) => {
    const link = part.match(/^\[([^\]]+)\]\(((?:https?:\/\/|mailto:)[^)]+)\)$/);
    if (link) {
      const safeHref = safeExternalUrl(link[2], true);
      if (safeHref) return <a key={i} href={safeHref} target="_blank" rel="noopener noreferrer">{link[1]}</a>;
      return link[1];
    }
    if ((part.startsWith("**") && part.endsWith("**")) || (part.startsWith("__") && part.endsWith("__"))) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if ((part.startsWith("*") && part.endsWith("*")) || (part.startsWith("_") && part.endsWith("_"))) return <em key={i}>{part.slice(1, -1)}</em>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={i}>{part.slice(1, -1)}</code>;
    return part;
  });
}

function renderMarkdown(source: string): ReactNode {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const out: ReactNode[] = [];
  let paragraph: string[] = [], list: string[] = [], listType: "ul" | "ol" | null = null;
  const flushP = () => { if (paragraph.length) { out.push(<p key={out.length}>{inline(paragraph.join(" "))}</p>); paragraph = []; } };
  const flushL = () => { if (list.length && listType) { const Tag = listType; out.push(<Tag key={out.length}>{list.map((x,i)=><li key={i}>{inline(x)}</li>)}</Tag>); } list=[]; listType=null; };
  for (let i=0; i<lines.length; i++) {
    const line=lines[i], t=line.trim();
    if (t.startsWith("```")) {
      flushP(); flushL(); const code: string[]=[]; i++;
      while (i<lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i++]);
      out.push(<pre key={out.length}><code>{code.join("\n")}</code></pre>); continue;
    }
    if (!t) { flushP(); flushL(); continue; }
    if (/^(\|?\s*:?-{3,}:?\s*\|)+$/.test(t)) continue;
    if (t.includes("|") && i+1<lines.length && /^[\s|:-]+$/.test(lines[i+1].trim())) {
      flushP(); flushL();
      const rows=[t]; let next=i+2;
      while(next<lines.length && lines[next].trim().includes("|") && lines[next].trim()) rows.push(lines[next++]);
      const cells=(s:string)=>s.replace(/^\|/,"").replace(/\|$/,"").split("|").map(x=>x.trim());
      out.push(<div className="table-wrap" key={out.length}><table><tbody>{rows.map((row,ri)=><tr key={ri}>{cells(row).map((cell,ci)=>ri===0?<th key={ci}>{inline(cell)}</th>:<td key={ci}>{inline(cell)}</td>)}</tr>)}</tbody></table></div>);
      i = next-1; continue;
    }
    if (/^(---+|\*\*\*+|___+)$/.test(t)) { flushP(); flushL(); out.push(<hr key={out.length}/>); continue; }
    const h=t.match(/^(#{1,4})\s+(.+)$/);
    if (h) { flushP(); flushL(); out.push(<h3 key={out.length}>{inline(h[2])}</h3>); continue; }
    if (t.startsWith(">")) { flushP(); flushL(); out.push(<blockquote key={out.length}>{inline(t.replace(/^>\s?/,""))}</blockquote>); continue; }
    const ul=t.match(/^[-*+]\s+(.+)$/), ol=t.match(/^\d+[.)]\s+(.+)$/);
    if (ul || ol) { flushP(); const kind=ul?"ul":"ol"; if (listType && listType!==kind) flushL(); listType=kind; list.push((ul||ol)![1]); continue; }
    flushL(); paragraph.push(t);
  }
  flushP(); flushL();
  return <>{out}</>;
}

export default function Home() {
  const [prompt,setPrompt]=useState("");
  const [manualSearch,setManualSearch]=useState(false);
  const [activePrompt,setActivePrompt]=useState("");
  const [mode,setMode]=useState("open_council");
  const [rounds,setRounds]=useState(1);
  const [maxTokens,setMaxTokens]=useState(600);
  const [autoSummaryOverride,setAutoSummaryOverride]=useState<boolean|null>(null);
  const autoSummaryEnabled=autoSummaryOverride??false;
  const [providerActive,setProviderActive]=useState<Record<string,boolean>>({});
  const [providerRoles,setProviderRoles]=useState<Record<string,string>>({});
  const [byokProviders,setByokProviders]=useState<BYOKProvider[]>([]);
  const [showByok,setShowByok]=useState(false);
  const [byokVendor,setByokVendor]=useState("groq");
  const [byokKey,setByokKey]=useState("");
  const [cloudflareAccount,setCloudflareAccount]=useState("");
  const [sessionSearch,setSessionSearch]=useState("");
  const searchSequence=useRef(0);
  const searchAbortRef=useRef<AbortController|null>(null);
  const searchInputTouched=useRef(false);
  const [messages,setMessages]=useState<CouncilMessage[]>([]);
  const [providers,setProviders]=useState<Provider[]>([]);
  const [sessions,setSessions]=useState<SavedSession[]>([]);
  const [currentSessionId,setCurrentSessionId]=useState<string|null>(null);
  const [sessionVersion,setSessionVersion]=useState<number|null>(null);
  const [preserveSessionForNextSend,setPreserveSessionForNextSend]=useState(false);
  const [apiReady,setApiReady]=useState(false);
  const [apiLoading,setApiLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [userScrolledUp,setUserScrolledUp]=useState(false);
  const [error,setError]=useState("");
  const [mobileTab,setMobileTab]=useState("chat");
  const [showGroupInfo,setShowGroupInfo]=useState(false);
  const abortRef=useRef<AbortController|null>(null);
  const runSequence=useRef(0);
  const feedRef=useRef<HTMLDivElement|null>(null);
  const preferencesLoaded=useRef(false);
  const lastSavedCount=useRef(0);
  const savingSession=useRef(false);
  const activeMode=MODES.find(x=>x[0]===mode)?.[1] || "Open Council";
  const visibleProviders=[...providers,...byokProviders];
  const activeProviders=visibleProviders.filter(p=>providerActive[p.id]!==false);
  const currentRound=messages.filter(m=>m.type==="message").reduce((n,m)=>Math.max(n,m.round||1),0);
  const totalTokens=messages.reduce((total,message)=>total+(message.usage?.total_tokens||0),0);
  const lastEventType=messages[messages.length-1]?.type;
  const completed=lastEventType==="session_finished";
  const stopped=lastEventType==="session_stopped";
  const streamFailed=lastEventType==="session_error";

  useEffect(()=>{
    let active=true;
    async function loadSessions(){
      const initialSearchSequence=searchSequence.current;
      let localSessions: SavedSession[]=[];
      try {
        const saved=localStorage.getItem("ai-council:sessions");
        if(saved){
          const parsed=JSON.parse(saved);
          if(Array.isArray(parsed)) localSessions=parsed.filter(item=>item&&typeof item.id==="string"&&typeof item.title==="string"&&Array.isArray(item.messages)).slice(0,30);
        }
      } catch { try { localStorage.removeItem("ai-council:sessions"); } catch {} }
      if(active) setSessions(localSessions);
      try {
        const {data:authSession}=await authClient.getSession();
        const token=authSession?.session?.token;
        if(!token) return;
        const response=await fetch("/api/v1/sessions",{headers:{Authorization:`Bearer ${token}`},cache:"no-store"});
        if(!response.ok) return;
        const body=await response.json();
        const cloudSessions: SavedSession[]=(body.sessions||[]).map((row:any)=>({
          id:row.id,title:row.title,prompt:row.title,mode:row.mode,updatedAt:row.updated_at||row.last_active_at||row.created_at||new Date().toISOString(),messages:[],version:row.version,rounds:row.rounds,status:row.status
        }));
        if(active && searchSequence.current===initialSearchSequence) setSessions(previous=>{
          const localOnly=previous.filter(item=>!item.version);
          return [...cloudSessions,...localOnly].sort((a,b)=>Date.parse(b.updatedAt)-Date.parse(a.updatedAt)).slice(0,50);
        });
      } catch {}
    }
    void loadSessions();
    return ()=>{active=false;};
  },[]);
  useEffect(()=>{try{localStorage.setItem("ai-council:sessions",JSON.stringify(sessions));}catch{}},[sessions]);
  useEffect(()=>{
    try{const saved=localStorage.getItem("ai-council:auto-summary");if(saved==="true"||saved==="false")setAutoSummaryOverride(saved==="true");}catch{}
  },[]);
  useEffect(()=>{if(autoSummaryOverride===null)return;try{localStorage.setItem("ai-council:auto-summary",String(autoSummaryOverride));}catch{}},[autoSummaryOverride]);
  useEffect(()=>{
    try{const saved=localStorage.getItem("ai-council:participant-settings");if(saved){const parsed=JSON.parse(saved);if(parsed&&typeof parsed==="object"){setProviderActive(parsed.active||{});setProviderRoles(parsed.roles||{});}}}catch{}finally{preferencesLoaded.current=true;}
  },[]);
  useEffect(()=>{if(!preferencesLoaded.current)return;try{localStorage.setItem("ai-council:participant-settings",JSON.stringify({active:providerActive,roles:providerRoles}));}catch{}},[providerActive,providerRoles]);
  useEffect(()=>{
    if((!busy&&!(completed||stopped||streamFailed))||!activePrompt.trim()||messages.length<=lastSavedCount.current||savingSession.current) return;
    const saveTimer=window.setTimeout(()=>{
    const snapshot=messages;
    const existingId=currentSessionId;
    const expectedVersion=sessionVersion;
    savingSession.current=true;
    void (async()=>{
      const {data:authSession,error:authError}=await authClient.getSession();
      const token=authSession?.session?.token;
      if(authError||!token) throw new Error("Your session expired. Sign in again to save this conversation.");
      const existingEntry=sessions.find(item=>item.id===existingId);
      const cleanTitle=(existingEntry?.title||activePrompt).trim().replace(/\s+/g," ").replace(/^[#>*\s]+/,"");
      const title=cleanTitle.charAt(0).toUpperCase()+cleanTitle.slice(1,72);
      const originalPrompt=existingEntry?.prompt||activePrompt.trim();
      const isCloudSession=Boolean(existingId&&expectedVersion);
      const payload={title,mode,rounds:Math.max(rounds,currentRound,1),status:busy?"active":completed?"completed":"interrupted",transcript:toStoredTranscript(snapshot)};
      const response=await fetch(isCloudSession?`/api/v1/sessions/${existingId}`:"/api/v1/sessions",{
        method:isCloudSession?"PATCH":"POST",
        headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},
        body:JSON.stringify(isCloudSession?{expected_version:expectedVersion,...payload}:payload),
      });
      const result=await response.json();
      if(!response.ok){
        if(response.status===409) throw new Error("This session changed on another device. Reopen it before saving more changes.");
        throw new Error(result.detail||"Unable to save this conversation to your account.");
      }
      lastSavedCount.current=snapshot.length;
      setCurrentSessionId(result.id);
      setSessionVersion(result.version);
      const entry:SavedSession={id:result.id,title:result.title||title,prompt:originalPrompt,mode,updatedAt:result.updated_at||new Date().toISOString(),messages:snapshot,version:result.version,rounds:result.rounds,status:result.status};
      setSessions(previous=>[entry,...previous.filter(item=>item.id!==result.id&&item.id!==existingId)].slice(0,30));
    })().catch(error=>{
      const message=error instanceof Error?error.message:"Unable to save this conversation.";
      if(/invalid or expired neon session|session expired|sign in again/i.test(message)){
        const localId=existingId?.startsWith("local-")?existingId:`local-${Date.now()}`;
        const prior=sessions.find(item=>item.id===existingId);
        const localEntry:SavedSession={
          id:localId,
          title:prior?.title||activePrompt.trim().replace(/\s+/g," ").slice(0,72)||"Recovered conversation",
          prompt:prior?.prompt||activePrompt.trim(),
          mode,
          updatedAt:new Date().toISOString(),
          messages:snapshot,
          rounds:Math.max(rounds,currentRound,1),
          status:completed?"completed":"interrupted",
        };
        lastSavedCount.current=snapshot.length;
        setCurrentSessionId(localId);
        setSessionVersion(null);
        setSessions(previous=>[localEntry,...previous.filter(item=>item.id!==localId)].slice(0,30));
        setError("Your sign-in expired. This conversation is saved on this device. Sign in to sync it to your account.");
      }else{
        setError(message);
      }
    }).finally(()=>{savingSession.current=false;});
    },busy?1500:0);
    return ()=>window.clearTimeout(saveTimer);
  },[messages,activePrompt,mode,currentSessionId,sessionVersion,rounds,currentRound,completed,stopped,streamFailed,sessions,busy]);
  useEffect(()=>{
    let active=true;
    fetch("/api/v1/capabilities").then(async r=>{if(!r.ok) throw new Error("API unavailable"); return r.json();})
      .then(data=>{if(active){setProviders(data.providers||[]);setApiReady(true);setApiLoading(false);}})
      .catch(()=>{if(active){setProviders([]);setApiReady(false);setApiLoading(false);}});
    return ()=>{active=false;runSequence.current+=1;abortRef.current?.abort();};
  },[]);
  useEffect(()=>{ if(!userScrolledUp) feedRef.current?.scrollTo({top:feedRef.current.scrollHeight,behavior:"smooth"}); },[messages,userScrolledUp]);
  function handleFeedScroll(){ const node=feedRef.current; if(!node)return; const distance=node.scrollHeight-node.scrollTop-node.clientHeight; setUserScrolledUp(distance>120); }

  async function searchCloudSessions(rawQuery:string){
    searchAbortRef.current?.abort();
    const controller=new AbortController();searchAbortRef.current=controller;
    const sequence=++searchSequence.current;
    const query=rawQuery.trim().slice(0,120);
    try{
      const {data:authSession}=await authClient.getSession();
      const token=authSession?.session?.token;
      if(!token||sequence!==searchSequence.current)return;
      const response=await fetch("/api/v1/sessions"+(query?"?q="+encodeURIComponent(query):""),{
        headers:{Authorization:"Bearer "+token},
        cache:"no-store",signal:controller.signal,
      });
      if(!response.ok)throw new Error("Conversation search is unavailable.");
      const body=await response.json();
      if(sequence!==searchSequence.current)return;
      const cloudSessions:SavedSession[]=(body.sessions||[]).map((row:any)=>({
        id:row.id,title:row.title,prompt:row.title,mode:row.mode,
        updatedAt:row.updated_at||row.last_active_at||row.created_at||new Date().toISOString(),
        messages:[],version:row.version,rounds:row.rounds,status:row.status,
      }));
      setSessions(previous=>{
        const localOnly=previous.filter(item=>!item.version&&(
          !query||item.title.toLowerCase().includes(query.toLowerCase())||
          item.prompt.toLowerCase().includes(query.toLowerCase())||
          item.messages.some(message=>(message.content||"").toLowerCase().includes(query.toLowerCase()))
        ));
        return [...cloudSessions,...localOnly].sort((a,b)=>Date.parse(b.updatedAt)-Date.parse(a.updatedAt)).slice(0,50);
      });
    }catch{
      if(sequence===searchSequence.current)setError("Conversation search is temporarily unavailable. Your saved sessions are safe.");
    }
  }

  
  async function syncLocalSession(session:SavedSession){
    if(!session.id.startsWith("local-"))return;
    try{
      const {data:authSession}=await authClient.getSession();
      const token=authSession?.session?.token;
      if(!token)throw new Error("Sign in before syncing this recovered conversation.");
      const response=await fetch("/api/v1/sessions",{
        method:"POST",
        headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},
        body:JSON.stringify({title:session.title,mode:session.mode,rounds:Math.max(session.rounds||1,1),status:session.status==="completed"?"completed":"interrupted",transcript:toStoredTranscript(session.messages)}),
      });
      const result=await response.json();
      if(!response.ok)throw new Error(result.detail||"Unable to sync this recovered conversation.");
      const synced:SavedSession={...session,id:result.id,version:result.version,updatedAt:result.updated_at||new Date().toISOString(),status:result.status};
      setSessions(previous=>[synced,...previous.filter(item=>item.id!==session.id&&item.id!==result.id)].slice(0,50));
      if(currentSessionId===session.id){setCurrentSessionId(result.id);setSessionVersion(result.version);lastSavedCount.current=session.messages.length;}
      setError("Recovered conversation synced to your account.");
    }catch(error){setError(error instanceof Error?error.message:"Unable to sync this recovered conversation.");}
  }

  useEffect(()=>{
    if(!searchInputTouched.current)return;
    const timer=window.setTimeout(()=>{void searchCloudSessions(sessionSearch);},350);
    return ()=>window.clearTimeout(timer);
  },[sessionSearch]);

  async function startCouncil(overridePrompt?: string, historyOverride?: CouncilMessage[], preserveSession=false) {
    const requestPrompt=(overridePrompt??prompt).trim();
    if(!requestPrompt||busy) return;
    if(savingSession.current){setError("Your previous session is still saving. Try again in a moment.");return;}
    const runId=++runSequence.current;
    const currentMessages=historyOverride??messages;
    const continuing=currentMessages.some(m=>["session_finished","session_stopped","session_error"].includes(m.type))||preserveSession||preserveSessionForNextSend;
    const previousMessages=currentMessages;
    const previousRound=previousMessages.filter(m=>m.type==="message").reduce((n,m)=>Math.max(n,m.round||1),0);
    if(continuing&&previousRound>=5){setError("This session has reached the five-round cap. Start a new session to continue.");return;}
    const prior_context=continuing?previousMessages.flatMap(m=>m.type==="user_prompt"?[{role:"user",content:m.content||""}]:m.type==="message"||m.type==="round_summary"||m.type==="synthesis"?[{role:"assistant",content:`[${m.model_name||"Council member"}]: ${m.content||""}`}]:[]):[];
    const pinned_models=continuing?previousMessages.reduce<Record<string,string>>((pins,m)=>{if((m.type==="message"||m.type==="round_summary")&&m.model_id&&m.served_model)pins[m.model_id]=m.served_model;return pins;},{}):{};
    const controller=new AbortController(); abortRef.current=controller;let sawStopped=false;
    setActivePrompt(requestPrompt);setPrompt("");setManualSearch(false);setPreserveSessionForNextSend(false);
    setBusy(true);setError("");setUserScrolledUp(false);
    setMessages(continuing?[...currentMessages,{type:"user_prompt",content:requestPrompt}]:[{type:"user_prompt",content:requestPrompt}]);
    if(!continuing){setCurrentSessionId(null);setSessionVersion(null);lastSavedCount.current=0;}
    try {
      const {data:authSession,error:authError}=await authClient.getSession();
      const jwt=authSession?.session?.token;
      if(authError||!jwt) throw new Error("Your session expired. Sign in again to continue.");
      const response=await fetch("/api/v1/council",{method:"POST",headers:{"Content-Type":"application/json","Authorization":`Bearer ${jwt}`},body:JSON.stringify({prompt:requestPrompt,session_id:continuing&&currentSessionId&&!currentSessionId.startsWith("local-")?currentSessionId:null,session_context_length:continuing?toStoredTranscript(previousMessages).length:0,mode,rounds:continuing&&previousRound>0?1:rounds,round_offset:continuing?previousRound:0,prior_context,max_tokens_per_model:maxTokens,user_providers:byokProviders.filter(p=>providerActive[p.id]!==false).map(({id,vendor,api_key,account_id,model})=>({id,vendor,api_key,account_id:account_id||"",model})),active_provider_ids:activeProviders.map(p=>p.id),provider_roles:providerRoles,pinned_models,auto_summary:autoSummaryEnabled,manual_search:manualSearch}),signal:controller.signal});
      if(!response.ok){let detail=`Council API returned ${response.status}`;try{const body=await response.json();detail=body.detail||detail;}catch{}if(response.status===401||/invalid or expired neon session/i.test(detail)){try{await authClient.signOut();}catch{}throw new Error("Your sign-in expired. Sign in again, then resend your message. Your message is still visible above.");}throw new Error(detail);}
      if(!response.body) throw new Error("The server did not open a response stream.");
      const reader=response.body.getReader(),decoder=new TextDecoder();let buffer="",sawFinished=false;
      const consumeFrame=(frame:string)=>{
        const data=frame.split(/\r?\n/).filter(line=>line.startsWith("data:")).map(line=>line.slice(5).replace(/^ /,"")).join("\n");
        if(!data.trim())return;
        const event=JSON.parse(data) as CouncilMessage;
        if(event.type==="session_finished")sawFinished=true;
        setMessages(current=>runSequence.current===runId?[...current,event]:current);
      };
      while(true){
        const {value,done}=await reader.read();
        if(done)break;
        buffer+=decoder.decode(value,{stream:true});
        const frames=buffer.split(/\r?\n\r?\n/);
        buffer=frames.pop()||"";
        for(const frame of frames)consumeFrame(frame);
      }
      buffer+=decoder.decode();
      if(buffer.trim())consumeFrame(buffer);
      if(runSequence.current===runId&&controller.signal.aborted&&!sawFinished&&!sawStopped){sawStopped=true;setMessages(current=>runSequence.current===runId?[...current,{type:"session_stopped"}]:current);}
      else if(runSequence.current===runId&&!sawFinished&&!controller.signal.aborted){setMessages(current=>runSequence.current===runId?[...current,{type:"session_error",error:"The response stream closed before the Council sent its completion event. Some responses may be missing; start a new session to retry."}]:current);}
    } catch(e) { if(runSequence.current===runId){if(e instanceof Error&&e.name==="AbortError"){sawStopped=true;setMessages(current=>runSequence.current===runId?[...current,{type:"session_stopped"}]:current);} else {const message=e instanceof Error?e.message:"Unable to reach the Council API.";setError(message);setMessages(current=>runSequence.current===runId?[...current,{type:"session_error",error:message}]:current);}} }
    finally {if(runSequence.current===runId){setBusy(false);abortRef.current=null;}}
  }
  function stopCouncil(){abortRef.current?.abort();}
  function jumpToLive(){setUserScrolledUp(false);feedRef.current?.scrollTo({top:feedRef.current.scrollHeight,behavior:"smooth"});}
  function chooseStarter(value:string){setPrompt(value);void startCouncil(value);}
  async function renameSession(session:SavedSession){
    if(savingSession.current){setError("Wait for the current conversation to finish saving.");return;}
    const nextTitle=window.prompt("Rename conversation",session.title)?.trim();
    if(!nextTitle||nextTitle===session.title)return;
    if(nextTitle.length>72){setError("Session titles must be 72 characters or fewer.");return;}
    try{
      let updated:SavedSession={...session,title:nextTitle};
      if(session.version){
        const {data:authSession}=await authClient.getSession();
        const token=authSession?.session?.token;
        if(!token) throw new Error("Sign in again to rename this session.");
        const response=await fetch(`/api/v1/sessions/${session.id}`,{
          method:"PATCH",headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},
          body:JSON.stringify({expected_version:session.version,title:nextTitle}),
        });
        const data=await response.json();
        if(!response.ok) throw new Error(response.status===409?"This session changed on another device. Reopen it before renaming.":data.detail||"Unable to rename this session.");
        updated={...updated,title:data.title,version:data.version,updatedAt:data.updated_at||new Date().toISOString()};
      }
      setSessions(previous=>previous.map(item=>item.id===session.id?updated:item));
      if(currentSessionId===session.id&&updated.version)setSessionVersion(updated.version);
    }catch(error){setError(error instanceof Error?error.message:"Unable to rename this session.");}
  }
  async function deleteSession(id:string){
    if(savingSession.current){setError("Wait for the current conversation to finish saving.");return;}
    const session=sessions.find(item=>item.id===id);
    if(session?.version){
      try{
        const {data:authSession}=await authClient.getSession();
        const token=authSession?.session?.token;
        if(!token) throw new Error("Sign in again to delete this session.");
        const response=await fetch(`/api/v1/sessions/${id}`,{method:"DELETE",headers:{Authorization:`Bearer ${token}`}});
        if(!response.ok) throw new Error("Unable to delete this saved session.");
      }catch(error){setError(error instanceof Error?error.message:"Unable to delete this saved session.");return;}
    }
    setSessions(previous=>previous.filter(item=>item.id!==id));
    if(currentSessionId===id){runSequence.current+=1;abortRef.current?.abort();abortRef.current=null;setBusy(false);setCurrentSessionId(null);setSessionVersion(null);setPreserveSessionForNextSend(false);lastSavedCount.current=0;setMessages([]);setActivePrompt("");setPrompt("");}
  }
  async function exportHistory(format:"json"|"markdown"){
    try{
      const {data:authSession}=await authClient.getSession();
      const token=authSession?.session?.token;
      if(!token)throw new Error("Sign in again before exporting your account history.");
      const response=await fetch("/api/v1/account/export",{headers:{Authorization:`Bearer ${token}`},cache:"no-store"});
      const payload=await response.json();
      if(!response.ok)throw new Error(payload.detail||"The account export could not be completed. No partial file was downloaded.");
      const rows=payload?.data?.council_sessions;
      if(!Array.isArray(rows))throw new Error("The export response did not contain a complete conversation archive.");
      const cloudSessions:SavedSession[]=rows.map((row:any)=>({
        id:row.id,title:row.title,prompt:fromStoredTranscript(row.transcript||[],row.status).find(message=>message.type==="user_prompt")?.content||row.title,
        mode:row.mode,updatedAt:row.updated_at||row.last_active_at||row.created_at||new Date().toISOString(),
        messages:fromStoredTranscript(row.transcript||[],row.status),version:row.version,rounds:row.rounds,status:row.status,
      }));
      const localSessions=sessions.filter(session=>!session.version);
      const detailed=[...cloudSessions,...localSessions];
      const content=format==="json"?JSON.stringify({exported_at:payload.exported_at,complete:payload.complete===true,sessions:detailed},null,2):detailed.map(session=>`# ${session.title}\n\nMode: ${session.mode}\nUpdated: ${session.updatedAt}\n\n${session.messages.filter(m=>["user_prompt","message","round_summary","synthesis","provider_error","summary_error","session_error","session_stopped"].includes(m.type)).map(m=>m.type==="user_prompt"?`## You\n\n${m.content}`:m.type==="round_summary"?`## Moderator summary — Round ${m.round}\n\n${m.content}`:m.type==="synthesis"?`## Council synthesis\n\n${m.content}`:m.type==="provider_error"?`## ${m.model_name||"Provider"} unavailable\n\n${m.error}`:m.type==="summary_error"?`## Summary unavailable\n\n${m.error}`:m.type==="session_error"?`## Session error\n\n${m.error}`:m.type==="session_stopped"?"## Session stopped":`## ${m.model_name||"Council"}\n\n${m.content}`).join("\n\n---\n\n")}`).join("\n\n---\n\n");
      const blob=new Blob([content],{type:format==="json"?"application/json":"text/markdown"});
      const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download=`ai-council-history.${format==="json"?"json":"md"}`;a.click();URL.revokeObjectURL(url);
      setError("");
    }catch(error){setError(error instanceof Error?error.message:"Unable to export complete conversation history.");}
  }
  function clearHistory(){if(savingSession.current){setError("Wait for the current conversation to finish saving.");return;}if(!window.confirm("Clear the local session cache and reset the current conversation? Cloud sessions in your account will remain available."))return;runSequence.current+=1;abortRef.current?.abort();abortRef.current=null;setBusy(false);setSessions(previous=>previous.filter(item=>item.version));setCurrentSessionId(null);setSessionVersion(null);setPreserveSessionForNextSend(false);lastSavedCount.current=0;setMessages([]);setPrompt("");setActivePrompt("");setError("");}
  function addByok(){if(!byokKey.trim()||activeProviders.length>=5||byokProviders.length>=4)return;const defaults:Record<string,{name:string,model:string}>={groq:{name:"GPT OSS 20B via Groq (BYOK)",model:"openai/gpt-oss-20b"},google:{name:"Gemini Flash via Google AI Studio (BYOK)",model:"gemini-3.1-flash-lite"},openrouter:{name:"OpenRouter Free (BYOK)",model:"openrouter/free"},cloudflare:{name:"Llama 3.1 8B via Cloudflare (BYOK)",model:"@cf/meta/llama-3.1-8b-instruct-fast"}};const meta=defaults[byokVendor];if(!meta)return;if(byokVendor==="cloudflare"&&!cloudflareAccount.trim())return;const id=`byok-${byokVendor}-${Date.now()}`;setByokProviders(prev=>[...prev,{id,vendor:byokVendor,name:meta.name,model:meta.model,api_key:byokKey.trim(),account_id:cloudflareAccount.trim()}]);setProviderActive(prev=>({...prev,[id]:true}));setByokKey("");setCloudflareAccount("");setShowByok(false);}
  function removeByok(id:string){setByokProviders(previous=>previous.filter(p=>p.id!==id));setProviderActive(previous=>{const next={...previous};delete next[id];return next;});setProviderRoles(previous=>{const next={...previous};delete next[id];return next;});}
  function newSession(){if(savingSession.current){setError("Wait for the current conversation to finish saving.");return;}runSequence.current+=1;abortRef.current?.abort();abortRef.current=null;setBusy(false);setMessages([]);setPrompt("");setActivePrompt("");setError("");setCurrentSessionId(null);setSessionVersion(null);setPreserveSessionForNextSend(false);lastSavedCount.current=0;setMobileTab("chat");}
  async function openSession(session:SavedSession){
    if(savingSession.current){setError("Wait for the current conversation to finish saving.");return;}
    runSequence.current+=1;abortRef.current?.abort();abortRef.current=null;setBusy(false);
    try{
      let selected=session;
      if(session.version){
        const {data:authSession}=await authClient.getSession();
        const token=authSession?.session?.token;
        if(!token) throw new Error("Sign in again to open this session.");
        const response=await fetch(`/api/v1/sessions/${session.id}`,{headers:{Authorization:`Bearer ${token}`},cache:"no-store"});
        const data=await response.json();
        if(!response.ok) throw new Error(data.detail||"Unable to load this saved session.");
        const restored=fromStoredTranscript(data.transcript||[],data.status);
        selected={...session,prompt:restored.find(message=>message.type==="user_prompt")?.content||data.title,title:data.title,mode:data.mode,rounds:data.rounds,status:data.status,version:data.version,updatedAt:data.updated_at||session.updatedAt,messages:restored};
        setSessions(previous=>previous.map(item=>item.id===session.id?selected:item));
      }
      setCurrentSessionId(selected.id);setSessionVersion(selected.version||null);setPreserveSessionForNextSend(false);lastSavedCount.current=selected.messages.length;
      setActivePrompt(selected.prompt||selected.title);setPrompt("");setMode(selected.mode);setRounds(selected.rounds||1);setMessages(selected.messages);setError("");setMobileTab("chat");
    }catch(error){setError(error instanceof Error?error.message:"Unable to open this saved session.");}
  }

  function editLastPrompt(index:number){
    const target=messages[index];
    if(busy||savingSession.current||target?.type!=="user_prompt")return;
    const history=messages.slice(0,index);
    lastSavedCount.current=history.length;
    setMessages(history);
    setPrompt(target.content||"");
    setActivePrompt(history.find(message=>message.type==="user_prompt")?.content||target.content||"");
    setPreserveSessionForNextSend(Boolean(currentSessionId));
    setError("");
  }
  function regenerateLastPrompt(index:number){
    const target=messages[index];
    if(busy||savingSession.current||target?.type!=="user_prompt")return;
    const history=messages.slice(0,index);
    lastSavedCount.current=history.length;
    setMessages(history);
    setError("");
    void startCouncil(target.content||"",history,true);
  }
  const lastUserPromptIndex=messages.reduce((last,message,index)=>message.type==="user_prompt"?index:last,-1);

  const feed=<div className="feed whatsapp-feed" ref={feedRef} onScroll={handleFeedScroll} aria-live="polite" aria-relevant="additions">
    {messages.length===0&&<div className="empty chat-empty"><div className="empty-mark"><Users size={27}/></div><h2>{busy?"Calling the council…":"AI Council group"}</h2><p>{busy?"Waiting for the first model response.":apiLoading?"Connecting to the council…":visibleProviders.length?activeProviders.length+" members are in this group. Start a conversation and let them weigh in.":"No members are configured yet. Add a provider in Group info."}</p>{!busy&&activeProviders.length>0&&<div className="starter-prompts">{STARTER_PROMPTS.map(item=><button key={item} onClick={()=>chooseStarter(item)}>{item}<ArrowUpRight size={13}/></button>)}</div>}</div>}
    {messages.map((m,i)=>{
      if(m.type==="web_sources") return <div className="web-sources" key={"sources-"+i}><div className="web-sources-heading"><span>WEB SEARCH</span><small>{m.sources?.length||0} sources</small></div>{(m.sources||[]).map((source,j)=>{const safeHref=safeExternalUrl(source.url);return <div className="web-source-item" key={j}>{safeHref?<a href={safeHref} target="_blank" rel="noopener noreferrer"><strong>{source.title}</strong><span>{source.snippet||source.url}</span></a>:<><strong>{source.title}</strong><span>{source.snippet||"Source link unavailable"}</span></>}</div>;})}</div>;
      if(m.type==="user_prompt") return <div className="chat-row chat-row-user" key={"prompt-"+i}><article className="chat-bubble user-bubble"><span className="bubble-sender">You</span><div className="bubble-content">{m.content}</div>{!busy&&i===lastUserPromptIndex&&<div className="bubble-actions"><button type="button" onClick={()=>editLastPrompt(i)}>Edit</button><button type="button" onClick={()=>regenerateLastPrompt(i)}>Regenerate</button></div>}</article></div>;
      if(m.type==="message") return <div className="chat-message-wrap" key={"message-"+i}><div className="chat-row chat-row-model"><span className={"avatar chat-avatar "+providerTone({id:m.model_id||"",name:m.model_name||""})}>{(m.model_name||"M").slice(0,1).toUpperCase()}</span><article className="chat-bubble model-bubble"><span className="bubble-sender">{m.used_fallback?modelLabel(m.served_model,m.model_name):m.model_name}</span><div className="markdown bubble-content">{renderMarkdown(m.content||"")}</div>{m.used_fallback&&m.served_model&&<div className="served-model">Served by {modelLabel(m.served_model,m.model_name)}</div>}{(m.used_fallback||m.usage?.total_tokens!==undefined)&&<span className="bubble-meta" title={m.usage?`Prompt ${m.usage.prompt_tokens??"?"} · Completion ${m.usage.completion_tokens??"?"}`:undefined}>{m.used_fallback?"Fallback response":""}{m.usage?.total_tokens!==undefined?`${m.used_fallback?" · ":""}${m.usage.total_tokens.toLocaleString()} tokens`:""}</span>}</article></div></div>;
      if(m.type==="round_summary") return null;
      if(m.type==="synthesis") return null;
      if(m.type==="provider_error"||m.type==="summary_error"||m.type==="session_error") return <div className="chat-system-error" role="alert" key={"error-"+i}><strong>{m.type==="provider_error"?m.model_name+" couldn't reply":m.type==="summary_error"?"Moderator summary unavailable":"Session interrupted"}</strong><p>{m.error}</p></div>;
      if(m.type==="session_started") return null;
      if(m.type==="session_stopped") return <div className="chat-system-divider" key={"stopped-"+i}><span>YOU STOPPED THE SESSION</span></div>;
      if(m.type==="session_finished") return null;
      return null;
    })}
    {busy&&<div className="chat-row chat-row-model typing-row"><span className="avatar chat-avatar system"><Sparkles size={13}/></span><div className="typing-bubble"><span></span><span></span><span></span></div></div>}
    {error&&<div className="chat-system-error" role="alert">{error}{/sign in again/i.test(error)&&<> <a href="/auth">Sign in</a></>}</div>}
  </div>;

  const participants=<section className="side-section"><div className="section-title"><span className="section-label"><Users size={12}/> PARTICIPANTS</span><span>{activeProviders.length}/{visibleProviders.length}</span></div>{visibleProviders.map(p=>{const latest=messages.slice().reverse().find(m=>m.type==="message"&&m.model_id===p.id);const actual=latest?.used_fallback?modelLabel(latest.served_model,p.name):p.name;return <div className="participant participant-config" key={p.id}><span className={`avatar ${providerTone(p)}`}>{p.name.slice(0,1)}</span><div className="participant-info"><strong>{actual}</strong><small>{p.model}</small><select aria-label={`Role for ${p.name}`} value={providerRoles[p.id]||"Generalist"} onChange={e=>setProviderRoles(prev=>({...prev,[p.id]:e.target.value}))} disabled={busy}><option>Generalist</option><option>Skeptic</option><option>Strategist</option><option>Scriptwriter</option><option>Code Auditor</option><option>Risk Manager</option><option>Researcher</option><option>Moderator</option></select></div><label className="switch" title={providerActive[p.id]===false?"Muted":"Active"}><input type="checkbox" checked={providerActive[p.id]!==false} onChange={e=>setProviderActive(prev=>({...prev,[p.id]:e.target.checked}))} disabled={busy}/><span/></label>{p.id.startsWith("byok-")&&<button className="delete-session" onClick={()=>removeByok(p.id)} disabled={busy} title="Remove provider" aria-label={`Remove ${p.name}`}><X size={13}/></button>}</div>;})}<button className="add-model-btn" onClick={()=>setShowByok(true)}><Plus size={14}/> Add model / provider key</button>{showByok&&<div className="byok-drawer"><div className="byok-head"><strong>Add a model</strong><button onClick={()=>setShowByok(false)} aria-label="Close"><X size={15}/></button></div><p>Bring your own provider key. It stays in memory for this tab and is sent to the hosted API only with Council requests; it is not saved to localStorage.</p><label>Provider<select value={byokVendor} onChange={e=>setByokVendor(e.target.value)}><option value="groq">Groq</option><option value="google">Google AI Studio</option><option value="openrouter">OpenRouter</option><option value="cloudflare">Cloudflare Workers AI</option></select></label>{byokVendor==="cloudflare"&&<label>Cloudflare Account ID<input value={cloudflareAccount} onChange={e=>setCloudflareAccount(e.target.value)} placeholder="Account ID"/></label>}<label>API key<input type="password" autoComplete="off" value={byokKey} onChange={e=>setByokKey(e.target.value)} placeholder="Paste your API key"/></label><div className="byok-actions"><button onClick={()=>setShowByok(false)}>Cancel</button><button onClick={addByok} disabled={!byokKey.trim()||activeProviders.length>=5||byokProviders.length>=4||(byokVendor==="cloudflare"&&!cloudflareAccount.trim())}>Add provider</button></div><small>{activeProviders.length>=5?"Mute a participant before adding another seat. ":byokProviders.length>=4?"Maximum of four BYOK seats reached. ":""}Ollama is not enabled in this hosted build: a hosted server cannot directly reach your device's localhost.</small></div>}</section>;
  const responseCount=messages.filter(m=>m.type==="message").length;
  const unavailableCount=messages.filter(m=>m.type==="provider_error").length;
  const latestSummary=messages.slice().reverse().find(m=>m.type==="synthesis")||messages.slice().reverse().find(m=>m.type==="round_summary");
  const summaryError=messages.slice().reverse().find(m=>m.type==="summary_error");
  const report=<section className="side-section"><div className="section-title"><span className="section-label"><Activity size={12}/> SESSION SUMMARY</span></div><div className="insight"><strong>{latestSummary?(latestSummary.type==="synthesis"?"Council synthesis":"Round "+latestSummary.round+" summary"):completed?"Round complete":streamFailed?"Connection lost":stopped?"Interrupted":busy?"Discussion in progress":"Awaiting discussion"}</strong>{latestSummary?<div className="markdown summary-markdown">{renderMarkdown(latestSummary.content||"")}</div>:summaryError?<p>{summaryError.error}</p>:<p>{completed||stopped||streamFailed?`${responseCount} model response${responseCount===1?"":"s"} received; ${unavailableCount} provider${unavailableCount===1?"":"s"} unavailable. No consensus is assumed.`:busy?`${responseCount} response${responseCount===1?"":"s"} received so far.`:"Start a council session to see its outcome."}</p>}</div></section>;
  const limits=<section className="side-section"><div className="section-title"><span className="section-label"><ShieldCheck size={12}/> SESSION LIMITS</span></div><div className="metric-control"><label>Round cap <strong>{rounds}</strong></label><input type="range" min="1" max="5" step="1" value={rounds} onChange={e=>setRounds(Number(e.target.value))} disabled={busy}/></div><div className="metric"><span>Providers</span><b>{activeProviders.length}/{visibleProviders.length}</b></div><div className="metric-control"><label>Response length <strong>{maxTokens===300?"Short":maxTokens<=600?"Balanced":"Deep"} · {maxTokens}</strong></label><input type="range" min="300" max="1000" step="50" value={maxTokens} onChange={e=>{const v=Number(e.target.value);setMaxTokens([300,600,1000].reduce((best,n)=>Math.abs(n-v)<Math.abs(best-v)?n:best,300));}} disabled={busy}/></div><div className="metric-control"><label htmlFor="auto-summary-toggle">Auto-Summary <strong>{autoSummaryEnabled?"ON":"OFF"}</strong></label><label className="switch" htmlFor="auto-summary-toggle"><input id="auto-summary-toggle" type="checkbox" checked={autoSummaryEnabled} onChange={e=>setAutoSummaryOverride(e.target.checked)} disabled={busy}/><span/></label><small className="setting-help">{autoSummaryEnabled?"Runs one Moderator summary after each completed round.":"Moderator summaries are disabled for this request; model replies still run normally."}</small></div><div className="metric"><span>Tool gateway</span><b>Manifest only</b></div><div className="metric"><span>Approval records</span><b>Record-only · no execution</b></div><div className="metric"><span>Provider spend</span><b>Not exposed</b></div><div className="metric"><span>Abuse guard</span><b>6/min · 30/hr</b></div><div className="metric"><span>Saved history</span><b>Account sync</b></div><div className="history-tools"><button onClick={()=>exportHistory("json")}>Export JSON</button><button onClick={()=>exportHistory("markdown")}>Export Markdown</button><button className="danger-link" onClick={clearHistory}>Clear local cache</button></div></section>;

  return <main className="app-shell">
    <header className="global-header"><button className="mobile-menu" onClick={()=>{setShowGroupInfo(false);setMobileTab("sessions");}} aria-label="Open sessions"><Menu size={17}/></button><div className="brand-mark"><Scale size={17}/></div><div className="brand-copy"><strong>AI COUNCIL</strong></div><div className="header-spacer"/><div className={apiReady?"connection connected":"connection"}><i/> {apiLoading?"CONNECTING TO API":apiReady?`${activeProviders.length} PROVIDERS ACTIVE`:"API OFFLINE"}</div><div className="budget-pill">DEVELOPMENT BUILD <span>·</span> USAGE VARIES</div><a className="header-account" href="/account">Account</a><button className="header-account" type="button" onClick={async()=>{await authClient.signOut();window.location.assign("/auth");}}>Sign out</button></header>
    <div className={showGroupInfo?"workspace-grid group-info-open":"workspace-grid"}>
       {(mobileTab==="sessions"||showGroupInfo)&&<button className="drawer-backdrop" aria-label="Close sidebar" onClick={()=>{setMobileTab("chat");setShowGroupInfo(false);}}/>}
      <aside className={mobileTab==="sessions"?"left-rail mobile-open":"left-rail"}>
        <div className="drawer-heading"><strong>AI Council</strong><button className="drawer-close" onClick={()=>setMobileTab("chat")} aria-label="Close sessions"><X size={17}/></button></div><button className="new-session" onClick={newSession}><Plus size={14}/> New Council Session</button>
        <div className="rail-label">RECENT SESSIONS <span className="history-local">ACCOUNT SYNC</span></div><input className="history-search" value={sessionSearch} maxLength={120} onChange={e=>{searchInputTouched.current=true;setSessionSearch(e.target.value);}} placeholder="Search all conversations…" aria-label="Search all saved conversations"/><div className={messages.length?"session-item active":"session-item"}><i/> <span>{activePrompt.trim()?activePrompt.trim().slice(0,36):"New council session"}</span><small>{busy?"LIVE":stopped?"STOPPED":streamFailed?"ERROR":completed?"DONE":"NEW"}</small></div>{sessions.map(session=><div className="history-row" key={session.id}><button className="history-item" onClick={()=>openSession(session)} title={session.title}><span>{session.title}</span><small>{new Date(session.updatedAt).toLocaleDateString()}</small></button>{session.id.startsWith("local-")&&<button className="rename-session" onClick={()=>void syncLocalSession(session)} title="Sync recovered conversation">Sync</button>}<button className="rename-session" onClick={()=>renameSession(session)} aria-label={"Rename "+session.title} title="Rename session">Rename</button><button className="delete-session" onClick={()=>deleteSession(session.id)} aria-label={"Delete "+session.title} title="Delete session"><X size={13}/></button></div>)}{sessions.length===0&&<p className="history-empty">Completed conversations will sync to your account.</p>}
        <div className="rail-label mode-label">DISCUSSION MODE</div><div className="mode-list">{MODES.map(m=><button key={m[0]} className={mode===m[0]?"mode-option selected":"mode-option"} onClick={()=>{setMode(m[0]);setMobileTab("chat");}} disabled={busy}><span>{m[1]}</span><small>{m[2]}</small></button>)}</div>
        <div className="provider-hub"><div className="rail-label">PROVIDER HUB</div><strong>{visibleProviders.length} configured · {activeProviders.length} active</strong><p>Groq · Google · Cloudflare · OpenRouter</p><small>Configured endpoints only</small></div>
      </aside>
      <section className="center-stage">
        <div className="session-bar chat-group-header"><div className="session-heading"><div className="group-heading-copy"><h1>Group chat</h1></div></div><div className="session-actions"><select className="inline-mode" aria-label="Discussion mode" value={mode} onChange={e=>setMode(e.target.value)} disabled={busy}>{MODES.map(m=><option key={m[0]} value={m[0]}>{m[1]}</option>)}</select><button className="btn-quiet group-info-button" onClick={()=>{const opening=!showGroupInfo;setShowGroupInfo(opening);setMobileTab(opening?"participants":"chat");}} aria-expanded={showGroupInfo}><Users size={14}/> Group info</button>{totalTokens>0&&<span className="token-total" title="Combined reported model token usage">{totalTokens.toLocaleString()} tokens</span>}{busy?<button className="btn-danger" onClick={stopCouncil}><Pause size={13}/> Stop</button>:<button className="btn-quiet" onClick={newSession}><Plus size={13}/> New</button>}</div></div>

        {feed}
        <div className="composer-dock">{userScrolledUp&&<button className="jump-live" onClick={jumpToLive}><ArrowDown size={13}/> Jump to live</button>}<div className="composer-options"><button type="button" className={manualSearch?"web-search-tool selected":"web-search-tool"} aria-pressed={manualSearch} onClick={()=>setManualSearch(v=>!v)} disabled={busy} title="Search the web for this message"><Globe size={14}/><span>Search</span>{manualSearch&&<span className="search-tool-ready">Ready</span>}</button><span className="search-tool-hint">{manualSearch?"Manual search selected":"Auto-search when useful"}</span></div><textarea aria-label="Message the council" value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder={completed?(currentRound>=5?"Five-round cap reached. Start a new session…":"Message the group…"):"Message the group…"} rows={2} enterKeyHint="enter" onInput={e=>{e.currentTarget.style.height="auto";e.currentTarget.style.height=Math.min(e.currentTarget.scrollHeight,170)+"px";}} disabled={busy}/><div className="composer-controls"><div className="round-control"><label>Rounds <select value={rounds} onChange={e=>setRounds(Number(e.target.value))} disabled={busy}>{[1,2,3,4,5].map(n=><option key={n} value={n}>{n}</option>)}</select></label><span className="mode-current">{activeMode}</span></div>{busy?<button className="btn-danger" onClick={stopCouncil}><Square size={12} fill="currentColor"/> Stop council</button>:<button className="btn-primary" type="button" aria-label="Send message" title="Send message" onClick={()=>void startCouncil()} disabled={!prompt.trim()||activeProviders.length===0||(completed&&currentRound>=5)}><SendHorizontal size={18}/></button>}</div></div>
      </section>
      {showGroupInfo&&<aside className="right-rail inspector-open"><div className="drawer-heading"><strong>Group info</strong><button className="drawer-close" onClick={()=>{setShowGroupInfo(false);setMobileTab("chat");}} aria-label="Close group info"><X size={17}/></button></div><div className="group-info-overview"><div className="group-info-overview-icon"><Users size={17}/></div><div><strong>AI members</strong><span>{activeProviders.length} active of {visibleProviders.length} configured</span></div></div>{participants}{report}{limits}<div className="disclaimer">Provider availability, quotas and any provider charges are controlled by each provider. AI Council does not apply subscription tiers during development.</div></aside>}
    </div>
  </main>;
}
