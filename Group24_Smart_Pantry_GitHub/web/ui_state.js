'use strict';
(function(root){
  class Session {
    constructor(){this.selectedDay='';this.labelVersion=0;}
    dayQuery(){return this.selectedDay?'?day='+encodeURIComponent(this.selectedDay):'';}
    chooseDay(day,today){this.selectedDay=day===today?'':day;}
    beginLabel(lane,file){return {version:++this.labelVersion,lane,file};}
    invalidateLabel(){this.labelVersion++;}
    labelCurrent(ticket,lane,file){return ticket.version===this.labelVersion&&ticket.lane===lane&&ticket.file===file;}
  }
  function canReturn(removal,addition){
    const a=removal.payload,b=addition.payload;
    const earlier=a.device_id===b.device_id?a.sequence<b.sequence:new Date(a.captured_at)<new Date(b.captured_at);
    return removal.kind==='removal'&&removal.status==='pending'&&removal.lane_id===addition.lane_id&&
      removal.units===addition.units&&a.revision===b.revision&&earlier&&JSON.stringify(removal.product)===JSON.stringify(addition.product);
  }
  const api={Session,canReturn};
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  else root.PantryUI=api;
})(globalThis);
