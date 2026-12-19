// 倒计时以剩余毫秒数为唯一动画时钟。暂停和预览定位不依赖上一帧。
const TickSand = (() => {
  'use strict';
  const clamp = x => Math.max(0, Math.min(1, x));
  const ease = x => { x = clamp(x); return x*x*(3-2*x); };
  const tau = Math.PI*2;
  const colors = ['#995018','#c47522','#eb9535','#ffb950','#ffdc85','#fff3c2'];
  const pad = x => String(x).padStart(2, '0');

  function timer() {
    let snapshot = null, at = 0;
    return {
      sync(value) {
        snapshot = value;
        at = performance.now();
      },
      read(now = performance.now()) {
        if (!snapshot) return null;
        const remainingMs = snapshot.remainingMs - (snapshot.paused ? 0 : Math.max(0, now-at));
        return remainingMs <= -6000 ? null : { ...snapshot, remainingMs };
      }
    };
  }

  function phase({durationMs, remainingMs, paused}) {
    const minutes = Math.ceil(Math.max(0, remainingMs)/60000);
    const seconds = minutes ? (remainingMs-(minutes-1)*60000)/1000 : 0;
    return {
      text: pad(Math.floor(minutes/60)) + ':' + pad(minutes%60),
      minutes, seconds, paused, ended: minutes === 0,
      t: 60-seconds, age: (durationMs-remainingMs)/1000,
      first: minutes*60000 === durationMs,
      pulse: minutes ? 0 : (1-Math.cos(remainingMs/1000*tau/1.5))/2
    };
  }

  function create() {
    const bed = document.createElement('canvas');
    bed.width = 800;
    bed.height = 340;
    const grains = [], sweep = [];
    let seed = 30346;
    const rand = () => (seed = (Math.imul(1664525,seed)+1013904223)>>>0)/4294967296;

    // 细砂和沉积层只烘焙一次。风蚀改变表面，尚未露出的纹理保持静止。
    const sand = bed.getContext('2d');
    sand.scale(2,2);
    const tone = sand.createLinearGradient(0,38,0,132);
    for (const [p,c] of [[0,'#fff0af'],[.34,'#f6bd5a'],[.76,'#e89735'],[1,'#b6591b']]) tone.addColorStop(p,c);
    sand.fillStyle=tone;
    sand.fillRect(30,32,340,106);
    for (let j=0;j<14;j++) {
      sand.beginPath();
      for (let x=30;x<=370;x+=2) sand.lineTo(x,39+j*7+4*Math.sin(x*.057+j*.46)+2*Math.sin(x*.093));
      sand.lineWidth=1+rand()*4;
      sand.strokeStyle=j%2 ? '#ffe59c38' : '#8e3c1319';
      sand.stroke();
    }
    for (let i=0;i<34500;i++) {
      const r=rand()**3;
      sand.globalAlpha=.22+rand()*.59;
      sand.fillStyle=colors[Math.floor(rand()*6)];
      sand.fillRect(30+rand()*340,34+rand()*104,.45+r,.4+r*.84);
    }
    for (let i=0;i<540;i++) {
      const size=.46+rand()**2*1.16;
      grains.push({x:42+rand()*316, delay:rand()*1.85, life:.68+rand()*.97,
        size, drag:1.3+rand()*2.1, speed:52+rand()*110, lift:36+rand()*68,
        phase:rand()*tau, color:colors[1+Math.floor(rand()*5)]});
    }
    for (let i=0;i<940;i++) {
      const x=39+rand()*322, height=rand();
      sweep.push({x,height,delay:arrival(x,height)+.05*(rand()-.5),
        span:.38+rand()*.38, speed:68+rand()*128, arc:10+rand()*48,
        twist:rand()*tau,size:.54+rand()*1.15,color:colors[1+Math.floor(rand()*5)]});
    }

    // 一阵斜向的沙浪先抵达左下方，高处和右侧稍晚堆满。
    function arrival(x,height) {
      return .09+.43*(x-40)/320+.38*(1-height)+.047*Math.sin(x*.09)+.019*Math.sin(x*.27);
    }
    function surface(x,t,top,h,refill) {
      const progress=clamp(t/60);
      const dunes=4.4*Math.sin(x*.062+t*.14)+2.3*Math.sin(x*.145-t*.13)+
        1.35*Math.sin(x*.35+t*.21)+.72*Math.sin(x*1.45);
      const cut=top+h*progress+dunes*Math.sin(Math.PI*progress);
      if (!refill || t>=1) return cut;
      return Math.max(cut, top+h*clamp((arrival(x,0)-t)/.38));
    }
    let stamp=null, pixels, stride;
    function updateMask(geo,mask) {
      if (stamp===geo) return;
      stamp=geo;
      stride=mask.width;
      pixels=mask.getContext('2d').getImageData(0,0,mask.width,mask.height).data;
    }
    function inside(x,y,ratio) {
      return pixels[4*(Math.floor(y*ratio)*stride+Math.floor(x*ratio))+3]>160;
    }
    function fill(ctx,s,geo) {
      if (s.ended) return;
      const top=geo.innerTop-1, h=geo.innerBottom+1-top;
      const ridge=new Path2D();
      for (let x=30;x<=370;x++) ridge.lineTo(x,surface(x,s.t,top,h,!s.first));
      const area=new Path2D(ridge);
      area.lineTo(370,141); area.lineTo(30,141); area.closePath();
      ctx.save();
      ctx.clip(area);
      ctx.drawImage(bed,0,0,400,170);
      ctx.strokeStyle='#e68422a0';ctx.lineWidth=9;ctx.stroke(ridge);
      ctx.strokeStyle='#fff1a9';ctx.lineWidth=3;ctx.stroke(ridge);
      ctx.restore();
    }

    function dust(ctx,s,geo,mask,ratio) {
      if (s.ended) return;
      updateMask(geo,mask);
      const top=geo.innerTop-1,h=geo.innerBottom+1-top;
      ctx.save();
      const dot=(p,x,y,a)=>{
        const fade=clamp(Math.min(x-2,398-x,y-2,168-y)/16);
        if (fade<=0 || a<=0) return;
        ctx.globalAlpha=fade*clamp(a);
        ctx.fillStyle=p.color;
        ctx.fillRect(x,y,p.size,p.size*.88);
      };
      // 从真实沙面脱落。用线性风阻的解析位移计算顺风加速和重力下落；
      // 邻近沙粒同时受阵风影响，各自的质量、升力和飞行时间不同。
      for (const p of grains) {
        const age=(s.t+p.delay)%1.85;
        const birth=s.t-age;
        if (age>=p.life || birth<0 || (!s.first && birth<.93)) continue;
        const y0=surface(p.x,birth,top,h,false);
        if (!inside(p.x,y0+.85,ratio)) continue;
        const gust=.73+.27*Math.sin(birth*2.7-p.x*.038);
        const drag=p.drag, inertia=(1-Math.exp(-drag*age))/drag;
        const wind=p.speed*(.65+gust*.6);
        const fall=36*p.size;
        const x=p.x+wind*(age-inertia)+11*inertia+4*age*Math.sin(p.phase+age*6);
        const y=y0+fall*(age-inertia)-p.lift*gust*inertia+age*5*Math.sin(age*5+p.phase);
        dot(p,x,y,ease((p.life-age)/.47)*ease(age/.07)*ease(s.seconds/.55));
      }
      // 跨分钟使用同一批粒子和连续的时间坐标，最后一分钟不再回填。
      const t=s.seconds<1 && s.minutes>1 ? -s.seconds : s.first ? 2 : s.t;
      if (t>-.72 && t<1) {
        for (const p of sweep) {
          const u=(p.delay-t)/p.span;
          const y0=top+h*p.height;
          if (u<=0 || u>=1) continue;
          const weight = t<0 ? .45 : inside(p.x,y0,ratio)
            ? .45+.55*ease(t/.16) : .45*(1-ease(t/.16));
          if (!weight) continue;
          const curve=Math.sin(Math.PI*u);
          const x=p.x-p.speed*u*u+curve*7*Math.sin(p.twist+u*5);
          const y=y0-p.arc*curve+curve*13*Math.sin(u*6+p.twist);
          dot(p,x,y,ease((1-u)*3)*ease(u*8)*weight);
        }
      }
      ctx.restore();
    }

    function hourglass(ctx,s,outline) {
      ctx.save();
      ctx.translate(200,85);
      ctx.lineCap='round';ctx.lineJoin='round';
      if (s.paused) {
        for(const x of [-7,2]) {
          ctx.fillStyle=outline;ctx.fillRect(x-2,-15,9,30);
          ctx.fillStyle='#ffce70';ctx.fillRect(x,-13,5,26);
        }
        ctx.restore();return;
      }
      // 换分钟时把已经接满的下半杯翻到上方。旋转到横向时略收小，给两侧笔画留空。
      const untilTurn=s.minutes>1 ? -s.seconds : -60;
      const turn=untilTurn>-.32 ? untilTurn : !s.first && !s.ended ? s.t : 60;
      const flipping=Math.abs(turn)<.32;
      if (flipping) {
        const angle=Math.PI*ease((turn+.32)/.64);
        const k=1-.31*Math.sin(angle);
        ctx.rotate(angle);
        ctx.scale(k,k);
      }
      const p=flipping ? 0 : s.seconds/60;
      const glass=new Path2D('M-10 -18 L10 -18 C10 -6 5 -6 1 0 C5 6 10 6 10 18 H-10 C-10 6 -5 6 -1 0 C-5 -6 -10 -6 -10 -18Z');
      ctx.fillStyle='#20232da0';ctx.fill(glass);
      ctx.save();ctx.clip(glass);
      ctx.fillStyle='#ffcb64';
      const top=-17*Math.sqrt(p);
      if (p>0) ctx.fillRect(-11,top,22,-top);
      const floor=18*Math.sqrt(p), mound=3*Math.sin(p*Math.PI);
      ctx.beginPath();ctx.moveTo(-10,20);ctx.lineTo(-10,floor+mound);
      ctx.quadraticCurveTo(0,floor-2*mound,10,floor+mound);ctx.lineTo(10,20);ctx.fill();
      if (!s.ended && !flipping) {
        ctx.fillStyle='#fff4be';
        for(let i=0;i<9;i++) {
          const u=(s.age*2.2+i/9)%1;
          ctx.fillRect(-.65+.42*Math.sin(i*5+s.age*9),u*u*17,1.3,1.55);
        }
      }
      ctx.restore();
      ctx.strokeStyle=outline;ctx.lineWidth=2.5;ctx.stroke(glass);
      for(const y of [-19,19]) {
        ctx.fillStyle=outline;ctx.fillRect(-13,y-2.4,26,4.8);
        ctx.fillStyle='#ffda86';ctx.fillRect(-11,y-.7,22,1.4);
      }
      ctx.restore();
    }
    return {fill,dust,hourglass};
  }
  return { create, timer, phase };
})();
