import assert from "node:assert/strict";
import {test} from "node:test";
import {startPet,limitPet,advancePet,resizePet,movePet,MIN_SIZE,MAX_SIZE,placeMenu} from "../mewlith/web/static/mewpet-state.js";

test("default paused, no motion without explicit walking",()=>{
  let s=startPet(500,300);
  assert.equal(s.walking,false);
  assert.deepEqual(advancePet(s,5,500,300),s);
});
test("walk moves and bounces inside bounds",()=>{
  let s={...startPet(300,200),walking:true};
  for(let i=0;i<200;i++){s=advancePet(s,.1,300,200);assert.ok(s.x>=0&&s.x+s.rendered<=300);}
  assert.notEqual(s.x,48);
});
test("pause, hide and reduced motion do not move",()=>{
  for(const flags of [{walking:false},{walking:true,hidden:true},{walking:true,reducedMotion:true}]){
    let s={...startPet(600,300),...flags};assert.equal(advancePet(s,.1,600,300).x,s.x);
  }
});
test("drag/size clamp including narrow desktop",()=>{
  let s=startPet(500,300);
  s=resizePet(s,1000,500,300);assert.equal(s.size,MAX_SIZE);
  s=movePet(s,900,-100,500,300);assert.equal(s.x,500-s.rendered);assert.equal(s.y,0);
  s=limitPet(s,44,31);assert.equal(s.rendered,31);assert.ok(s.x<=13&&s.y===0);
  s=resizePet(s,1,500,300);assert.equal(s.size,MIN_SIZE);
});
test("nonfinite and large delta cannot escape region",()=>{
  let s=limitPet({size:NaN,x:Infinity,y:NaN,direction:5,walking:true},200,200);
  assert.equal(s.size,112);assert.equal(s.x,0);assert.equal(s.direction,1);
  assert.ok(advancePet(s,10,200,200).x<=9);
});

test("menu avoids the pet near each edge when there is room",()=>{
  for(const [x,y] of [[0,0],[440,0],[0,180],[440,180],[200,90]]){
    const s=movePet(resizePet(startPet(600,340),160,600,340),x,y,600,340);
    const m=placeMenu(s,600,340,225,130);
    assert.ok(m.left>=0&&m.top>=0&&m.left+225<=600&&m.top+130<=340);
    assert.ok(m.left+225<=s.x||m.left>=s.x+s.rendered||m.top+130<=s.y||m.top>=s.y+s.rendered);
  }
});
test("menu remains bounded when the stage cannot fit both",()=>{
  const s=startPet(90,90);
  const m=placeMenu(s,90,90,225,130);
  assert.deepEqual(m,{left:0,top:0});
});