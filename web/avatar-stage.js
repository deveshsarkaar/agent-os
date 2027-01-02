/* Avatar Stage v2 - original procedural Canvas2D Indian-office characters for the Ghar Leads meeting.
   No external models or raster assets. Each member gets a distinct professional look
   (saree / salwar / blazer / kurta / shirt-tie) and jaw-lip sync from a Web Audio AnalyserNode. */
(function(){
  'use strict';
  if(typeof window==='undefined' || typeof document==='undefined') return;
  var STAGES=[], SPEAKER=null, ANALYSER=null, AMBIENT=false, AMBIENT_ID=null, BUF=null, FREQ=null, ENERGY=0, ZCR=0, LOW=0, HIGH=0, FRAMES=0, E_S=0;
  var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  function hash(s){ var h=2166136261; s=String(s||''); for(var i=0;i<s.length;i++){ h^=s.charCodeAt(i); h=Math.imul(h,16777619); } return h>>>0; }
  function hex2rgb(x){ x=String(x||'').replace('#',''); if(x.length===3) x=x[0]+x[0]+x[1]+x[1]+x[2]+x[2]; var n=parseInt(x,16); return [(n>>16)&255,(n>>8)&255,n&255]; }
  function shade(x,amt){ var c=hex2rgb(x); var f=function(v){ v=amt>0? v+(255-v)*amt : v*(1+amt); return Math.max(0,Math.min(255,Math.round(v))); }; return 'rgb('+f(c[0])+','+f(c[1])+','+f(c[2])+')'; }
  function pal(a,opts){
    var seed=hash((a&&a.id)+'|'+(a&&a.name)+'|'+(opts&&opts.index));
    var female=/female|f$/i.test(String(a&&a.gender||'')) || ((opts&&opts.index)%2===1 && !a.gender);
    var skins=['#8d5524','#a86b3c','#c68642','#b97a4a','#6f4426','#d9a066'];
    var hairs=['#17120f','#241812','#2e1b12','#3a2418','#101418'];
    var femaleOutfits=[{n:'saree',c:['#b91c1c','#be123c','#a21caf','#c2410c','#0f766e'],a:['#fbbf24','#f9a8d4','#fde68a','#fdba74','#99f6e4']},
      {n:'salwar',c:['#0f766e','#1d4ed8','#7c3aed','#be123c','#15803d'],a:['#fde68a','#bfdbfe','#f9a8d4','#fecdd3','#bbf7d0']},
      {n:'blazer',c:['#1e293b','#334155','#3b0764','#0f172a','#14532d'],a:['#f8fafc','#e2e8f0','#fbcfe8','#93c5fd','#bef264']},
      {n:'kurti',c:['#7c3aed','#0e7490','#be123c','#b45309','#15803d'],a:['#fde68a','#a5f3fc','#fecdd3','#fed7aa','#bbf7d0']}];
    var maleOutfits=[{n:'shirt_tie',c:['#2563eb','#0369a1','#1d4ed8','#0f766e','#475569'],a:['#dc2626','#f59e0b','#0d9488','#1e3a8a','#7c3aed']},
      {n:'blazer',c:['#1e293b','#334155','#111827','#3f3f46','#0f172a'],a:['#f8fafc','#bfdbfe','#fecaca','#fde68a','#d1fae5']},
      {n:'kurta',c:['#f59e0b','#0d9488','#7e22ce','#b91c1c','#15803d'],a:['#78350f','#042f2e','#3b0764','#7f1d1d','#052e16']},
      {n:'polo',c:['#2563eb','#059669','#db2777','#7c3aed','#ea580c'],a:['#f8fafc','#fef3c7','#ecfeff','#fce7f3','#ffedd5']}];
    var list=female?femaleOutfits:maleOutfits;
    var oi=(seed + ((opts&&opts.index)||0)*2) % list.length;
    var outfit=list[oi]; var ci=((seed>>>4)+(opts&&opts.index||0))%outfit.c.length;
    var hairStyle=female?['bun','long','ponytail','wavy'][seed%4]:['short','side','crop','wavy'][(seed>>>2)%4];
    return {female:female, skin:skins[(seed+(opts&&opts.index||0))%skins.length], hair:hairs[(seed>>>3)%hairs.length], shirt:outfit.c[ci], accent:outfit.a[ci], outfit:outfit.n, hairStyle:hairStyle,
      glasses:(seed%7===0)||((opts&&opts.index||0)===4&&seed%2===0), beard:!female && seed%5===0, moustache:!female && seed%4===0, bindi:female && seed%3===0, earrings:female && seed%2===0,
      lip:female?'#b23a52':'#8a4638', seed:seed};
  }
  function size(st){
    var r=st.canvas.getBoundingClientRect(); var w=Math.max(72, Math.round(r.width||st.canvas.clientWidth||120)); var h=Math.max(72, Math.round(r.height||st.canvas.clientHeight||120));
    var dpr=Math.min(window.devicePixelRatio||1,2); var pw=Math.round(w*dpr), ph=Math.round(h*dpr);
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
    ENERGY=0; ZCR=0; LOW=0; HIGH=0;
    if(!ANALYSER) return;
    try{
      if(!BUF||BUF.length!==ANALYSER.fftSize) BUF=new Uint8Array(ANALYSER.fftSize);
      ANALYSER.getByteTimeDomainData(BUF); var sum=0, zc=0, prev=BUF[0];
      for(var i=0;i<BUF.length;i++){ var v=(BUF[i]-128)/128; sum+=v*v; if((v>=0)!==(prev>=0)) zc++; prev=v; }
      var rms=Math.sqrt(sum/BUF.length); ENERGY=Math.min(1,Math.max(0,(rms-0.010)*3.6)); ZCR=Math.min(1,zc/Math.max(1,BUF.length)*10);
      try{
        var bins=ANALYSER.frequencyBinCount||0; if(bins){ if(!FREQ||FREQ.length!==bins) FREQ=new Uint8Array(bins); ANALYSER.getByteFrequencyData(FREQ);
          var lo=0,hi=0,k; for(k=1;k<Math.min(10,bins);k++) lo+=FREQ[k]; for(k=18;k<Math.min(72,bins);k++) hi+=FREQ[k];
          LOW=lo/(9*255); HIGH=hi/(54*255); }
      }catch(e){}
    }catch(e){ ENERGY=0; ZCR=0; }
  }
  function draw(st,t){
    var c=st.ctx,w=st.w,h=st.h,p=st.p; if(!c||!w||!h) return;
    c.setTransform(st.dpr,0,0,st.dpr,0,0); c.clearRect(0,0,w,h);
    var speaking=st.speaking, motion=reduce?0.35:1;
    var breathe=Math.sin(t*1.55+st.phase)*h*0.011*motion;
    var sway=Math.sin(t*0.62+st.phase)*w*0.016*motion*(speaking?0.5:1);
    var tilt=Math.sin(t*0.9+st.phase*1.7)*0.04*motion + (speaking?Math.sin(t*2.7+st.phase)*0.04*motion:0);
    var gw=st.gw||{explain:0,point:0,openpalm:0,bothhands:0}; var gsum=(gw.explain||0)+(gw.point||0)+(gw.openpalm||0)+(gw.bothhands||0);
    var wE=gsum>0.01?(gw.explain||0)/gsum:1,wP=gsum>0.01?(gw.point||0)/gsum:0,wO=gsum>0.01?(gw.openpalm||0)/gsum:0,wB=gsum>0.01?(gw.bothhands||0)/gsum:0;
    var lift=st.gestureLift; var torsoX=Math.sin(t*1.12+st.phase)*w*0.010*motion*(speaking?0.9:0.35); var torsoRot=Math.sin(t*0.84+st.phase*0.6)*0.018*motion*(speaking?1:0.4);
    st.torsoX=torsoX; st.torsoRot=torsoRot;
    var dark=p.outfit==='blazer'?'#0b1018':'#0b1220';
    /* ---------- torso / costume ---------- */
    c.save(); c.translate(w/2+torsoX,h*0.83+breathe); c.rotate(torsoRot);
    var g=c.createLinearGradient(0,-h*0.27,0,h*0.2); g.addColorStop(0,shade(p.shirt,.18)); g.addColorStop(.6,p.shirt); g.addColorStop(1,dark);
    c.fillStyle=g; c.beginPath(); c.moveTo(-w*0.36,h*0.22); c.quadraticCurveTo(-w*0.35,-h*0.05,-w*0.17,-h*0.09); c.quadraticCurveTo(0,-h*0.128,w*0.17,-h*0.09); c.quadraticCurveTo(w*0.35,-h*0.05,w*0.36,h*0.22); c.closePath(); c.fill();
    /* shoulder highlight for 3D volume */
    var sh=c.createLinearGradient(-w*0.36,0,w*0.36,0); sh.addColorStop(0,'rgba(255,255,255,.20)'); sh.addColorStop(.35,'rgba(255,255,255,0)'); sh.addColorStop(.72,'rgba(0,0,0,0)'); sh.addColorStop(1,'rgba(0,0,0,.25)');
    c.fillStyle=sh; c.beginPath(); c.moveTo(-w*0.36,h*0.22); c.quadraticCurveTo(-w*0.35,-h*0.05,-w*0.17,-h*0.09); c.quadraticCurveTo(0,-h*0.128,w*0.17,-h*0.09); c.quadraticCurveTo(w*0.35,-h*0.05,w*0.36,h*0.22); c.closePath(); c.fill();
    if(p.outfit==='shirt_tie'){
      c.fillStyle=shade(p.shirt,.35); c.beginPath(); c.moveTo(-w*0.07,-h*0.098); c.lineTo(0,-h*0.035); c.lineTo(w*0.07,-h*0.098); c.lineTo(w*0.03,-h*0.11); c.lineTo(-w*0.03,-h*0.11); c.closePath(); c.fill();
      c.fillStyle=p.accent; c.beginPath(); c.moveTo(-w*0.018,-h*0.09); c.lineTo(w*0.018,-h*0.09); c.lineTo(w*0.026,-h*0.045); c.lineTo(0,-h*0.018); c.lineTo(-w*0.026,-h*0.045); c.closePath(); c.fill();
      c.strokeStyle='rgba(255,255,255,.25)'; c.lineWidth=Math.max(1,w*0.008); c.beginPath(); c.moveTo(0,-h*0.018); c.lineTo(0,h*0.2); c.stroke();
    } else if(p.outfit==='blazer'){
      c.fillStyle=shade(p.shirt,.5); c.beginPath(); c.moveTo(-w*0.085,-h*0.10); c.lineTo(0,-h*0.02); c.lineTo(w*0.085,-h*0.10); c.lineTo(w*0.05,-h*0.115); c.lineTo(-w*0.05,-h*0.115); c.closePath(); c.fill();
      c.fillStyle='rgba(0,0,0,.28)'; c.beginPath(); c.moveTo(-w*0.150,-h*0.085); c.lineTo(-w*0.085,-h*0.10); c.lineTo(0,-h*0.02); c.lineTo(-w*0.06,h*0.10); c.closePath(); c.fill(); c.beginPath(); c.moveTo(w*0.150,-h*0.085); c.lineTo(w*0.085,-h*0.10); c.lineTo(0,-h*0.02); c.lineTo(w*0.06,h*0.10); c.closePath(); c.fill();
      c.fillStyle=p.accent; c.beginPath(); c.arc(w*0.02,h*0.045,w*0.014,0,6.283); c.fill(); c.beginPath(); c.arc(w*0.02,h*0.085,w*0.014,0,6.283); c.fill();
    } else if(p.outfit==='kurta'){
      c.fillStyle=shade(p.shirt,.28); c.beginPath(); c.roundRect? c.roundRect(-w*0.075,-h*0.11,w*0.15,h*0.04,w*0.02):c.rect(-w*0.075,-h*0.11,w*0.15,h*0.04); c.fill();
      c.strokeStyle=p.accent; c.lineWidth=Math.max(1,w*0.012); c.beginPath(); c.moveTo(-w*0.055,-h*0.075); c.lineTo(-w*0.06,h*0.19); c.stroke(); c.beginPath(); c.moveTo(w*0.055,-h*0.075); c.lineTo(w*0.06,h*0.19); c.stroke();
      c.fillStyle=p.accent; for(var bi=0;bi<3;bi++){ c.beginPath(); c.arc(0,-h*0.055+bi*h*0.035,w*0.012,0,6.283); c.fill(); }
    } else if(p.outfit==='polo'){
      c.fillStyle=shade(p.shirt,.45); c.beginPath(); c.moveTo(-w*0.08,-h*0.095); c.lineTo(-w*0.01,-h*0.055); c.lineTo(-w*0.04,-h*0.115); c.closePath(); c.fill(); c.beginPath(); c.moveTo(w*0.08,-h*0.095); c.lineTo(w*0.01,-h*0.055); c.lineTo(w*0.04,-h*0.115); c.closePath(); c.fill();
    } else if(p.outfit==='saree'){
      c.fillStyle=shade(p.shirt,.55); c.beginPath(); c.moveTo(-w*0.095,-h*0.093); c.lineTo(0,-h*0.035); c.lineTo(w*0.095,-h*0.093); c.lineTo(w*0.05,-h*0.112); c.lineTo(-w*0.05,-h*0.112); c.closePath(); c.fill();
      c.fillStyle=p.accent; c.beginPath(); c.moveTo(w*0.10,-h*0.115); c.quadraticCurveTo(w*0.30,-h*0.03,w*0.30,h*0.21); c.lineTo(w*0.22,h*0.21); c.quadraticCurveTo(w*0.21,-h*0.005,w*0.02,-h*0.07); c.closePath(); c.fill();
      c.strokeStyle=shade(p.accent,-.3); c.lineWidth=Math.max(1,w*0.012); c.beginPath(); c.moveTo(w*0.30,-h*0.05); c.quadraticCurveTo(w*0.29,h*0.09,w*0.30,h*0.21); c.stroke();
    } else if(p.outfit==='salwar'||p.outfit==='kurti'){
      c.fillStyle=shade(p.shirt,.55); c.beginPath(); c.moveTo(-w*0.10,-h*0.09); c.quadraticCurveTo(0,-h*0.055,w*0.10,-h*0.09); c.lineTo(w*0.06,-h*0.112); c.lineTo(-w*0.06,-h*0.112); c.closePath(); c.fill();
      c.fillStyle=p.accent; c.globalAlpha=.9; c.beginPath(); c.moveTo(-w*0.15,-h*0.075); c.quadraticCurveTo(-w*0.03,-h*0.04,w*0.05,h*0.03); c.lineTo(w*0.015,h*0.06); c.quadraticCurveTo(-w*0.07,-h*0.01,-w*0.19,-h*0.045); c.closePath(); c.fill(); c.globalAlpha=1;
    }
    /* arms + gesture hand (kept from v1 pose system) */
    var armY=-h*0.02; c.lineCap='round'; c.strokeStyle=shade(p.shirt,-.08); c.lineWidth=w*0.10;
    var gx=wE*(w*0.30+lift*w*0.06)+wP*(w*0.355)+wO*(w*0.365)+wB*(w*0.350);
    var gy=wE*(armY+h*0.09-lift*h*0.16)+wP*(armY-h*0.010)+wO*(armY-h*0.045)+wB*(armY-h*0.085);
    var elbowLift=wP*0.025+wO*0.045+wB*0.065;
    var lx0=-w*0.33,ly0=armY+h*0.16,lx1=-w*0.350,ly1=armY-h*0.080; var lx=lx0+(lx1-lx0)*wB, ly=ly0+(ly1-ly0)*wB;
    c.beginPath(); c.moveTo(-w*0.275,armY); c.quadraticCurveTo(-w*0.365,armY+h*0.075-wB*h*0.10,lx,ly); c.stroke();
    c.beginPath(); c.moveTo(w*0.275,armY); c.quadraticCurveTo(w*0.345,armY+h*0.06-elbowLift*h,gx,gy); c.stroke();
    function palmFingers(cx,cy,alpha,dir){ if(alpha<=0.30) return; c.save(); c.globalAlpha=Math.min(1,alpha); c.strokeStyle=p.skin; c.lineWidth=w*0.022; c.lineCap='round'; var angs=[-0.38,-0.13,0.13,0.38]; for(var k=0;k<angs.length;k++){ var an=angs[k]*dir; c.beginPath(); c.moveTo(cx+Math.sin(an)*w*0.020,cy-h*0.030); c.lineTo(cx+Math.sin(an)*w*0.072,cy-h*0.030-Math.cos(an)*h*0.070); c.stroke(); } c.restore(); }
    c.fillStyle=p.skin; c.beginPath(); c.arc(lx,ly,w*0.044,0,6.283); c.fill(); palmFingers(lx,ly,wB,-1);
    c.beginPath(); c.arc(gx,gy,w*0.048,0,6.283); c.fill();
    if(wP>0.30){ c.save(); c.globalAlpha=Math.min(1,wP); c.strokeStyle=p.skin; c.lineWidth=w*0.030; c.lineCap='round'; c.beginPath(); c.moveTo(gx,gy); c.lineTo(gx+w*0.042,gy-h*0.074); c.stroke(); c.beginPath(); c.moveTo(gx+w*0.012,gy-h*0.006); c.lineTo(gx+w*0.034,gy+h*0.022); c.stroke(); c.restore(); }
    palmFingers(gx,gy,wO+wB,1);
    /* ID badge */
    c.strokeStyle='rgba(226,232,240,.65)'; c.lineWidth=Math.max(1,w*0.008); c.beginPath(); c.moveTo(-w*0.115,-h*0.075); c.lineTo(-w*0.095,h*0.045); c.stroke();
    c.fillStyle='rgba(248,250,252,.92)'; c.beginPath(); if(c.roundRect) c.roundRect(-w*0.150,h*0.04,w*0.115,h*0.085,w*0.012); else c.rect(-w*0.150,h*0.04,w*0.115,h*0.085); c.fill();
    c.fillStyle=p.accent; c.beginPath(); c.arc(-w*0.118,h*0.062,w*0.018,0,6.283); c.fill();
    c.fillStyle='rgba(15,23,42,.55)'; c.fillRect(-w*0.14,h*0.088,w*0.095,h*0.008); c.fillRect(-w*0.14,h*0.102,w*0.065,h*0.008);
    c.restore();
    /* ---------- neck + head ---------- */
    c.save(); c.translate(w/2+sway,h*0.56+breathe*0.5); c.rotate(tilt);
    /* hair behind head for long styles */
    if(p.hairStyle==='long'){ var hb=c.createLinearGradient(0,-h*0.16,0,h*0.22); hb.addColorStop(0,shade(p.hair,.22)); hb.addColorStop(1,p.hair); c.fillStyle=hb; c.beginPath(); c.ellipse(0,h*0.035,w*0.185,h*0.215,0,0,6.283); c.fill(); }
    if(p.hairStyle==='ponytail'){ c.fillStyle=p.hair; c.beginPath(); c.ellipse(w*0.13,h*0.05,w*0.06,h*0.135,0.45,0,6.283); c.fill(); }
    /* neck with shadow */
    var ng=c.createLinearGradient(0,h*0.09,0,h*0.19); ng.addColorStop(0,shade(p.skin,-.28)); ng.addColorStop(.45,p.skin); ng.addColorStop(1,shade(p.skin,-.1));
    c.fillStyle=ng; c.beginPath(); if(c.roundRect) c.roundRect(-w*0.058,h*0.075,w*0.116,h*0.12,w*0.02); else c.rect(-w*0.058,h*0.075,w*0.116,h*0.12); c.fill();
    /* ears */
    c.fillStyle=shade(p.skin,-.12); c.beginPath(); c.ellipse(-w*0.156,h*0.005,w*0.03,h*0.046,0,0,6.283); c.fill(); c.beginPath(); c.ellipse(w*0.156,h*0.005,w*0.03,h*0.046,0,0,6.283); c.fill();
    c.fillStyle='rgba(60,30,15,.25)'; c.beginPath(); c.ellipse(-w*0.154,h*0.006,w*0.012,h*0.024,0,0,6.283); c.fill(); c.beginPath(); c.ellipse(w*0.154,h*0.006,w*0.012,h*0.024,0,0,6.283); c.fill();
    if(p.earrings){ c.fillStyle=p.accent; c.beginPath(); c.arc(-w*0.16,h*0.048,w*0.018,0,6.283); c.fill(); c.beginPath(); c.arc(w*0.16,h*0.048,w*0.018,0,6.283); c.fill(); }
    /* face with radial shading for a 3D look */
    var fg=c.createRadialGradient(-w*0.04,-h*0.055,w*0.01,0,0,w*0.205); fg.addColorStop(0,shade(p.skin,.28)); fg.addColorStop(.55,p.skin); fg.addColorStop(1,shade(p.skin,-.24));
    c.fillStyle=fg; c.beginPath(); c.ellipse(0,0,w*0.150,h*0.162,0,0,6.283); c.fill();
    /* jaw shadow */
    c.fillStyle='rgba(70,35,15,.10)'; c.beginPath(); c.ellipse(0,h*0.095,w*0.105,h*0.062,0,0,6.283); c.fill();
    /* hair top */
    var hg=c.createLinearGradient(0,-h*0.17,0,h*0.02); hg.addColorStop(0,shade(p.hair,.32)); hg.addColorStop(1,p.hair);
    c.fillStyle=hg; c.beginPath(); c.ellipse(0,-h*0.055,w*0.158,h*0.135,Math.PI,0,true); c.lineTo(w*0.155,-h*0.03); c.quadraticCurveTo(w*0.05,-h*0.105,0,-h*0.095); c.quadraticCurveTo(-w*0.10,-h*0.10,-w*0.155,-h*0.03); c.closePath(); c.fill();
    if(p.hairStyle==='side'){ c.fillStyle=shade(p.hair,.18); c.beginPath(); c.ellipse(w*0.045,-h*0.125,w*0.115,h*0.055,0.15,0,6.283); c.fill(); }
    if(p.hairStyle==='wavy'||p.hairStyle==='long'){ c.beginPath(); c.ellipse(-w*0.11,-h*0.04,w*0.065,h*0.11,-0.15,0,6.283); c.fill(); c.beginPath(); c.ellipse(w*0.11,-h*0.04,w*0.065,h*0.11,0.15,0,6.283); c.fill(); }
    if(p.hairStyle==='bun'){ c.fillStyle=shade(p.hair,.12); c.beginPath(); c.arc(w*0.035,-h*0.185,w*0.07,0,6.283); c.fill(); }
    if(p.hairStyle!=='crop'){ c.fillStyle='rgba(255,255,255,.10)'; c.beginPath(); c.ellipse(-w*0.045,-h*0.10,w*0.07,h*0.02,-0.4,0,6.283); c.fill(); }
    /* eyebrows */
    var brow=speaking?Math.max(0,ENERGY)*(reduce?0.5:1)*h*0.018:0; c.strokeStyle=shade(p.hair,.1); c.lineWidth=Math.max(1,w*0.013); c.lineCap='round';
    c.beginPath(); c.moveTo(-w*0.100,-h*0.038-brow); c.quadraticCurveTo(-w*0.060,-h*0.055-brow,-w*0.022,-h*0.038-brow); c.stroke(); c.beginPath(); c.moveTo(w*0.022,-h*0.038-brow); c.quadraticCurveTo(w*0.060,-h*0.055-brow,w*0.100,-h*0.038-brow); c.stroke();
    /* eyes */
    var blink=0; if(t>st.nextBlink){ var dt=t-st.nextBlink; if(dt<0.13) blink=Math.sin(dt/0.13*Math.PI); else st.nextBlink=t+1.8+Math.random()*3.4; }
    var eyeH=(h*0.024)*(1-blink*0.92), ex=w*0.060, ey=-h*0.005;
    var sg=c.createRadialGradient(0,ey,1,0,ey,w*0.045); sg.addColorStop(0,'#ffffff'); sg.addColorStop(1,'#dfe3ea');
    c.fillStyle=sg; c.beginPath(); c.ellipse(-ex,ey,w*0.037,Math.max(0.5,eyeH),0,0,6.283); c.fill(); c.beginPath(); c.ellipse(ex,ey,w*0.037,Math.max(0.5,eyeH),0,0,6.283); c.fill();
    var gazeX=speaking?Math.sin(t*1.9+st.phase)*w*0.004:sway*0.30; var gazeY=speaking?Math.sin(t*1.3+st.phase*0.7)*h*0.002:0; st.gazeX=gazeX; st.gazeY=gazeY;
    if(blink<0.6){ c.fillStyle='#3b2313'; c.beginPath(); c.arc(-ex+gazeX,ey+gazeY,w*0.0175,0,6.283); c.fill(); c.beginPath(); c.arc(ex+gazeX,ey+gazeY,w*0.0175,0,6.283); c.fill(); c.fillStyle='#0f0a07'; c.beginPath(); c.arc(-ex+gazeX,ey+gazeY,w*0.0085,0,6.283); c.fill(); c.beginPath(); c.arc(ex+gazeX,ey+gazeY,w*0.0085,0,6.283); c.fill(); c.fillStyle='rgba(255,255,255,.85)'; c.beginPath(); c.arc(-ex+gazeX-w*0.006,ey+gazeY-h*0.006,w*0.0045,0,6.283); c.fill(); c.beginPath(); c.arc(ex+gazeX-w*0.006,ey+gazeY-h*0.006,w*0.0045,0,6.283); c.fill(); }
    c.strokeStyle='rgba(40,20,10,.45)'; c.lineWidth=Math.max(1,w*0.008); c.beginPath(); c.moveTo(-ex-w*0.040,ey-eyeH*0.55); c.quadraticCurveTo(-ex,ey-eyeH*1.28,-ex+w*0.040,ey-eyeH*0.55); c.stroke(); c.beginPath(); c.moveTo(ex-w*0.040,ey-eyeH*0.55); c.quadraticCurveTo(ex,ey-eyeH*1.28,ex+w*0.040,ey-eyeH*0.55); c.stroke();
    if(p.female){ c.strokeStyle='#1f130d'; c.lineWidth=Math.max(1,w*0.007); c.beginPath(); c.moveTo(-ex-w*0.040,ey-eyeH*0.62); c.lineTo(-ex-w*0.052,ey-eyeH*0.86); c.stroke(); c.beginPath(); c.moveTo(ex+w*0.040,ey-eyeH*0.62); c.lineTo(ex+w*0.052,ey-eyeH*0.86); c.stroke(); }
    if(p.glasses){ c.strokeStyle='rgba(15,23,42,.75)'; c.lineWidth=Math.max(1.2,w*0.010); var gw2=w*0.050,gh2=h*0.040; if(c.roundRect){ c.beginPath(); c.roundRect(-ex-gw2,ey-gh2,gw2*2,gh2*2,w*0.012); c.stroke(); c.beginPath(); c.roundRect(ex-gw2,ey-gh2,gw2*2,gh2*2,w*0.012); c.stroke(); } c.beginPath(); c.moveTo(-ex+gw2,ey); c.lineTo(ex-gw2,ey); c.stroke(); }
    /* nose */
    c.strokeStyle=shade(p.skin,-.28); c.lineWidth=Math.max(1,w*0.010); c.beginPath(); c.moveTo(0,ey+h*0.018); c.quadraticCurveTo(-w*0.018,h*0.052,-w*0.006,h*0.060); c.stroke(); c.fillStyle='rgba(70,35,15,.25)'; c.beginPath(); c.ellipse(0,h*0.066,w*0.022,h*0.010,0,0,6.283); c.fill();
    /* lips + jaw sync */
    var m=Math.max(0,Math.min(1,st.mouth)); var open=m*h*0.078; var mw=w*0.074*(0.92+(1-ZCR)*0.16);
    var my=h*0.099+open*0.22; var jawDrop=open*0.30; st.jaw=jawDrop;
    /* chin shade follows the jaw */
    c.fillStyle='rgba(70,35,15,.10)'; c.beginPath(); c.ellipse(0,h*0.132+jawDrop*0.45,w*0.072,h*0.030,0,0,6.283); c.fill();
    c.fillStyle='#2a0d12'; c.beginPath(); c.ellipse(0,my,mw,Math.max(h*0.011,(h*0.010)+open*0.55),0,0,6.283); c.fill();
    if(open>h*0.004){ c.fillStyle='rgba(255,255,255,.92)'; c.beginPath(); c.ellipse(0,my-open*0.55,mw*0.72,Math.max(1.2,open*0.26),0,0,6.283); c.fill(); c.fillStyle='rgba(190,70,80,.55)'; c.beginPath(); c.ellipse(0,my+open*0.35,mw*0.50,Math.max(1,open*0.24),0,0,6.283); c.fill(); }
    c.fillStyle=p.lip; c.beginPath(); c.ellipse(0,my-open*0.55,mw,Math.max(h*0.010,open*0.24+h*0.008),0,0,6.283); c.fill();
    c.beginPath(); c.ellipse(0,my+open*0.62,mw*0.96,Math.max(h*0.010,open*0.28+h*0.008),0,0,6.283); c.fill();
    c.strokeStyle='rgba(60,20,25,.45)'; c.lineWidth=Math.max(1,w*0.007); c.beginPath(); c.moveTo(-mw,my); c.lineTo(-mw-w*0.008,my-h*0.003); c.moveTo(mw,my); c.lineTo(mw+w*0.008,my-h*0.003); c.stroke();
    if(p.moustache){ c.strokeStyle=p.hair; c.lineWidth=Math.max(1.4,w*0.014); c.lineCap='round'; c.beginPath(); c.moveTo(-mw*0.95,my-h*0.012-open*0.30); c.quadraticCurveTo(0,my-h*0.030-open*0.30,mw*0.95,my-h*0.012-open*0.30); c.stroke(); }
    if(p.beard){ c.fillStyle='rgba(26,18,14,.20)'; c.beginPath(); c.ellipse(0,h*0.118+jawDrop*0.4,w*0.105,h*0.050,0,0,6.283); c.fill(); }
    if(p.bindi){ c.fillStyle=p.accent; c.beginPath(); c.arc(0,-h*0.070,w*0.012,0,6.283); c.fill(); }
    /* soft rim light on the right side for depth */
    c.strokeStyle='rgba(255,255,255,.13)'; c.lineWidth=Math.max(1,w*0.012); c.beginPath(); c.arc(0,0,w*0.152, -1.15, 0.25); c.stroke();
    c.restore();
  }
  var LASTT=0;
  function renderFrame(now){
    FRAMES++; var t=now/1000; measure(); E_S += (ENERGY-E_S)*0.35;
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
            if(isAmb && E_S<=0.025) target=0.30+0.25*Math.abs(Math.sin(t*11+st.phase));
            else if(E_S>0.020) target=Math.min(1, E_S*(0.86+0.30*Math.abs(Math.sin(t*17+st.phase))));
          }
          st.mouth += (target-st.mouth)*(target>st.mouth?0.62:0.30);
          if(st.mouth<0.015) st.mouth*=0.75;
          var e=(isAmb && E_S<=0.025)?0.45:E_S;
          var lift=0;
          if(st.speaking){ var beat=Math.max(0,Math.sin(t*2.3+st.phase*0.8)); lift=(reduce?0.35:1)*Math.min(1,e*1.4)*(0.15+0.85*beat); }
          st.gestureLift += (lift-st.gestureLift)*0.12;
          if(!st.gw) st.gw={explain:0,point:0,openpalm:0,bothhands:0};
          var gNames=['explain','point','openpalm','bothhands']; var gTarget='';
          if(st.speaking && (e>0.03 || (isAmb && E_S<=0.025))){ var step=Math.floor((t+st.phase*1.15)/1.9)+(st.seed%4); gTarget=gNames[((step%4)+4)%4]; }
          for(var gi=0; gi<gNames.length; gi++){ var gk=gNames[gi]; var tv=(gk===gTarget)?1:0; st.gw[gk]+=(tv-st.gw[gk])*(tv?0.085:0.065); }
          var gTop=0,gName='idle'; for(var gj=0; gj<gNames.length; gj++){ if(st.gw[gNames[gj]]>gTop){ gTop=st.gw[gNames[gj]]; gName=gNames[gj]; } }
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
    setAnalyser:function(a){ ANALYSER=a||null; BUF=null; FREQ=null; },
    setAmbientSpeaking:function(on){ AMBIENT=!!on; },
    setBanterSpeaker:function(id){ AMBIENT_ID=id==null?null:String(id); },
    energy:function(){ return {rms:ENERGY,zcr:ZCR,low:LOW,high:HIGH}; },
    state:function(id){ for(var i=0;i<STAGES.length;i++){ if(STAGES[i].id===String(id)){ return {mouthOpen:STAGES[i].mouth,gesture:STAGES[i].gesture,weights:STAGES[i].gw,gazeX:STAGES[i].gazeX||0,torsoX:STAGES[i].torsoX||0,speaking:STAGES[i].speaking,frames:STAGES[i].frames,lift:STAGES[i].gestureLift,jaw:STAGES[i].jaw||0,outfit:STAGES[i].p.outfit,color:STAGES[i].p.shirt}; } } return null; }
  };
  window.__pvAvatarState=function(id){ return window.PVAvatarStage.state(id); };
  if(typeof window.requestAnimationFrame==='function') window.requestAnimationFrame(tick);
})();
