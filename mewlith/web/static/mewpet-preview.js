/* MewPet: optional local companion preview, not an OS overlay. */
import { h } from "./app-dom.js";
import { MIN_SIZE,MAX_SIZE,startPet,limitPet,resizePet,movePet,advancePet,placeMenu } from "./mewpet-state.js";

const CAT = `<svg class="mp-cat" viewBox="0 0 180 150" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
<defs><linearGradient id="mp-fur" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#b79aff"/><stop offset="1" stop-color="#6947bd"/></linearGradient><linearGradient id="mp-face" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#f6efff"/><stop offset="1" stop-color="#d9c7fa"/></linearGradient></defs>
<ellipse cx="92" cy="137" rx="64" ry="7" fill="#0c1020" opacity=".32"/>
<path class="mp-tail" d="M49 101C5 107 6 76 22 64c9-7 19 2 13 10-7 8-3 15 12 13" fill="none" stroke="#9370e6" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>
<ellipse cx="83" cy="103" rx="50" ry="28" fill="url(#mp-fur)" stroke="#4b347f" stroke-width="3"/>
<path class="mp-leg-a" d="M50 115q-9 11-7 17l15 1 8-15M105 113q-5 12-2 19h16l6-16" fill="#bd9fff" stroke="#4b347f" stroke-width="3" stroke-linejoin="round"/>
<path class="mp-leg-b" d="M73 115q-6 11-4 18h15l8-15M125 111q-5 13-2 20h16l5-15" fill="#7957ca" stroke="#4b347f" stroke-width="3" stroke-linejoin="round"/>
<path d="M89 55 83 18q-1-8 6-5l31 24 24-2 21-24q6-5 8 4l-1 43q9 15 3 33-8 26-43 29-34 3-54-21-16-20 11-44Z" fill="url(#mp-fur)" stroke="#4b347f" stroke-width="4" stroke-linejoin="round"/>
<path d="m94 42-4-20 20 17ZM151 39l15-20-2 25Z" fill="#f5b8d8"/>
<path d="M91 80q12-15 28-7 12-9 25-1 19-1 23 17-2 18-30 22-33 4-46-11-9-11 0-20Z" fill="url(#mp-face)"/>
<g class="mp-eyes" fill="#24193f"><ellipse cx="109" cy="70" rx="5.5" ry="8"/><ellipse cx="151" cy="69" rx="5.5" ry="8"/><circle cx="111" cy="67" r="1.6" fill="#fff"/><circle cx="153" cy="66" r="1.6" fill="#fff"/></g>
<path d="M126 83q4-4 8 0l-4 4Z" fill="#a65b80"/><path d="M130 87v4m0 0q-5 5-9 0m9 0q4 5 9 0" fill="none" stroke="#5c3a68" stroke-width="1.8" stroke-linecap="round"/>
<path d="m89 87 13 2m-11 4 13 1m57-7 12-3m-12 9 12-2" stroke="#8b6aaa" stroke-width="1.5" stroke-linecap="round"/>
<path d="M117 30q7-7 15 0l5-6 9 3-7 13-7 3-8-6Z" fill="#6449b2" opacity=".65"/>
<circle cx="88" cy="108" r="7" fill="#61dacd" stroke="#4b347f" stroke-width="2"/><path d="m85 108 2 2 4-5" fill="none" stroke="#3b4b59" stroke-width="1.5"/>
</svg>`;

