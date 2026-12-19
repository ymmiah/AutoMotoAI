/* Single central AutoMoto agent link for ALL existing Studio pages. */
import { mwConfirm, mwPrompt } from "./ui-kit.js";
export function mountStudioAgentBridge({api,host,studio,enqueue}) {
  const anchor=host.querySelector(".lead")||host.querySelector("h2");
  if(!anchor)return;
  const panel=document.createElement("section");
  panel.className="studio-agent-bridge";
  panel.setAttribute("aria-label","Central AutoMoto Agent hand-off");
  panel.innerHTML=
    '<div class="studio-agent-title"><strong>AutoMoto Agent</strong>'+
    '<span class="studio-agent-state" role="status" aria-live="polite">Checking link…</span></div>'+
    '<p class="muted">This Studio uses the same central agent, not an isolated model. Agent reviews and deployment-readiness plans are linked to a saved conversation and task ID. Nothing is deployed or published automatically.</p>'+
    '<div class="studio-agent-controls">'+
      '<fieldset id="studioAgentTeam" class="studio-agent-team" hidden><legend>Agents</legend></fieldset>'+
      '<label for="studioAgentAction">Agent workflow</label>'+
      '<select id="studioAgentAction" class="input">'+
      '<option value="review">Review project</option>'+
      '<option value="plan">Plan next work</option>'+
      '<option value="deployment_readiness">Review deployment readiness</option></select>'+
      '<label for="studioAgentMessage">Request</label>'+
      '<textarea id="studioAgentMessage" class="input" rows="2" maxlength="2200" placeholder="What should the central agent review?"></textarea>'+
      '<button class="btn primary" id="studioAgentSend" type="button" disabled>Send to central agent</button></div>'+
    '<p id="studioAgentResult" class="muted" role="status" aria-live="polite">'+
    'Your request and selected Studio are shared only when you confirm. No file bytes or secrets are included automatically.</p>';
  anchor.insertAdjacentElement("afterend",panel);
  const el=id=>panel.querySelector("#"+id);
  let ready=false;
  const status=(s,bad=false)=>{el("studioAgentResult").textContent=s;
    el("studioAgentResult").classList.toggle("bad",bad);};
  function controls(){el("studioAgentSend").disabled=!ready||
    el("studioAgentMessage").value.trim().length<5;}
  /* Agents (Developer Studio): AutoMoto is always on; tick Mew or any later agent to add it. Several can be
     on at once; each request goes to the best one, and @Name in the request forces one. The selection is
     remembered per project. Names come from the server (mewlith/agents.py), never hard-coded here. */
  const session="studio-"+studio+"-"+Math.random().toString(36).slice(2,10);
  let agentList=[];
  const project=()=>studio==="developer"&&host.querySelector("#dsTrustState")?.textContent?.startsWith("Trusted")
    ?(host.querySelector("#dsPath")?.value?.trim()||null):null;
  function chosenAgents(){
    return [...panel.querySelectorAll('#studioAgentTeam input:checked')].map(x=>x.value);
  }
  async function saveAgents(){
    try{await api("/api/agents/selection",{workspace:project(),agents:chosenAgents()},"PUT");}
    catch(e){status("Couldn't remember the agents: "+e.message,true);}
  }
  async function addAgentPicker(){
    agentList=[];
    let data;
    try{data=await api("/api/agents"+(project()?"?workspace="+encodeURIComponent(project()):""));}
    catch{return;}
    agentList=(data.agents||[]).filter(a=>a.studios?.includes(studio));
    const box=el("studioAgentTeam");
    if(agentList.length<2)return;
    box.querySelectorAll("label").forEach(x=>x.remove());
    for(const a of agentList){
      const lab=document.createElement("label");
      lab.className="studio-agent-pick";
      const cb=document.createElement("input");
      cb.type="checkbox";cb.value=a.id;
      cb.checked=a.default||(data.active||[]).includes(a.id);
      cb.disabled=!!a.default;
      cb.addEventListener("change",()=>void saveAgents());
      lab.append(cb," "+a.name+(a.default?" (always on)":" - "+a.role));
      box.appendChild(lab);
    }
    box.hidden=false;
  }
  function showSuggestion(card,resend){
    panel.querySelector(".studio-agent-suggest")?.remove();
    if(!card)return;
    const strip=document.createElement("div");
    strip.className="studio-agent-suggest";
    strip.setAttribute("role","note");
    const text=document.createElement("span");
    text.textContent=card.text+" ";
    strip.appendChild(text);
    for(const act of card.actions||[]){
      const b=document.createElement("button");
      b.type="button";b.className="btn sm";b.dataset.action=act.id;b.textContent=act.label;
      b.addEventListener("click",async()=>{
        strip.remove();
        try{
          const r=await api("/api/agents/suggestion",{agent:card.id,topic:card.topic,session,action:act.id,
            workspace:project()});
          if(act.id==="add_project")await addAgentPicker();
          if(act.id==="add_once"||act.id==="add_project")await resend(r.use_agents);
        }catch(e){status("Couldn't save that choice: "+e.message,true);}
      });
      strip.appendChild(b);
    }
    el("studioAgentResult").insertAdjacentElement("beforebegin",strip);
  }
  async function load(){
    try{
      const data=await api("/api/agent/studios/catalog");
      const match=data.studios?.find(x=>x.id===studio);
      if(!match?.connected||data.central_agent!=="AutoMoto Agent")
        throw Error("The central agent did not register this Studio.");
      ready=true;
      void addAgentPicker();
      panel.querySelector(".studio-agent-state").textContent="Connected to central agent";
      controls();
    }catch(e){
      ready=false;controls();
      panel.querySelector(".studio-agent-state").textContent="Agent link unavailable";
      status("Central agent handshake failed: "+e.message,true);
    }
  }
  async function handoff(){
    const note=el("studioAgentMessage").value.trim();
    if(!ready||note.length<5)return;
    const action=el("studioAgentAction").value;
    const explanation="Send this "+studio+" Studio request to the central AutoMoto Agent "+
      "as a REVIEW-ONLY task? It will create a saved Agent conversation and audit task. "+
      "Risky tools are denied for this hand-off. No deployment, publication, installation "+
      "or file upload is authorised.";
    if(!await mwConfirm(explanation))return;
    const req={studio,action,request:note,confirmed:true,accept_agent_review_only:true};
    if(agentList.length>1)req.agents=chosenAgents();
    req.session=session;
    if(studio==="developer"&&host.querySelector("#dsTrustState")?.textContent?.startsWith("Trusted")){
      const folder=host.querySelector("#dsPath")?.value?.trim();
      if(folder)req.workspace=folder;
    }
    el("studioAgentMessage").value="";
    controls();
    await submit(req,note,action);
    if(agentList.length>1){
      try{
        const s=await api("/api/agents/suggest",{text:note,agents:req.agents,session,workspace:project()});
        showSuggestion(s.suggestion,async(agents)=>submit({...req,agents},note,action));
      }catch{/* a suggestion is optional; the request already went to the active agents */}
    }
  }
  async function submit(req,note,action){
    const send=enqueue||(async(item)=>item.run());
    status("Queued. This studio stays open. The task starts when the one ahead of it finishes.");
    try{
      await send({studio,title:action+": "+note.slice(0,80),run:async(job)=>{
        await job.update("Asking the central agent…");
        const result=await api("/api/agent/studios/handoff",req);
        if(!result.linked||!result.conversation_id||result.deployment_started)
          throw Error("Agent did not confirm a safe, linked hand-off.");
        status("Linked as task "+result.task_id+". The studio stayed open. Open the conversation when you want it.");
        return result;
      }});
    }catch(e){status("Agent hand-off refused: "+e.message,true);}
  }
  el("studioAgentMessage").addEventListener("input",controls);
  el("studioAgentSend").addEventListener("click",()=>void handoff());
  void load();
}
