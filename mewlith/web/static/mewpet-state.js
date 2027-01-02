// Pure size, position and walking model for the local MewPet preview.
export const MIN_SIZE=56, MAX_SIZE=176;
const clamp=(value,min,max)=>Math.min(max,Math.max(min,value));
const finite=(value,fallback=0)=>Number.isFinite(value)?value:fallback;
export function limitPet(state,width,height) {
  const w=Math.max(1,finite(width,1)),h=Math.max(1,finite(height,1));
  const size=clamp(finite(state.size,112),MIN_SIZE,MAX_SIZE);
  const rendered=Math.min(size,w,h);
  return {...state,size,rendered,x:clamp(finite(state.x),0,w-rendered),
    y:clamp(finite(state.y),0,h-rendered),direction:state.direction===-1?-1:1};
}
export function resizePet(state,size,width,height) {
  return limitPet({...state,size:finite(size,state.size)},width,height);
}
export function movePet(state,x,y,width,height) {
  return limitPet({...state,x,y},width,height);
}
export function advancePet(state,seconds,width,height) {
  const s=limitPet(state,width,height);
  if(!s.walking||s.hidden||s.reducedMotion)return s;
  let x=s.x+s.direction*84*clamp(finite(seconds),0,0.1);
  let direction=s.direction;
  const right=Math.max(0,width-s.rendered);
  if(x>=right){x=right;direction=-1;}
  if(x<=0){x=0;direction=1;}
  return limitPet({...s,x,direction},width,height);
}
export function startPet(width,height,reducedMotion=false) {
  return limitPet({size:112,x:48,y:height-136,direction:1,walking:false,hidden:false,reducedMotion:!!reducedMotion},width,height);
}

/* Place a menu beside the pet when space permits, entirely within the stage. */
export function placeMenu(state,width,height,menuWidth,menuHeight) {
  const w=Math.max(0,finite(width)),h=Math.max(0,finite(height));
  const mw=Math.min(w,Math.max(0,finite(menuWidth))),mh=Math.min(h,Math.max(0,finite(menuHeight)));
  const p=limitPet(state,w,h),gap=8;
  const options=[
    [p.x+p.rendered+gap,p.y],
    [p.x-mw-gap,p.y],
    [p.x,p.y+p.rendered+gap],
    [p.x,p.y-mh-gap],
  ];
  let best=null,overlap=Infinity;
  for(const [x,y] of options){
    const left=clamp(x,0,w-mw),top=clamp(y,0,h-mh);
    const area=Math.max(0,Math.min(left+mw,p.x+p.rendered)-Math.max(left,p.x))*
      Math.max(0,Math.min(top+mh,p.y+p.rendered)-Math.max(top,p.y));
    if(area<overlap){best={left,top};overlap=area;}
    if(overlap===0)break;
  }
  return best;
}