export function mountMewPet({page}) {
  if(!document.querySelector("#mewpet-css")){
    const css=h("link",{id:"mewpet-css",rel:"stylesheet",href:"/static/mewpet-preview.css"});
    document.head.appendChild(css);
  }
  const root=h("section",{class:"mp-shell","aria-label":"MewPet companion prototype"});
  page("MewPet","Your optional desktop companion. Try the controls in a simulated desktop; it cannot operate your computer.",root);
  const top=h("div","mp-head",h("div",null,h("div","mp-eyebrow","MEWLITH · COMPANION"),h("h3",null,"Make MewPet yours"),h("p","mp-sub","Choose a size, let MewPet walk, or keep it still. No desktop monitoring.")),h("div","mp-badge","PREVIEW ONLY"));
  const osButtons=["Windows","macOS","Linux"].map((name,i)=>h("button",{type:"button",class:"mp-tab","aria-pressed":String(i===0),dataset:{platform:name.toLowerCase()}},name));
  const tabs=h("div",{class:"mp-tabs","aria-label":"Desktop concept"},...osButtons);
  const stage=h("div",{class:"mp-stage",dataset:{platform:"windows"},"aria-label":"Simulated desktop preview"});
  const label=h("span","mp-stage-label","Windows concept · simulated desktop");
  const wallpaper=h("div",{"aria-hidden":"true",class:"mp-wallpaper"},h("div","mp-orb mp-orb-a"),h("div","mp-orb mp-orb-b"));
  const fake=h("div",{"aria-hidden":"true",class:"mp-fake-window"},h("div","mp-fake-bar",h("span","mp-dot"),h("span","mp-dot"),h("span","mp-dot"),h("span","mp-fake-title","Mewlith")),
    h("div","mp-fake-content",h("img",{src:"/static/brand/mewlith-app-icon-violet.svg",alt:""}),h("div",null,h("b",null,"Your workspace"),h("p",null,"Chat · Studios · Local files"))),
    h("div","mp-lines",h("i"),h("i"),h("i")));
  const dock=h("div",{"aria-hidden":"true",class:"mp-dock"},...["⌂","▤","✦","▣"].map(x=>h("span",null,x)));
  const pet=h("button",{type:"button",class:"mp-pet","aria-label":"MewPet. Click for companion menu; use arrow keys to move.",dataset:{walking:"false"}});
  if(!window.mewlithSetSafeHtml)return;
  window.mewlithSetSafeHtml(pet,CAT); // fixed original SVG only; no user or model content
  const menu=h("div",{class:"mp-menu",hidden:true},h("strong",null,"Hello! I’m MewPet."),h("p",null,"Preview only · Computer control off"),h("a",{class:"btn sm",href:"#/new"},"Open Mewlith chat"),h("button",{type:"button",class:"btn sm",id:"mpCloseMenu"},"Close"));
  stage.append(wallpaper,label,fake,dock,pet,menu);
  const size=h("input",{type:"range",id:"mpSize",min:MIN_SIZE,max:MAX_SIZE,step:8,value:112,"aria-label":"Pet size"});
  const sizeText=h("output",{for:"mpSize",class:"mp-size-value"},"112 px");
  const walk=h("button",{type:"button",id:"mpWalk",class:"btn primary","aria-pressed":"false"},"Start walking");
  const hide=h("button",{type:"button",id:"mpHide",class:"btn"},"Hide pet");
  const reset=h("button",{type:"button",id:"mpReset",class:"btn"},"Reset position");
  const status=h("p",{class:"mp-status",id:"mpStatus",role:"status","aria-live":"polite"},"Paused · no permission granted");
  const controls=h("div","mp-controls",h("div","mp-size",h("label",{for:"mpSize"},"Pet size"),sizeText,size,h("div","mp-range-label",h("span",null,"Small"),h("span",null,"Large"))),
      h("div","mp-actions",walk,hide,reset),status);
  root.append(top,tabs,stage,controls,h("div","mp-info",h("b",null,"Your control stays with you."),h("span",null,"Click the pet for chat. Drag it or use arrow keys. It cannot grant permission, click other apps or start itself.")));
  const reduced=window.matchMedia("(prefers-reduced-motion: reduce)");
  let state=startPet(stage.clientWidth,stage.clientHeight,reduced.matches),frame=0,previous=0,drag=null,suppressClick=false;
  const bounds=()=>[stage.clientWidth,stage.clientHeight];
  function hideMenu(){menu.hidden=true;}
  function draw(announce=false){
    state=limitPet(state,...bounds());
    pet.hidden=state.hidden;
    pet.style.width=state.rendered+"px";pet.style.height=state.rendered+"px";
    pet.style.transform=`translate3d(${state.x}px,${state.y}px,0)`;
    pet.style.setProperty("--mp-direction",String(state.direction));
    pet.dataset.walking=String(state.walking&&!state.reducedMotion&&!state.hidden);
    sizeText.textContent=state.size+" px";size.value=String(state.size);
    walk.textContent=state.walking?"Pause walking":"Start walking";walk.setAttribute("aria-pressed",String(state.walking));
    walk.disabled=state.hidden||state.reducedMotion;
    hide.textContent=state.hidden?"Show pet":"Hide pet";
    if(announce)status.textContent=state.hidden?"Hidden · no desktop control":state.reducedMotion?"Reduced motion · walking disabled":state.walking?"Walking inside preview · no permissions":"Paused · no permission granted";
    if(!menu.hidden){
      const position=placeMenu(state,...bounds(),menu.offsetWidth,menu.offsetHeight);
      menu.style.left=position.left+"px";menu.style.top=position.top+"px";
    }
  }
  function stopLoop(){if(frame)cancelAnimationFrame(frame);frame=0;previous=0;}
  function tick(t){
    if(!root.isConnected||!state.walking||state.hidden||state.reducedMotion){stopLoop();return;}
    state=advancePet(state,previous?(t-previous)/1000:0,...bounds());previous=t;draw();
    frame=requestAnimationFrame(tick);
  }
  function pause(){state={...state,walking:false};stopLoop();draw(true);}
  walk.onclick=()=>{if(state.walking){pause();return;}if(state.hidden||state.reducedMotion)return;hideMenu();state={...state,walking:true};draw(true);frame=requestAnimationFrame(tick);};
  hide.onclick=()=>{pause();hideMenu();state={...state,hidden:!state.hidden};draw(true);};
  reset.onclick=()=>{pause();hideMenu();state=movePet(state,48,stage.clientHeight-state.rendered-22,...bounds());draw(true);};
  size.oninput=()=>{state=resizePet(state,Number(size.value),...bounds());draw(true);};
  osButtons.forEach(button=>button.onclick=()=>{pause();hideMenu();stage.dataset.platform=button.dataset.platform;
      osButtons.forEach(b=>b.setAttribute("aria-pressed",String(b===button)));label.textContent=button.textContent+" concept · simulated desktop";draw(true);});
  pet.addEventListener("pointerdown",e=>{if(e.button!==0)return;pause();hideMenu();drag={id:e.pointerId,x:e.clientX,y:e.clientY,px:state.x,py:state.y};suppressClick=false;pet.setPointerCapture(e.pointerId);});
  pet.addEventListener("pointermove",e=>{if(!drag||drag.id!==e.pointerId)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>5)suppressClick=true;state=movePet(state,drag.px+dx,drag.py+dy,...bounds());draw();});
  function endDrag(e){if(drag?.id===e.pointerId){drag=null;if(pet.hasPointerCapture(e.pointerId))pet.releasePointerCapture(e.pointerId);}}
  pet.addEventListener("pointerup",endDrag);pet.addEventListener("pointercancel",endDrag);pet.addEventListener("lostpointercapture",endDrag);
  pet.onclick=()=>{if(suppressClick){suppressClick=false;return;}pause();menu.hidden=!menu.hidden;draw(true);};
  pet.addEventListener("keydown",e=>{const keys={ArrowLeft:[-12,0],ArrowRight:[12,0],ArrowUp:[0,-12],ArrowDown:[0,12]};if(e.key==="Escape"){hideMenu();return;}if(!keys[e.key])return;e.preventDefault();pause();hideMenu();state=movePet(state,state.x+keys[e.key][0],state.y+keys[e.key][1],...bounds());draw();});
  menu.querySelector("#mpCloseMenu").onclick=()=>{hideMenu();pet.focus();};
  menu.addEventListener("keydown",e=>{if(e.key==="Escape"){hideMenu();pet.focus();}});
  function motionChanged(){state={...state,reducedMotion:reduced.matches};pause();}
  reduced.addEventListener("change",motionChanged);
  const ro=new ResizeObserver(()=>draw());ro.observe(stage);
  const observer=new MutationObserver(()=>{if(!root.isConnected){stopLoop();ro.disconnect();reduced.removeEventListener("change",motionChanged);observer.disconnect();}});
  observer.observe(document.querySelector("#view"),{childList:true,subtree:true});
  draw(true);
}
