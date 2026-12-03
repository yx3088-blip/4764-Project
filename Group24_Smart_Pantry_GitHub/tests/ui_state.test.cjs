const test=require('node:test');
const assert=require('node:assert/strict');
const {Session,canReturn}=require('../web/ui_state.js');

test('automatic current day follows server date across midnight',()=>{
  const state=new Session();
  assert.equal(state.dayQuery(),'');
  state.chooseDay('2026-11-28','2026-11-29');
  assert.equal(state.dayQuery(),'?day=2026-11-28');
  state.chooseDay('2026-11-30','2026-11-30');
  assert.equal(state.dayQuery(),'');
});

test('late label result cannot overwrite another lane, photo or edited form',()=>{
  const state=new Session();
  const photo={name:'label.png'};
  const ticket=state.beginLabel('1',photo);
  assert.equal(state.labelCurrent(ticket,'1',photo),true);
  assert.equal(state.labelCurrent(ticket,'2',photo),false);
  assert.equal(state.labelCurrent(ticket,'1',{name:'new.png'}),false);
  state.invalidateLabel();
  assert.equal(state.labelCurrent(ticket,'1',photo),false);
  const older=state.beginLabel('1',photo);
  const newer=state.beginLabel('1',photo);
  assert.equal(state.labelCurrent(older,'1',photo),false);
  assert.equal(state.labelCurrent(newer,'1',photo),true);
});

test('return options require an earlier removal and matching revision',()=>{
  const removal={kind:'removal',status:'pending',lane_id:1,units:1,product:{name:'Tea'},payload:{device_id:'rack',sequence:1,revision:1}};
  const addition={kind:'addition',status:'pending',lane_id:1,units:1,product:{name:'Tea'},payload:{device_id:'rack',sequence:2,revision:1}};
  assert.equal(canReturn(removal,addition),true);
  assert.equal(canReturn({...removal,payload:{...removal.payload,sequence:3}},addition),false);
  assert.equal(canReturn({...removal,payload:{...removal.payload,revision:2}},addition),false);
});
