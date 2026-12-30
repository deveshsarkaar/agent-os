/* Avatar Stage - original procedural Canvas2D character busts for the Ghar Leads meeting.
   No external models or raster character assets. Lip sync reads a Web Audio AnalyserNode. */
(function(){
  'use strict';
  if(typeof window==='undefined' || typeof document==='undefined') return;
  var STAGES=[], SPEAKER=null, ANALYSER=null, AMBIENT=false, AMBIENT_ID=null, BUF=null, ENERGY=0, ZCR=0, FRAMES=0;
  var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  function hash(s){ var h=2166136261; s=String(s||''); for(var i=0;i<s.length;i++){ h^=s.charCodeAt(i); h=Math.imul(h,16777619); } return h>>>0; }
  function pal(a,opts){
    var seed=hash((a&&a.id)+'|'+(a&&a.name)+'|'+(opts&&opts.index));
    var female=/female|f$/i.test(String(a&&a.gender||'')) || ((opts&&opts.index)%2===1 && !a.gender);
    var skins=['#8d5524','#a86b3c','#c68642','#b97a4a','#6f4426','#d9a066'];
    var hairs=['#17120f','#241812','#2e1b12','#3a2418','#101418'];
    var shirts=['#2563eb','#0f766e','#7c3aed','#be123c','#b45309','#0369a1','#15803d'];
    return {female:female, skin:skins[seed%skins.length], skinDark:'rgba(40,20,10,.28)', hair:hairs[(seed>>>3)%hairs.length]||'#17120f', hairHi:'rgba(255,255,255,.10)', shirt:shirts[(seed>>>5)%shirts.length]||'#2563eb', lip:female?'#9f3a4a':'#6f3b32', seed:seed};
  }
  function size(st){
    var r=st.canvas.getBoundingClientRect(); var w=Math.max(72, Math.round(r.width||st.canvas.clientWidth||120)); var h=Math.max(72, Math.round(r.height||st.canvas.clientHeight||120));
    var dpr=Math.min(window.devicePixelRatio||1,1.5); var pw=Math.round(w*dpr), ph=Math.round(h*dpr);
    if(st.canvas.width!==pw||st.canvas.height!==ph){ st.canvas.width=pw; st.canvas.height=ph; }
    st.w=w; st.h=h; st.dpr=dpr;
  }
  function mount(canvas,agent,opts){
    if(!canvas||!canvas.getContext) return null;
    var old=canvas.__pvAvatar; if(old){ var ix=STAGES.indexOf(old); if(ix>=0) STAGES.splice(ix,1); }
    var st={canvas:canvas,ctx:canvas.getContext('2d'),agent:agent||{},id:String((agent&&agent.id)||''),phase:Math.random()*6.28,seed:hash(String(agent&&agent.name)+'|'+(opts&&opts.index)),p:pal(agent,opts||{}),nextBlink:performance.now()/1000+1+Math.random()*3,mouth:0,gestureLift:0,gesture:'idle',gw:{explain:0,point:0,openpalm:0,bothhands:0},speaking:false,frames:0};
    size(st); canvas.__pvAvatar=st; STAGES.push(st); try{ draw(st, performance.now()/1000); st.frames=1; }catch(e){} return st;
  }
  function measure(){
    ENERGY=0; ZCR=0;
    if(!ANALYSER) return;
    try{
      if(!BUF||BUF.length!==ANALYSER.fftSize) BUF=new Uint8Array(ANALYSER.fftSize);
      ANALYSER.getByteTimeDomainData(BUF); var sum=0, zc=0, prev=BUF[0];
      for(var i=0;i<BUF.length;i++){ var v=(BUF[i]-128)/128; sum+=v*v; if((v>=0)!==(prev>=0)) zc++; prev=v; }
      var rms=Math.sqrt(sum/BUF.length); ENERGY=Math.min(1,Math.max(0,(rms-0.012)*3.4)); ZCR=Math.min(1,zc/Math.max(1,BUF.length)*10);
    }catch(e){ ENERGY=0; ZCR=0; }
  }
  function draw(st,t){
    var c=st.ctx,w=st.w,h=st.h,p=st.p; if(!c||!w||!h) return;
    c.setTransform(st.dpr,0,0,st.dpr,0,0); c.clearRect(0,0,w,h);
    var speaking=st.speaking;
    var motion=reduce?0.35:1;
    var breathe=Math.sin(t*1.55+st.phase)*h*0.012*motion;
    var sway=Math.sin(t*0.62+st.phase)*w*0.018*motion*(speaking?0.55:1);
    var tilt=Math.sin(t*0.9+st.phase*1.7)*0.045*motion + (speaking?Math.sin(t*2.7+st.phase)*0.045*motion:0);
    var gw=st.gw||{explain:0,point:0,openpalm:0,bothhands:0};
    var gsum=(gw.explain||0)+(gw.point||0)+(gw.openpalm||0)+(gw.bothhands||0);
    var wE=gsum>0.01?(gw.explain||0)/gsum:1;
    var wP=gsum>0.01?(gw.point||0)/gsum:0;
    var wO=gsum>0.01?(gw.openpalm||0)/gsum:0;
    var wB=gsum>0.01?(gw.bothhands||0)/gsum:0;
    var lift=st.gestureLift;
    var torsoX=Math.sin(t*1.12+st.phase)*w*0.010*motion*(speaking?0.9:0.35);
    var torsoRot=Math.sin(t*0.84+st.phase*0.6)*0.018*motion*(speaking?1:0.4);
    st.torsoX=torsoX; st.torsoRot=torsoRot;
    c.save(); c.translate(w/2+torsoX, h*0.80+breathe); c.rotate(torsoRot);
    var grad=c.createLinearGradient(0,-h*0.25,0,h*0.22); grad.addColorStop(0,p.shirt); grad.addColorStop(1,'#0b1220');
    c.fillStyle=grad; c.beginPath(); c.moveTo(-w*0.36,h*0.22); c.quadraticCurveTo(-w*0.34,-h*0.05,-w*0.16,-h*0.09); c.quadraticCurveTo(0,-h*0.125,w*0.16,-h*0.09); c.quadraticCurveTo(w*0.34,-h*0.05,w*0.36,h*0.22); c.closePath(); c.fill();
    c.strokeStyle='rgba(255,255,255,.22)'; c.lineWidth=Math.max(1,w*0.012); c.beginPath(); c.moveTo(-w*0.065,-h*0.083); c.lineTo(0,-h*0.025); c.lineTo(w*0.065,-h*0.083); c.stroke();
    var armY=-h*0.02;
    c.lineCap='round'; c.strokeStyle=p.shirt; c.lineWidth=w*0.105;
    /* FE-PROD-27: pose targets for explain, point, open palm and both hands. Weights blend smoothly, never random. */
    var gx=wE*(w*0.30+lift*w*0.06) + wP*(w*0.355) + wO*(w*0.365) + wB*(w*0.350);
    var gy=wE*(armY+h*0.09-lift*h*0.16) + wP*(armY-h*0.010) + wO*(armY-h*0.045) + wB*(armY-h*0.085);
    var elbowLift=wP*0.025 + wO*0.045 + wB*0.065;
    var lx0=-w*0.33, ly0=armY+h*0.16, lx1=-w*0.350, ly1=armY-h*0.080;
    var lx=lx0+(lx1-lx0)*wB, ly=ly0+(ly1-ly0)*wB;
    c.beginPath(); c.moveTo(-w*0.275,armY); c.quadraticCurveTo(-w*0.365,armY+h*0.075-wB*h*0.10,lx,ly); c.stroke();
    c.beginPath(); c.moveTo(w*0.275,armY); c.quadraticCurveTo(w*0.345,armY+h*0.06-elbowLift*h,gx,gy); c.stroke();
    function palmFingers(cx,cy,alpha,dir){
      if(alpha<=0.30) return;
      c.save(); c.globalAlpha=Math.min(1,alpha); c.strokeStyle=p.skin; c.lineWidth=w*0.022; c.lineCap='round';
      var angs=[-0.38,-0.13,0.13,0.38];
      for(var k=0;k<angs.length;k++){
        var an=angs[k]*dir;
        c.beginPath(); c.moveTo(cx+Math.sin(an)*w*0.020, cy-h*0.030); c.lineTo(cx+Math.sin(an)*w*0.072, cy-h*0.030-Math.cos(an)*h*0.070); c.stroke();
      }
      c.restore();
    }
    c.fillStyle=p.skin; c.beginPath(); c.arc(lx,ly,w*0.044,0,6.283); c.fill();
    palmFingers(lx,ly,wB,-1);
    c.beginPath(); c.arc(gx,gy,w*0.048,0,6.283); c.fill();
    if(wP>0.30){
      c.save(); c.globalAlpha=Math.min(1,wP); c.strokeStyle=p.skin; c.lineWidth=w*0.030; c.lineCap='round';
      c.beginPath(); c.moveTo(gx,gy); c.lineTo(gx+w*0.042,gy-h*0.074); c.stroke();
      c.beginPath(); c.moveTo(gx+w*0.012,gy-h*0.006); c.lineTo(gx+w*0.034,gy+h*0.022); c.stroke();
      c.restore();
    }
    palmFingers(gx,gy,wO+wB,1);
    c.restore();
    c.save(); c.translate(w/2+sway,h*0.57+breathe*0.5); c.rotate(tilt);
    c.fillStyle=p.skin; c.fillRect(-w*0.055,h*0.055,w*0.11,h*0.11);
    c.fillStyle=p.skin; c.beginPath(); c.ellipse(-w*0.155,h*0.005,w*0.028,h*0.045,0,0,6.283); c.fill(); c.beginPath(); c.ellipse(w*0.155,h*0.005,w*0.028,h*0.045,0,0,6.283); c.fill();
    c.fillStyle=p.skin; c.beginPath(); c.ellipse(0,0,w*0.148,h*0.16,0,0,6.283); c.fill();
    c.fillStyle=p.hair; c.beginPath(); c.ellipse(0,-h*0.055,w*0.158,h*0.135,Math.PI,0,true); c.lineTo(w*0.155,-h*0.03); c.quadraticCurveTo(w*0.05,-h*0.105,0,-h*0.095); c.quadraticCurveTo(-w*0.10,-h*0.10,-w*0.155,-h*0.03); c.closePath(); c.fill();
    if(p.female){ c.beginPath(); c.ellipse(0,h*0.085,w*0.165,h*0.15,0,0,Math.PI); c.fill(); c.beginPath(); c.arc(w*0.02,-h*0.19,w*0.065,0,6.283); c.fill(); }
    c.fillStyle=p.hairHi; c.beginPath(); c.ellipse(-w*0.045,-h*0.10,w*0.07,h*0.02,-0.4,0,6.283); c.fill();
    var blink=0; if(t>st.nextBlink){ var dt=t-st.nextBlink; if(dt<0.13) blink=Math.sin(dt/0.13*Math.PI); else st.nextBlink=t+1.6+Math.random()*3.2; }
    var eyeH=(h*0.018)*(1-blink*0.92), ex=w*0.060, ey=-h*0.005;
    c.fillStyle='#fff'; c.beginPath(); c.ellipse(-ex,ey,w*0.034,Math.max(0.4,eyeH),0,0,6.283); c.fill(); c.beginPath(); c.ellipse(ex,ey,w*0.034,Math.max(0.4,eyeH),0,0,6.283); c.fill();
    /* eye contact: while speaking pupils hold steady on the viewer with only a tiny saccade */
    var gazeX=speaking?Math.sin(t*1.9+st.phase)*w*0.0045:sway*0.35;
    var gazeY=speaking?Math.sin(t*1.3+st.phase*0.7)*h*0.0025:0;
    st.gazeX=gazeX; st.gazeY=gazeY;
    if(blink<0.6){ c.fillStyle='#24140c'; c.beginPath(); c.arc(-ex+gazeX,ey+gazeY,w*0.016,0,6.283); c.fill(); c.beginPath(); c.arc(ex+gazeX,ey+gazeY,w*0.016,0,6.283); c.fill(); }
    var brow=speaking?Math.max(0,ENERGY)*(reduce?0.5:1)*h*0.02:0;
    c.strokeStyle=p.hair; c.lineWidth=Math.max(1,w*0.012); c.lineCap='round'; c.beginPath(); c.moveTo(-ex-w*0.038,ey-h*0.034-brow); c.quadraticCurveTo(-ex,ey-h*0.05-brow,-ex+w*0.036,ey-h*0.034-brow); c.stroke(); c.beginPath(); c.moveTo(ex-w*0.036,ey-h*0.034-brow); c.quadraticCurveTo(ex,ey-h*0.05-brow,ex+w*0.038,ey-h*0.034-brow); c.stroke();
    c.strokeStyle=p.skinDark; c.lineWidth=1.4; c.beginPath(); c.moveTo(0,ey+h*0.012); c.quadraticCurveTo(-w*0.02,h*0.046,0,h*0.054); c.stroke();
    var m=Math.max(0,Math.min(1,st.mouth)); var open=m*h*0.068; var mw=w*0.072*(1+(0.5-ZCR)*0.18); var my=h*0.094;
    c.fillStyle=p.lip; c.beginPath(); c.ellipse(0,my,mw,(h*0.012)+open,0,0,6.283); c.fill();
    if(open>h*0.004){ c.fillStyle='#2a0d12'; c.beginPath(); c.ellipse(0,my+open*0.08,mw*0.78,open*0.78,0,0,6.283); c.fill(); }
    c.strokeStyle=p.lip; c.lineWidth=Math.max(1.2,w*0.012); c.beginPath(); c.moveTo(-mw,my); c.quadraticCurveTo(0,my+Math.min(h*0.012,open*0.4),mw,my); c.stroke();
    c.restore();
  }
  var LASTT=0;
  function renderFrame(now){
    FRAMES++; var t=now/1000; measure();
    var i=0;
    for(i=STAGES.length-1;i>=0;i--){ if(!STAGES[i].canvas.isConnected) STAGES.splice(i,1); }
    if(!document.hidden){
      for(i=0;i<STAGES.length;i++){
        var st=STAGES[i];
        try{
          if(st.frames%20===0) size(st);

        var isAmb=AMBIENT || !!(AMBIENT_ID && st.id===AMBIENT_ID);
        st.speaking=!!((SPEAKER && st.id===SPEAKER) || isAmb);
        var target=0;
        if(st.speaking){
          if(isAmb && ENERGY<=0.025) target=0.28+0.24*Math.abs(Math.sin(t*11+st.phase));
          else if(ENERGY>0.025) target=Math.min(1, ENERGY*(0.8+0.35*Math.abs(Math.sin(t*19+st.phase))));
        }
        st.mouth += (target-st.mouth)*(target>st.mouth?0.55:0.32);
        if(st.mouth<0.015) st.mouth*=0.75;
        var e=(isAmb && ENERGY<=0.025)?0.45:ENERGY;
        var lift=0;
        if(st.speaking){
          var beat=Math.max(0,Math.sin(t*2.3+st.phase*0.8));
          lift=(reduce?0.35:1)*Math.min(1,e*1.4)*(0.15+0.85*beat);
        }
        st.gestureLift += (lift-st.gestureLift)*0.12;
        if(!st.gw) st.gw={explain:0,point:0,openpalm:0,bothhands:0};
        var gNames=['explain','point','openpalm','bothhands'];
        var gTarget='';
        if(st.speaking && (ENERGY>0.03 || (isAmb && ENERGY<=0.025))){
          var step=Math.floor((t+st.phase*1.15)/1.9)+(st.seed%4);
          gTarget=gNames[((step%4)+4)%4];
        }
        for(var gi=0; gi<gNames.length; gi++){
          var gk=gNames[gi]; var tv=(gk===gTarget)?1:0;
          st.gw[gk]+=(tv-st.gw[gk])*(tv?0.085:0.065);
        }
        var gTop=0,gName='idle';
        for(var gj=0; gj<gNames.length; gj++){ if(st.gw[gNames[gj]]>gTop){ gTop=st.gw[gNames[gj]]; gName=gNames[gj]; } }
        st.gesture=(gTop>0.25)?gName:'idle';
        draw(st,t); st.frames++;
        }catch(e){}
      }
    }
  }
  function tick(now){ LASTT=now; try{ renderFrame(now); }catch(e){} if(typeof window.requestAnimationFrame==='function') window.requestAnimationFrame(tick); }
  function fallbackTick(){ if(document.hidden) return; var now=performance.now(); if(now-LASTT<450) return; LASTT=now; renderFrame(now); }
  if(typeof window.setInterval==='function') window.setInterval(fallbackTick,500);
  window.PVAvatarStage={
    mount:mount,
    setSpeaker:function(id){ SPEAKER=id==null?null:String(id); AMBIENT_ID=null; },
    setAnalyser:function(a){ ANALYSER=a||null; BUF=null; },
    setAmbientSpeaking:function(on){ AMBIENT=!!on; },
    setBanterSpeaker:function(id){ AMBIENT_ID=id==null?null:String(id); },
    energy:function(){ return {rms:ENERGY,zcr:ZCR}; },
    state:function(id){ for(var i=0;i<STAGES.length;i++){ if(STAGES[i].id===String(id)){ return {mouthOpen:STAGES[i].mouth,gesture:STAGES[i].gesture,weights:STAGES[i].gw,gazeX:STAGES[i].gazeX||0,torsoX:STAGES[i].torsoX||0,speaking:STAGES[i].speaking,frames:STAGES[i].frames,lift:STAGES[i].gestureLift}; } } return null; }
  };
  window.__pvAvatarState=function(id){ return window.PVAvatarStage.state(id); };
  if(typeof window.requestAnimationFrame==='function') window.requestAnimationFrame(tick);
})();