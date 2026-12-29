const TickFlow = (() => {
  'use strict';
  // 轮廓颜色预设（与 Rust 侧 OUTLINE_COLOR_IDS 对应）
  const OUTLINE_COLORS = {
    black:  { name: '墨黑', css: '#000000' },
    white:  { name: '纯白', css: '#ffffff' },
    gray:   { name: '雾灰', css: '#8e97a3' },
    blue:   { name: '湖蓝', css: '#3b82f6' },
    orange: { name: '暖橙', css: '#f59e0b' },
    rose:   { name: '樱粉', css: '#f472b6' },
  };
  // 水色预设（与 Rust 侧 WATER_COLOR_IDS 对应）；clear = 半透明液体样式（浅海渐变 + 回浪 + 水下折光）；
  // holo = 炫彩（青蓝到粉紫的流动珠光）
  const WATER_COLORS = {
    white: { name: '纯白', kind: 'solid', css: '#ffffff', highlight: 'rgba(190, 228, 255, 0.92)' },
    clear: { name: '透明水感', kind: 'liquid' },
    holo:  { name: '炫彩', kind: 'holo' },
    ice:   { name: '冰蓝', kind: 'solid', css: '#8fd0ff', highlight: 'rgba(255, 255, 255, 0.85)' },
    mint:  { name: '薄荷', kind: 'solid', css: '#86f0d4', highlight: 'rgba(255, 255, 255, 0.82)' },
    amber: { name: '琥珀', kind: 'solid', css: '#ffc56e', highlight: 'rgba(255, 255, 255, 0.82)' },
    rose:  { name: '樱粉', kind: 'solid', css: '#ffa3c8', highlight: 'rgba(255, 255, 255, 0.85)' },
  };
  const PALETTES = {
    fiesta: { name: '派对', colors: ['#ff5176','#ff9864','#ffda55','#37ddbd','#54baff','#ab85ff'] },
    candy: { name: '糖果', colors: ['#ff8cba','#ffd3a0','#fff5ad','#8ae8d8','#98caff','#dbadff'] },
    aurora: { name: '极光', colors: ['#48ebc7','#92ffdd','#61d6ff','#608aff','#9372ff','#d8abff'] },
    sunset: { name: '落日', colors: ['#ff615e','#ff9450','#ffcd75','#ffe2b0','#ff7292','#ee5080'] },
    gold: { name: '香槟金', colors: ['#f3ae43','#ffcf6f','#fff2c2','#d78c32','#ffdf97','#fff8e4'] }
  };
  const DEFAULT_APPEARANCE = {
    clockScale: 100, paperPalette: 'fiesta', paperSize: 50, paperDrift: 55, paperOverflow: true, waterOverflow: true,
    digitStyle: 'square', secondsEffect: 'water', waveSpeed: 50, fatness: 25, outlineColor: 'black', waterColor: 'white', waveStrength: 40
  };

  function normalizeAppearance(a) {
    const src = a && typeof a === 'object' ? a : {};
    const clampPct = (v, d) => {
      const n = Number(v);
      return Number.isFinite(n) ? Math.min(100, Math.max(0, Math.round(n))) : d;
    };
    return {
      clockScale: Number.isFinite(src.clockScale) ? Math.min(200, Math.max(50, Math.round(src.clockScale))) : DEFAULT_APPEARANCE.clockScale,
      digitStyle: src.digitStyle === 'round' ? 'round' : 'square',
      secondsEffect: Object.hasOwn(effects, src.secondsEffect) ? src.secondsEffect : 'water',
      paperPalette: Object.hasOwn(PALETTES, src.paperPalette) ? src.paperPalette : DEFAULT_APPEARANCE.paperPalette,
      paperSize: clampPct(src.paperSize, DEFAULT_APPEARANCE.paperSize),
      paperDrift: clampPct(src.paperDrift, DEFAULT_APPEARANCE.paperDrift),
      waterOverflow: typeof src.waterOverflow === 'boolean' ? src.waterOverflow : DEFAULT_APPEARANCE.waterOverflow,
      paperOverflow: typeof src.paperOverflow === 'boolean' ? src.paperOverflow : DEFAULT_APPEARANCE.paperOverflow,
      waveSpeed: clampPct(src.waveSpeed, 50),
      fatness: clampPct(src.fatness, DEFAULT_APPEARANCE.fatness),
      outlineColor: Object.hasOwn(OUTLINE_COLORS, src.outlineColor) ? src.outlineColor : DEFAULT_APPEARANCE.outlineColor,
      waterColor: Object.hasOwn(WATER_COLORS, src.waterColor) ? src.waterColor : DEFAULT_APPEARANCE.waterColor,
      waveStrength: clampPct(src.waveStrength, DEFAULT_APPEARANCE.waveStrength),
    };
  }

  // 每个读秒模式声明自己的设置，设置页据此生成参数面板。
  const effects = {
    confetti: {
      name: '缤纷彩纸', description: '第 56 秒起风，彩纸翻卷飞散，整分重新飘落。',
      controls: [
        { key: 'paperPalette', label: '彩纸配色', choices: PALETTES, id: 'paperSwatches' },
        { key: 'paperSize', label: '纸片大小', id: 'paperSizeRange' },
        { key: 'paperDrift', label: '飘摆幅度', id: 'paperDriftRange' },
        { key: 'paperOverflow', label: '阵风时飞出轮廓', id: 'paperOverflow', toggle: true }
      ]
    },
    water: {
      name: '潮汐注水', description: '前 56 秒涨潮，最后 4 秒拍岸退潮。',
      controls: [
        { key: 'waterColor', label: '水色', choices: WATER_COLORS, id: 'waterSwatches' },
        { key: 'waveStrength', label: '波浪强度', id: 'waveRange' },
        { key: 'waveSpeed', label: '流动速度', id: 'speedRange', format: v => (0.5 + v / 100).toFixed(2) + '×' },
        { key: 'waterOverflow', label: '水花溢出数字轮廓', id: 'waterOverflow', toggle: true }
      ]
    }
  };

  function create(faceEl, { fitWindow = false, onContextChange } = {}) {
    const pad = (n) => (n < 10 ? '0' + n : '' + n);
    let lastText = '', oldEdge = null, plan = null, sand = null;

    // WebView2 可分别回收各个画布的位图。恢复时连同依赖位图的状态一起作废，
    // 包括已画入纸堆的张数和沙纹。下一帧按当前时间重建，不能只看分钟是否变化。
    function watch(canvas, name) {
      for (const event of ['contextlost', 'contextrestored']) {
        canvas.addEventListener(event, () => {
          lastText = '';
          oldEdge = plan = sand = null;
          onContextChange?.(name, event);
        });
      }
      return canvas;
    }

    // 长期复用的静态图层统一请求软件光栅化。每帧变化的画布仍由 WebView2 加速。
    function staticLayer(name) {
      const layer = watch(document.createElement('canvas'), name);
      return layer.getContext('2d', { willReadFrequently: true });
    }

    const fctx = watch(faceEl, 'face').getContext('2d');
    const mctx = staticLayer('mask'), maskEl = mctx.canvas;
    const waterEl = watch(document.createElement('canvas'), 'content');
    const wctx = waterEl.getContext('2d');
    const ectx = staticLayer('outline'), edgeEl = ectx.canvas;

    const OUTLINE = 3.4;
    const CHANNEL = 14;
    let appearance = Object.assign({}, DEFAULT_APPEARANCE);
    let fat = 0;          // 胖度换算出的额外加粗宽度（逻辑像素）
    let waveAmp = 0;      // 波纹强度换算出的振幅（逻辑像素）
    let outlineCss = '#000000';

    function deriveAppearance() {
      fat = (appearance.fatness / 100) * 4.5;
      waveAmp = 11 * Math.pow(appearance.waveStrength / 100, 0.78);
      outlineCss = OUTLINE_COLORS[appearance.outlineColor].css;
    }

    function applyAppearance(next) {
      const n = normalizeAppearance(next);
      const changed = n.fatness !== appearance.fatness || n.outlineColor !== appearance.outlineColor ||
                      n.digitStyle !== appearance.digitStyle;
      // 纸堆和字形蒙版都是缓存下来的位图。换读秒动效或彩纸配色后，
      // 旧缓存与当前内容不再对应，合成器可能把上一套外观的图块
      // 留在透明窗口上（一条色带）。这里一并作废，下一帧重建。
      const paperChanged = n.secondsEffect !== appearance.secondsEffect ||
                           n.paperPalette !== appearance.paperPalette ||
                           n.paperSize !== appearance.paperSize;
      appearance = n;
      deriveAppearance();
      if (changed || paperChanged) lastText = '';
      if (paperChanged) plan = null;
    }
    deriveAppearance();

    // 38 × 68 的中心线网格。统一圆角、端点和字距，9 由 6 旋转得到。
    const digits = [
      'M19 0 Q0 0 0 20 V48 Q0 68 19 68 Q38 68 38 48 V20 Q38 0 19 0 Z',
      'M2 13 L20 0 V68 M4 68 H36',
      'M1 12 C7 -6 38 -4 38 15 C38 24 33 28 23 36 L9 47 Q0 54 0 68 H38',
      'M1 8 C11 -5 36 -2 36 15 Q36 32 15 32 C46 30 45 68 19 68 Q6 68 0 58',
      'M16 0 L0 46 H40 M35 23 V68',
      'M36 0 H4 L2 30 C21 23 38 29 38 47 C38 69 13 75 0 59',
      'M34 4 C18 -7 0 5 0 28 V49 C0 74 38 74 38 49 C38 24 0 24 0 49',
      'M0 0 H38 C38 16 12 36 12 68',
      'M19 32 C-4 32 -4 0 19 0 C42 0 42 32 19 32 C-6 32 -6 68 19 68 C44 68 44 32 19 32 Z',
    ].map(d => new Path2D(d));
    digits[9] = new Path2D();
    digits[9].addPath(digits[6], new DOMMatrix([-1, 0, 0, -1, 38, 68]));
    // 方体的笔画只用水平线、垂线和切角。普通横画与外沿对齐，1 的底脚和 6、9 的开放端单独内收。
    const square = [
      'M6 0 H32 L38 6 V62 L32 68 H6 L0 62 V6 Z',
      '', // 1 的斜端帽随笔宽计算，见 rebuildLayers。
      'M0 0 H32 L38 6 V27 L31 34 H7 L0 41 V68 H38',
      'M0 0 H32 L38 6 V27 L31 34 L38 41 V62 L32 68 H0 M31 34 H16',
      'M0 0 V43 H38 M38 0 V68',
      'M38 0 H0 V34 H32 L38 40 V62 L32 68 H0',
      'M33 0 H6 L0 6 V62 L6 68 H32 L38 62 V40 L32 34 H0',
      'M0 0 H38 V12 L13 55 V68',
      'M6 0 H32 L38 6 V28 L32 34 H6 L0 28 V6 Z M6 34 L0 40 V62 L6 68 H32 L38 62 V40 L32 34',
    ].map(d => new Path2D(d));
    square[9] = new Path2D();
    square[9].addPath(square[6], new DOMMatrix([-1, 0, 0, -1, 38, 68]));
    let cssW = 0, cssH = 0, dpr = 1;
    let geo = null;
    function ensureLayers(text, crossfade = false) {
      // 各层的恢复事件并不一定在同一帧到达。恢复前不要把空图层当作新缓存。
      if (fctx.isContextLost?.() || wctx.isContextLost?.() ||
          mctx.isContextLost?.() || ectx.isContextLost?.()) return false;
      if (text !== lastText) {
        oldEdge = null;
        if (crossfade && lastText[2] === '~') {
          const previous = staticLayer('previous-outline');
          oldEdge = previous.canvas;
          oldEdge.width = edgeEl.width;
          oldEdge.height = edgeEl.height;
          previous.drawImage(edgeEl, 0, 0);
        }
        rebuildLayers(text);
        lastText = text;
      }
      return true;
    }

    function rebuildLayers(text) {
      const width = CHANNEL + fat;
      const angular = appearance.digitStyle === 'square';
      // 1 的 45° 方端帽水平伸出 √2 倍半径，抵消多出的部分，让尖角对齐字框左沿，底脚在竖笔两侧各伸出 11。
      const tip = (Math.SQRT2 - 1) * (width / 2 + OUTLINE);
      const one = angular && text.includes('1')
        ? new Path2D(`M${tip} ${16 - tip} L16 0 H19 V68 M8 68 H30`)
        : null;
      const step = 70 + fat;
      const cx = cssW / 2, cy = cssH / 2;
      const path = new Path2D();
      const offset = 51 + fat / 2;
      const centers = [cx-offset-step, cx-offset, cx, cx+offset, cx+offset+step];
      for (const i of [0, 1, 3, 4]) {
        const x = centers[i];
        const glyph = !angular ? digits[text[i]] : text[i] === '1' ? one : square[text[i]];
        path.addPath(glyph, new DOMMatrix().translate(x - 19, cy - 34));
      }
      if (text[2] === ':') for (const y of [cy - 16, cy + 16]) {
        path.moveTo(cx, y);
        path.lineTo(cx, y + 0.01);
      }
      geo = { digits: centers.filter(x => x !== cx), innerTop: cy - 34 - width / 2, innerBottom: cy + 34 + width / 2 };

      // 用同一条路径画水腔和外沿，交叉处只保留最外侧的轮廓。
      function strokeLayer(ctx, size, color, shadow) {
        ctx.save();
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, cssW, cssH);
        ctx.lineJoin = angular ? 'miter' : 'round';
        ctx.miterLimit = 1.6;
        ctx.lineCap = angular ? 'square' : 'round';
        ctx.lineWidth = size;
        ctx.strokeStyle = color;
        if (shadow) {
          ctx.shadowColor = 'rgba(0,0,0,0.38)';
          ctx.shadowBlur = 4 * dpr;
          ctx.shadowOffsetY = 1.5 * dpr;
        }
        ctx.stroke(path);
        ctx.restore();
      }
      strokeLayer(mctx, width, '#fff', false);
      strokeLayer(ectx, width + 2 * OUTLINE, outlineCss, true);
      ectx.globalCompositeOperation = 'destination-out';
      ectx.drawImage(maskEl, 0, 0);
      ectx.globalCompositeOperation = 'source-over';
      if (fitWindow) geo.bounds = measureOutline();
    }

    // 仅换字、换字形或改变分辨率时读取静态描边。忽略低透明度的投影，
    // 四边各保留一个设备像素给抗锯齿，坐标换回画布设计单位。
    function measureOutline() {
      const { width, height } = edgeEl;
      const pixels = ectx.getImageData(0, 0, width, height).data;
      let left = width, right = -1, top = height, bottom = -1;
      for (let y = 0; y < height; y++) {
        for (let x = 0, i = y*width*4+3; x < width; x++, i+=4) {
          if (pixels[i] < 112) continue;
          left = Math.min(left, x);
          right = Math.max(right, x);
          top = Math.min(top, y);
          bottom = y;
        }
      }
      if (right < left) return null;
      return [(left-1)/dpr, (top-1)/dpr, (right+2)/dpr, (bottom+2)/dpr];
    }

    function resize() {
      const w = 400, h = 170;
      // 按已提交的比例绘制。拖动期间保持画布和纸堆缓存稳定。
      const ratio = (window.devicePixelRatio || 1) * (fitWindow ? appearance.clockScale / 100 : 1);
      if (w === cssW && h === cssH && ratio === dpr) return;
      cssW = w; cssH = h; dpr = ratio;
      for (const c of [faceEl, maskEl, waterEl, edgeEl]) {
        c.width = Math.max(1, Math.round(w * dpr));
        c.height = Math.max(1, Math.round(h * dpr));
      }
      // 画布位图尺寸变了，旧的合成图块尺寸不再匹配；Chromium 仍可能复用它，
      // 在分层透明窗口上留下上一帧的残影。撤掉 will-change 强制重新栅格化。
      faceEl.style.willChange = 'auto';
      void faceEl.offsetWidth;
      faceEl.style.willChange = 'transform';
      lastText = '';   // 下一帧按新尺寸重算布局与离屏层
    }

    // 长涌浪推着短浪向右走。波峰处压缩水平间距，前沿陡、后沿缓；
    // 反向回流与下一道浪相遇时，白沫沿着浪肩散开。
    function buildSurf(level, amp, t, drift, swell, sec, energy) {
      const front = new Path2D(), back = new Path2D(), foam = new Path2D();
      if (!amp && sec < 56) {
        front.moveTo(-20, level);
        front.lineTo(cssW + 20, level);
        return { front, back, foam };
      }
      let crestY = level;
      const frothBand = sec >= 56 ? new Path2D() : null;
      const strength = amp / 11;
      for (let u = -20; u <= cssW + 20; u += 1) {
        const swellAngle = u * 0.043 - swell;
        const angle = u * 0.098 - drift;
        const crest = Math.cos(angle);
        const push = 0.5 + 0.5 * Math.cos(swellAngle - 0.65);
        const run = Math.sin(angle);
        const x = u - Math.sqrt(strength) * (3.4 + 4.2 * push) * run;
        const lift = 0.32 * Math.cos(swellAngle) + (0.35 + 0.20 * push) * crest
                   + 0.17 * run * (1 + crest) + 0.10 * Math.sin(u * 0.166 + 2.1 * t);
        const base = sec < 56 ? level : geo.innerTop + (geo.innerBottom-geo.innerTop)*retreat(u,sec,energy);
        const y = base - amp * lift;
        crestY = Math.min(crestY, y);
        front.lineTo(x, y);
        back.lineTo(u, base - amp * (0.16 + 0.43 * Math.sin(0.076 * u + 1.83 * t)
                       + 0.21 * Math.cos(swellAngle + 0.8)));
        // 用随波移动的细碎反光勾出浪头，避免每帧随机闪烁。
        const froth = (crest + 1) * 0.5 * push;
        const ripple = Math.sin(9 * angle + 0.7 * t) * Math.sin(4 * angle - t);
        const width = amp * froth * froth * (0.44 + 0.23 * ripple);
        if (frothBand && u % 2 === 0) {
          const age = sec - impact(u);
          const reflectedAge = sec - returnTime(u);
          const churn = ease(age/0.22)*ease((1.05-age)/0.68) + 0.74*Math.exp(-((reflectedAge/0.41)**2));
          // 白沫附着在水面，随回流向左平移、拉长、破碎。
          const q = 0.43*u + 27*reflectedAge;
          const r = Math.min(1,churn)*amp*(0.34 + 0.17*Math.sin(q) + 0.12*Math.cos(2.74*q));
          if (r > 0.18) {
            frothBand.moveTo(x+r, y+0.57*r);
            frothBand.arc(x, y+0.57*r, r, 0, TAU);
            const bubble = r*0.32;
            const by = y + r*(2.5 + Math.sin(q*2));
            frothBand.moveTo(x+bubble,by);
            frothBand.arc(x,by,bubble,0,TAU);
          }
        }
        if (width > 0.16) foam.lineTo(x, y + width);
        else foam.moveTo(x, y);
      }
      return { front, back, foam, crestY, frothBand };
    }

    // 浪尖的水珠沿抛物线落回水面。用波峰编号和时间定位，掉帧时无需追赶粒子。
    function drawSpray(t, level, amp, drift, swell) {
      const turn = 2 * Math.PI;
      const first = Math.ceil((-drift - 2) / turn);
      wctx.fillStyle = '#efffff';
      for (let k = first; k * turn + drift < cssW * 0.098; k++) {
        const x = (k * turn + drift) / 0.098;
        const angle = x * 0.043 - swell;
        const push = Math.max(0, Math.cos(angle - 0.65));
        if (!push) continue;
        const y = level - amp * (0.32 * Math.cos(angle) + 0.45 + 0.1 * push
                  + 0.10 * Math.sin(x * 0.166 + 2.1 * t));
        for (let j = 0; j < 6; j++) {
          const phase = t * (1.3 + 0.07 * j) + j * 0.163 + k * 0.35;
          const age = phase - Math.floor(phase);
          const lift = 4 * age * (1 - age);
          wctx.globalAlpha = push * lift * Math.min(1, amp / 7);
          wctx.beginPath();
          wctx.arc(x + age * (j * 2.6 - 4), y + amp * (0.48 * age - lift * (0.28 + 0.09 * (j % 3))),
                   0.45 + 0.18 * (j % 3), 0, turn);
          wctx.fill();
        }
      }
      wctx.globalAlpha = 1;
    }

    function below(line) {
      const area = new Path2D(line);
      area.lineTo(cssW + 20, cssH);
      area.lineTo(-20, cssH);
      area.closePath();
      return area;
    }

    // 浅海的表层透青，深处透蓝。窄的折光带随回流摆动，底部仍能看见壁纸。
    function drawClearWater(top, depth, t, amp) {
      const sea = wctx.createLinearGradient(0, top, 0, top + depth);
      sea.addColorStop(0, '#dbfffce6');
      sea.addColorStop(0.18, '#72f2e4a6');
      sea.addColorStop(0.48, '#27cce982');
      sea.addColorStop(0.88, '#148ddd69');
      sea.addColorStop(1, '#66dfff91');
      wctx.fillStyle = sea;
      wctx.fillRect(0, top, cssW, depth);
      if (!amp) return;

      wctx.save();
      wctx.globalAlpha = Math.min(1, amp / 5);
      const spacing = 82;
      const shift = (t * 9) % spacing;
      for (let x = shift - spacing; x < cssW + spacing; x += spacing) {
        const lean = 0.35 + 0.15 * Math.sin(t * 1.3 + x * 0.05);
        const beam = wctx.createLinearGradient(x, top, x + 26, top + 26 * lean);
        beam.addColorStop(0, '#cefffa00');
        beam.addColorStop(0.34, '#cefffa55');
        beam.addColorStop(1, '#cefffa00');
        wctx.fillStyle = beam;
        wctx.fillRect(x - depth * lean, top, depth * lean + 34, depth);
      }
      wctx.restore();
    }

    function drawHoloWater(top, depth, t) {
      // 渐变斜穿字形，中心缓慢往返，避免每个数字都重复同一组颜色。
      const center = cssW / 2 + 40 * Math.sin(t * 0.32);
      const mid = top + depth / 2;
      const tilt = 54 + 22 * Math.sin(t * 0.47);
      const opal = wctx.createLinearGradient(center - 134, mid + tilt, center + 134, mid - tilt);
      opal.addColorStop(0, '#71f4d4');
      opal.addColorStop(0.24, '#46d6f7');
      opal.addColorStop(0.45, '#6396ff');
      opal.addColorStop(0.64, '#a28aff');
      opal.addColorStop(0.84, '#f4a7dc');
      opal.addColorStop(1, '#ffcfad');
      wctx.fillStyle = opal;
      wctx.fillRect(0, top, cssW, depth);

      // 两束错位的散射光在水中交叠，随水位收展。
      function glint(x, y, radius, color) {
        const glow = wctx.createRadialGradient(x, y, 0, x, y, radius);
        glow.addColorStop(0, color + 'cc');
        glow.addColorStop(1, color + '00');
        wctx.fillStyle = glow;
        wctx.fillRect(x - radius, y - radius, 2 * radius, 2 * radius);
      }
      glint(center - 68, top + depth * (0.6 + 0.3 * Math.sin(t * 0.56)), 64, '#baffee');
      glint(center + 66, top + depth * (0.4 + 0.32 * Math.cos(t * 0.43)), 58, '#ffe3f7');

      const sheen = wctx.createLinearGradient(0, top, 0, top + depth);
      sheen.addColorStop(0, '#ffffffad');
      sheen.addColorStop(0.26, '#ffffff00');
      sheen.addColorStop(0.76, '#4531ac00');
      sheen.addColorStop(1, '#39249650');
      wctx.fillStyle = sheen;
      wctx.fillRect(0, top, cssW, depth);

    }

    // 浪先向右拍岸，撞碎的白水再向左涌回。所有阶段由秒数定位，拖动预览也能重现。
    const impact = x => 56.66 + (x - 72) * 0.0051;
    function ease(v) {
      const u = clamp01(v);
      return u * u * (3 - 2 * u);
    }

    const returnTime = x => 58.32 + (332 - x) * 0.0031;
    const drainTime = x => 58.04 + (332 - x)*0.00088;

    function retreat(x, sec, energy) {
      const age = sec - impact(x);
      // 浪前的水先被抽进浪背，浪唇落水后水体冲高、再落下。
      const trough = ease((sec-56)/0.74) * ease((age + 0.85) / 0.6) * (1 - ease((age + 0.04) / 0.26));
      const wash = ease((age + 0.18) / 0.38) * (1 - ease((age - 0.33) / 0.65));
      const back = sec - returnTime(x);
      const lag = energy * (0.1 * Math.sin(x * 0.092) + 0.036 * Math.cos(x * 0.22));
      const drain = ease((sec - drainTime(x) - lag) / 1.52);
      // 回头浪把正在退下的水重新推高，后沿比前沿平缓。
      const reflected = Math.exp(-((back / (back < 0 ? 0.14 : 0.28)) ** 2));
      const drawdown = 0.31 * trough + 0.19 * ease((age - 0.12) / 0.5) + 0.055 * wash;
      return drain + (1-drain) * energy * (drawdown - 0.4 * reflected);
    }

    // 喷溅位置来自字形，窄笔画的水束更集中。喷溅方向、液滴大小每次预览保持一致。
    function shorePoints() {
      if (geo.shore) return geo.shore;
      const { width, height } = maskEl;
      const data = mctx.getImageData(0, 0, width, height).data;
      const inside = (x, y) => data[4 * (Math.floor(y*dpr)*width + Math.floor(x*dpr)) + 3] > 128;
      const waves = [], beads = [];
      let seed = 729;
      function random() {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        return seed / 4294967296;
      }
      for (const center of geo.digits) {
        let left = center, right = center;
        for (let x = center - 30; x <= center + 30; x++) {
          if (inside(x, geo.innerTop + 6)) {
            left = Math.min(left, x);
            right = Math.max(right, x);
          }
        }
        const x = (left + right) / 2;
        const jets = [];
        // 每一束水先共用出射方向，随后按质量和初速度分散成大小水滴。
        const main = waves.length % 2 === 1;
        for (let i = 0; i < (main ? 17 : 8); i++) {
          const angle = -1.15 + 2.32 * random();
          const delay = 0.035 + random()*0.19;
          const speed = (main ? 135 : 99) + random()*54;
          for (let j = 0; j < 8; j++) {
            const a = angle + (random()-0.5)*0.36;
            const v = speed * (0.62 + 0.37*random());
            jets.push({offset: (i%3 - 1)*6 + 5*random(), delay: delay + random()*0.06, vx: 24 + Math.sin(a)*v, vy: Math.cos(a)*v,
              r: j === 0 ? 1.4 + random()*0.95 : 0.42 + 1.16*random()**2});
          }
        }
        // 回流撞上迎面的水体时卷起较低、向左倾斜的一层碎浪。
        for (let i = 0; i < 52; i++) {
          jets.push({back: true, offset: 16*random()-8, delay: random()*0.17,
            vx: -48-98*random(), vy: 34+56*random(), r: 0.4+1.08*random()});
        }
        waves.push({x, span: 0.62 + 0.41 * clamp01((right-left)/44), jets});
      }
      for (let y = geo.innerTop + 5; y < geo.innerBottom - 4; y += 4 + random()*5) {
        for (let x = 24; x < cssW - 24; x++) {
          if (inside(x,y) && (!inside(x-1,y) || !inside(x+1,y)) && random() < 0.52) {
            beads.push({x: x + (inside(x+1,y) ? 1 : -1), y, r: 0.6 + random()*0.95,
              delay: random()*0.26});
          }
        }
      }
      return geo.shore = {waves, beads};
    }

    function drop(ctx, x, y, r, dx, dy, color, alpha) {
      ctx.globalAlpha = alpha;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.ellipse(x, y, r * (1 + Math.hypot(dx,dy)/180), r, Math.atan2(dy,dx), 0, TAU);
      ctx.fill();
      ctx.fillStyle = '#efffff';
      ctx.beginPath();
      ctx.arc(x-r*0.24, y-r*0.35, r*0.45, 0, TAU);
      ctx.fill();
    }

    // 将浪背、前探的浪唇和向内凹的浪管画在同一条曲线上，允许一个 x 对应多段水面。
    function curlAt(age, start, end, energy) {
      const rise = ease((age + 0.98)/0.67);
      const roll = ease((age + 0.72)/0.48);
      const fall = clamp01((age + 0.32)/0.32) ** 2;
      const foam = 1 - ease(age/0.27);
      const x = start + (end-start)*ease((age+1)/1.19);
      const y = geo.innerTop + energy*(17 + 5*roll - 16*ease((age+0.02)/0.26));
      const h = (appearance.waterOverflow ? 48 : 24)*energy*rise*foam;
      const span = 1.25 + 0.62*rise;
      const lip = 9 + 6*roll + 5*fall;
      const tip = -h * (0.55 - 0.66*fall);
      return {x,y,h,span,rise,roll,lip,tip,foam};
    }

    function drawCurl(ctx, age, start, end, energy, color) {
      if (age <= -0.98 || age >= 0.27) return;
      const {x,y,h,span,rise,roll,lip,tip,foam} = curlAt(age,start,end,energy);
      if (h < 0.2) return;
      const barrel = 8 - 14*roll;
      ctx.save();
      // 从浪尖甩出的碎沫继承离开那一刻的前进速度，在浪唇砸下前掠过空腔。
      for (let i = 0; i < 76; i++) {
        const birth = -0.61 + i*0.008;
        const dt = age-birth;
        if (dt <= 0 || dt > 0.32) continue;
        const src = curlAt(birth,start,end,energy);
        const side = Math.sin(78*i);
        const vx = (end-start) * (0.9 + 0.45*side);
        const vy = -28 - 40*Math.sin(i*17) + 58*ease((birth+0.34)/0.28);
        const px = src.x + src.span*(src.lip-5+3*side) + vx*dt;
        const py = src.y - src.h*(0.85+0.13*Math.cos(i*7)) + vy*dt + 226*dt*dt;
        const alpha = rise*ease((0.32-dt)/0.17)*ease(py/7)*foam;
        drop(ctx,px,py,0.36+0.62*Math.cos(i*37)**2,vx,vy+452*dt,'#eaffff',alpha);
      }
      ctx.translate(x,y);
      ctx.scale(span,1);
      ctx.globalAlpha = rise * foam;
      const tail = 14 + (x-start)/span;
      const sheet = new Path2D();
      sheet.moveTo(-tail, 2);
      sheet.bezierCurveTo(-tail*0.5, -h*0.08, -tail*0.35, -h, 0, -h);
      sheet.bezierCurveTo(lip*0.66, -h, lip+2, -h*0.8, lip, tip);
      sheet.quadraticCurveTo(lip-1, tip+3, lip-4, tip);
      sheet.bezierCurveTo(lip-8, -h*0.86, barrel, -h*0.74, barrel, -h*0.43);
      sheet.bezierCurveTo(barrel, -h*0.1, 10, 2, 31, 4);
      const body = new Path2D(sheet);
      body.bezierCurveTo(14, 11, -tail*0.48, 13, -tail, 2);
      body.closePath();
      const water = ctx.createLinearGradient(0, -h, 0, 10);
      water.addColorStop(0, '#f1ffff');
      water.addColorStop(0.19, color);
      water.addColorStop(0.49, color + 'e6');
      water.addColorStop(1, color + '00');
      ctx.fillStyle = water;
      ctx.fill(body);
      ctx.save();
      ctx.clip(body);
      // 浪管背光，细长反光随水流爬上浪背，绕着空腔翻过去。
      const shade = ctx.createLinearGradient(0,-h,0,3);
      shade.addColorStop(0,'#06599669');
      shade.addColorStop(1,'#026ba300');
      ctx.strokeStyle = shade;
      ctx.lineWidth = 5;
      ctx.stroke(sheet);
      for (let i = 0; i < 5; i++) {
        const s = (rise*1.8 + age*1.4 + i*0.2 + 2) % 1;
        ctx.strokeStyle = 'rgba(240,255,255,' + (0.34*Math.sin(Math.PI*s)) + ')';
        ctx.lineWidth = 0.4 + s;
        ctx.beginPath();
        ctx.moveTo(-tail*(0.7-0.36*s), 4);
        ctx.bezierCurveTo(-13+8*s, -h*0.28, -21+10*s, -h*(0.94-0.3*s), 6, -h*(0.92-0.26*s));
        ctx.stroke();
      }
      ctx.restore();
      const rim = ctx.createLinearGradient(0,-h,0,2);
      rim.addColorStop(0,'#ffffff');
      rim.addColorStop(0.65,'#f4ffffa2');
      rim.addColorStop(1,'#efffff00');
      ctx.strokeStyle = rim;
      ctx.lineWidth = 1.45;
      ctx.lineJoin = 'round';
      ctx.stroke(sheet);

      // 白沫沿浪唇的三次曲线加速下落，在接触水面时散开。
      ctx.fillStyle = '#f4ffff';
      ctx.beginPath();
      for (let i = 0; i < 42; i++) {
        const u = (i/42 + 2 + age*1.65) % 1, v = 1-u;
        const px = 3*v*v*u*lip*0.66 + 3*v*u*u*(lip+2) + u*u*u*lip;
        const py = -h*(v*v*v + 3*v*v*u + 2.4*v*u*u) + u*u*u*tip;
        const r = (0.85 + 1.65*Math.sin(i*41)**2)*Math.sin(u*Math.PI)*roll;
        const fx = px+2.6*Math.sin(i*7), fy = py+2.5*Math.cos(i*3);
        ctx.moveTo(fx+r,fy);
        ctx.arc(fx,fy,r,0,TAU);
      }
      ctx.fill();
      // 卷起的薄膜破裂成贴着浪背前进的泡沫，末端随风拉散。
      for (let i = 0; i < 48; i++) {
        const u = (i/48 + age*0.73 + 1) % 1, v = 1-u;
        const px = -tail*(v*v*v + 1.5*v*v*u + 1.05*v*u*u);
        const py = 2*v*v*v - h*(0.24*v*v*u + 3*v*u*u + u*u*u);
        ctx.globalAlpha = rise*foam*u*u*0.87;
        ctx.beginPath();
        ctx.arc(px,py+Math.sin(i*8)*2.5,0.48+0.83*Math.sin(i*13)**2,0,TAU);
        ctx.fill();
      }
      ctx.restore();
    }

    function drawBreakers(ctx, sec, energy, color) {
      ctx.save();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const { waves } = shorePoints();
      const height = geo.innerBottom - geo.innerTop;
      // 两道涌浪分别在小时和分钟的末位翻下，落水点与下方水体的起伏共用时间轴。
      for (const i of [1,3]) {
        const end = waves[i].x;
        drawCurl(ctx, sec-impact(end), waves[i-1].x-(i===1 ? 24 : 49), end-17, i===1 ? energy*0.92 : energy, color);
      }
      for (const wave of waves) {
        const hit = impact(wave.x), back = returnTime(wave.x);
        if (sec < hit || sec > back+0.78) continue;
        for (const j of wave.jets) {
          const birth = (j.back ? back : hit) + j.delay;
          const dt = sec - birth;
          if (dt <= 0 || dt > (j.back ? 0.58 : 1.23)) continue;
          // 抛射点随撞岸的水舌一起上冲。小液滴失速更快，大水珠沿较长的弧线落回。
          const root = wave.x + wave.span*(j.offset + (j.back ? 8-92*j.delay : 75*j.delay-9));
          const base = geo.innerTop + (j.back
            ? height * Math.max(0,retreat(root,birth,energy))
            : 15*energy*(1-ease((j.delay+0.04)/0.28)));
          const vx = (wave.x > 300 && !j.back ? j.vx * 0.8 - 48 : j.vx) * energy;
          const vy = j.vy * Math.sqrt(energy);
          const drag = 1.45 / j.r;
          const speed = Math.exp(-drag * dt);
          const x = root + vx * (1-speed) / drag;
          const y = base - vy*dt + 212*dt*dt;
          const level = geo.innerTop + height*retreat(x,sec,energy);
          const alpha = ease((Math.max(geo.innerTop,level)+5-y)/9)
                      * ease(((j.back ? 0.56 : 0.53+j.r*0.34)-dt)/0.21)
                      * ease(y/7) * ease(Math.min(x,cssW-x)/9) * ease((60-sec)/0.28);
          if (alpha <= 0) continue;
          // 起飞初段水膜仍连着浪尖，拉细、断开之后才成为独立水滴。
          if (dt < 0.22 && j.r > 1.1 && y < base) {
            const width = (j.back ? 2 : 5.3)*energy*(1-dt/0.22);
            ctx.globalAlpha = alpha*0.8;
            ctx.fillStyle = color;
            ctx.beginPath();
            ctx.moveTo(root-width, base);
            ctx.quadraticCurveTo(root+vx*dt*0.46, base-vy*dt*0.57, x, y);
            ctx.quadraticCurveTo(root+vx*dt*0.46+width, base-vy*dt*0.53, root+width, base);
            ctx.fill();
          }
          drop(ctx,x,y,j.r*energy,vx*speed,424*dt-vy,color,alpha);
        }
      }
      ctx.restore();
    }

    function drawBeads(sec, energy, color) {
      const h = geo.innerBottom-geo.innerTop;
      wctx.save();
      for (const b of shorePoints().beads) {
        const age = sec - drainTime(b.x);
        if (age <= 0) continue;
        const u = clamp01(((b.y-geo.innerTop)/h - 0.19*energy)/(1-0.19*energy));
        // smoothstep 的反函数给出水面经过这一点的时间，挂壁后才开始加速。
        const dt = age - 1.52 * (0.5 - Math.sin(Math.asin(1-2*u)/3));
        if (dt < 0 || dt > 0.82) continue;
        const slide = Math.max(0,dt-b.delay);
        const y = b.y + 95*slide*slide;
        const gap = geo.innerTop + h*retreat(b.x,sec,energy) - y;
        const alpha = ease(gap/4)*ease((0.82-dt)/0.32)*ease((60-sec)/0.26);
        if (alpha > 0) drop(wctx,b.x,y,b.r*energy,0,190*slide,color,alpha);
      }
      wctx.restore();
    }

    const waveEnergy = () => 0.71 + 0.37 * waveAmp / 11;
    const sprayColor = () => WATER_COLORS[appearance.waterColor].css || (appearance.waterColor === 'holo' ? '#9dbfff' : '#6ce0ef');
    let previousTime = null, phase = 0;
    function drawWater(p, ms) {
      // 只积分波速，水位使用真实秒数。拖动波速时不跳相位。
      if (previousTime === null) phase = (ms % 3600000) / 1000;
      else phase += Math.max(0, ms - previousTime) / 1000 * (0.5 + appearance.waveSpeed / 100);
      previousTime = ms;
      const t = phase;
      // 长浪追上前浪时加速抬升，回落后留出一段平缓水面。
      const tide = Math.sin(t * 1.03);
      const drift = 2.16 * t + 0.63 * tide + 0.22 * Math.sin(t * 0.43);
      const swell = 1.38 * t + 0.43 * Math.sin(t * 0.71);
      const height = geo.innerBottom - geo.innerTop;
      const sec = p * 60;
      const ebb = sec >= 56;
      const energy = waveEnergy();
      const fill = Math.min(1, sec / 56);
      const level = ebb ? geo.innerTop + height*retreat(cssW/2,sec,energy) : geo.innerBottom - fill * height;
      // 接近空瓶、满瓶时逐渐收浪，让水位在整分钟边界准确归零。
      const envelope = 0.83 + 0.13 * Math.cos(t * 1.03 - 0.5) + 0.04 * Math.sin(0.37 * t);
      const surge = ease((sec-56)/0.55)*ease((59.82-sec)/0.5);
      const reverse = ease((sec-58.05)/1.72);
      const amp = ebb ? 10*energy*surge : Math.min(waveAmp * envelope, height * Math.min(fill, 1 - fill) * 0.72);
      const { front, back, foam, crestY, frothBand } = buildSurf(
        level, amp, t, drift - 18*reverse, swell - 9*reverse, sec, energy);
      const top = ebb ? crestY - amp * 0.15 : level - amp * 1.25;
      const depth = geo.innerBottom + 4 - top;
      const water = WATER_COLORS[appearance.waterColor] || WATER_COLORS.white;
      const clear = water.kind === 'liquid';
      if (ebb) {
        drawBeads(sec,energy,sprayColor());
      }

      if (amp) {
        const wash = wctx.createLinearGradient(0, top, 0, level + amp);
        const tint = clear ? '#c5fffd' : water.css || '#c9ceff';
        wash.addColorStop(0, tint + (clear ? '99' : '77'));
        wash.addColorStop(1, tint + '00');
        wctx.fillStyle = wash;
        wctx.fill(below(back));
      }
      if (amp > 0 && !ebb) drawSpray(t, level, amp, drift, swell);
      wctx.clip(below(front));
      if (clear) {
        drawClearWater(top, depth, t, amp);
      } else if (water.kind === 'holo') {
        drawHoloWater(top, depth, t);
      } else {
        wctx.fillStyle = water.css;
        wctx.fillRect(0, top, cssW, depth);
      }

      wctx.lineJoin = 'round';
      if (amp && water.kind === 'solid') {
        // 纯色水面用一条随浪头收窄的阴影衬出白沫。
        wctx.strokeStyle = 'rgba(20,78,125,0.15)';
        wctx.lineWidth = 1.8 + 0.55 * amp;
        wctx.stroke(front);
      }
      wctx.strokeStyle = water.highlight || '#f5ffff';
      wctx.lineWidth = clear ? 2.1 : 1.6;
      wctx.stroke(front);
      if (amp) {
        wctx.globalAlpha = Math.min(0.74, amp / 7);
        wctx.lineWidth = 1.15;
        wctx.stroke(foam);
        if (ebb) {
          wctx.fillStyle = '#f3ffff';
          wctx.fill(frothBand);
        }
      }
    }

    // 独立于字形的连续纸堆。先在整块平面上计算，最后由公共字形蒙版裁剪。
    const pile = watch(document.createElement('canvas'), 'pile');
    const pileCtx = pile.getContext('2d');
    const TAU = 2 * Math.PI;
    const clamp01 = x => Math.max(0, Math.min(1, x));

    function planConfetti(cycle) {
      let seed = Math.imul(cycle, 2654435761) >>> 0;
      function random() {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        return seed / 4294967296;
      }
      const { innerTop: top, innerBottom: bottom } = geo;
      const width = 332, left = (cssW-width)/2;
      const size = 5 + appearance.paperSize * 0.047;
      const n = Math.ceil(width / (size * 0.72)), dx = width / n;
      const surface = new Float64Array(n).fill(bottom);
      const cards = [];
      const height = bottom - top;

      // 随机沉积。高处纸片容易沿斜坡滑向低处，起伏随相邻落点逐渐形成。
      // 每个位置的高度单独累计，不用一条抬升的水平线揭开纸堆。
      let open = n, patch = 0;
      const surfaceAngle = random() * TAU;
      while (open) {
        // 一阵气流携带数张纸，形成小堆；风向缓慢摆动，下一簇落在别处。
        if (cards.length % 5 === 0) patch = random()*n;
        let i = Math.floor((patch + (random()-random())*4 + n) % n);
        if (surface[i] <= top) {
          i = Math.floor(random()*n);
          for (let j=0; j<n && surface[i] <= top; j++) i = (i+1) % n;
        }
        const side = i===0 ? 1 : i===n-1 ? -1 : (surface[i-1] > surface[i+1] ? -1 : 1);
        const drop = surface[i+side] - surface[i];
        if (drop > dx * (0.44 + 0.38*random())) i += side;
        const slope = (surface[Math.min(n-1,i+1)] - surface[Math.max(0,i-1)]) / (2*dx);
        const thickness = size * (0.27 + random()*0.17);
        const w = size * (0.95 + 0.32*random());
        const h = size * (0.49 + 0.18*random());
        const x = left + dx*(i+0.31 + random()*0.38);
        const y = surface[i] - thickness*0.5;
        const angle = 0.53*Math.atan(slope) + (random()-0.5)*1.08;
        surface[i] -= thickness;
        if (surface[i] <= top) open--;
        const depth = clamp01((y-top)/height);
        const across = clamp01((x-63)/280);
        // 风先掀起表层，再钻进底层；用局部延迟打破整齐推进的边界。
        const heavy = random() < 0.18;
        const eddy = 0.2*Math.sin(x*0.115 + y*0.064 + surfaceAngle);
        const release = Math.max(0,0.81*across + 0.49*depth + eddy + 0.29*random() - 0.14);
        const tau = (heavy ? 0.12 : 0.06) + 0.055*random();
        const speed = 76 + 148*random();
        cards.push({
          x, y, w, h, angle, release, tau, speed,
          phase: TAU*random(), flutter: 2.3 + random()*2.3,
          spin: (random()<0.5 ? -1 : 1)*(2.6+random()*4.8),
          lean: (random()-0.5)*4, color: random(),
          terminal: 20 + random()*15, lift: (heavy ? 36 : 82) + random()*(heavy ? 68 : 138),
          slide: Math.atan(slope)*1.8 + (random()-0.5)*1.5,
          weight: thickness * (0.75 + random()*0.5)
        });
      }
      // 整分开始飘入，56 秒前全部落稳。
      const total = cards.reduce((sum,c) => sum + c.weight, 0);
      let sum = 0;
      for (const c of cards) {
        const distance = c.y - top + 7;
        const u = sum / total;
        c.land = 3.2 + 52.44*u;
        c.duration = Math.min(c.land, 0.25 + distance/c.terminal);
        c.settle = 0.16 + 0.12*random();
        // 不同重量的纸先后脱离旋流。尾风向右上方托出最后一批纸片。
        c.sweep = Math.max(c.release+0.52, 1.02 + 2.50*random());
        c.updraft = 101 + random()*142;
        sum += c.weight;
      }
      pile.width = maskEl.width;
      pile.height = maskEl.height;
      return { cycle, top, size: appearance.paperSize, palette: appearance.paperPalette,
        ratio: dpr, cards, count: 0, phase: surfaceAngle };
    }

    function paper(ctx, c, x, y, angle, flip, color) {
      const cos = Math.cos(angle)*dpr, sin = Math.sin(angle)*dpr;
      ctx.setTransform(cos, sin, -sin, cos, x*dpr, y*dpr);
      const w = c.w, h = c.h * (0.10 + 0.90*Math.abs(flip));
      ctx.fillStyle = '#20162f50';
      ctx.fillRect(0.36-w/2, 0.58-h/2, w, h);
      ctx.fillStyle = color;
      ctx.fillRect(-w/2,-h/2,w,h);
      ctx.fillStyle = flip < 0 ? '#38235038' : '#ffffff50';
      ctx.fillRect(-w/2,-h/2,w,flip < 0 ? h : Math.min(0.55,h));
    }

    function fall(c, sec, color) {
      const t = sec-c.land;
      const drift = appearance.paperDrift/100;
      if (t >= 0) {
        // 接触时短暂滑移、轻弹，余振衰减到零，之后留在原位。
        const u = clamp01(t/c.settle);
        const bounce = Math.sin(Math.PI*u)*(1-u);
        paper(wctx, c, c.x-c.slide*(1-u)**2, c.y-bounce*0.85,
          c.angle+bounce*0.32, 1, color);
        return;
      }
      // 终端速度下的轻纸片周期性偏航。相位与振幅持续到接触，不向落点收拢。
      const a = c.phase + c.flutter*t;
      const dx = 7.8*(Math.sin(a)-Math.sin(c.phase))
        + 2.7*(Math.sin(1.61*a)-Math.sin(1.61*c.phase)) + c.lean*t;
      const distance = c.y-plan.top+7;
      // 对正的下落速度积分，翻面时下落稍快，平展时空气阻力增大。
      const phase = 2*c.phase;
      const travel = v => v + 0.36*(Math.sin(phase+2*c.flutter*v)-Math.sin(phase))/(2*c.flutter);
      const y = c.y - distance*travel(t)/travel(-c.duration);
      const angle = c.angle + 0.75*(Math.cos(a)-Math.cos(c.phase)) + c.spin*t*0.28;
      const flip = Math.cos(c.spin*t + 0.52*(Math.sin(a)-Math.sin(c.phase)));
      paper(wctx,c,c.x-c.slide+drift*dx,y,angle,flip,color);
    }

    // 固定时间步长积分风场。整分、设置页倒拖或掉帧时，仍能从同一初态重现轨迹。
    const WIND_HZ = 60;
    function startWind() {
      plan.tick = 0;
      plan.overflow = appearance.paperOverflow;
      plan.windGeo = geo;
      // 只让起点在笔画内、翻转较快的纸片飞到前景。其余纸片始终经过字形遮罩。
      const mask = plan.overflow && mctx.getImageData(0,0,maskEl.width,maskEl.height).data;
      plan.flight = plan.cards.map(c => ({
        free: !!mask && Math.abs(c.spin) > 5.85 &&
          mask[4*(Math.floor(c.y*dpr)*maskEl.width + Math.floor(c.x*dpr))+3] > 200,
        x:c.x, y:c.y, vx:0, vy:0, turn:0, roll:0, spin:0, lift:0,
        drag:1-Math.exp(-1/(WIND_HZ*c.tau))
      }));
    }

    function stepWind() {
      const t = ++plan.tick / WIND_HZ;
      const dt = 1/WIND_HZ;
      // 旋涡随风移动，邻近涡旋方向相反，让纸片在同一片气流里成簇绕行。
      const eddies = [];
      for (let j=0; j<5; j++) {
        const phase = plan.phase + j*2.4 + t*2;
        eddies.push({
          x: 24 + 82*j + 25*t + 10*Math.sin(phase),
          y: 82 + 16*Math.cos(phase*0.8),
          strength: (j%2 ? -1 : 1)*(5.6 + 1.4*Math.sin(phase))
        });
      }
      for (let i=0; i<plan.cards.length; i++) {
        const c = plan.cards[i], f = plan.flight[i];
        const age = t-c.release;
        if (age<=0 || f.x>cssW) continue;
        const wave = c.phase + t*c.flutter;
        const flutter = Math.sin(wave);
        const rise = Math.max(0,1-age/0.55);
        let vx = 34 + 18*flutter + c.lean*9;
        let vy = c.terminal - 18 - c.lift*rise + 21*Math.cos(wave*1.4);
        let curl = 0;
        for (const e of eddies) {
          const dx=f.x-e.x, dy=f.y-e.y;
          const r2 = (dx*dx + dy*dy)/1156;
          if (r2 >= 4) continue;
          const w = e.strength*(1-r2/4)**2/(1+0.35*r2);
          vx -= w*dy;
          vy += w*dx;
          curl += w;
        }
        // 风在下方托起回落的纸片，先抛起、再翻面，几股回流交错穿过笔画。
        vy -= 3.6*Math.max(0,f.y-101);
        vy += 1.6*Math.max(0,35-f.y);
        if (t >= c.sweep) {
          if (!f.lift) {
            // 沿用当前速度，按离散风阻的位移求和。只在进入尾风时计算一次
            // 最低上升风速，确保最晚脱离涡旋的纸也能在整分前完全飞过上沿。
            const steps = 4*WIND_HZ - plan.tick;
            const decay = 1-f.drag;
            const inertia = dt*decay*(1-decay**steps)/f.drag;
            const gap = f.y - (f.free ? 0 : geo.innerTop) + 8;
            f.lift = Math.max(c.updraft, (gap+f.vy*inertia)/(steps*dt-inertia));
          }
          vx = c.speed+18*flutter;
          vy = -f.lift;
        }
        f.vx += (vx-f.vx)*f.drag;
        f.vy += (vy-f.vy)*f.drag;
        f.x += f.vx*dt;
        f.y += f.vy*dt;
        if (!f.free && f.y > geo.innerBottom) {
          f.y = geo.innerBottom;
          f.vy = -Math.abs(f.vy)*0.28;
        }
        f.spin += (curl*0.9 + c.spin*(0.42+0.4*flutter) - f.spin)*f.drag;
        f.turn += f.spin*dt;
        f.roll += (c.spin*(1.35+0.5*flutter) + curl*0.45)*dt;
      }
    }

    const airborne = [];
    function blowAway(seconds, colors) {
      const t = seconds-56;
      const tick = Math.floor(t*WIND_HZ);
      if (!plan.flight || tick<plan.tick || plan.windGeo!==geo ||
          plan.overflow!==appearance.paperOverflow) startWind();
      while (plan.tick<tick) stepWind();
      const remaining = t-tick/WIND_HZ;
      // 没有按横坐标裁切或擦除，所有纸片都从自己的静止位置出发。
      for (let i=0; i<plan.cards.length; i++) {
        const c = plan.cards[i], f = plan.flight[i];
        const x = f.x + remaining*f.vx;
        const y = f.y + remaining*f.vy;
        if (f.free && t>c.release) {
          const age = t-c.release;
          // 起飞时逐渐越过描边，靠近透明窗口边缘时淡出，避免在矩形边界被切断。
          const margin = Math.min(x,cssW-x,y,cssH-y);
          const alpha = clamp01(age/0.12)*clamp01((margin-8)/18);
          if (alpha>0) airborne.push({c,x,y,alpha,angle:c.angle+f.turn+remaining*f.spin,
            flip:Math.cos(f.roll),color:colors[Math.floor(c.color*colors.length)]});
          if (age>=0.12) continue;
        }
        if (x<30 || x>370 || y<geo.innerTop-10 || y>geo.innerBottom+10) continue;
        paper(wctx,c,x,y,c.angle+f.turn+remaining*f.spin,Math.cos(f.roll),
          colors[Math.floor(c.color*colors.length)]);
      }
    }

    function drawConfetti(progress, ms) {
      const sec = progress*60;
      const cycle = Math.floor(ms/60000);
      const { paperPalette, paperSize } = appearance;
      if (!plan || plan.cycle !== cycle || plan.top !== geo.innerTop ||
          plan.ratio !== dpr || plan.palette !== paperPalette || plan.size !== paperSize) {
        plan = planConfetti(cycle);
      }
      const { cards } = plan;
      const colors = PALETTES[paperPalette].colors;
      if (sec >= 56) {
        blowAway(sec, colors);
        return;
      }
      // 静止纸片缓存到离屏画布。预览倒拖时按相同落地顺序重建。
      if (plan.count && cards[plan.count-1].land+0.3 > sec) {
        pileCtx.setTransform(1,0,0,1,0,0);
        pileCtx.clearRect(0,0,pile.width,pile.height);
        plan.count = 0;
      }
      while (plan.count < cards.length && cards[plan.count].land+0.3 <= sec) {
        const c = cards[plan.count++];
        paper(pileCtx,c,c.x,c.y,c.angle,1,colors[Math.floor(c.color*colors.length)]);
      }
      wctx.setTransform(1,0,0,1,0,0);
      wctx.drawImage(pile,0,0);
      for (let i=plan.count; i<cards.length; i++) {
        const c = cards[i];
        if (c.land-sec > 5.1) break;
        if (sec >= c.land-c.duration) fall(c,sec,colors[Math.floor(c.color*colors.length)]);
      }
    }

    function drawCountdown(snapshot) {
      resize();
      const s = TickSand.phase(snapshot);
      const key = s.text.replace(':','~');
      const elapsed = s.ended ? -snapshot.remainingMs/1000 : s.t;
      if (!ensureLayers(key, !s.first && elapsed < .24)) return;
      if (!sand) sand = TickSand.create(staticLayer('sand'));
      wctx.setTransform(dpr,0,0,dpr,0,0);
      wctx.clearRect(0,0,cssW,cssH);
      sand.fill(wctx,s,geo);
      maskContent();
      fctx.setTransform(1,0,0,1,0,0);
      fctx.clearRect(0,0,faceEl.width,faceEl.height);
      fctx.drawImage(waterEl,0,0);
      fctx.save();
      if (oldEdge && elapsed < .24) {
        const u=elapsed/.24;
        // 在透明层上按权重相加，两个字形共用的笔画保持不透明，避免整排数字闪暗。
        wctx.save();
        wctx.clearRect(0,0,waterEl.width,waterEl.height);
        wctx.globalAlpha=1-u;
        wctx.drawImage(oldEdge,0,0);
        wctx.globalCompositeOperation='lighter';
        wctx.globalAlpha=u;
        wctx.drawImage(edgeEl,0,0);
        wctx.restore();
      } else {
        oldEdge=null;
      }
      if (s.ended) {
        fctx.shadowColor='#ffad39';
        fctx.shadowBlur=(3+14*s.pulse)*dpr;
        fctx.globalAlpha*=1-.38*s.pulse;
      }
      fctx.drawImage(oldEdge ? waterEl : edgeEl,0,0);
      fctx.restore();
      fctx.setTransform(dpr,0,0,dpr,0,0);
      sand.dust(fctx,s,geo,maskEl,dpr);
      sand.hourglass(fctx,s,outlineCss);
      // 换分扫沙和归零光晕临时使用完整动效空间。
      return s.ended || (!s.first && s.t < 1) || (s.minutes > 1 && s.seconds < 0.72)
        ? null : geo.bounds;
    }

    // 每个动效只负责画内容，共用时间进度、字形蒙版和外轮廓。
    const painters = { water: drawWater, confetti: drawConfetti };
    function draw(now, seconds = now.getSeconds() + now.getMilliseconds() / 1000) {
      resize();
      const text = pad(now.getHours()) + ':' + pad(now.getMinutes());
      if (appearance.secondsEffect === 'confetti' && pileCtx.isContextLost?.()) return;
      if (!ensureLayers(text)) return;
      wctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      wctx.clearRect(0, 0, cssW, cssH);
      wctx.save();
      airborne.length = 0;
      painters[appearance.secondsEffect](seconds / 60, now.getTime());
      wctx.restore();
      const breaking = appearance.secondsEffect === 'water' && seconds >= 56 && seconds < 60;
      if (breaking && !appearance.waterOverflow) drawBreakers(wctx,seconds,waveEnergy(),sprayColor());
      maskContent();

      // 允许溢出时让浪唇和水花绕过字形蒙版，描边始终压在水面上方。
      fctx.setTransform(1, 0, 0, 1, 0, 0);
      fctx.globalCompositeOperation = 'source-over';
      fctx.clearRect(0, 0, faceEl.width, faceEl.height);
      // 在亚像素水位收尾时淡出抗锯齿边缘，换字前后都保留完整描边。
      if (appearance.secondsEffect === 'water') {
        fctx.globalAlpha = ease(seconds/0.28)*ease((60-seconds)/0.22);
      }
      fctx.drawImage(waterEl, 0, 0);
      fctx.globalAlpha = 1;
      if (breaking && appearance.waterOverflow) drawBreakers(fctx,seconds,waveEnergy(),sprayColor());
      fctx.drawImage(edgeEl, 0, 0);
      if (airborne.length) {
        fctx.save();
        for (const p of airborne) {
          fctx.globalAlpha = p.alpha;
          paper(fctx,p.c,p.x,p.y,p.angle,p.flip,p.color);
        }
        fctx.restore();
      }
      return airborne.length || (breaking && appearance.waterOverflow) ? null : geo.bounds;
    }

    function maskContent() {
      wctx.setTransform(1, 0, 0, 1, 0, 0);
      wctx.globalCompositeOperation = 'destination-in';
      wctx.drawImage(maskEl, 0, 0);
      wctx.globalCompositeOperation = 'source-over';
    }

    return { draw, drawCountdown, applyAppearance };
  }

  return { create, effects, normalizeAppearance, defaults: DEFAULT_APPEARANCE, outlines: OUTLINE_COLORS };
})();
