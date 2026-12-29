// The house: a pre-rendered floor/wall layer plus y-sorted prop sprites.
// Geometry comes from the server (world.py); this file is only the art.

import { OUT, shade, drawBust } from './avatar.js?v=editions-12';

const TAU = Math.PI * 2;
const GOLD = '#f5c542';
const RIM = '#3a2a5c';
const SIGN = 'Bangers, Impact, "Arial Black", sans-serif';
const BODY = '"Baloo 2", system-ui, sans-serif';

function rng(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function box(c, x, y, w, h, r, fill, lw = 2.5, stroke = OUT) {
  c.beginPath(); c.roundRect(x, y, w, h, r);
  if (fill) { c.fillStyle = fill; c.fill(); }
  if (lw) { c.strokeStyle = stroke; c.lineWidth = lw; c.stroke(); }
}
function ell(c, x, y, rx, ry, fill, lw = 2.5, rot = 0, stroke = OUT) {
  c.beginPath(); c.ellipse(x, y, rx, ry, rot, 0, TAU);
  if (fill) { c.fillStyle = fill; c.fill(); }
  if (lw) { c.strokeStyle = stroke; c.lineWidth = lw; c.stroke(); }
}
function poly(c, pts, fill, lw = 2.5, stroke = OUT) {
  c.beginPath(); c.moveTo(pts[0], pts[1]);
  for (let i = 2; i < pts.length; i += 2) c.lineTo(pts[i], pts[i + 1]);
  c.closePath();
  if (fill) { c.fillStyle = fill; c.fill(); }
  if (lw) { c.strokeStyle = stroke; c.lineWidth = lw; c.lineJoin = 'round'; c.stroke(); }
}
function line(c, pts, col, lw = 2.5) {
  c.beginPath(); c.moveTo(pts[0], pts[1]);
  for (let i = 2; i < pts.length; i += 2) c.lineTo(pts[i], pts[i + 1]);
  c.strokeStyle = col; c.lineWidth = lw; c.lineCap = 'round'; c.lineJoin = 'round'; c.stroke();
}
function limb(c, x1, y1, x2, y2, w, col) { line(c, [x1, y1, x2, y2], OUT, w + 5); line(c, [x1, y1, x2, y2], col, w); }
function txt(c, s, x, y, size, fill, o = {}) {
  c.font = `${o.weight || 400} ${size}px ${o.font || SIGN}`;
  c.textAlign = o.align || 'center'; c.textBaseline = o.base || 'middle';
  if (o.stroke) { c.lineJoin = 'round'; c.lineWidth = o.sw || 5; c.strokeStyle = o.stroke; c.strokeText(s, x, y); }
  c.fillStyle = fill; c.fillText(s, x, y);
}

// The all-seeing eye. Our own design: a kaleidoscope iris around a gold core.
export function drawEye(c, x, y, r, lx = 0, ly = 0, lid = 1) {
  c.save(); c.translate(x, y);
  const almond = () => {
    c.beginPath(); c.moveTo(-r * 1.75, 0);
    c.quadraticCurveTo(0, -r * 1.35 * lid, r * 1.75, 0);
    c.quadraticCurveTo(0, r * 1.35 * lid, -r * 1.75, 0); c.closePath();
  };
  almond(); c.fillStyle = '#fff8ea'; c.fill();
  c.save(); c.clip();
  const ix = lx * r * 0.5, iy = ly * r * 0.28, ir = r * 0.84;
  const cols = ['#8a4fd0', '#2f7de1', '#e3173e', '#ff8a1f', '#16a6a0', '#b23fd6', '#2fb7e1', '#ff5a3c'];
  for (let i = 0; i < 16; i++) {
    c.beginPath(); c.moveTo(ix, iy); c.arc(ix, iy, ir, (i * TAU) / 16, ((i + 1) * TAU) / 16 + 0.03); c.closePath();
    c.fillStyle = shade(cols[i % 8], i % 2 ? 0.14 : -0.06); c.fill();
  }
  c.beginPath(); c.arc(ix, iy, ir, 0, TAU); c.strokeStyle = OUT; c.lineWidth = Math.max(1.4, r * 0.07); c.stroke();
  c.beginPath(); c.arc(ix, iy, r * 0.36, 0, TAU); c.fillStyle = GOLD; c.fill();
  c.beginPath(); c.arc(ix, iy, r * 0.2, 0, TAU); c.fillStyle = '#150c22'; c.fill();
  c.beginPath(); c.arc(ix - r * 0.24, iy - r * 0.3, r * 0.12, 0, TAU); c.fillStyle = 'rgba(255,255,255,.9)'; c.fill();
  c.restore();
  almond(); c.strokeStyle = GOLD; c.lineWidth = Math.max(2, r * 0.16); c.stroke();
  almond(); c.strokeStyle = OUT; c.lineWidth = Math.max(1, r * 0.04); c.stroke();
  c.restore();
}

function flower(c, x, y, r, col) {
  c.fillStyle = col;
  for (let i = 0; i < 5; i++) { const a = (i * TAU) / 5; c.beginPath(); c.arc(x + Math.cos(a) * r * 0.62, y + Math.sin(a) * r * 0.62, r * 0.52, 0, TAU); c.fill(); }
  c.fillStyle = '#ffe14a'; c.beginPath(); c.arc(x, y, r * 0.36, 0, TAU); c.fill();
}

function mushroom(c, x, y, s, col) {
  box(c, x - s * 0.22, y - s * 0.1, s * 0.44, s * 0.95, s * 0.2, '#fff3dc', 2);
  c.beginPath(); c.ellipse(x, y, s, s * 0.7, 0, Math.PI, TAU); c.closePath();
  c.fillStyle = col; c.fill(); c.strokeStyle = OUT; c.lineWidth = 2; c.stroke();
  c.fillStyle = '#fff';
  for (const [dx, dy, r] of [[-0.5, -0.3, 0.16], [0.1, -0.45, 0.2], [0.55, -0.22, 0.13], [-0.15, -0.14, 0.1]]) { c.beginPath(); c.arc(x + dx * s, y + dy * s, r * s, 0, TAU); c.fill(); }
}

function camera(c, x, y, dir) {
  line(c, [x, y - 10, x, y], '#1a1029', 3);
  box(c, x - 10, y - 6, 20, 13, 3, '#2b2140', 2);
  ell(c, x + dir * 8, y + 0.5, 4.2, 4.2, '#39c6e8', 1.6);
}

const STYLE = {
  bath: { wall: '#ff8fc0' }, bed: { wall: '#6a45b8' }, living: { wall: '#17908f' }, kitchen: { wall: '#ef5f3e' },
  conf: { wall: '#3a1560' }, r20: { wall: '#3d2c14' }, r2x: { wall: '#27415f' },
};
const STYLE_MARATHI = {
  bath: { wall: '#d4738b' }, bed: { wall: '#6d2240' }, living: { wall: '#d45b1a' }, kitchen: { wall: '#b8292f' },
  conf: { wall: '#5c122d' }, r20: { wall: '#3d2412' }, r2x: { wall: '#173a5e' },
};
const STYLE_KANNADA = {
  bath: { wall: '#3fb3c9' }, bed: { wall: '#2b3e70' }, living: { wall: '#0f7f8a' }, kitchen: { wall: '#c93b2b' },
  conf: { wall: '#4d1f66' }, r20: { wall: '#4a3318' }, r2x: { wall: '#1d3c5e' },
};
const STYLE_TELUGU = {
  bath: { wall: '#e072a4' }, bed: { wall: '#7b287d' }, living: { wall: '#b82d6f' }, kitchen: { wall: '#d95338' },
  conf: { wall: '#52154e' }, r20: { wall: '#4f3116' }, r2x: { wall: '#28386b' },
};
const PALETTES = { hindi: STYLE, marathi: STYLE_MARATHI, kannada: STYLE_KANNADA, telugu: STYLE_TELUGU };
const THEME_META = {
  hindi: { bg: '#150c22', rim: RIM, p20: '20', bag: 'MK', bagCol: '#e3173e', tv: 'TRP RATINGS · LIVE', tvA: '#3a1560', tvB: '#b3123f', seed: 11 },
  marathi: { bg: '#1a0a16', rim: '#4a1b33', p20: 'S6', bag: 'BHAU', bagCol: '#ff7a1a', tv: 'BBM6 TRP · LIVE', tvA: '#5c1430', tvB: '#d96b1f', seed: 66 },
  kannada: { bg: '#0c1824', rim: '#1d3b54', p20: 'S13', bag: 'BBK', bagCol: '#c9243f', tv: 'BBK13 TRP · LIVE', tvA: '#133a5c', tvB: '#c9243f', seed: 13 },
  telugu: { bg: '#1c0b21', rim: '#4f1b4d', p20: 'S10', bag: 'BBT', bagCol: '#b82d6f', tv: 'BBT10 TRP · LIVE', tvA: '#4f154a', tvB: '#d97a1f', seed: 10 },
};
const BEDS = ['#ff6fae', '#ffc928', '#39c6e8', '#8a4fd0', '#2fae5f', '#ff7a1a'];

function drawKeyhole(c, x, y, r, fill = '#1a1029') {
  c.fillStyle = fill;
  c.beginPath(); c.arc(x, y - r * 0.25, r * 0.45, 0, TAU); c.fill();
  c.beginPath(); c.moveTo(x - r * 0.26, y - r * 0.05); c.lineTo(x + r * 0.26, y - r * 0.05);
  c.lineTo(x + r * 0.44, y + r * 0.85); c.lineTo(x - r * 0.44, y + r * 0.85); c.closePath(); c.fill();
}

function drawPowerKey(c, x, y, s = 1, rot = 0) {
  c.save(); c.translate(x, y); c.rotate(rot); c.scale(s, s);
  ell(c, -22, 0, 14, 14, GOLD, 2.5);
  ell(c, -22, 0, 5.5, 5.5, '#1a1029', 1.8);
  box(c, -9, -4.5, 38, 9, 4, GOLD, 2.2);
  box(c, 13, 4.5, 7, 10, 2, GOLD, 2);
  box(c, 22, 4.5, 7, 7, 2, GOLD, 2);
  c.restore();
}

function drawArchDoor(c, x, y, w, h, fill, frame = GOLD, key = true) {
  box(c, x, y, w, h, [w * 0.48, w * 0.48, 2, 2], fill, 2, frame);
  box(c, x + 4, y + 5, w - 8, h - 9, [w * 0.35, w * 0.35, 1, 1], shade(fill, -0.15), 1.2, frame);
  if (key) ell(c, x + w - 7, y + h * 0.56, 2, 2, frame, 0);
}

// ------------------------------------------------------------ static layer
function floorPattern(c, id, x, y, w, h, theme = 'hindi', world = null) {
  c.save(); c.beginPath(); c.rect(x, y, w, h); c.clip();
  const rnd = rng(id.length * 97 + x);
  const mar = theme === 'marathi';
  const prop = (k, pred) => world && world.props.find((p) => p.k === k && (!pred || pred(p)));
  switch (id) {
    case 'living': {
      if (theme === 'kannada') {
        // Aviation slate & parchment world-map grid floor + Compass Rose rug
        c.fillStyle = '#edf3f8'; c.fillRect(x, y, w, h);
        c.strokeStyle = 'rgba(19,58,92,.14)'; c.lineWidth = 2;
        for (let i = 0; i <= w; i += 48) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
        for (let j = 0; j <= h; j += 48) { c.beginPath(); c.moveTo(x, y + j); c.lineTo(x + w, y + j); c.stroke(); }
        const ct = prop('ctable');
        const rx = ct ? ct.r[0] + ct.r[2] / 2 : x + w * 0.5;
        const ry = ct ? ct.r[1] + ct.r[3] / 2 + 8 : y + 228;
        ell(c, rx, ry, 215, 128, '#133a5c', 3, 0, GOLD);
        ell(c, rx, ry, 188, 108, '#1d5685', 0);
        ell(c, rx, ry, 140, 78, '#0c2740', 0);
        for (const [dx, dy] of [[0, -68], [0, 68], [-115, 0], [115, 0]]) line(c, [rx, ry, rx + dx, ry + dy], GOLD, 3);
        c.strokeStyle = '#39c6e8'; c.lineWidth = 2.5; c.setLineDash([8, 8]);
        c.beginPath(); c.ellipse(rx, ry, 200, 116, 0, 0, TAU); c.stroke(); c.setLineDash([]);
        const th = prop('choc');
        const tx = th ? th.r[0] + th.r[2] / 2 : x + w - 124;
        const ty = th ? th.r[1] + th.r[3] + 18 : y + 284;
        ell(c, tx, ty, 78, 28, '#7a1020', 2.5, 0, GOLD);
        ell(c, tx, ty, 56, 18, '#c9243f', 0);
      } else if (theme === 'telugu') {
        // Dasavatharam Palace ivory-gold marble floor + pink/purple/gold floral mandala rug
        c.fillStyle = '#fdf2f8'; c.fillRect(x, y, w, h);
        c.fillStyle = '#f5d0e6';
        for (let j = 0; j * 24 <= h + 24; j += 2) for (let i = 0; i * 48 <= w + 48; i++) {
          const cx = x + i * 48, cy = y + j * 24;
          c.beginPath(); c.moveTo(cx, cy - 24); c.lineTo(cx + 24, cy); c.lineTo(cx, cy + 24); c.lineTo(cx - 24, cy); c.closePath(); c.fill();
        }
        const ct = prop('ctable');
        const rx = ct ? ct.r[0] + ct.r[2] / 2 : x + w * 0.5;
        const ry = ct ? ct.r[1] + ct.r[3] / 2 + 8 : y + 228;
        ell(c, rx, ry, 220, 132, '#6e1b63', 3, 0, GOLD);
        ell(c, rx, ry, 194, 112, '#b82d6f', 0);
        ell(c, rx, ry, 152, 84, '#e05297', 0);
        for (let i = 0; i < 12; i++) {
          const a = (i / 12) * TAU;
          ell(c, rx + Math.cos(a) * 168, ry + Math.sin(a) * 94, 10, 6, '#ffe14a', 1.2, a);
        }
        c.strokeStyle = GOLD; c.lineWidth = 3; c.setLineDash([10, 9]);
        c.beginPath(); c.ellipse(rx, ry, 206, 120, 0, 0, TAU); c.stroke(); c.setLineDash([]);
        const th = prop('choc');
        const tx = th ? th.r[0] + th.r[2] / 2 : x + w - 124;
        const ty = th ? th.r[1] + th.r[3] + 18 : y + 284;
        ell(c, tx, ty, 78, 28, '#6e1b63', 2.5, 0, GOLD);
        ell(c, tx, ty, 54, 17, '#ffe14a', 0);
        ell(c, tx, ty, 32, 10, '#b82d6f', 0);
      } else {
        c.fillStyle = mar ? '#fff4de' : '#fff1d6'; c.fillRect(x, y, w, h);
        c.fillStyle = mar ? '#ffd084' : '#ffd595';
        for (let j = 0; j * 20 <= h + 20; j += 2) for (let i = 0; i * 40 <= w + 40; i++) {
          const cx = x + i * 40, cy = y + j * 20;
          c.beginPath(); c.moveTo(cx, cy - 20); c.lineTo(cx + 20, cy); c.lineTo(cx, cy + 20); c.lineTo(cx - 20, cy); c.closePath(); c.fill();
        }
        if (mar) {
          const ct = prop('ctable');
          const rx = ct ? ct.r[0] + ct.r[2] / 2 : x + w * 0.5;
          const ry = ct ? ct.r[1] + ct.r[3] / 2 + 8 : y + 228;
          ell(c, rx, ry, 215, 128, '#8f133b', 3);
          ell(c, rx, ry, 190, 108, '#c42754', 0);
          ell(c, rx, ry, 148, 80, '#8f133b', 0);
          c.strokeStyle = GOLD; c.lineWidth = 3; c.setLineDash([10, 9]);
          c.beginPath(); c.ellipse(rx, ry, 202, 118, 0, 0, TAU); c.stroke(); c.setLineDash([]);
          const th = prop('choc');
          const tx = th ? th.r[0] + th.r[2] / 2 : x + w - 124;
          const ty = th ? th.r[1] + th.r[3] + 18 : y + 284;
          ell(c, tx, ty, 76, 26, '#f5c542', 2.5);
          ell(c, tx, ty, 54, 17, '#ff7a1a', 0);
          ell(c, tx, ty, 30, 9, '#b3123f', 0);
        } else {
          // rug under the sofa set
          ell(c, 1570, 668, 215, 128, '#8a4fd0', 3);
          ell(c, 1570, 668, 190, 108, '#a56ee6', 0);
          ell(c, 1570, 668, 150, 80, '#8a4fd0', 0);
          c.strokeStyle = GOLD; c.lineWidth = 3; c.setLineDash([10, 9]); c.beginPath(); c.ellipse(1570, 668, 202, 118, 0, 0, TAU); c.stroke(); c.setLineDash([]);
          // spilt hot chocolate around the teapot throne
          ell(c, 1320, 772, 86, 22, '#7a4424', 0); ell(c, 1250, 768, 40, 12, '#7a4424', 0);
        }
      }
      break;
    }
    case 'bed': {
      if (theme === 'kannada') {
        // Emperor & Global Bedroom: deep navy-blue & gold parquet with compass medallion
        c.fillStyle = '#1b2b4a'; c.fillRect(x, y, w, h);
        c.strokeStyle = 'rgba(245,197,66,.22)'; c.lineWidth = 2;
        for (let j = 0; j * 30 < h; j++) {
          c.beginPath(); c.moveTo(x, y + j * 30); c.lineTo(x + w, y + j * 30); c.stroke();
          for (let i = (j % 2) * 60; i < w; i += 120) { c.beginPath(); c.moveTo(x + i, y + j * 30); c.lineTo(x + i, y + j * 30 + 30); c.stroke(); }
        }
        ell(c, x + w / 2, y + 300, 148, 70, '#133a5c', 3, 0, GOLD);
        ell(c, x + w / 2, y + 300, 116, 52, '#2f7de1', 0);
        txt(c, 'EMPEROR', x + w / 2, y + 292, 18, GOLD);
      } else if (theme === 'telugu') {
        // Floral Palace Bedroom: rich plum-blush carpet with gold floral runner
        c.fillStyle = '#f9e0ee'; c.fillRect(x, y, w, h);
        c.strokeStyle = 'rgba(184,45,111,.18)'; c.lineWidth = 2;
        for (let j = 0; j * 28 < h; j++) { c.beginPath(); c.moveTo(x, y + j * 28); c.lineTo(x + w, y + j * 28); c.stroke(); }
        ell(c, x + w / 2, y + 300, 152, 72, '#8a2c8a', 3, 0, GOLD);
        ell(c, x + w / 2, y + 300, 124, 54, '#e05297', 0);
        for (let i = 0; i < 8; i++) flower(c, x + 70 + i * 68, y + h / 2, 6, '#ffe14a');
      } else if (mar) {
        // Swarg (Heaven, left) vs Narak (Hell, right) split bedroom floor
        const mid = x + w / 2;
        c.fillStyle = '#fff5d6'; c.fillRect(x, y, w / 2, h);
        c.fillStyle = '#31121f'; c.fillRect(mid, y, w / 2, h);
        c.strokeStyle = 'rgba(245,197,66,.26)'; c.lineWidth = 2;
        for (let j = 0; j * 28 < h; j++) { c.beginPath(); c.moveTo(x, y + j * 28); c.lineTo(mid, y + j * 28); c.stroke(); }
        c.strokeStyle = 'rgba(255,80,40,.18)';
        for (let j = 0; j * 28 < h; j++) { c.beginPath(); c.moveTo(mid, y + j * 28); c.lineTo(x + w, y + j * 28); c.stroke(); }
        c.fillStyle = '#b3123f'; c.fillRect(mid - 5, y, 10, h);
        c.fillStyle = GOLD; c.fillRect(mid - 2, y, 4, h);
        txt(c, 'SWARG', x + w * 0.25, y + h / 2 - 48, 23, 'rgba(217,107,31,.45)');
        txt(c, 'NARAK', x + w * 0.75, y + h / 2 - 48, 23, 'rgba(255,61,110,.55)');
        const rx = mid, ry = y + 300;
        ell(c, rx, ry, 148, 68, '#ffe9a8', 3);
        c.save(); c.beginPath(); c.ellipse(rx, ry, 148, 68, 0, 0, TAU); c.clip();
        c.fillStyle = '#6d1b38'; c.fillRect(mid, ry - 70, 155, 140);
        c.fillStyle = '#ff9d3c'; c.beginPath(); c.ellipse(rx, ry, 114, 48, 0, Math.PI * 0.5, Math.PI * 1.5); c.fill();
        c.fillStyle = '#b3123f'; c.beginPath(); c.ellipse(rx, ry, 114, 48, 0, -Math.PI * 0.5, Math.PI * 0.5); c.fill();
        c.restore();
        ell(c, rx, ry, 148, 68, null, 3);
      } else {
        c.fillStyle = '#d9c8f7'; c.fillRect(x, y, w, h); c.strokeStyle = '#c3acec'; c.lineWidth = 2;
        for (let j = 0; j * 26 < h; j++) {
          c.beginPath(); c.moveTo(x, y + j * 26); c.lineTo(x + w, y + j * 26); c.stroke();
          for (let i = (j % 2) * 55; i < w; i += 110) { c.beginPath(); c.moveTo(x + i, y + j * 26); c.lineTo(x + i, y + j * 26 + 26); c.stroke(); }
        }
        ell(c, 810, 730, 150, 70, '#ffe9a8', 3); ell(c, 810, 730, 122, 52, '#ffd76a', 0);
      }
      break;
    }
    case 'kitchen': {
      for (let j = 0; j * 40 < h; j++) for (let i = 0; i * 40 < w; i++) {
        if (theme === 'kannada') c.fillStyle = (i + j) % 2 ? '#591622' : '#3d0e17';
        else if (theme === 'telugu') c.fillStyle = (i + j) % 2 ? '#f3d1ec' : '#fff5fa';
        else c.fillStyle = mar ? ((i + j) % 2 ? '#f6cc8e' : '#fff4de') : ((i + j) % 2 ? '#ffe7a0' : '#fff8e2');
        c.fillRect(x + i * 40, y + j * 40, 40, 40);
        if (mar && (i + j) % 2 === 0) {
          c.fillStyle = 'rgba(184,41,47,.16)';
          c.beginPath(); c.moveTo(x + i * 40 + 20, y + j * 40 + 12); c.lineTo(x + i * 40 + 28, y + j * 40 + 20);
          c.lineTo(x + i * 40 + 20, y + j * 40 + 28); c.lineTo(x + i * 40 + 12, y + j * 40 + 20); c.closePath(); c.fill();
        }
      }
      if (theme === 'kannada') txt(c, 'STAGE KITCHEN', x + w / 2, y + 60, 16, 'rgba(245,197,66,.55)');
      else if (theme === 'telugu') txt(c, 'PALACE RASOI', x + w / 2, y + 60, 16, 'rgba(110,27,99,.45)');
      break;
    }
    case 'bath': {
      if (theme === 'kannada') {
        c.fillStyle = '#e8f5fa'; c.fillRect(x, y, w, h);
        c.strokeStyle = '#b9dce8'; c.lineWidth = 2;
        for (let i = 0; i <= w; i += 36) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
        for (let j = 0; j <= h; j += 36) { c.beginPath(); c.moveTo(x, y + j); c.lineTo(x + w, y + j); c.stroke(); }
        const bs = prop('sofafront', (p) => p.v === 'bath');
        const bx = bs ? bs.r[0] - 30 : x + 90, by = bs ? bs.r[1] - 13 : y + 192;
        box(c, bx, by, 180, 76, 14, '#133a5c', 3, GOLD);
        box(c, bx + 10, by + 10, 160, 56, 10, '#39c6e8', 0);
      } else if (theme === 'telugu') {
        c.fillStyle = '#fcebf4'; c.fillRect(x, y, w, h);
        c.strokeStyle = '#e6b8d2'; c.lineWidth = 2;
        for (let i = 0; i <= w; i += 36) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
        for (let j = 0; j <= h; j += 36) { c.beginPath(); c.moveTo(x, y + j); c.lineTo(x + w, y + j); c.stroke(); }
        const bs = prop('sofafront', (p) => p.v === 'bath');
        const bx = bs ? bs.r[0] - 30 : x + 90, by = bs ? bs.r[1] - 13 : y + 192;
        box(c, bx, by, 180, 76, 14, '#b82d6f', 3, GOLD);
        box(c, bx + 10, by + 10, 160, 56, 10, '#ff8fc0', 0);
      } else if (mar) {
        c.fillStyle = '#f6efe6'; c.fillRect(x, y, w, h);
        c.strokeStyle = '#e3cbb6'; c.lineWidth = 2;
        for (let i = 0; i <= w; i += 40) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
        for (let j = 0; j <= h; j += 40) { c.beginPath(); c.moveTo(x, y + j); c.lineTo(x + w, y + j); c.stroke(); }
        // luxury shower glass floor tray in top-left corner
        box(c, x + 16, y + 14, 130, 88, 12, '#e6f2f5', 2.5, GOLD);
        ell(c, x + 81, y + 58, 7, 7, '#c7a454', 1.5);
        // plush 5-star bath rug under the vanity sofa
        const bs = prop('sofafront', (p) => p.v === 'bath');
        const bx = bs ? bs.r[0] - 30 : x + 90, by = bs ? bs.r[1] - 13 : y + 192;
        box(c, bx, by, 180, 76, 14, '#c42754', 3, GOLD);
        box(c, bx + 10, by + 10, 160, 56, 10, '#e38ca6', 0);
      } else {
        c.fillStyle = '#cdf4ec'; c.fillRect(x, y, w, h); c.strokeStyle = '#a9e3d7'; c.lineWidth = 2;
        for (let i = 0; i <= w; i += 32) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
        for (let j = 0; j <= h; j += 32) { c.beginPath(); c.moveTo(x, y + j); c.lineTo(x + w, y + j); c.stroke(); }
        box(c, 190, 746, 180, 76, 14, '#ff8fc0', 3); box(c, 200, 756, 160, 56, 10, '#ffb3d6', 0);
      }
      break;
    }
    case 'conf': {
      c.fillStyle = mar ? '#5c102b' : '#6b1235'; c.fillRect(x, y, w, h);
      c.strokeStyle = GOLD; c.lineWidth = 3; c.strokeRect(x + 12, y + 12, w - 24, h - 24);
      c.fillStyle = 'rgba(245,197,66,.16)';
      for (let j = 0; j < 5; j++) for (let i = 0; i < 7; i++) {
        const cx = x + 34 + i * 32 + (j % 2) * 16, cy = y + 34 + j * 34;
        if (mar) drawKeyhole(c, cx, cy, 8, 'rgba(245,197,66,.22)');
        else { c.beginPath(); c.moveTo(cx, cy - 8); c.lineTo(cx + 8, cy); c.lineTo(cx, cy + 8); c.lineTo(cx - 8, cy); c.fill(); }
      }
      break;
    }
    case 'r20': {
      c.fillStyle = mar ? '#17111e' : '#17131f'; c.fillRect(x, y, w, h);
      c.strokeStyle = 'rgba(245,197,66,.3)'; c.lineWidth = 2;
      for (let i = -h; i < w; i += 36) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i + h, y + h); c.stroke(); c.beginPath(); c.moveTo(x + i + h, y); c.lineTo(x + i, y + h); c.stroke(); }
      if (theme === 'kannada') {
        txt(c, 'ONE WORLD · BBK13', x + w / 2, y + h - 42, 18, 'rgba(57,198,232,.75)');
      } else if (theme === 'telugu') {
        txt(c, 'DASAVATHARAM · BBT10', x + w / 2, y + h - 42, 16, 'rgba(255,111,174,.75)');
      } else if (mar) {
        c.save(); c.translate(x + w / 2, y + h - 32); c.rotate(Math.PI);
        txt(c, 'ULTA-PULTA', 0, 0, 16, 'rgba(255,122,26,.45)');
        c.restore();
        txt(c, '900 DAARA · BBM6', x + w / 2, y + h - 70, 19, 'rgba(245,197,66,.65)');
      } else {
        txt(c, 'TATHAS-TWO', x + w / 2, y + h - 34, 30, 'rgba(245,197,66,.55)');
      }
      break;
    }
    case 'r2x': {
      c.fillStyle = mar ? '#162c46' : '#2f5a66'; c.fillRect(x, y, w, h);
      c.strokeStyle = mar ? '#1f4168' : '#25474f'; c.lineWidth = 3;
      for (let i = 0; i <= w; i += 92) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
      c.beginPath(); c.moveTo(x, y + h / 2); c.lineTo(x + w, y + h / 2); c.stroke();
      c.fillStyle = mar ? '#f5c542' : '#25474f';
      for (let i = 8; i < w; i += 92) for (const yy of [8, h / 2 + 8]) { c.beginPath(); c.arc(x + i, y + yy, 3, 0, TAU); c.fill(); }
      if (mar) {
        // glowing power conduits from Mehnat/Shortcut buzzers to the Power Key pods
        c.strokeStyle = 'rgba(245,197,66,.35)'; c.lineWidth = 4;
        c.beginPath(); c.moveTo(x + 56, y + 74); c.lineTo(x + 310, y + 74); c.stroke();
        c.strokeStyle = 'rgba(57,230,255,.35)';
        c.beginPath(); c.moveTo(x + 116, y + 92); c.lineTo(x + 310, y + 92); c.stroke();
      }
      // hazard apron around the pods
      const pods = world ? world.props.filter((p) => p.k === 'pod') : [];
      const ax = pods.length ? Math.min(...pods.map((p) => p.r[0])) - 14 : 2356;
      const aw = pods.length ? Math.max(...pods.map((p) => p.r[0] + p.r[2])) - ax + 14 : 164;
      const ay = pods.length ? pods[0].r[1] + 36 : 216;
      c.save(); c.beginPath(); c.roundRect(ax, ay, aw, 54, 8); c.clip();
      for (let i = -60; i < aw + 80; i += 24) {
        c.fillStyle = (i / 24) % 2 ? '#1a1029' : '#ffd23f';
        c.beginPath(); c.moveTo(ax + i, ay); c.lineTo(ax + i + 12, ay); c.lineTo(ax + i - 42, ay + 54); c.lineTo(ax + i - 54, ay + 54); c.fill();
      }
      c.restore();
      break;
    }
    case 'garden': {
      for (let i = 0; i * 96 < w; i++) {
        c.fillStyle = mar ? (i % 2 ? '#66b847' : '#5dae3f') : (i % 2 ? '#74c94f' : '#69bd46');
        c.fillRect(x + i * 96, y, 96, h);
      }
      c.strokeStyle = '#4f9e33'; c.lineWidth = 2; c.lineCap = 'round';
      for (let i = 0; i < 520; i++) { const tx = x + rnd() * w, ty = y + 10 + rnd() * (h - 16); c.beginPath(); c.moveTo(tx - 4, ty - 6); c.lineTo(tx, ty); c.lineTo(tx + 4, ty - 6); c.stroke(); }
      const fc = mar ? ['#ff7a1a', '#ffe14a', '#fff', '#ff6fae'] : ['#ff6fae', '#fff', '#ffe14a', '#b78cf5'];
      for (let i = 0; i < 90; i++) flower(c, x + rnd() * w, y + 12 + rnd() * (h - 20), 4 + rnd() * 2.5, fc[i % 4]);
      break;
    }
  }
  c.restore();
}

function roofSign(c, theme = 'hindi') {
  if (theme === 'kannada' || theme === 'telugu') {
    const isKn = theme === 'kannada';
    const glow = isKn ? 'rgba(57,198,232,' : 'rgba(224,114,164,';
    for (let i = 0; i < 9; i++) {
      c.fillStyle = `${glow}${0.05 + i * 0.012})`;
      c.beginPath(); c.ellipse(2020, 200, 510 - i * 38, 185 - i * 14, 0, 0, TAU); c.fill();
    }
    drawEye(c, 1620, 202, 64, 0.25, 0.1);
    txt(c, 'BIGG TOSS', 1732, 106, 102, '#ffe14a', { align: 'left', stroke: OUT, sw: 14 });
    txt(c, isKn ? 'KANNADA' : 'TELUGU', 1756, 214, 102, isKn ? '#39c6e8' : '#ff6fae', { align: 'left', stroke: OUT, sw: 14 });
    txt(c, 'SEASON', 2365, 82, 74, '#fff', { stroke: OUT, sw: 11 });
    txt(c, isKn ? '13' : '10', 2365, 208, 162, '#ffe14a', { stroke: OUT, sw: 17 });
    txt(c, isKn ? 'IDHI JAGATTU ONDU · THE WHOLE WORLD IS ONE!' : 'DASAVATHARAM · ANNAPURNA ROYAL PALACE!', 2030, 302, 20, 'rgba(255,247,230,.85)');
    c.strokeStyle = 'rgba(255,255,255,.07)'; c.lineWidth = 6;
    c.beginPath(); c.moveTo(80, 40); c.lineTo(1440, 40); c.stroke();
    return;
  }
  const mar = theme === 'marathi';
  if (mar) {
    for (let i = 0; i < 9; i++) {
      c.fillStyle = `rgba(255,122,26,${0.05 + i * 0.012})`;
      c.beginPath(); c.ellipse(2020, 200, 510 - i * 38, 185 - i * 14, 0, 0, TAU); c.fill();
    }
    drawEye(c, 1620, 202, 64, 0.25, 0.1);
    txt(c, 'BIGG TOSS', 1732, 106, 102, '#ffe14a', { align: 'left', stroke: OUT, sw: 14 });
    txt(c, 'MARATHI', 1762, 214, 102, '#ff7a1a', { align: 'left', stroke: OUT, sw: 14 });
    txt(c, 'SEASON', 2365, 82, 74, '#fff', { stroke: OUT, sw: 11 });
    txt(c, '6', 2365, 208, 178, '#ffe14a', { stroke: OUT, sw: 17 });
    drawPowerKey(c, 2248, 72, 0.95, -0.2);
    txt(c, '800 KHIDKYA · 900 DAARA · LAI BHARI!', 2030, 302, 21, 'rgba(255,247,230,.85)');
    c.strokeStyle = 'rgba(255,255,255,.07)'; c.lineWidth = 6;
    c.beginPath(); c.moveTo(80, 40); c.lineTo(1440, 40); c.stroke();
    return;
  }
  // "roof" of the bathroom/bedroom wing doubles as the title card
  for (let i = 0; i < 9; i++) {
    c.fillStyle = `rgba(138,79,208,${0.05 + i * 0.012})`;
    c.beginPath(); c.ellipse(560, 210, 520 - i * 40, 190 - i * 14, 0, 0, TAU); c.fill();
  }
  drawEye(c, 250, 215, 70, 0.25, 0.1);
  txt(c, 'BIGG', 400, 118, 132, '#ffe14a', { align: 'left', stroke: OUT, sw: 15 });
  txt(c, 'TOSS', 452, 236, 132, '#ff3d6e', { align: 'left', stroke: OUT, sw: 15 });
  txt(c, 'SEASON', 930, 84, 84, '#fff', { stroke: OUT, sw: 12 });
  txt(c, '20', 930, 214, 190, '#ffe14a', { stroke: OUT, sw: 18 });
  txt(c, 'TATHAS-TWO · UNOFFICIAL PARODY', 290, 404, 21, 'rgba(255,255,255,.6)');
  // studio lighting rig over the rest of the roof
  c.strokeStyle = 'rgba(255,255,255,.07)'; c.lineWidth = 6;
  for (const y of [40, 250]) { c.beginPath(); c.moveTo(1120, y); c.lineTo(2600, y); c.stroke(); }
}

function getEyes(world, theme) {
  if (theme === 'hindi') return EYES;
  const R = Object.fromEntries(world.rooms.map((r) => [r.id, r.r]));
  const [lx, ly, lw] = R.living, [bx, by, bw] = R.bed, [cx, cy, cw] = R.conf;
  const F = world.face;
  return [
    { x: lx + 60, y: ly - F + 44, r: 13, frame: 1 },
    { x: lx + lw - 60, y: ly - F + 44, r: 13, frame: 1 },
    { x: bx + 140, y: by - F + 48, r: 12, frame: 1 },
    { x: bx + bw - 140, y: by - F + 48, r: 12, frame: 1 },
    { x: cx + cw / 2, y: cy - F + 44, r: 23 },
  ];
}

function drawStatic(c, world, cast, theme = 'hindi', eyes = EYES) {
  const mar = theme === 'marathi';
  const meta = THEME_META[theme] || THEME_META.hindi;
  const pal = PALETTES[theme] || STYLE;
  const F = world.face, R = Object.fromEntries(world.rooms.map((r) => [r.id, r.r]));
  const rnd = rng(meta.seed);
  c.fillStyle = meta.bg; c.fillRect(0, 0, world.w, world.h);
  c.fillStyle = 'rgba(255,255,255,.06)';
  for (let i = 0; i < 700; i++) c.fillRect(rnd() * world.w, rnd() * world.h, 2, 2);
  roofSign(c, theme);

  // wall tops (union outline: stroke everything, then refill)
  const inner = world.rooms.filter((r) => r.id !== 'garden');
  for (const pass of [1, 0]) for (const r of inner) { const [x, y, w, h] = r.r; box(c, x - 14, y - F - 14, w + 28, h + F + 28, 6, meta.rim, pass ? 6 : 0); }
  // garden hedge base
  const [gx, gy, gw, gh] = R.garden;
  box(c, gx - 22, gy - 74, gw + 44, gh + 96, 10, '#256b33', 4);

  // wall faces
  for (const r of inner) {
    const [x, y, w] = r.r, col = pal[r.id].wall;
    const g = c.createLinearGradient(0, y - F, 0, y); g.addColorStop(0, shade(col, -0.32)); g.addColorStop(1, col);
    c.fillStyle = g; c.fillRect(x, y - F, w, F);
    c.save(); c.beginPath(); c.rect(x, y - F, w, F); c.clip();
    if (r.id === 'living' || r.id === 'kitchen') { c.fillStyle = 'rgba(255,255,255,.07)'; for (let i = 0; i < w; i += 28) c.fillRect(x + i, y - F, 14, F); }
    if (mar && r.id === 'living') {
      // 800 Khidkya, 900 Daara miniature decorative doors & windows along Sabhamandap north wall
      const dcols = ['#ffe14a', '#39c6e8', '#b3123f', '#2fae5f', '#ff8fc0'];
      let idx = 0;
      for (const sx of [726, 856, 892, 1192, 1224, 1344, 1378]) {
        drawArchDoor(c, sx, y - F + 18, 24, 48, dcols[idx++ % dcols.length], GOLD, true);
      }
    }
    if (r.id === 'bath') {
      if (mar) {
        c.fillStyle = 'rgba(255,245,230,.14)'; for (let i = 0; i < w; i += 36) c.fillRect(x + i, y - F, 18, F);
        c.strokeStyle = 'rgba(245,197,66,.28)'; c.lineWidth = 1.5;
        for (let j = 22; j < F; j += 28) { c.beginPath(); c.moveTo(x, y - F + j); c.lineTo(x + w, y - F + j); c.stroke(); }
      } else {
        c.strokeStyle = 'rgba(255,255,255,.4)'; c.lineWidth = 1.5;
        for (let i = 0; i < w; i += 22) { c.beginPath(); c.moveTo(x + i, y - F); c.lineTo(x + i, y); c.stroke(); }
        for (let j = 0; j < F; j += 22) { c.beginPath(); c.moveTo(x, y - F + j); c.lineTo(x + w, y - F + j); c.stroke(); }
      }
    }
    if (r.id === 'conf') { c.strokeStyle = 'rgba(0,0,0,.28)'; c.lineWidth = 2; for (let i = -F; i < w + F; i += 26) { c.beginPath(); c.moveTo(x + i, y - F); c.lineTo(x + i + F, y); c.stroke(); c.beginPath(); c.moveTo(x + i + F, y - F); c.lineTo(x + i, y); c.stroke(); } }
    if (r.id === 'r2x') { c.strokeStyle = 'rgba(0,0,0,.3)'; c.lineWidth = 2; for (let i = 0; i < w; i += 58) { c.beginPath(); c.moveTo(x + i, y - F); c.lineTo(x + i, y); c.stroke(); } }
    if (r.id === 'bed') {
      if (mar) {
        const mid = x + w / 2;
        const sg = c.createLinearGradient(0, y - F, 0, y); sg.addColorStop(0, '#c28820'); sg.addColorStop(1, '#f5c542');
        c.fillStyle = sg; c.fillRect(x, y - F, w / 2, F);
        const ng = c.createLinearGradient(0, y - F, 0, y); ng.addColorStop(0, '#2e0b18'); ng.addColorStop(1, '#6b142c');
        c.fillStyle = ng; c.fillRect(mid, y - F, w / 2, F);
        c.fillStyle = 'rgba(255,255,255,.55)'; for (let i = 0; i < 32; i++) c.fillRect(x + rnd() * (w / 2), y - F + rnd() * 64, 2.5, 2.5);
        c.fillStyle = 'rgba(255,95,40,.45)'; for (let i = 0; i < 24; i++) c.fillRect(mid + rnd() * (w / 2), y - F + rnd() * 64, 2.5, 2.5);
        c.fillStyle = GOLD; c.fillRect(mid - 3, y - F, 6, F);
      } else {
        c.fillStyle = 'rgba(255,255,255,.5)'; for (let i = 0; i < 60; i++) c.fillRect(x + rnd() * w, y - F + rnd() * 60, 2, 2);
      }
    }
    c.restore();
    c.fillStyle = shade(col, 0.3); c.fillRect(x, y - F, w, 6);
    c.fillStyle = shade(col, -0.45); c.fillRect(x, y - 9, w, 9);
    c.strokeStyle = OUT; c.lineWidth = 2.5; c.strokeRect(x, y - F, w, F);
  }

  // floors
  for (const r of world.rooms) {
    const [x, y, w, h] = r.r;
    floorPattern(c, r.id, x, y, w, h, theme, world);
    if (r.id !== 'garden') { const g = c.createLinearGradient(0, y, 0, y + 22); g.addColorStop(0, 'rgba(20,8,40,.28)'); g.addColorStop(1, 'rgba(20,8,40,0)'); c.fillStyle = g; c.fillRect(x, y, w, 22); }
    c.strokeStyle = OUT; c.lineWidth = 2.5; c.strokeRect(x, y, w, h);
  }

  // glass facade between the house and the garden
  const fy = 1014, fh = 76;
  const gg = c.createLinearGradient(0, fy, 0, fy + fh); gg.addColorStop(0, '#9be3f2'); gg.addColorStop(1, '#3f9fc4');
  c.fillStyle = gg; c.fillRect(gx - 14, fy, gw + 28, fh);
  c.save(); c.beginPath(); c.rect(gx - 14, fy, gw + 28, fh); c.clip();
  c.strokeStyle = 'rgba(255,255,255,.35)'; c.lineWidth = 9;
  for (let i = 0; i < gw + 80; i += 150) { c.beginPath(); c.moveTo(gx + i, fy + fh); c.lineTo(gx + i + 50, fy); c.stroke(); c.lineWidth = 3; c.beginPath(); c.moveTo(gx + i + 22, fy + fh); c.lineTo(gx + i + 72, fy); c.stroke(); c.lineWidth = 9; }
  c.fillStyle = mar ? '#4a1b33' : OUT; for (let i = 0; i <= gw + 28; i += 92) c.fillRect(gx - 14 + i - 2, fy, 4, fh);
  if (mar) {
    c.strokeStyle = GOLD; c.lineWidth = 2;
    for (let i = 0; i < gw + 28; i += 92) { c.beginPath(); c.arc(gx - 14 + i + 46, fy + 26, 26, Math.PI, TAU); c.stroke(); }
  }
  c.restore();
  c.fillStyle = GOLD; c.fillRect(gx - 14, fy, gw + 28, 8); c.fillStyle = '#2b1b3d'; c.fillRect(gx - 14, fy + fh - 6, gw + 28, 6);
  c.strokeStyle = OUT; c.lineWidth = 2.5; c.strokeRect(gx - 14, fy, gw + 28, fh);

  // garden details
  const mainDoor = world.doors.find((d) => d.id === 'main');
  const mainX = mainDoor ? mainDoor.r[0] + mainDoor.r[2] / 2 : 1700;
  if (theme === 'kannada') {
    // Airport Runway Walkway from entrance to GATE 13 EXIT
    box(c, mainX - 54, 1110, 108, 630, 0, '#2a3342', 3, '#fff');
    c.strokeStyle = '#fff'; c.lineWidth = 5; c.setLineDash([22, 18]);
    c.beginPath(); c.moveTo(mainX, 1130); c.lineTo(mainX, 1715); c.stroke(); c.setLineDash([]);
    txt(c, 'GATE 13', mainX, 1170, 16, '#ffe14a');
    const bagProp = world.props.find((p) => p.k === 'bag');
    const bx = bagProp ? bagProp.r[0] + 32 : 592, by = bagProp ? bagProp.r[1] + 16 : 1296;
    ell(c, bx, by, 70, 30, '#133a5c', 3, 0, GOLD); ell(c, bx, by, 52, 20, '#c9243f', 0);
  } else if (theme === 'telugu') {
    // Royal Pink & Gold Palace Carpet Walkway
    box(c, mainX - 52, 1115, 104, 625, 0, '#6e1b63', 2.5, GOLD);
    box(c, mainX - 38, 1115, 76, 625, 0, '#e05297', 0);
    for (let j = 0; j < 16; j++) flower(c, mainX, 1140 + j * 36, 7, '#ffe14a');
    const bagProp = world.props.find((p) => p.k === 'bag');
    const bx = bagProp ? bagProp.r[0] + 32 : 1912, by = bagProp ? bagProp.r[1] + 16 : 1306;
    ell(c, bx, by, 70, 30, '#6e1b63', 3, 0, GOLD); ell(c, bx, by, 52, 20, '#ff6fae', 0);
  } else if (mar) {
    // Royal crimson & gold sandstone walkway from main 900 Daara entrance to gate
    box(c, mainX - 50, 1115, 100, 625, 0, '#7a1230', 2.5);
    box(c, mainX - 38, 1115, 76, 625, 0, '#c42754', 0);
    c.fillStyle = GOLD;
    for (let j = 0; j < 18; j++) {
      const cy = 1138 + j * 34;
      c.beginPath(); c.moveTo(mainX, cy - 9); c.lineTo(mainX + 12, cy); c.lineTo(mainX, cy + 9); c.lineTo(mainX - 12, cy); c.closePath(); c.fill();
    }
    // Chaupar / Royal Chess Lawn under chess props
    const cprops = world.props.filter((p) => p.k === 'chess');
    const clx = cprops.length ? Math.min(...cprops.map((p) => p.r[0])) - 30 : 1660;
    const cly = cprops.length ? Math.min(...cprops.map((p) => p.r[1])) - 36 : 1520;
    for (let j = 0; j < 4; j++) for (let i = 0; i < 6; i++) {
      c.fillStyle = (i + j) % 2 ? 'rgba(122,18,48,.84)' : 'rgba(255,244,222,.9)';
      c.fillRect(clx + i * 42, cly + j * 42, 42, 42);
    }
    c.strokeStyle = GOLD; c.lineWidth = 3; c.strokeRect(clx, cly, 252, 168);
    // Bhau Cha Dhakka punching bag mat
    const bagProp = world.props.find((p) => p.k === 'bag');
    const bx = bagProp ? bagProp.r[0] + 32 : 1872, by = bagProp ? bagProp.r[1] + 16 : 1306;
    ell(c, bx, by, 70, 30, '#d96b1f', 3, 0, GOLD); ell(c, bx, by, 52, 20, '#ff9d3c', 0);
  } else {
    // chequered Wonderland path from the gate to the ringmaster
    for (let j = 0; j < 25; j++) for (let i = 0; i < 4; i++) { c.fillStyle = (i + j) % 2 ? '#2b1b3d' : '#fff7e6'; c.fillRect(1650 + i * 25, 1130 + j * 25 - 15, 25, 25); }
    c.strokeStyle = OUT; c.lineWidth = 2.5; c.strokeRect(1650, 1115, 100, 625);
    // chess lawn
    for (let j = 0; j < 4; j++) for (let i = 0; i < 6; i++) { c.fillStyle = (i + j) % 2 ? 'rgba(43,27,61,.75)' : 'rgba(255,247,230,.85)'; c.fillRect(980 + i * 42, 1500 + j * 42, 42, 42); }
    c.strokeRect(980, 1500, 252, 168);
    ell(c, 912, 1306, 70, 30, '#e8553a', 3); ell(c, 912, 1306, 52, 20, '#ff8a6a', 0);
  }
  // pool (shark pool for Hindi, Lotus Resort Pool for Marathi)
  const [wx, wy, ww, wh] = world.water;
  box(c, wx - 16, wy - 16, ww + 32, wh + 32, 74, mar ? '#f5dfbe' : '#f6ecd6', 3, mar ? GOLD : OUT);
  const wg = c.createLinearGradient(0, wy, 0, wy + wh); wg.addColorStop(0, '#4fd4f0'); wg.addColorStop(1, '#1b9fd6');
  box(c, wx, wy, ww, wh, 60, wg, 3);
  c.save(); c.beginPath(); c.roundRect(wx, wy, ww, wh, 60); c.clip();
  c.strokeStyle = 'rgba(255,255,255,.16)'; c.lineWidth = 2;
  for (let i = 0; i < ww; i += 40) { c.beginPath(); c.moveTo(wx + i, wy); c.lineTo(wx + i, wy + wh); c.stroke(); }
  for (let j = 0; j < wh; j += 40) { c.beginPath(); c.moveTo(wx, wy + j); c.lineTo(wx + ww, wy + j); c.stroke(); }
  if (mar || theme === 'kannada' || theme === 'telugu') {
    c.strokeStyle = theme === 'kannada' ? 'rgba(57,198,232,.4)' : 'rgba(245,197,66,.35)'; c.lineWidth = 4;
    c.beginPath(); c.roundRect(wx + 8, wy + 8, ww - 16, wh - 16, 54); c.stroke();
  } else {
    c.fillStyle = '#fff'; // shark teeth along the rim
    for (let i = 70; i < ww - 60; i += 26) { c.beginPath(); c.moveTo(wx + i, wy); c.lineTo(wx + i + 13, wy + 16); c.lineTo(wx + i + 26, wy); c.fill(); c.beginPath(); c.moveTo(wx + i, wy + wh); c.lineTo(wx + i + 13, wy + wh - 16); c.lineTo(wx + i + 26, wy + wh); c.fill(); }
  }
  c.restore();
  // fallen flowers under the tap (Hindi) or around the key_fountain (Marathi)
  const fc = ['#ff6fae', '#fff', '#ffe14a', '#b78cf5', '#ff8a1f'];
  if (mar) {
    const kf = world.props.find((p) => p.k === 'key_fountain');
    const kfx = kf ? kf.r[0] - 8 : 666, kfy = kf ? kf.r[1] + 24 : 1234;
    ell(c, kfx + 36, kfy + 10, 44, 16, 'rgba(79,212,240,.35)', 0);
    for (let i = 0; i < 18; i++) flower(c, kfx + rnd() * 72, kfy - 6 + rnd() * 34, 5 + rnd() * 2.5, ['#ff7a1a', '#ffe14a', '#fff'][i % 3]);
  } else {
    for (let i = 0; i < 26; i++) flower(c, 1905 + rnd() * 70, 1312 + rnd() * 44, 6 + rnd() * 3, fc[i % 5]);
  }
  // hedges + roses/marigolds
  const bush = (x, y) => { ell(c, x, y, 17, 15, '#2f8f3a', 2.5); };
  for (let x = gx - 8; x <= gx + gw + 8; x += 26) bush(x, gy + gh + 10);
  for (let y = gy + 8; y <= gy + gh; y += 26) { bush(gx - 9, y); bush(gx + gw + 9, y); }
  for (let i = 0; i < 70; i++) {
    const s = i % 3;
    const px = s === 0 ? gx + rnd() * gw : s === 1 ? gx - 9 : gx + gw + 9;
    const py = s === 0 ? gy + gh + 8 : gy + rnd() * gh;
    const bcol = mar ? ['#ff7a1a', '#ffe14a', '#e3173e'][i % 3] : (i % 2 ? '#e3173e' : '#fff');
    ell(c, px + rnd() * 6, py + rnd() * 6 - 3, 4, 4, bcol, 1.2);
  }
  // main gate
  if (theme === 'kannada') {
    box(c, mainX - 78, gy + gh - 8, 156, 34, 8, '#133a5c', 3, GOLD);
    box(c, mainX - 66, gy + gh - 2, 62, 24, 4, '#2f7de1', 2, GOLD);
    box(c, mainX + 4, gy + gh - 2, 62, 24, 4, '#2f7de1', 2, GOLD);
    txt(c, 'GATE 13 · EXIT', mainX, gy + gh + 11, 14, '#ffe14a', { stroke: OUT, sw: 4 });
  } else if (theme === 'telugu') {
    box(c, mainX - 78, gy + gh - 8, 156, 34, 8, '#6e1b63', 3, GOLD);
    box(c, mainX - 66, gy + gh - 2, 62, 24, 4, '#b82d6f', 2, GOLD);
    box(c, mainX + 4, gy + gh - 2, 62, 24, 4, '#b82d6f', 2, GOLD);
    txt(c, 'PALACE · EXIT', mainX, gy + gh + 11, 14, '#ffe14a', { stroke: OUT, sw: 4 });
  } else if (mar) {
    box(c, mainX - 74, gy + gh - 8, 148, 34, 8, '#4a1b33', 3, GOLD);
    box(c, mainX - 64, gy + gh - 2, 60, 24, 4, '#b3123f', 2, GOLD);
    box(c, mainX + 4, gy + gh - 2, 60, 24, 4, '#b3123f', 2, GOLD);
    txt(c, '900 DAARA · EXIT', mainX, gy + gh + 11, 15, GOLD, { stroke: OUT, sw: 4 });
  } else {
    box(c, 1630, gy + gh - 8, 140, 34, 8, '#3b2a6b', 3); box(c, 1640, gy + gh - 2, 58, 24, 4, '#6a45b8', 2); box(c, 1702, gy + gh - 2, 58, 24, 4, '#6a45b8', 2);
    txt(c, 'EXIT', 1700, gy + gh + 11, 18, GOLD, { stroke: OUT, sw: 4 });
  }

  // doors
  for (const d of world.doors) {
    const [x, y, w, h] = d.r;
    if (d.d === 'n') {
      const g = c.createLinearGradient(0, y, 0, y + h); g.addColorStop(0, mar ? '#5c142a' : '#6b4a2a'); g.addColorStop(1, mar ? '#d49a58' : '#c9a26b');
      c.fillStyle = g; c.fillRect(x, y, w, h);
      const top = d.mini ? 378 : 336;
      box(c, x - 6, top, 6, y + h - top, 2, GOLD, 2); box(c, x + w, top, 6, y + h - top, 2, GOLD, 2);
      if (d.label) { const lw = d.label.length > 3 ? 104 : 46; box(c, x + w / 2 - lw / 2, y - 16, lw, 28, 7, mar ? '#4a1b33' : '#1a1029', 3, GOLD); txt(c, d.label, x + w / 2, y - 1, 19, GOLD); }
    } else if (d.d === 'v') {
      c.fillStyle = mar ? '#deb176' : '#c9a26b'; c.fillRect(x - 1, y, w + 2, h);
      box(c, x - 3, y - 7, w + 6, 7, 2, GOLD, 2); box(c, x - 3, y + h, w + 6, 7, 2, GOLD, 2);
    } else {
      c.fillStyle = mar ? '#deb176' : '#c9a26b'; c.fillRect(x, y, w, h);
      c.strokeStyle = '#a9824f'; c.lineWidth = 2; for (let i = 20; i < w; i += 20) { c.beginPath(); c.moveTo(x + i, y); c.lineTo(x + i, y + h); c.stroke(); }
      box(c, x - 8, y + 8, 8, h - 8, 2, GOLD, 2); box(c, x + w, y + 8, 8, h - 8, 2, GOLD, 2);
      const matLabel = mar && d.id === 'main' ? 'SWAGAT · 6' : 'SWAGAT';
      box(c, x + 8, y + h + 4, w - 16, 22, 5, '#b3123f', 2.5, mar ? GOLD : OUT);
      txt(c, matLabel, x + w / 2, y + h + 16, mar && d.id === 'main' ? 11.5 : 13, '#ffe9a8');
    }
  }

  // stools
  for (const [i, s] of world.stools.entries()) {
    if (s.v === 'bar') {
      line(c, [s.x, s.y - 6, s.x, s.y + 5], mar ? '#c7a454' : '#8892a6', 4);
      ell(c, s.x, s.y + 6, 9, 4, mar ? '#c7a454' : '#8892a6', 2);
      ell(c, s.x, s.y - 8, 14, 7.5, mar ? '#b3123f' : '#ff3d6e', 2.5, 0, mar ? GOLD : OUT);
    } else if (s.v === 'patio') {
      box(c, s.x - 13, s.y - 4, 26, 12, 5, '#8a5a3c', 2);
      ell(c, s.x, s.y - 6, 15, 8.5, i % 2 ? '#ff7a1a' : '#f5c542', 2.5);
    } else if (s.v === 'mush') {
      box(c, s.x - 7, s.y - 8, 14, 16, 5, '#fff3dc', 2);
      c.beginPath(); c.ellipse(s.x, s.y - 6, 19, 12, 0, Math.PI, TAU); c.closePath();
      c.fillStyle = i % 2 ? '#8a4fd0' : '#e3173e'; c.fill(); c.strokeStyle = OUT; c.lineWidth = 2.5; c.stroke();
      c.fillStyle = '#fff'; for (const dx of [-9, 0, 9]) { c.beginPath(); c.arc(s.x + dx, s.y - 12 + Math.abs(dx) * 0.25, 2.4, 0, TAU); c.fill(); }
    } else {
      line(c, [s.x - 7, s.y - 2, s.x - 8, s.y + 6], '#5a3a22', 3); line(c, [s.x + 7, s.y - 2, s.x + 8, s.y + 6], '#5a3a22', 3);
      ell(c, s.x, s.y - 5, 14, 8, mar ? ['#b3123f', '#f5c542', '#d96b1f', '#177e89'][i % 4] : BEDS[i % BEDS.length], 2.5);
    }
  }

  // ---- wall dressing
  const tvProp = world.props.find((p) => p.k === 'tvunit');
  const tvCx = tvProp ? tvProp.r[0] + tvProp.r[2] / 2 : 1570;
  // living: TV, hanging messages / London Bridge (Kannada) / Palace Arches (Telugu)
  box(c, tvCx - 124, 344, 248, 80, 8, '#15121c', 3, mar || theme === 'kannada' || theme === 'telugu' ? GOLD : OUT);
  box(c, tvCx - 116, 350, 232, 66, 4, '#241640', 0);
  if (theme === 'kannada') {
    // London Bridge twin towers framing the TV wall
    for (const tx of [tvCx - 180, tvCx + 136]) {
      box(c, tx, 336, 44, 88, 4, '#d9cfc0', 2.5, '#133a5c');
      poly(c, [tx - 4, 336, tx + 22, 314, tx + 48, 336], '#2f7de1', 2, '#133a5c');
      box(c, tx + 10, 356, 24, 18, 3, '#133a5c', 1.5);
    }
    line(c, [tvCx - 136, 348, tvCx + 136, 348], '#39c6e8', 5);
  } else if (theme === 'telugu') {
    // Dasavatharam floral & bird palace arches flanking the TV wall
    for (const ax of [tvCx - 178, tvCx + 134]) {
      box(c, ax, 346, 44, 78, [22, 22, 2, 2], '#6e1b63', 2.5, GOLD);
      flower(c, ax + 22, 376, 12, '#ff6fae');
      flower(c, ax + 22, 404, 8, '#ffe14a');
    }
  }
  const notes = ['#ffe14a', '#ff8fc0', '#9be3f2', '#b9f5a0', '#ffc28a'];
  if (mar) {
    // Winged-lock crest & Bhaucha Dhakka notes in Sabhamandap
    for (const wx of [750, 1366]) {
      ell(c, wx, 360, 10, 7, GOLD, 1.8);
      box(c, wx - 6, 365, 12, 11, 2, '#b3123f', 1.6, GOLD);
    }
    const sx = 842;
    line(c, [sx, 350, sx + 48, 358, sx + 96, 350], '#fff7e6', 1.5);
    for (let i = 0; i < 3; i++) {
      c.save(); c.translate(sx + 16 + i * 32, 354 + (i === 1 ? 4 : 0)); c.rotate((rnd() - 0.5) * 0.25);
      box(c, -8, 0, 16, 20, 2, notes[i % 5], 1.5); c.restore();
    }
  } else {
    for (const [sx, n] of [[1336, 4], [1704, 4]]) {
      line(c, [sx, 352, sx + 50, 360, sx + 100, 352], '#fff7e6', 1.5);
      for (let i = 0; i < n; i++) { c.save(); c.translate(sx + 12 + i * 25, 356 + (i === 1 || i === 2 ? 4 : 0)); c.rotate((rnd() - 0.5) * 0.3); box(c, -9, 0, 18, 22, 2, notes[(i + (sx > 1500 ? 2 : 0)) % 5], 1.5); c.strokeStyle = 'rgba(43,27,61,.55)'; c.lineWidth = 1.2; for (const yy of [6, 11, 16]) { c.beginPath(); c.moveTo(-5, yy); c.lineTo(5, yy); c.stroke(); } c.restore(); }
    }
  }

  // bedroom wall dressing
  if (mar) {
    const [bx, by, bw] = R.bed, bmid = bx + bw / 2;
    // Swarg wildlife portrait & golden arch windows on left; Narak iron-barred windows on right
    box(c, bx + 26, by - F + 16, 56, 46, 5, '#fff5d6', 2.5, GOLD);
    ell(c, bx + 54, by - F + 38, 12, 12, '#d96b1f', 1.8);
    drawArchDoor(c, bx + 216, by - F + 18, 28, 52, '#ffe14a', GOLD, false);
    drawArchDoor(c, bmid + 24, by - F + 18, 28, 52, '#7b1430', '#ff7a1a', false);
    drawArchDoor(c, bx + bw - 64, by - F + 18, 28, 52, '#4a1222', '#ff7a1a', false);
    // fairy lights across Swarg (gold/white) and Narak (crimson/amber)
    line(c, [bx + 10, by - F + 12, bx + bw * 0.25, by - F + 26, bmid, by - F + 12, bx + bw * 0.75, by - F + 26, bx + bw - 10, by - F + 12], '#fff7e6', 1.5);
    for (let i = 0; i < 18; i++) {
      const px = bx + 22 + i * 33;
      const inSwarg = px < bmid;
      const py = by - F + 18 + Math.sin(i * 1.1) * 6;
      ell(c, px, py, 4, 5, inSwarg ? (i % 2 ? '#ffe14a' : '#fff') : (i % 2 ? '#ff3d6e' : '#ff7a1a'), 1.2);
    }
  } else {
    // bedroom: mushrooms growing out of the wall, fairy lights
    for (const [mx, my, s, col] of [[546, 404, 20, '#e3173e'], [590, 412, 12, '#ff8fc0'], [712, 400, 22, '#e3173e'], [770, 412, 12, '#ffc928'], [880, 404, 18, '#ff8fc0'], [930, 414, 10, '#e3173e'], [1062, 400, 22, '#e3173e'], [1098, 414, 11, '#ffc928']]) mushroom(c, mx, my, s, col);
    line(c, [504, 352, 660, 366, 810, 352, 960, 366, 1116, 352], '#fff7e6', 1.5);
    for (let i = 0; i < 20; i++) { const px = 520 + i * 31, k = (px - 504) % 306, py = 352 + (k < 153 ? k : 306 - k) * 0.092 + 4; ell(c, px, py, 4, 5, ['#ffe14a', '#ff6fae', '#39c6e8', '#b9f5a0'][i % 4], 1.2); }
  }

  // kitchen: shelves and the menu board
  if (mar) {
    const [kx, ky, kw] = R.kitchen;
    for (const [sx, sw] of [[kx + 18, 80], [kx + kw - 94, 80]]) {
      box(c, sx, ky - F + 52, sw, 7, 2, '#8a5a3c', 2, GOLD);
      for (let i = 0; i < sw - 14; i += 17) box(c, sx + 5 + i, ky - F + 32 + (i % 2) * 4, 12, 20 - (i % 2) * 4, 3, ['#ffe14a', '#ff7a1a', '#b9f5a0', '#fff'][(i / 17) % 4 | 0], 1.6);
    }
    const mbx = kx + 204;
    box(c, mbx, ky - F + 10, 140, 68, 5, '#22342c', 3, GOLD);
    txt(c, 'AAJCHA MENU', mbx + 70, ky - F + 24, 15, '#fff7e6');
    txt(c, 'Misal · Zunka Bhakar', mbx + 70, ky - F + 44, 12.5, '#ffe14a', { font: BODY, weight: 700 });
    txt(c, 'Extra tarri? Fight!', mbx + 70, ky - F + 62, 11, '#ff9d3c', { font: BODY, weight: 600 });
  } else {
    for (const [sx, sw] of [[2030, 70], [2182, 96]]) {
      box(c, sx, 392, sw, 7, 2, '#8a5a3c', 2);
      for (let i = 0; i < sw - 14; i += 17) box(c, sx + 5 + i, 372 + (i % 2) * 4, 12, 20 - (i % 2) * 4, 3, ['#ffe14a', '#ff8fc0', '#b9f5a0', '#fff'][(i / 17) % 4 | 0], 1.6);
    }
    box(c, 2350, 350, 140, 68, 5, '#22342c', 3, '#8a5a3c');
    txt(c, "TODAY'S MENU", 2420, 364, 15, '#fff7e6'); txt(c, 'Daal · Chai · Drama', 2420, 384, 13, '#ffe14a', { font: BODY, weight: 700 }); txt(c, 'Aloo in chicken? Fight!', 2420, 402, 11, '#ff8fc0', { font: BODY, weight: 600 });
  }

  // bathroom: mirrors & stalls (Hindi has neon bunny; Marathi has 5-star illuminated circular mirrors & 900-Daara shower doors)
  if (mar) {
    const [bx, by] = R.bath;
    const sinks = world.props.find((p) => p.k === 'sinks');
    const sx0 = sinks ? sinks.r[0] : bx + 160;
    for (const dx of [34, 100, 166]) {
      const mx = sx0 + dx, my = by - F + 48;
      ell(c, mx, my, 24, 24, 'rgba(255,244,210,.55)', 0);
      ell(c, mx, my, 20, 20, '#d9f4ff', 3, 0, GOLD);
      line(c, [mx - 8, my - 6, mx - 2, my - 12], '#fff', 2.5);
    }
    for (const [k, stx] of [bx + 20, bx + 84].entries()) {
      box(c, stx, by - F + 14, 48, 76, [10, 10, 0, 0], k ? '#f7d8e0' : '#d9f4ff', 2.5, GOLD);
      ell(c, stx + 24, by - F + 38, 9, 9, '#fff', 2, 0, GOLD);
      ell(c, stx + 40, by - F + 58, 2.6, 2.6, GOLD, 1.2);
    }
  } else {
    for (const mx of [134, 200]) { ell(c, mx, 512, 23, 30, '#d9f4ff', 3, 0, GOLD); line(c, [mx - 9, 500, mx - 2, 492], '#fff', 3); }
    for (const sx of [422]) { box(c, sx, 484, 48, 76, [10, 10, 0, 0], '#fff7fb', 2.5); ell(c, sx + 24, 508, 9, 9, '#9be3f2', 2); ell(c, sx + 40, 528, 2.6, 2.6, GOLD, 1.2); }
    c.save(); c.shadowColor = '#ff3dbb'; c.shadowBlur = 16; c.strokeStyle = '#ff3dbb'; c.lineWidth = 3.4; c.lineCap = 'round';
    c.beginPath(); c.ellipse(322, 488, 11, 9, 0, 0, TAU); c.stroke();
    c.beginPath(); c.arc(322, 506, 11, 0, TAU); c.stroke();
    c.beginPath(); c.ellipse(315, 532, 4.4, 14, 0.14, 0, TAU); c.stroke(); c.beginPath(); c.ellipse(329, 532, 4.4, 14, -0.14, 0, TAU); c.stroke();
    c.fillStyle = '#ff3dbb'; c.beginPath(); c.arc(318, 508, 1.6, 0, TAU); c.arc(326, 508, 1.6, 0, TAU); c.fill();
    c.restore();
  }

  // confession room: velvet drapes + the frame for the big eye
  const [cfx, cfy, cfw] = R.conf;
  for (const dx of [cfx + 4, cfx + cfw - 38]) {
    box(c, dx, cfy - F, 34, F, [0, 0, 10, 10], '#b3123f', 2.5, mar ? GOLD : OUT);
    c.strokeStyle = '#7d0c2b'; c.lineWidth = 2;
    for (const k of [9, 17, 25]) { c.beginPath(); c.moveTo(dx + k, cfy - F + 2); c.lineTo(dx + k, cfy - 4); c.stroke(); }
  }
  if (mar) {
    box(c, cfx + cfw / 2 - 72, cfy - F + 10, 144, 78, [70, 70, 8, 8], 'rgba(245,197,66,.12)', 2.5, GOLD);
  }
  ell(c, cfx + cfw / 2, cfy - F + 44, 66, 38, '#1a1029', 4, 0, GOLD);

  // room 20: the Wall of Fame, one split-face portrait per housemate
  const [r20x, r20y, r20w] = R.r20;
  const r20cx = r20x + r20w / 2;
  const r20lbl = theme === 'kannada' ? 'ONE WORLD · BBK13' : theme === 'telugu' ? 'DASAVATHARAM · BBT10' : mar ? '900 DAARA · ULTA-PULTA' : 'WALL OF FAME';
  txt(c, r20lbl, r20cx, r20y - F + 8, mar || theme === 'kannada' || theme === 'telugu' ? 11.5 : 13, GOLD);
  cast.forEach((L, i) => {
    const px = r20cx - 121 + (i % 9) * 27, py = r20y - F + 17 + ((i / 9) | 0) * 36;
    box(c, px, py, 23, 31, mar ? [9, 9, 2, 2] : 3, '#efe6ff', 2, GOLD);
    c.save(); c.beginPath(); c.rect(px + 1, py + 1, 21, 29); c.clip();
    drawBust(c, L, px + 11.5, py + 17, 0.46);
    c.fillStyle = mar ? 'rgba(217,107,31,.38)' : 'rgba(138,79,208,.42)'; c.fillRect(px + 11.5, py, 12, 31);
    c.restore();
    if (mar) ell(c, px + 19, py + 18, 1.6, 1.6, GOLD, 0);
  });

  // room 2X / Power Chamber
  const [r2xx, r2xy, r2xw] = R.r2x;
  c.save(); c.shadowColor = theme === 'kannada' ? '#39c6e8' : theme === 'telugu' ? '#ff6fae' : mar ? '#ffd23f' : '#39e6ff'; c.shadowBlur = 18;
  const r2xlbl = theme === 'kannada' ? 'AGNIPARIKSHE' : theme === 'telugu' ? 'DANGER ZONE' : mar ? 'POWER CHAMBER' : '2X';
  txt(c, r2xlbl, r2xx + r2xw / 2, r2xy - F + 38, r2xlbl === '2X' ? 60 : 28, theme === 'kannada' ? '#aef6ff' : theme === 'telugu' ? '#ffc2e2' : mar ? '#ffe89a' : '#aef6ff', { stroke: theme === 'telugu' ? '#6e1b63' : mar ? '#8a4b00' : '#1583a8', sw: 5 });
  c.restore();
  for (const [idx, gxp] of [r2xx + 48, r2xx + r2xw - 48].entries()) {
    ell(c, gxp, r2xy - F + 42, 20, 20, '#e9f3f8', 3, 0, mar ? GOLD : OUT);
    line(c, [gxp, r2xy - F + 42, gxp + (idx ? -9 : 9), r2xy - F + 32], idx ? '#16a6a0' : '#e3173e', 2.5);
    ell(c, gxp, r2xy - F + 42, 2.6, 2.6, OUT, 0);
    if (mar) txt(c, idx ? 'SHORTCUT' : 'MEHNAT', gxp, r2xy - F + 70, 9.5, idx ? '#9be3f2' : '#ff9d3c');
  }
  txt(c, mar ? 'POWER KEY PODS' : 'JEEVANDAAN PODS', mar ? r2xx + r2xw - 118 : r2xx + r2xw - 92, r2xy - F + (mar ? 68 : 80), mar ? 10.5 : 12, '#ffd23f');
  c.save(); c.beginPath(); c.rect(r2xx + 16, r2xy - F + 72, r2xw - 190, 9); c.clip();
  for (let i = 0; i < r2xw; i += 18) {
    c.fillStyle = (i / 18) % 2 ? '#1a1029' : '#ffd23f';
    c.beginPath(); c.moveTo(r2xx + 16 + i, r2xy - F + 72); c.lineTo(r2xx + 25 + i, r2xy - F + 72);
    c.lineTo(r2xx + 16 + i, r2xy - F + 81); c.lineTo(r2xx + 7 + i, r2xy - F + 81); c.fill();
  }
  c.restore();

  // eye frames
  for (const e of eyes) if (e.frame) ell(c, e.x, e.y, e.r * 2.3, e.r * 1.75, '#1a1029', 4, 0, GOLD);
  // surveillance
  for (const r of inner) { const [x, y, w] = r.r; camera(c, x + 15, y - F + 20, 1); camera(c, x + w - 15, y - F + 20, -1); }
  for (const [px, py, d] of [[112, 1122, 1], [2528, 1122, -1], [112, 1712, 1], [2528, 1712, -1]]) { line(c, [px, py + 26, px, py], '#1a1029', 4); camera(c, px, py, d); }
}

// Eyes on the walls that follow you around (the season's recurring motif).
const EYES = [
  { x: 1200, y: 384, r: 13, frame: 1 }, { x: 1940, y: 384, r: 13, frame: 1 },
  { x: 646, y: 388, r: 12, frame: 1 }, { x: 992, y: 388, r: 12, frame: 1 },
  { x: 1290, y: 64, r: 23 },
];
const LEDS = [];

// ------------------------------------------------------------ prop sprites
function critters(c, x, y, w) {
  // chameleon on the left, scorpion on the right of the bedroom sofa
  const cx = x + 40, cy = y - 46;
  c.strokeStyle = OUT; c.lineWidth = 9; c.beginPath(); c.arc(cx - 26, cy + 2, 9, 0.2, 5.2); c.stroke();
  c.strokeStyle = '#4ccf5a'; c.lineWidth = 5; c.beginPath(); c.arc(cx - 26, cy + 2, 9, 0.2, 5.2); c.stroke();
  ell(c, cx, cy, 22, 11, '#4ccf5a'); ell(c, cx + 20, cy - 5, 11, 9, '#4ccf5a');
  line(c, [cx - 8, cy - 9, cx - 4, cy - 14, cx + 2, cy - 10, cx + 7, cy - 15], '#ffe14a', 2.5);
  ell(c, cx + 23, cy - 7, 4.6, 4.6, '#fff', 1.6); ell(c, cx + 24, cy - 7, 1.8, 1.8, OUT, 0);
  line(c, [cx - 8, cy + 9, cx - 10, cy + 16], '#3aa648', 4); line(c, [cx + 9, cy + 9, cx + 11, cy + 16], '#3aa648', 4);
  const sx = x + w - 42, sy = y - 44;
  for (const s of [-1, 1]) { limb(c, sx + s * 12, sy, sx + s * 26, sy - 9, 4, '#ff7a1a'); ell(c, sx + s * 30, sy - 12, 7, 5, '#ff7a1a', 2, s * 0.5); }
  ell(c, sx, sy, 15, 10, '#ff7a1a'); ell(c, sx, sy + 1, 9, 5, '#ffa04d', 0);
  let px = sx, py = sy - 8;
  for (let i = 0; i < 5; i++) { const a = -1.9 + i * 0.5; px += Math.cos(a) * 9; py += Math.sin(a) * 9; ell(c, px, py, 5.5 - i * 0.4, 5.5 - i * 0.4, '#ff7a1a', 2); }
  poly(c, [px + 3, py - 1, px + 12, py + 6, px + 2, py + 6], '#2b1b3d', 0);
  ell(c, sx - 5, sy - 3, 1.6, 1.6, OUT, 0); ell(c, sx + 5, sy - 3, 1.6, 1.6, OUT, 0);
}

const KINDS = {
  leg: () => [],
  bed(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    if (mar) {
      const swarg = p.v !== 'narak', bunk = !!p.bunk;
      const head = swarg ? '#c78c20' : '#4a1222', sheet = swarg ? '#f5c542' : '#b3123f';
      const trim = swarg ? '#fff7e6' : '#ff7a1a', frame = swarg ? '#8a5a18' : '#2b121c';
      return [{ bb: [x - 10, y - (bunk ? 48 : 28), w + 20, h + (bunk ? 54 : 34)], sortY: y + 1, draw(c) {
        if (bunk) {
          for (const px of [x - 5, x + w - 3]) box(c, px, y - 42, 8, h + 40, 3, frame, 2);
          box(c, x - 3, y - 40, w + 6, 24, 7, head, 2, GOLD);
          box(c, x + 2, y - 35, w - 4, 14, 5, trim, 1.8);
          box(c, x + 12, y - 33, w - 24, 8, 3, '#fff', 1.5);
          // side ladder
          line(c, [x + w + 4, y - 36, x + w + 4, y + 34], GOLD, 3);
          for (const ly of [-24, -10, 4, 18]) line(c, [x + w - 2, y + ly, x + w + 5, y + ly], GOLD, 2.5);
        } else {
          box(c, x - 3, y - 22, w + 6, 36, 11, head, 2.5, GOLD);
          ell(c, x + w / 2, y - 14, 11, 7, swarg ? '#ffe89a' : '#ff7a1a', 1.8);
        }
        box(c, x, y, w, h, 9, '#fff6ea', 2.5);
        box(c, x + 10, y + 6, w - 20, 27, 9, swarg ? '#fff' : '#f7d8dc', 2);
        box(c, x, y + 40, w, h - 40, 9, sheet, 2.5);
        box(c, x, y + 40, w, 13, 6, trim, 2);
        drawEye(c, x + w / 2, y + 74, 7.5);
      } }];
    }
    const col = BEDS[p.c % BEDS.length];
    return [{ bb: [x - 6, y - 26, w + 12, h + 32], sortY: y + 1, draw(c) {
      box(c, x - 3, y - 22, w + 6, 36, 11, '#4b2f86');
      mushroom(c, x + w - 14, y - 12, 8, '#e3173e');
      box(c, x, y, w, h, 9, '#fff6ea'); box(c, x + 10, y + 6, w - 20, 27, 9, '#fff', 2);
      box(c, x, y + 40, w, h - 40, 9, col); box(c, x, y + 40, w, 13, 6, shade(col, 0.4), 2);
      c.fillStyle = shade(col, 0.3); for (const [dx, dy] of [[16, 70], [40, 62], [56, 84], [26, 90]]) { c.beginPath(); c.arc(x + dx, y + dy, 4, 0, TAU); c.fill(); }
    } }];
  },
  bedside(p, theme) {
    const [x, y, w, h] = p.r, f = p.f, mar = theme === 'marathi';
    if (mar) {
      const swarg = p.v !== 'narak', head = swarg ? '#c78c20' : '#4a1222', sheet = swarg ? '#f5c542' : '#b3123f', trim = swarg ? '#fff7e6' : '#ff7a1a';
      return [{ bb: [x - 26, y - 8, w + 52, h + 16], sortY: y + 1, draw(c) {
        box(c, f > 0 ? x - 20 : x + w - 12, y - 4, 32, h + 8, 10, head, 2.5, GOLD);
        box(c, x, y, w, h, 9, '#fff6ea', 2.5);
        box(c, f > 0 ? x + 8 : x + w - 34, y + 9, 26, h - 18, 9, '#fff', 2);
        box(c, f > 0 ? x + 40 : x, y, w - 40, h, 9, sheet, 2.5);
        box(c, f > 0 ? x + 40 : x + w - 53, y, 13, h, 6, trim, 2);
        drawEye(c, f > 0 ? x + 74 : x + 26, y + h / 2, 6);
      } }];
    }
    const col = BEDS[p.c % BEDS.length];
    return [{ bb: [x - 26, y - 8, w + 52, h + 16], sortY: y + 1, draw(c) {
      box(c, f > 0 ? x - 20 : x + w - 12, y - 4, 32, h + 8, 10, '#4b2f86');
      box(c, x, y, w, h, 9, '#fff6ea'); box(c, f > 0 ? x + 8 : x + w - 34, y + 9, 26, h - 18, 9, '#fff', 2);
      box(c, f > 0 ? x + 40 : x, y, w - 40, h, 9, col); box(c, f > 0 ? x + 40 : x + w - 53, y, 13, h, 6, shade(col, 0.4), 2);
    } }];
  },
  sofafront(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    const pal = mar
      ? { bed: ['#e89228', '#7b1430'], bath: ['#fff2e2', '#c99e56'], garden: ['#fff2d6', '#9e622a'], living: ['#c42754', '#7b1430'] }
      : { bed: ['#ff8fc0', '#d94d93'], bath: ['#5fd3ee', '#1e9cc4'], garden: ['#fff0cf', '#b98a55'], living: ['#ff6fae', '#c93a80'] };
    const [c1, c2] = pal[p.v] || pal.living;
    const out = [{ bb: [x - 12, y - 40, w + 24, h + 50], sortY: y + 1, draw(c) {
      box(c, x - 2, y - 34, w + 4, 52, 14, c2, 2.5, mar ? GOLD : OUT);
      const n = Math.max(2, Math.round(w / 55)), cw = (w - 8) / n;
      for (let i = 0; i < n; i++) box(c, x + 4 + i * cw, y - 28, cw - 3, 36, 9, shade(c1, 0.15), 2);
      box(c, x - 4, y + 2, w + 8, h + 2, 11, c1);
      c.strokeStyle = shade(c1, -0.2); c.lineWidth = 2; for (let i = 1; i < n; i++) { c.beginPath(); c.moveTo(x + 4 + i * cw, y + 6); c.lineTo(x + 4 + i * cw, y + h); c.stroke(); }
      box(c, x - 10, y - 12, 18, h + 16, 8, c2); box(c, x + w - 8, y - 12, 18, h + 16, 8, c2);
      if (mar && p.v === 'bed') {
        box(c, x + 12, y - 24, 22, 18, 5, '#ffe14a', 2);
        box(c, x + w - 34, y - 24, 22, 18, 5, '#b3123f', 2);
      }
    } }];
    if (!mar && p.v === 'bed') out.push({ bb: [x - 10, y - 104, w + 20, 76], sortY: y + 0.5, draw(c) { critters(c, x, y, w); } });
    return out;
  },
  sofaside(p, theme) {
    const [x, y, w, h] = p.r, f = p.f, mar = theme === 'marathi';
    const [c1, c2] = mar
      ? (p.v === 'bath' ? ['#fff2e2', '#c99e56'] : ['#c42754', '#7b1430'])
      : (p.v === 'bath' ? ['#5fd3ee', '#1e9cc4'] : ['#ff6fae', '#c93a80']);
    return [{ bb: [x - 14, y - 32, w + 28, h + 44], sortY: y + 1, draw(c) {
      box(c, f > 0 ? x - 9 : x + w - 9, y - 24, 18, h + 28, 9, c2, 2.5, mar ? GOLD : OUT);
      box(c, f > 0 ? x + 4 : x - 6, y - 10, w + 2, h + 12, 11, c1);
      c.strokeStyle = shade(c1, -0.2); c.lineWidth = 2; const n = Math.round(h / 44);
      for (let i = 1; i < n; i++) { const yy = y - 6 + (i * (h + 4)) / n; c.beginPath(); c.moveTo(x, yy); c.lineTo(x + w, yy); c.stroke(); }
      box(c, x - 9, y - 28, w + 18, 22, 9, c2); box(c, x - 9, y + h - 10, w + 18, 20, 9, c2);
    } }];
  },
  ottoman(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 4, y - 14, w + 8, h + 22], sortY: y + 1, draw(c) {
      box(c, x, y - 10, w, h + 14, 14, mar ? '#ff9d3c' : '#ffc928');
      box(c, x, y - 10, w, h - 4, 14, mar ? '#ffd23f' : '#ffd95c', 0);
      c.fillStyle = mar ? '#b3123f' : '#d99a00';
      for (let i = 30; i < w; i += 40) { c.beginPath(); c.arc(x + i, y + 4, 3, 0, TAU); c.fill(); }
      c.strokeStyle = mar ? GOLD : OUT; c.lineWidth = 2.5; c.beginPath(); c.roundRect(x, y - 10, w, h + 14, 14); c.stroke();
    } }];
  },
  ctable(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 6, y - 22, w + 12, h + 30], sortY: y + h, draw(c) {
      for (const lx of [x + 8, x + w - 8]) line(c, [lx, y + h - 14, lx, y + h + 2], mar ? '#5a3318' : '#2a1d4e', 6);
      box(c, x - 3, y - 16, w + 6, h + 6, 12, mar ? '#7a1230' : '#3b2a6b', 2.5, mar ? GOLD : OUT);
      box(c, x + 4, y - 10, w - 8, h - 8, 8, mar ? '#fff3dc' : '#4d3a86', 0);
      if (mar) {
        for (let j = 0; j < 4; j++) for (let i = 0; i < 4; i++) { c.fillStyle = (i + j) % 2 ? '#b3123f' : '#ffd23f'; c.fillRect(x + 12 + i * 9, y - 6 + j * 9, 9, 9); }
        drawPowerKey(c, x + 76, y + 4, 0.45, -0.25);
        ell(c, x + 92, y + 22, 8, 5, '#d96b1f', 2);
      } else {
        for (let j = 0; j < 4; j++) for (let i = 0; i < 4; i++) { c.fillStyle = (i + j) % 2 ? '#2b1b3d' : '#fff7e6'; c.fillRect(x + 12 + i * 9, y - 6 + j * 9, 9, 9); }
        ell(c, x + 74, y + 4, 13, 8, '#fff', 2); ell(c, x + 74, y + 2, 8, 4.5, '#b9763a', 1.5);
        ell(c, x + 92, y + 22, 8, 5, '#ff8fc0', 2);
      }
    } }];
  },
  choc(p, theme) {   // chocolate teapot (Hindi), Rajgad (Marathi), Dragon (Kannada), Dasavatharam (Telugu)
    const [x, y] = p.r;
    if (p.v === 'dragon_throne' || theme === 'kannada') {
      return [{ bb: [x - 16, y - 64, 124, 130], sortY: y - 31, fade: 1, draw(c) {
        box(c, x - 2, y - 44, 96, 54, [24, 24, 10, 10], '#9e1227', 3, GOLD);
        box(c, x + 6, y - 36, 80, 40, [18, 18, 6, 6], '#d92638', 0);
        poly(c, [x + 22, y - 44, x + 34, y - 62, x + 46, y - 48, x + 58, y - 62, x + 70, y - 44], '#ffe14a', 2.2);
        box(c, x - 8, y - 4, 108, 52, 18, '#c9243f', 2.8, GOLD);
        ell(c, x + 46, y + 12, 38, 12, '#ff6a4d', 0);
        box(c, x - 12, y - 10, 14, 44, 6, GOLD, 2); box(c, x + 90, y - 10, 14, 44, 6, GOLD, 2);
        for (const [dx, h] of [[4, 21], [30, 16], [70, 21], [90, 16]]) box(c, x + dx, y + 38, 9, h, 5, GOLD, 2);
      } }];
    }
    if (p.v === 'dasavatharam_throne' || theme === 'telugu') {
      return [{ bb: [x - 16, y - 64, 124, 130], sortY: y - 31, fade: 1, draw(c) {
        box(c, x - 2, y - 44, 96, 54, [24, 24, 10, 10], '#6e1b63', 3, GOLD);
        box(c, x + 6, y - 36, 80, 40, [18, 18, 6, 6], '#b82d6f', 0);
        poly(c, [x + 26, y - 44, x + 46, y - 62, x + 66, y - 44], GOLD, 2.2);
        ell(c, x + 46, y - 16, 13, 13, '#ffe14a', 2);
        box(c, x - 8, y - 4, 108, 52, 18, '#d95796', 2.8, GOLD);
        ell(c, x + 46, y + 12, 38, 12, '#ffd23f', 0);
        box(c, x - 12, y - 10, 14, 44, 6, GOLD, 2); box(c, x + 90, y - 10, 14, 44, 6, GOLD, 2);
        for (const [dx, h] of [[4, 21], [30, 16], [70, 21], [90, 16]]) box(c, x + dx, y + 38, 9, h, 5, GOLD, 2);
      } }];
    }
    const mar = theme === 'marathi';
    if (mar) {
      return [{ bb: [x - 16, y - 64, 124, 130], sortY: y - 31, fade: 1, draw(c) {
        box(c, x - 2, y - 44, 96, 54, [24, 24, 10, 10], '#7b1430', 3, GOLD);
        box(c, x + 6, y - 36, 80, 40, [18, 18, 6, 6], '#b3123f', 0);
        poly(c, [x + 26, y - 44, x + 36, y - 60, x + 46, y - 48, x + 56, y - 60, x + 66, y - 44], GOLD, 2.2);
        drawPowerKey(c, x + 46, y - 16, 0.55, 0);
        box(c, x - 8, y - 4, 108, 52, 18, '#ff7a1a', 2.8, GOLD);
        ell(c, x + 46, y + 12, 38, 12, '#ffd23f', 0);
        box(c, x - 12, y - 10, 14, 44, 6, GOLD, 2);
        box(c, x + 90, y - 10, 14, 44, 6, GOLD, 2);
        for (const [dx, h] of [[4, 21], [30, 16], [70, 21], [90, 16]]) box(c, x + dx, y + 38, 9, h, 5, GOLD, 2);
      } }];
    }
    return [{ bb: [x - 14, y - 48, 122, 114], sortY: y - 31, fade: 1, draw(c) {
      box(c, x - 2, y - 34, 98, 44, 20, '#5a2f17', 2.5, OUT);
      box(c, x - 8, y - 6, 110, 56, 22, '#7a4424', 2.5, OUT);
      ell(c, x + 47, y + 12, 40, 12, '#93582f', 0);
      for (const [dx, h] of [[4, 21], [30, 16], [70, 21], [90, 16]]) box(c, x + dx, y + 38, 9, h, 5, '#7a4424', 2);
    } }];
  },
  basket(p, theme) {
    const [x, y, w, h] = p.r, cx = x + w / 2, mar = theme === 'marathi' || p.v === 'jhula';
    if (mar) {
      // Ornate Royal Marathi Jhula (Palace Swing) with marigold-garlanded teak arch & brass chains
      return [
        { bb: [x - 8, y - 36, w + 16, h + 40], sortY: y + 1, draw(c) {
          box(c, x - 2, y - 26, w + 4, h + 24, 12, '#6b361a', 2.5, GOLD);
          box(c, x + 4, y - 20, w - 8, 34, 8, '#b3123f', 2, GOLD);
        } },
        { bb: [x - 8, y + 12, w + 16, h - 4], sortY: y + h + 1, draw(c) {
          box(c, x - 4, y + 18, w + 8, h - 14, 10, '#8a4a24', 2.5, GOLD);
          box(c, x + 2, y + 14, w - 4, 12, 5, '#ff9d3c', 2);
        } },
        { bb: [cx - 72, y - 164, 144, 224], sortY: y + h + 2, fade: 1, draw(c) {
          for (const sx of [x - 2, x + w + 2]) line(c, [sx, y + 12, sx, y - 134], '#6b361a', 7);
          for (const sx of [x + 8, x + w - 8]) line(c, [sx, y - 124, sx, y + 14], GOLD, 2.5);
          box(c, x - 10, y - 144, w + 20, 20, 9, '#7a1230', 2.5, GOLD);
          poly(c, [cx - 26, y - 144, cx, y - 162, cx + 26, y - 144], GOLD, 2);
          for (let i = 0; i < 6; i++) flower(c, x + 6 + i * 16, y - 122 + (i % 2) * 4, 5.5, i % 2 ? '#ff7a1a' : '#ffe14a');
        } },
      ];
    }
    const weave = (c, bx, by, bw, bh) => { c.save(); c.beginPath(); c.roundRect(bx, by, bw, bh, 9); c.clip(); c.strokeStyle = 'rgba(90,58,34,.6)'; c.lineWidth = 2; for (let i = -bh; i < bw; i += 11) { c.beginPath(); c.moveTo(bx + i, by); c.lineTo(bx + i + bh, by + bh); c.stroke(); c.beginPath(); c.moveTo(bx + i + bh, by); c.lineTo(bx + i, by + bh); c.stroke(); } c.restore(); };
    return [
      { bb: [x - 6, y - 30, w + 12, h + 34], sortY: y + 1, draw(c) { box(c, x, y - 24, w, h + 22, 10, '#a66f36'); weave(c, x, y - 24, w, h + 22); } },
      { bb: [x - 8, y + 14, w + 16, h - 6], sortY: y + h + 1, draw(c) { box(c, x - 3, y + 20, w + 6, h - 16, 10, '#c98d4b'); weave(c, x - 3, y + 20, w + 6, h - 16); box(c, x - 5, y + 16, w + 10, 10, 5, '#e0a866', 2.5); } },
      { bb: [cx - 72, y - 200, 144, 200], sortY: y + h + 2, fade: 1, draw(c) {
        line(c, [x + 4, y - 20, cx - 34, y - 82], '#5a3a22', 2.5); line(c, [x + w - 4, y - 20, cx + 34, y - 82], '#5a3a22', 2.5);
        line(c, [cx - 14, y - 22, cx - 14, y - 76], '#5a3a22', 2); line(c, [cx + 14, y - 22, cx + 14, y - 76], '#5a3a22', 2);
        const by = y - 132, cols = ['#e3173e', '#ffc928', '#16a6a0', '#8a4fd0', '#ff7a1a'];
        c.save(); c.beginPath(); c.ellipse(cx, by, 64, 62, 0, 0, TAU); c.clip();
        for (let i = 0; i < 5; i++) { c.fillStyle = cols[i]; c.beginPath(); c.ellipse(cx, by, 64 - i * 14, 64, 0, 0, TAU); c.fill(); }
        c.fillStyle = 'rgba(255,255,255,.18)'; c.beginPath(); c.ellipse(cx - 26, by - 24, 20, 26, -0.4, 0, TAU); c.fill();
        c.restore();
        ell(c, cx, by, 64, 62, null, 3); box(c, cx - 22, by + 55, 44, 11, 5, '#5a3a22', 2.5);
      } },
    ];
  },
  dining(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 8, y - 24, w + 16, h + 34], sortY: y + 1, draw(c) {
      box(c, x - 4, y + 22, w + 8, h - 14, 9, mar ? '#6b361a' : '#d9c2ff');
      box(c, x - 4, y - 18, w + 8, 56, 11, mar ? '#fff4de' : '#fff7e6', 2.5, mar ? GOLD : OUT);
      c.strokeStyle = mar ? '#d96b1f' : '#ff8fc0'; c.lineWidth = 3; c.setLineDash([9, 8]);
      c.beginPath(); c.roundRect(x + 3, y - 12, w - 6, 44, 8); c.stroke(); c.setLineDash([]);
      for (let i = 0; i < 5; i++) {
        const px = x + 28 + i * 56;
        ell(c, px, y - 4, 11, 5.5, mar ? '#f5c542' : '#fff', 2);
        ell(c, px, y + 22, 11, 5.5, mar ? '#f5c542' : '#fff', 2);
      }
      if (mar) {
        box(c, x + w / 2 - 22, y - 2, 44, 16, 6, '#b3123f', 2, GOLD);
        flower(c, x + w / 2, y + 5, 7, '#ff7a1a');
      } else {
        box(c, x + w / 2 - 22, y - 4, 44, 18, 6, '#ff8fc0', 2.5); ell(c, x + w / 2, y - 4, 22, 7, '#fff', 2.5); ell(c, x + w / 2, y - 10, 4, 4, '#e3173e', 1.5);
        for (const dx of [70, w - 70]) { ell(c, x + dx, y + 8, 10, 8, '#9be3f2', 2.5); line(c, [x + dx + 9, y + 4, x + dx + 16, y + 1], OUT, 2.5); }
      }
    } }];
  },
  plant(p, theme) {
    const [x, y, w, h] = p.r, cx = x + w / 2, by = y + h, mar = theme === 'marathi';
    return [{ bb: [cx - 44, by - 104, 88, 108], sortY: by, draw(c) {
      if (p.v === 0) for (const [a, l] of [[-2.2, 62], [-1.57, 76], [-0.95, 62], [-2.7, 44], [-0.45, 44]]) { const ex = cx + Math.cos(a) * l, ey = by - 22 + Math.sin(a) * l; line(c, [cx, by - 22, ex, ey], '#2f8f3a', 4); ell(c, ex, ey, 17, 10, '#3fb04f', 2.5, a); }
      else if (p.v === 1) { line(c, [cx, by - 20, cx, by - 58], '#8a5a3c', 5); for (const [dy, r] of [[-58, 18], [-80, 13], [-96, 8]]) ell(c, cx, by + dy, r, r, '#3fb04f', 2.5); ell(c, cx, by - 58, 5, 5, mar ? '#ff7a1a' : '#ff6fae', 1.5); }
      else { box(c, cx - 9, by - 74, 18, 56, 9, mar ? '#d96b1f' : '#ff8fc0'); box(c, cx - 22, by - 54, 12, 22, 6, mar ? '#d96b1f' : '#ff8fc0'); box(c, cx + 10, by - 64, 12, 26, 6, mar ? '#d96b1f' : '#ff8fc0'); ell(c, cx, by - 76, 5, 5, '#ffe14a', 1.5); }
      poly(c, [cx - 16, by - 24, cx + 16, by - 24, cx + 12, by, cx - 12, by], mar ? '#b85d2e' : '#ffc928');
      box(c, cx - 18, by - 28, 36, 8, 3, mar ? GOLD : '#ffd95c', 2.5);
    } }];
  },
  truck(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 14, y - 116, w + 28, h + 132], sortY: y + 1, fade: 1, draw(c) {
      for (const px of [x + 14, x + w - 14]) line(c, [px, y - 30, px, y - 96], '#8892a6', 5);
      box(c, x + 4, y - 110, w - 8, 44, 10, mar ? '#d96b1f' : '#ff3d6e', 3);
      txt(c, mar ? 'MISAL & CHAI STALL' : 'BB FOOD TRUCK', x + w / 2, y - 86, mar ? 28 : 31, '#fff7e6', { stroke: OUT, sw: 5 });
      for (const wx of [x + 52, x + w - 52]) { ell(c, wx, y + h - 2, 19, 17, '#1a1029', 2.5); ell(c, wx, y + h - 2, 8, 7, '#8892a6', 2); }
      box(c, x, y - 34, w, h + 22, 16, mar ? '#b3123f' : '#19b5a5'); c.save(); c.beginPath(); c.roundRect(x, y - 34, w, h + 22, 16); c.clip(); c.fillStyle = '#ffd23f'; c.fillRect(x, y + 38, w, 40); c.fillStyle = '#ff7a1a'; c.fillRect(x, y + 34, w, 6); c.restore();
      box(c, x + 28, y - 18, 176, 44, 6, '#fff3d6');
      for (let i = 0; i < 8; i++) { c.fillStyle = i % 2 ? '#fff' : (mar ? '#ff7a1a' : '#e3173e'); c.beginPath(); c.moveTo(x + 20 + i * 24, y - 40); c.lineTo(x + 44 + i * 24, y - 40); c.lineTo(x + 44 + i * 24, y - 20); c.arc(x + 32 + i * 24, y - 20, 12, 0, Math.PI); c.closePath(); c.fill(); c.strokeStyle = OUT; c.lineWidth = 2; c.stroke(); }
      for (const [dx, col] of [[52, '#ffe14a'], [86, '#ff8a1f'], [120, '#8a5a3c'], [156, '#fff']]) { ell(c, x + dx, y + 16, 13, 6, '#fff', 2); ell(c, x + dx, y + 12, 9, 5, col, 1.5); }
      box(c, x + 222, y - 18, 58, 44, 6, mar ? '#5c1430' : '#0f8478');
      txt(c, mar ? 'MISAL' : 'CHAI', x + 251, y - 5, 16, '#ffe14a');
      txt(c, mar ? 'tarri ON' : '₹ drama', x + 251, y + 13, 12, '#fff', { font: BODY, weight: 700 });
      ell(c, x + w - 4, y + 44, 7, 7, '#ffe14a', 2); ell(c, x + 4, y + 44, 7, 7, '#ffe14a', 2);
    } }];
  },
  counter(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    if (mar && w > h) {
      // Marathi Season 6 Horizontal Kitchen Island (Misal Pav prep & chai bar)
      return [{ bb: [x - 8, y - 22, w + 16, h + 32], sortY: y + 1, draw(c) {
        box(c, x - 4, y + 14, w + 8, h - 8, 9, '#7a1230', 2.5, GOLD);
        box(c, x - 6, y - 10, w + 12, h - 18, 9, '#fff3dc', 2.5, GOLD);
        // Misal kadhai + pav platter + kulhad chai
        ell(c, x + 46, y + 12, 22, 12, '#c98d4b', 2); ell(c, x + 46, y + 10, 16, 8, '#e33b2b', 1.5);
        box(c, x + 90, y - 1, 38, 26, 5, '#e0c690', 2);
        for (const [px, py] of [[101, 8], [117, 8], [109, 17]]) ell(c, x + px, y + py, 6, 4.5, '#f5c542', 1.2);
        for (const cx of [156, 176, 196]) ell(c, x + cx, y + 12, 7, 5, '#b85d2e', 1.8);
        txt(c, 'MISAL BAR', x + w / 2, y + h - 8, 12, GOLD);
      } }];
    }
    if (mar) {
      // Marathi Season 6 West-wall Stove & Brass Utensil Counter
      return [{ bb: [x - 6, y - 82, w + 14, h + 92], sortY: y + 1, draw(c) {
        box(c, x, y + 4, w + 2, h - 2, 6, '#f7e7c6', 2.5, GOLD);
        box(c, x + w - 9, y + 4, 9, h - 2, 4, '#b85d2e', 2);
        box(c, x + 10, y + 90, 42, 66, 6, '#2b2b36', 2.5);
        for (const [dx, dy] of [[21, 108], [41, 108], [21, 138], [41, 138]]) ell(c, x + dx, y + dy, 7, 7, '#ff7a1a', 1.6);
        box(c, x + 10, y + 190, 42, 58, 8, '#cfe0ea', 2.5); ell(c, x + 31, y + 219, 12, 18, '#9fc3d6', 2);
        box(c, x + 12, y + 286, 38, 52, 5, '#c98d4b', 2.5);
        for (const [dx, dy, col] of [[24, 304, '#e3173e'], [38, 304, '#ffc928'], [24, 322, '#2fae5f'], [38, 322, '#ff7a1a']]) ell(c, x + dx, y + dy, 6, 6, col, 1.4);
        ell(c, x + 31, y + 382, 16, 16, '#d9a82a', 2.5); ell(c, x + 31, y + 382, 10, 10, '#e33b2b', 0);
        box(c, x, y - 76, w, 96, 8, '#7a1230', 2.5, GOLD);
        txt(c, 'RASOI', x + w / 2, y - 28, 12, GOLD);
      } }];
    }
    return [{ bb: [x - 6, y - 96, w + 12, h + 104], sortY: y + 1, draw(c) {
      box(c, x - 3, y + 6, w + 3, h - 2, 6, '#f7e7c6'); box(c, x - 3, y + 6, 9, h - 2, 4, '#e0c690', 2);
      box(c, x + 12, y + 120, 40, 62, 6, '#2b2b36', 2.5); for (const [dx, dy] of [[23, 136], [41, 136], [23, 164], [41, 164]]) ell(c, x + dx, y + dy, 7, 7, '#55556a', 1.6);
      box(c, x + 12, y + 220, 40, 56, 8, '#cfe0ea', 2.5); ell(c, x + 32, y + 248, 12, 18, '#9fc3d6', 2);
      box(c, x + 14, y + 320, 36, 50, 5, '#c98d4b', 2.5); ell(c, x + 26, y + 338, 7, 7, '#e3173e', 1.6); ell(c, x + 38, y + 352, 7, 7, '#ffc928', 1.6);
      ell(c, x + 32, y + 420, 16, 16, '#fff', 2.5); ell(c, x + 32, y + 420, 10, 10, '#ffd595', 0);
      box(c, x - 2, y - 92, w + 2, 118, 9, '#dfe9f2', 3); line(c, [x + 6, y - 44, x + 6, y - 8], '#8892a6', 4); line(c, [x - 2, y - 52, x + w, y - 52], OUT, 2.5); line(c, [x + 6, y - 80, x + 6, y - 60], '#8892a6', 4);
    } }];
  },
  store(p) {
    const [x, y, w, h] = p.r;
    return [{ bb: [x - 8, y - 66, w + 16, h + 74], sortY: y + h, draw(c) {
      box(c, x, y - 56, w, h + 52, 8, '#6b361a', 2.5, GOLD);
      for (const sy of [-38, -2, 34]) {
        box(c, x + 6, y + sy, w - 12, 26, 4, '#3d1d0e', 1.6);
        for (let i = 0; i < 4; i++) box(c, x + 10 + i * 16, y + sy + 4, 12, 18, 3, ['#ffe14a', '#ff7a1a', '#b9f5a0', '#fff'][i], 1.4);
      }
      ell(c, x + 24, y + h - 18, 16, 12, '#c9a26b', 2);
      ell(c, x + 56, y + h - 18, 16, 12, '#b98d4b', 2);
      box(c, x + 10, y - 64, w - 20, 16, 4, '#b3123f', 2, GOLD);
      txt(c, 'RATION', x + w / 2, y - 56, 10, GOLD);
    } }];
  },
  pod(p, theme) {
    const [x, y, w] = p.r, mar = theme === 'marathi';
    return [
      { bb: [x - 6, y - 74, w + 12, 128], sortY: y + 1, draw(c) {
        box(c, x - 3, y + 30, w + 6, 18, 7, mar ? '#7a4b14' : '#3d5a73', 2.5, mar ? GOLD : OUT);
        box(c, x, y - 68, w, 110, 27, mar ? '#1d1424' : '#0f2030');
        const g = c.createRadialGradient(x + w / 2, y - 10, 4, x + w / 2, y - 10, 46);
        g.addColorStop(0, mar ? 'rgba(245,197,66,.55)' : 'rgba(57,230,255,.5)');
        g.addColorStop(1, mar ? 'rgba(245,197,66,0)' : 'rgba(57,230,255,0)');
        c.fillStyle = g; c.fillRect(x, y - 68, w, 110);
        if (mar) drawPowerKey(c, x + w / 2, y - 36, 0.45, -1.57);
      } },
      { bb: [x - 6, y - 74, w + 12, 128], sortY: y + 46, draw(c) {
        box(c, x, y - 68, w, 110, 27, mar ? 'rgba(255,225,130,.2)' : 'rgba(140,235,255,.22)', 3, mar ? GOLD : '#9fefff');
        line(c, [x + 9, y - 44, x + 9, y + 12], 'rgba(255,255,255,.7)', 3.5);
        box(c, x - 4, y + 32, w + 8, 16, 7, mar ? '#a6741e' : '#4f7391', 2.5, mar ? GOLD : OUT);
        ell(c, x + w / 2, y + 40, 5, 5, mar ? '#ffe14a' : '#39ff9a', 1.5);
      } },
    ];
  },
  buzzer(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    const alt = p.v === '2' || p.v === 'S';
    const c1 = mar ? (alt ? '#16a6a0' : '#ff7a1a') : (alt ? '#39e67a' : '#ff3d5a');
    const c2 = mar ? (alt ? '#0d6e6a' : '#b3123f') : (alt ? '#1e9e4f' : '#a8112c');
    return [{ bb: [x - 6, y - 34, w + 12, h + 38], sortY: y + h, draw(c) {
      box(c, x + 3, y - 12, w - 6, h + 12, 5, '#44506a', 2.5, mar ? GOLD : OUT);
      ell(c, x + w / 2, y - 12, w / 2 + 2, 9, '#2b3346');
      ell(c, x + w / 2, y - 17, w / 2 - 2, 8, c2, 2.5); ell(c, x + w / 2, y - 21, w / 2 - 2, 8, c1);
      txt(c, p.v, x + w / 2, y - 20, 15, '#fff', { stroke: OUT, sw: 3 });
    } }];
  },
  p20(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    const meta = THEME_META[theme] || THEME_META.hindi;
    return [{ bb: [x - 14, y - 84, w + 28, h + 90], sortY: y + h, draw(c) {
      box(c, x, y + 6, w, h - 4, 5, mar ? '#4a1b33' : '#24202e', 2.5, mar ? GOLD : OUT);
      box(c, x - 4, y, w + 8, 12, 4, mar ? '#7a1230' : '#3a3448', 2.5, mar ? GOLD : OUT);
      const label = meta.p20;
      txt(c, label, x + w / 2, y - 30, label.length > 2 ? 62 : 78, GOLD, { stroke: OUT, sw: 9 }); txt(c, label, x + w / 2 - 2, y - 32, label.length > 2 ? 62 : 78, '#ffe89a');
      txt(c, label, x + w / 2, y - 30, 78, 'rgba(245,197,66,.55)');
    } }];
  },
  ulta(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2;
    return [{ bb: [x - 10, y - 54, w + 20, h + 60], sortY: y + h, draw(c) {
      if (p.v === 'chair') {
        // Upside-down Ulta-Pulta armchair: backrest on floor, four legs pointing UP!
        box(c, x + 2, y - 18, w - 4, h + 14, 9, '#b3123f', 2.5, GOLD);
        box(c, x + 6, y - 10, w - 12, h - 2, 5, '#ff7a1a', 0);
        for (const lx of [x + 8, x + w - 8]) {
          line(c, [lx, y - 18, lx, y - 42], '#fff7e6', 5);
          ell(c, lx, y - 44, 4, 3, GOLD, 1.5);
        }
      } else {
        // Upside-down Ulta-Pulta glowing lamp
        box(c, cx - 14, y + h - 10, 28, 10, 4, '#24202e', 2, GOLD);
        line(c, [cx, y + h - 10, cx, y - 24], GOLD, 4);
        poly(c, [cx - 18, y - 44, cx + 18, y - 44, cx + 10, y - 18, cx - 10, y - 18], '#ffe14a', 2.5);
      }
    } }];
  },
  cchair(p, theme) {
    const [x, y, w, h] = p.r, cx = x + w / 2, mar = theme === 'marathi';
    return [{ bb: [x - 16, y - 84, w + 32, h + 92], sortY: y + 1, draw(c) {
      box(c, x + 2, y - 76, w - 4, 100, [30, 30, 8, 8], mar ? '#7b1430' : '#7b1fa2', 3, mar ? GOLD : OUT);
      box(c, x + 9, y - 68, w - 18, 84, [24, 24, 6, 6], mar ? '#b3123f' : '#9c3fc4', 0);
      c.fillStyle = 'rgba(0,0,0,.18)'; for (const [dx, dy] of [[-10, -40], [10, -40], [0, -22], [-10, -4], [10, -4]]) { c.beginPath(); c.arc(cx + dx, y + dy, 2.4, 0, TAU); c.fill(); }
      drawEye(c, cx, y - 60, 7);
      if (mar) drawPowerKey(c, cx, y - 34, 0.42, 0);
      box(c, x - 6, y + 4, w + 12, h, 9, mar ? '#8f133b' : '#9c27b0', 2.5, mar ? GOLD : OUT);
      box(c, x - 12, y - 10, 15, h + 14, 7, GOLD); box(c, x + w - 3, y - 10, 15, h + 14, 7, GOLD);
    } }];
  },
  sinks(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 6, y - 16, w + 12, h + 22], sortY: y + 1, draw(c) {
      box(c, x - 2, y + 10, w + 4, h - 8, 5, mar ? '#c99e56' : '#e3a9c8', 2.5, mar ? GOLD : OUT);
      box(c, x - 4, y - 10, w + 8, 26, 7, mar ? '#fff6eb' : '#fff');
      for (const dx of [34, 100, 166]) {
        ell(c, x + dx, y + 3, mar ? 20 : 22, mar ? 10 : 8.5, mar ? '#fff' : '#d9f4ff', 2, 0, mar ? GOLD : OUT);
        if (mar) ell(c, x + dx, y + 3, 14, 6, '#d9f4ff', 0);
        line(c, [x + dx, y - 7, x + dx, y - 14, x + dx + 8, y - 14], GOLD, 3.5);
      }
    } }];
  },
  telephone(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2;
    return [{ bb: [x - 10, y - 56, w + 20, h + 62], sortY: y + h, draw(c) {
      box(c, x + 6, y - 14, w - 12, h + 12, 5, '#4a1b33', 2.5, GOLD);
      box(c, x + 2, y - 36, w - 4, 24, 6, '#b3123f', 2.5, GOLD);
      ell(c, cx, y - 24, 7, 7, '#fff7e6', 1.8);
      line(c, [cx - 13, y - 40, cx + 13, y - 40], '#d9a82a', 7);
      ell(c, cx - 14, y - 40, 5, 6, '#b3123f', 2); ell(c, cx + 14, y - 40, 5, 6, '#b3123f', 2);
      box(c, cx - 16, y - 58, 32, 13, 4, '#ffe14a', 1.8);
      txt(c, 'RING!', cx, y - 51.5, 9, OUT);
    } }];
  },
  chimps(p, theme) {
    if (theme === 'marathi') return [];
    const [x, y, w, h] = p.r;
    const chimp = (c, cx, f) => {
      const top = y + 14;
      limb(c, cx - 4 * f, top + 36, cx - 6 * f, top, 6, '#6b4a3a'); limb(c, cx + 9 * f, top + 44, cx + 19 * f, top + 62, 6, '#6b4a3a');
      limb(c, cx - 5, top + 58, cx - 13, top + 70, 6, '#6b4a3a'); limb(c, cx + 5, top + 58, cx + 12, top + 72, 6, '#6b4a3a');
      ell(c, cx, top + 46, 13, 16, '#6b4a3a'); ell(c, cx + 1 * f, top + 50, 7, 9, '#a8795c', 0);
      ell(c, cx - 2 * f, top + 24, 4.5, 5, '#e8c4a0', 2); ell(c, cx + 18 * f, top + 24, 4.5, 5, '#e8c4a0', 2);
      ell(c, cx + 8 * f, top + 24, 11.5, 11, '#6b4a3a'); ell(c, cx + 9 * f, top + 27, 8, 7.5, '#e8c4a0', 0);
      ell(c, cx + 5.5 * f, top + 24, 1.6, 1.9, OUT, 0); ell(c, cx + 12.5 * f, top + 24, 1.6, 1.9, OUT, 0);
      c.strokeStyle = OUT; c.lineWidth = 1.6; c.beginPath(); c.arc(cx + 9 * f, top + 28.5, 4, 0.2, Math.PI - 0.2); c.stroke();
    };
    return [{ bb: [x, y, w, h], sortY: y + h - 29, draw(c) {
      c.strokeStyle = OUT; c.lineWidth = 7; c.lineCap = 'round'; c.beginPath(); c.moveTo(x + 4, y + 10); c.quadraticCurveTo(x + w / 2, y + 22, x + w - 4, y + 10); c.stroke();
      c.strokeStyle = '#3fb04f'; c.lineWidth = 4; c.stroke();
      chimp(c, x + 152, 1); chimp(c, x + 268, -1);
    } }];
  },
  ringmaster(p, theme) {
    const cx = p.r[0] + p.r[2] / 2, by = p.r[1] + p.r[3] - 4;
    if (theme === 'kannada') {
      // Eiffel Tower replica spanning the One World main entrance
      return [{ bb: [cx - 120, by - 312, 240, 320], sortY: by + 1, fade: 1, draw(c) {
        poly(c, [cx - 72, by, cx - 22, by - 140, cx + 22, by - 140, cx + 72, by], null, 6, '#8a6b32');
        poly(c, [cx - 32, by - 140, cx - 10, by - 260, cx + 10, by - 260, cx + 32, by - 140], null, 5, '#c7a454');
        box(c, cx - 44, by - 148, 88, 14, 3, '#c7a454', 2);
        box(c, cx - 24, by - 264, 48, 10, 3, '#ffe14a', 2);
        line(c, [cx, by - 264, cx, by - 306], '#ffe14a', 5);
        ell(c, cx, by - 308, 7, 7, '#39c6e8', 2);
        txt(c, 'PARIS · ONE WORLD', cx, by - 154, 11, '#fff', { stroke: OUT, sw: 3 });
      } }];
    }
    if (theme === 'telugu') {
      // Grand Dasavatharam Royal Palace Dome Archway over the entrance
      return [{ bb: [cx - 150, by - 270, 300, 280], sortY: by + 1, fade: 1, draw(c) {
        box(c, cx - 110, by - 140, 22, 140, 4, '#6e1b63', 3, GOLD);
        box(c, cx + 88, by - 140, 22, 140, 4, '#6e1b63', 3, GOLD);
        box(c, cx - 122, by - 160, 244, 24, 6, '#b82d6f', 3, GOLD);
        ell(c, cx, by - 160, 62, 56, '#e05297', 3, 0, GOLD);
        ell(c, cx, by - 160, 40, 36, '#ffe14a', 2);
        poly(c, [cx - 10, by - 216, cx, by - 252, cx + 10, by - 216], GOLD, 2);
        txt(c, 'DASAVATHARAM', cx, by - 148, 15, '#ffe14a', { stroke: OUT, sw: 3 });
      } }];
    }
    if (theme === 'marathi') {
      // 900 Daara Golden Gateway + Giant Winged Power Key Monument over the main entrance
      return [{ bb: [cx - 150, by - 318, 300, 326], sortY: by + 1, fade: 1, draw(c) {
        const dcols = ['#ffe14a', '#39c6e8', '#ff7a1a'];
        for (const s of [-1, 1]) {
          const px = cx + s * 62;
          box(c, px - 18, by - 210, 36, 202, 8, '#7a1230', 3, GOLD);
          box(c, px - 22, by - 224, 44, 20, 6, GOLD, 2.5);
          box(c, px - 22, by - 22, 44, 22, 6, GOLD, 2.5);
          [-172, -122, -72].forEach((dy, k) => drawArchDoor(c, px - 11, by + dy, 22, 36, dcols[k], GOLD, true));
        }
        // ornate golden arch & crest
        box(c, cx - 96, by - 252, 192, 42, 12, '#b3123f', 3, GOLD);
        txt(c, '900 DAARA', cx, by - 230, 26, '#ffe14a', { stroke: OUT, sw: 5 });
        // winged emblem + giant Power Key standing atop the arch
        for (const s of [-1, 1]) poly(c, [cx + s * 20, by - 278, cx + s * 58, by - 296, cx + s * 46, by - 266], '#ffe89a', 2);
        drawPowerKey(c, cx - 10, by - 282, 1.35, 0);
      } }];
    }
    return [{ bb: [cx - 150, by - 312, 300, 320], sortY: by + 1, fade: 1, draw(c) {
      for (const s of [-1, 1]) {
        const fx = cx + s * 55;
        const leg = [fx - 13, by - 12, fx + 13, by - 12, cx + s * 34, by - 104, cx + s * 2, by - 104];
        poly(c, leg, '#fff7e6', 0); c.save(); c.beginPath(); c.moveTo(leg[0], leg[1]); for (let i = 2; i < 8; i += 2) c.lineTo(leg[i], leg[i + 1]); c.closePath(); c.clip();
        c.strokeStyle = '#e3173e'; c.lineWidth = 6; for (let k = -40; k < 80; k += 14) { c.beginPath(); c.moveTo(fx + k - s * 46, by - 110); c.lineTo(fx + k, by - 8); c.stroke(); }
        c.restore(); poly(c, leg, null, 3);
        box(c, fx - 18, by - 18, 36, 20, 8, '#1a1029', 3);
      }
      // coat
      limb(c, cx - 30, by - 176, cx - 104, by - 204, 20, '#d81e3f'); limb(c, cx + 30, by - 176, cx + 104, by - 204, 20, '#d81e3f');
      ell(c, cx - 112, by - 208, 14, 14, '#fff', 3); ell(c, cx + 112, by - 208, 14, 14, '#fff', 3);
      line(c, [cx + 116, by - 214, cx + 134, by - 276], OUT, 7); line(c, [cx + 116, by - 214, cx + 134, by - 276], GOLD, 3.5); ell(c, cx + 135, by - 280, 6, 6, '#e3173e', 2);
      box(c, cx - 40, by - 196, 80, 104, 18, '#d81e3f', 3);
      poly(c, [cx - 13, by - 196, cx + 13, by - 196, cx, by - 150], '#fff7e6', 2.5);
      poly(c, [cx - 12, by - 190, cx, by - 184, cx - 12, by - 177], '#8a4fd0', 2); poly(c, [cx + 12, by - 190, cx, by - 184, cx + 12, by - 177], '#8a4fd0', 2);
      for (const yy of [-150, -132, -114]) { ell(c, cx - 14, by + yy, 4, 4, GOLD, 1.5); ell(c, cx + 14, by + yy, 4, 4, GOLD, 1.5); line(c, [cx - 14, by + yy, cx + 14, by + yy], GOLD, 2); }
      box(c, cx - 42, by - 104, 84, 12, 4, GOLD, 2.5);
      // head
      for (const s of [-1, 1]) { ell(c, cx + s * 27, by - 216, 11, 13, '#ff7a1a', 2.5); ell(c, cx + s * 33, by - 204, 8, 9, '#ff7a1a', 2.5); }
      ell(c, cx, by - 218, 27, 27, '#ffe2c4', 3);
      ell(c, cx - 14, by - 208, 6, 4, 'rgba(255,90,120,.4)', 0); ell(c, cx + 14, by - 208, 6, 4, 'rgba(255,90,120,.4)', 0);
      ell(c, cx - 9, by - 224, 5, 6, '#fff', 2); ell(c, cx + 9, by - 224, 5, 6, '#fff', 2); ell(c, cx - 8, by - 223, 2.2, 2.8, OUT, 0); ell(c, cx + 10, by - 223, 2.2, 2.8, OUT, 0);
      c.strokeStyle = OUT; c.lineWidth = 3.5; c.lineCap = 'round';
      c.beginPath(); c.moveTo(cx, by - 211); c.quadraticCurveTo(cx - 14, by - 204, cx - 24, by - 214); c.moveTo(cx, by - 211); c.quadraticCurveTo(cx + 14, by - 204, cx + 24, by - 214); c.stroke();
      c.beginPath(); c.arc(cx, by - 208, 11, 0.25, Math.PI - 0.25); c.closePath(); c.fillStyle = '#fff'; c.fill(); c.lineWidth = 2; c.stroke();
      // mad hatter top hat
      ell(c, cx, by - 240, 42, 10, '#2a1d4e', 3);
      poly(c, [cx - 25, by - 242, cx + 25, by - 242, cx + 34, by - 298, cx - 34, by - 298], '#3b2a6b', 3);
      poly(c, [cx - 26.5, by - 252, cx + 26.5, by - 252, cx + 28.5, by - 264, cx - 28.5, by - 264], '#ff6fae', 2);
      ell(c, cx, by - 298, 34, 8, '#4d3a86', 3);
      c.save(); c.translate(cx + 20, by - 268); c.rotate(0.3); box(c, -9, -12, 18, 22, 2, '#fff7e6', 2); txt(c, '20', 0, 0, 13, OUT); c.restore();
    } }];
  },
  gorilla(p, theme) {
    const cx = p.r[0] + p.r[2] / 2, wy = 1016;
    if (theme === 'marathi') {
      // Giant Dhol & Saffron Toran stand overlooking the Aangan
      return [{ bb: [cx - 80, wy - 126, 160, 196], sortY: wy + 5, fade: 1, draw(c) {
        for (let i = 0; i < 6; i++) flower(c, cx - 45 + i * 18, wy - 74 + (i % 2) * 5, 6, i % 2 ? '#ff7a1a' : '#ffe14a');
        box(c, cx - 44, wy - 64, 88, 66, 16, '#b3123f', 3, GOLD);
        ell(c, cx - 42, wy - 31, 12, 33, '#fff7e6', 2.5);
        ell(c, cx + 42, wy - 31, 12, 33, '#fff7e6', 2.5);
        c.strokeStyle = GOLD; c.lineWidth = 2.5;
        for (const dx of [-26, -8, 10, 28]) { c.beginPath(); c.moveTo(cx + dx, wy - 62); c.lineTo(cx + dx - 12, wy); c.stroke(); }
        line(c, [cx - 18, wy - 86, cx + 22, wy - 60], '#5a3a22', 6);
        line(c, [cx + 18, wy - 86, cx - 22, wy - 60], '#5a3a22', 6);
        txt(c, 'DHOL', cx, wy - 31, 20, '#ffe14a', { stroke: OUT, sw: 4 });
      } }];
    }
    return [{ bb: [cx - 80, wy - 126, 160, 196], sortY: wy + 5, fade: 1, draw(c) {
      limb(c, cx - 40, wy - 56, cx - 54, wy + 34, 19, '#4a4458'); limb(c, cx + 40, wy - 56, cx + 54, wy + 34, 19, '#4a4458');
      ell(c, cx - 54, wy + 42, 13, 11, '#35303f'); ell(c, cx + 54, wy + 42, 13, 11, '#35303f');
      ell(c, cx, wy - 38, 48, 42, '#4a4458', 3); ell(c, cx, wy - 28, 28, 26, '#6b6480', 0);
      ell(c, cx - 26, wy + 2, 14, 9, '#35303f'); ell(c, cx + 26, wy + 2, 14, 9, '#35303f');
      ell(c, cx, wy - 88, 28, 26, '#4a4458', 3); ell(c, cx, wy - 82, 19, 17, '#8d86a0', 2);
      line(c, [cx - 18, wy - 94, cx + 18, wy - 94], '#35303f', 6);
      ell(c, cx - 8, wy - 88, 3.4, 3.4, '#ffe14a', 1.5); ell(c, cx + 8, wy - 88, 3.4, 3.4, '#ffe14a', 1.5); ell(c, cx - 8, wy - 88, 1.4, 1.4, OUT, 0); ell(c, cx + 8, wy - 88, 1.4, 1.4, OUT, 0);
      ell(c, cx - 3.5, wy - 79, 1.8, 1.4, OUT, 0); ell(c, cx + 3.5, wy - 79, 1.8, 1.4, OUT, 0);
      line(c, [cx - 9, wy - 71, cx + 9, wy - 71], OUT, 2.2);
      ell(c, cx, wy - 114, 9, 6, '#4a4458', 2.5);
    } }];
  },
  tap(p) {
    const [x, y] = p.r, cx = x + 25, by = y + 22;
    return [{ bb: [x - 12, y - 130, 150, 190], sortY: y + 30, draw(c) {
      box(c, x + 2, by - 6, 46, 16, 6, '#d9a82a'); box(c, cx - 11, by - 102, 22, 100, 7, GOLD);
      c.lineCap = 'round'; c.lineJoin = 'round';
      c.beginPath(); c.moveTo(cx, by - 94); c.lineTo(cx + 38, by - 94); c.quadraticCurveTo(cx + 52, by - 94, cx + 52, by - 74);
      c.strokeStyle = OUT; c.lineWidth = 26; c.stroke(); c.strokeStyle = GOLD; c.lineWidth = 20; c.stroke();
      c.strokeStyle = '#ffe89a'; c.lineWidth = 4; c.beginPath(); c.moveTo(cx - 2, by - 100); c.lineTo(cx + 36, by - 100); c.stroke();
      box(c, cx - 4, by - 122, 8, 22, 2, GOLD); box(c, cx - 24, by - 130, 48, 11, 5, '#e3173e'); ell(c, cx, by - 125, 6, 6, '#fff', 2);
      const cols = ['#ff6fae', '#fff', '#ffe14a', '#b78cf5', '#ff8a1f'], rnd = rng(5);
      for (let i = 0; i < 20; i++) { const k = i / 19; flower(c, cx + 52 + (rnd() - 0.5) * (8 + k * 46), by - 62 + k * 88, 6 + rnd() * 3, cols[i % 5]); }
    } }];
  },
  key_fountain(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2, by = y + h;
    return [{ bb: [x - 16, y - 110, w + 32, h + 118], sortY: by, draw(c) {
      ell(c, cx, by - 12, w / 2 + 8, 15, '#e6d3b3', 2.5, 0, GOLD);
      ell(c, cx, by - 14, w / 2, 10, '#4fd4f0', 1.8);
      box(c, cx - 8, by - 68, 16, 54, 4, '#c79a40', 2);
      drawPowerKey(c, cx, by - 82, 0.85, -1.57);
      c.strokeStyle = '#9be3f2'; c.lineWidth = 2.5; c.lineCap = 'round';
      for (const s of [-1, 1]) {
        c.beginPath(); c.moveTo(cx + s * 6, by - 62); c.quadraticCurveTo(cx + s * 24, by - 46, cx + s * 18, by - 16); c.stroke();
      }
    } }];
  },
  lounger(p) {
    const [x, y, w, h] = p.r;
    return [{ bb: [x - 6, y - 16, w + 12, h + 22], sortY: y + 1, draw(c) {
      box(c, x, y - 8, w, h + 10, 10, '#8a5a3c', 2.5, GOLD);
      box(c, x + 5, y - 2, w - 10, h - 4, 7, '#fff4de', 2);
      c.fillStyle = '#ff9d3c'; for (let yy = y + 18; yy < y + h - 14; yy += 18) c.fillRect(x + 7, yy, w - 14, 7);
      box(c, x + 9, y + 3, w - 18, 14, 6, '#b3123f', 1.8, GOLD);
      box(c, x + 10, y + h - 22, w - 20, 14, 4, '#f5c542', 1.5);
    } }];
  },
  shark(p, theme) {
    const [x, y] = p.r; // facing the shallow end, jaws open (or Giant Lotus / World Buoy)
    if (theme === 'kannada') {
      const cx = x + 48, cy = y + 32;
      return [{ bb: [x - 46, y - 98, 176, 200], sortY: y + 82, draw(c) {
        ell(c, cx, cy + 28, 52, 18, '#133a5c', 3, 0, GOLD);
        ell(c, cx, cy + 4, 34, 34, '#2f7de1', 3, 0, GOLD);
        ell(c, cx - 10, cy - 4, 12, 10, '#39d98a', 0);
        ell(c, cx + 12, cy + 10, 13, 8, '#39d98a', 0);
        c.strokeStyle = 'rgba(255,255,255,.85)'; c.lineWidth = 4; c.beginPath(); c.ellipse(cx, cy + 36, 62, 12, 0, 0, TAU); c.stroke();
      } }];
    }
    if (theme === 'marathi' || theme === 'telugu') {
      const cx = x + 48, cy = y + 32;
      return [{ bb: [x - 46, y - 98, 176, 200], sortY: y + 82, draw(c) {
        ell(c, cx, cy + 30, 68, 22, '#2fae5f', 3);
        ell(c, cx, cy + 28, 52, 15, '#4ccf5a', 0);
        for (const a of [-0.9, -0.45, 0, 0.45, 0.9]) {
          c.save(); c.translate(cx, cy + 16); c.rotate(a);
          ell(c, 0, -24, 16, 30, '#ff6fae', 2.5);
          ell(c, 0, -24, 9, 20, '#ff9bc7', 0);
          c.restore();
        }
        ell(c, cx, cy + 8, 18, 12, GOLD, 2.5);
        c.strokeStyle = 'rgba(255,255,255,.85)'; c.lineWidth = 4; c.beginPath(); c.ellipse(cx, cy + 36, 74, 14, 0, 0, TAU); c.stroke();
      } }];
    }
    return [{ bb: [x - 46, y - 98, 176, 200], sortY: y + 82, draw(c) {
      poly(c, [x + 82, y - 38, x + 108, y - 88, x + 116, y - 20], '#5f7d95', 3);
      c.beginPath(); c.moveTo(x + 112, y + 84); c.quadraticCurveTo(x + 120, y - 16, x + 72, y - 44); c.quadraticCurveTo(x + 22, y - 72, x - 24, y - 46);
      c.lineTo(x + 24, y + 8); c.lineTo(x - 18, y + 52); c.quadraticCurveTo(x + 2, y + 84, x + 52, y + 86); c.closePath();
      c.fillStyle = '#7d9cb5'; c.fill(); c.strokeStyle = OUT; c.lineWidth = 3; c.stroke();
      poly(c, [x + 24, y + 8, x - 18, y + 52, x + 6, y + 80, x + 70, y + 86, x + 74, y + 34], '#e9f3f8', 0);
      poly(c, [x - 22, y - 44, x + 26, y + 8, x - 16, y + 50, x + 2, y + 30, x + 4, y - 8], '#b3123f', 2.5);
      c.fillStyle = '#fff'; c.strokeStyle = OUT; c.lineWidth = 1.4;
      for (let i = 0; i < 5; i++) { const k = i / 5, ax = x - 20 + k * 44, ay = y - 42 + k * 48; c.beginPath(); c.moveTo(ax, ay); c.lineTo(ax + 9, ay + 9.6); c.lineTo(ax - 1, ay + 14); c.closePath(); c.fill(); c.stroke(); }
      for (let i = 0; i < 4; i++) { const k = i / 4, ax = x - 15 + k * 38, ay = y + 49 - k * 38; c.beginPath(); c.moveTo(ax, ay); c.lineTo(ax + 9.5, ay - 9.5); c.lineTo(ax + 1, ay - 13); c.closePath(); c.fill(); c.stroke(); }
      ell(c, x + 64, y - 16, 7, 7, '#fff', 2); ell(c, x + 62, y - 15, 3, 3.6, OUT, 0);
      line(c, [x + 56, y - 30, x + 72, y - 30], OUT, 3);
      for (const dx of [86, 94, 102]) line(c, [x + dx, y + 8, x + dx - 3, y + 30], '#5f7d95', 2.5);
      c.strokeStyle = 'rgba(255,255,255,.85)'; c.lineWidth = 5; c.beginPath(); c.ellipse(x + 50, y + 88, 70, 11, 0, 0, TAU); c.stroke();
    } }];
  },
  tree(p, theme) {
    const [x, y, w, h] = p.r, cx = x + w / 2, mar = theme === 'marathi';
    return [
      { bb: [cx - 80, y - 116, 160, 196], sortY: y + 1, draw(c) {
        ell(c, cx, y + 42, 72, 30, mar ? '#e09145' : '#d9a25f', 3, 0, mar ? GOLD : OUT);
        ell(c, cx, y + 38, 50, 19, mar ? '#b86e2d' : '#b98148', 0);
        poly(c, [cx - 22, y - 110, cx + 22, y - 110, cx + 30, y + 40, cx - 30, y + 40], '#8a5a3c', 3);
        c.strokeStyle = '#6b422a'; c.lineWidth = 2; for (const dx of [-10, 4, 14]) { c.beginPath(); c.moveTo(cx + dx, y - 100); c.lineTo(cx + dx * 1.2, y + 30); c.stroke(); }
        if (mar) {
          // Pimpal / Banyan aerial roots & marigold temple garland (NO snake)
          for (const dx of [-34, -24, 24, 34]) line(c, [cx + dx * 0.7, y - 92, cx + dx, y + 18], '#7a4d32', 4);
          for (let i = 0; i < 5; i++) flower(c, cx - 20 + i * 10, y - 12 + (i % 2) * 3, 5, i % 2 ? '#ff7a1a' : '#ffe14a');
        } else {
          for (let i = 0; i < 4; i++) { const yy = y - 84 + i * 27, wd = 23 + i * 1.6; poly(c, [cx - wd - 3, yy + 15, cx + wd + 3, yy, cx + wd + 3, yy + 12, cx - wd - 3, yy + 27], '#5ec24a', 2.5); c.fillStyle = '#ffe14a'; for (const k of [-0.5, 0, 0.5]) { c.beginPath(); c.arc(cx + k * wd * 1.3, yy + 13.5 - k * 15, 2.6, 0, TAU); c.fill(); } }
          line(c, [cx + 24, y - 82, cx + 40, y - 90], OUT, 15); line(c, [cx + 24, y - 82, cx + 40, y - 90], '#5ec24a', 10);
          ell(c, cx + 46, y - 92, 15, 10.5, '#5ec24a', 2.5, -0.3); ell(c, cx + 49, y - 96, 3.4, 3.4, '#ffe14a', 1.5); ell(c, cx + 50, y - 96, 1.3, 1.6, OUT, 0);
          line(c, [cx + 59, y - 94, cx + 70, y - 97, cx + 76, y - 102], '#e3173e', 2.2); line(c, [cx + 70, y - 97, cx + 77, y - 94], '#e3173e', 2.2);
        }
      } },
      { bb: [cx - 124, y - 262, 248, 190], sortY: y + h + 1, fade: 1, draw(c) {
        const puff = [[0, -150, 64], [-62, -124, 46], [62, -124, 46], [-32, -192, 46], [36, -196, 46]];
        c.fillStyle = OUT; for (const [dx, dy, r] of puff) { c.beginPath(); c.arc(cx + dx, y + dy, r + 3, 0, TAU); c.fill(); }
        c.fillStyle = '#3fa34d'; for (const [dx, dy, r] of puff) { c.beginPath(); c.arc(cx + dx, y + dy, r, 0, TAU); c.fill(); }
        c.fillStyle = '#58bf63'; for (const [dx, dy, r] of puff) { c.beginPath(); c.arc(cx + dx - r * 0.2, y + dy - r * 0.25, r * 0.6, 0, TAU); c.fill(); }
        for (const [dx, dy] of [[-70, -140], [-20, -210], [40, -170], [80, -120], [0, -120], [-44, -108]]) flower(c, cx + dx, y + dy, 7, mar ? '#ffe14a' : '#ff8fc0');
      } },
    ];
  },
  bag(p) {
    const [x, y, w, h] = p.r;
    return [{ bb: [x - 14, y - 124, 100, 154], sortY: y + h, draw(c) {
      // only the stand is baked; the bag itself swings (see makeBag)
      box(c, x - 8, y + 6, w + 16, 18, 6, '#44506a'); box(c, x + 14, y - 114, 10, 126, 3, '#8892a6'); box(c, x + 14, y - 116, 54, 9, 3, '#8892a6');
    } }];
  },
  gym(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2;
    return [{ bb: [x - 14, y - 56, w + 28, h + 64], sortY: y + h, draw(c) {
      // outdoor gym bench & barbell rack
      box(c, x + 12, y - 8, w - 24, h, 8, '#2b2140', 2.5);
      box(c, x + 18, y - 4, w - 36, h - 10, 6, '#ff7a1a', 2);
      for (const rx of [x + 22, x + w - 22]) line(c, [rx, y - 6, rx, y - 42], '#8892a6', 5);
      line(c, [x - 4, y - 38, x + w + 4, y - 38], '#d8e0eb', 5);
      for (const px of [x - 2, x + 5, x + w - 5, x + w + 2]) box(c, px - 3, y - 50, 6, 24, 2, '#f5c542', 1.8);
      txt(c, 'GYM', cx, y + 14, 11, '#fff', { stroke: OUT, sw: 3 });
    } }];
  },
  keystatue(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2, by = y + h;
    if (p.v === 'globe') {
      return [{ bb: [x - 24, y - 118, w + 48, h + 124], sortY: by, draw(c) {
        box(c, x, by - 26, w, 26, 6, '#133a5c', 2.5, GOLD);
        box(c, x + 6, by - 34, w - 12, 10, 4, '#fff4de', 2, GOLD);
        line(c, [cx, by - 34, cx, by - 50], GOLD, 6);
        ell(c, cx, by - 82, 34, 34, '#2f7de1', 3, 0, GOLD);
        ell(c, cx - 10, by - 88, 12, 10, '#39d98a', 0);
        ell(c, cx + 12, by - 74, 14, 9, '#39d98a', 0);
        c.strokeStyle = GOLD; c.lineWidth = 2.5; c.beginPath(); c.ellipse(cx, by - 82, 42, 12, -0.3, 0, TAU); c.stroke();
        txt(c, 'ONE WORLD', cx, by - 13, 10, '#ffe14a');
      } }];
    }
    if (p.v === 'palace') {
      return [{ bb: [x - 20, y - 108, w + 40, h + 116], sortY: by, draw(c) {
        box(c, x, by - 26, w, 26, 6, '#6e1b63', 2.5, GOLD);
        box(c, x + 6, by - 34, w - 12, 10, 4, '#fff4de', 2, GOLD);
        poly(c, [cx - 26, by - 34, cx, by - 96, cx + 26, by - 34], '#b82d6f', 2.5, GOLD);
        ell(c, cx, by - 64, 11, 11, '#ffe14a', 2);
        txt(c, 'BBT10', cx, by - 13, 10, '#ffe14a');
      } }];
    }
    return [{ bb: [x - 20, y - 108, w + 40, h + 116], sortY: by, draw(c) {
      box(c, x, by - 26, w, 26, 6, '#7a1230', 2.5, GOLD);
      box(c, x + 6, by - 34, w - 12, 10, 4, '#fff4de', 2, GOLD);
      for (const s of [-1, 1]) poly(c, [cx + s * 10, by - 58, cx + s * 42, by - 84, cx + s * 32, by - 48], '#ffe89a', 2);
      box(c, cx - 16, by - 72, 32, 30, 6, GOLD, 2.5);
      c.strokeStyle = GOLD; c.lineWidth = 5; c.beginPath(); c.arc(cx, by - 72, 11, Math.PI, TAU); c.stroke();
      drawKeyhole(c, cx, by - 57, 6.5, '#1a1029');
      drawPowerKey(c, cx, by - 96, 0.72, -0.3);
    } }];
  },
  chess(p, theme) {
    const [x, y, w, h] = p.r, cx = x + w / 2, by = y + h, dark = p.v === 'pawn', mar = theme === 'marathi';
    const col = dark ? (mar ? '#7a1230' : '#3b2a6b') : '#fff7e6', hi = dark ? (mar ? '#b3123f' : '#5a47a0') : '#fff';
    return [{ bb: [x - 12, by - 110, w + 24, 116], sortY: by, draw(c) {
      ell(c, cx, by - 7, w / 2 + 5, 9, col);
      if (p.v === 'pawn') { poly(c, [cx - 11, by - 9, cx + 11, by - 9, cx + 5, by - 38, cx - 5, by - 38], col); ell(c, cx, by - 38, 10, 4.5, col); ell(c, cx, by - 50, 11, 11, col); ell(c, cx - 3, by - 54, 3.5, 3.5, hi, 0); }
      else if (p.v === 'king') { poly(c, [cx - 14, by - 9, cx + 14, by - 9, cx + 7, by - 64, cx - 7, by - 64], col); ell(c, cx, by - 64, 13, 5.5, col); poly(c, [cx - 11, by - 68, cx - 14, by - 86, cx - 5, by - 78, cx, by - 90, cx + 5, by - 78, cx + 14, by - 86, cx + 11, by - 68], GOLD); line(c, [cx, by - 90, cx, by - 104], OUT, 5); line(c, [cx - 6, by - 98, cx + 6, by - 98], OUT, 5); line(c, [cx, by - 90, cx, by - 104], GOLD, 2); line(c, [cx - 6, by - 98, cx + 6, by - 98], GOLD, 2); }
      else { poly(c, [cx - 12, by - 9, cx + 12, by - 9, cx + 8, by - 34, cx - 8, by - 34], col); poly(c, [cx - 10, by - 32, cx - 6, by - 60, cx + 4, by - 72, cx + 18, by - 58, cx + 22, by - 44, cx + 10, by - 42, cx + 10, by - 32], col); poly(c, [cx - 2, by - 70, cx + 2, by - 82, cx + 8, by - 68], col); ell(c, cx + 8, by - 58, 2.2, 2.2, OUT, 0); line(c, [cx - 7, by - 58, cx - 10, by - 44], dark ? hi : '#c9bfa8', 3); }
    } }];
  },
  gmush(p) {
    const [x, y, w, h] = p.r, cx = x + w / 2;
    return [{ bb: [cx - 60, y - 96, 120, h + 100], sortY: y + h, draw(c) {
      box(c, cx - 12, y - 48, 24, h + 46, 10, '#fff3dc');
      c.beginPath(); c.ellipse(cx, y - 44, 54, 44, 0, Math.PI, TAU); c.closePath(); c.fillStyle = x < 1000 ? '#e3173e' : '#8a4fd0'; c.fill(); c.strokeStyle = OUT; c.lineWidth = 3; c.stroke();
      c.fillStyle = '#fff'; for (const [dx, dy, r] of [[-28, -58, 8], [6, -70, 10], [32, -54, 6.5], [-8, -50, 5]]) { c.beginPath(); c.arc(cx + dx, y + dy, r, 0, TAU); c.fill(); }
      ell(c, cx - 4, y - 22, 2, 2.6, OUT, 0); ell(c, cx + 5, y - 22, 2, 2.6, OUT, 0); c.strokeStyle = OUT; c.lineWidth = 1.8; c.beginPath(); c.arc(cx + 0.5, y - 16, 4, 0.2, Math.PI - 0.2); c.stroke();
    } }];
  },
  tvunit(p, theme) {
    const [x, y, w, h] = p.r, mar = theme === 'marathi';
    return [{ bb: [x - 4, y - 10, w + 8, h + 16], sortY: y + h, draw(c) {
      box(c, x, y - 6, w, h + 8, 6, mar ? '#5c1430' : '#3b2a6b', 2.5, mar ? GOLD : OUT);
      for (let i = 0; i < 4; i++) {
        box(c, x + 6 + i * 48, y - 1, 44, h - 2, 4, mar ? '#8f133b' : '#4d3a86', 2);
        ell(c, x + 28 + i * 48, y + h / 2 - 2, 2.6, 2.6, GOLD, 0);
      }
    } }];
  },
};

// Wall above the "Drink Me" / "Shortcut" mini door, drawn over anyone crawling through it.
function makeMini(world, theme = 'hindi') {
  const mar = theme === 'marathi';
  const meta = THEME_META[theme] || THEME_META.hindi;
  const wallCol = (PALETTES[theme] || STYLE).kitchen.wall;
  const md = world.doors.find((d) => d.mini);
  const [mx, my, mw, mh] = md ? md.r : [2290, 320, 44, 110];
  const bx = mx - 8, by = my - 4, bw = mw + 16;
  return { bb: [bx, by, bw, 64], sortY: my + mh + 1, draw(c) {
    c.fillStyle = meta.rim; c.fillRect(bx + 2, by + 2, bw - 4, 23);
    const g = c.createLinearGradient(0, by + 24, 0, by + 114); g.addColorStop(0, shade(wallCol, -0.32)); g.addColorStop(1, wallCol);
    c.fillStyle = g; c.fillRect(bx + 2, by + 24, bw - 4, 36); c.fillStyle = shade(wallCol, 0.3); c.fillRect(bx + 2, by + 24, bw - 4, 6);
    box(c, bx + 2, by + 56, bw - 4, 7, 3, GOLD, 2);
    box(c, bx + 9, by + 35, bw - 18, 16, 4, '#fff7e6', 1.6); txt(c, mar ? 'SHORTCUT' : 'DRINK ME', mx + mw / 2, by + 43.5, mar ? 8.5 : 10, OUT);
  } };
}

// The punching bag hangs from its stand on a damped pendulum, so it can be hit.
function makeBag(p, theme = 'hindi') {
  const [x, y, , h] = p.r, mar = theme === 'marathi';
  const meta = THEME_META[theme] || THEME_META.hindi;
  return {
    px: x + 56, py: y - 107, sortY: y + h + 0.05, ang: 0, vel: 0, squash: 0,
    hit(dir, power = 1) {   // dir: +1 knocks it to the right, -1 to the left
      this.vel = Math.max(-9, Math.min(9, this.vel - dir * 4.6 * power));
      this.squash = 1;
    },
    update(dt) {
      this.vel += (-40 * this.ang - 1.7 * this.vel) * dt;
      this.ang = Math.max(-1.15, Math.min(1.15, this.ang + this.vel * dt));
      this.squash = Math.max(0, this.squash - dt * 6);
    },
    visible(vx, vy, vw, vh) { return this.px + 110 > vx && this.px - 110 < vx + vw && this.py + 110 > vy && this.py - 20 < vy + vh; },
    draw(c) {
      c.save(); c.translate(this.px, this.py); c.rotate(this.ang); c.lineJoin = 'round';
      line(c, [0, 0, 0, 15], OUT, 2.5);
      const s = this.squash * 0.12;
      c.translate(0, 15); c.scale(1 + s, 1 - s * 0.6);
      box(c, -15, 0, 30, 76, 13, meta.bagCol, 3); box(c, -15, 16, 30, 8, 0, mar ? GOLD : '#fff', 0); txt(c, meta.bag, 0, 42, meta.bag.length > 2 ? 11 : 14, '#fff');
      c.restore();
    },
  };
}

export class House {
  constructor(world, cast, theme = 'hindi') {
    this.world = world;
    this.theme = theme;
    this.eyes = getEyes(world, theme);
    const tv = world.props.find((p) => p.k === 'tvunit');
    this.tvX = tv ? tv.r[0] + tv.r[2] / 2 : 1570;
    const coarse = matchMedia('(pointer: coarse)').matches || document.documentElement.classList.contains('mobile');
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    // Floor layer: one big canvas, kept under ~11M pixels for phones.
    this.fs = coarse ? 1 : dpr > 1.2 ? 1.5 : 1;
    const fl = document.createElement('canvas');
    fl.width = world.w * this.fs; fl.height = world.h * this.fs;
    const fc = fl.getContext('2d'); fc.scale(this.fs, this.fs);
    drawStatic(fc, world, cast, theme, this.eyes);
    this.floor = fl;

    const ps = coarse ? 1.5 : 2;
    this.sprites = [];
    for (const p of world.props) for (const L of (KINDS[p.k] ? KINDS[p.k](p, theme) : [])) this.sprites.push(this.bake(L, ps));
    this.sprites.push(this.bake(makeMini(world, theme), ps));
    this.sprites.sort((a, b) => a.sortY - b.sortY);
    const bag = world.props.find((p) => p.k === 'bag');
    this.bag = bag ? makeBag(bag, theme) : null;
    LEDS.length = 0;
    for (const r of world.rooms) if (r.id !== 'garden') { const [x, y, w] = r.r; LEDS.push([x + 15, y - world.face + 13], [x + w - 15, y - world.face + 13]); }
    for (const [px, py] of [[112, 1122], [2528, 1122], [112, 1712], [2528, 1712]]) LEDS.push([px, py - 7]);
    this.mini = world.doors.find((d) => d.mini).r;
  }

  bake(L, ps) {
    const [x, y, w, h] = L.bb, cv = document.createElement('canvas');
    cv.width = Math.ceil(w * ps); cv.height = Math.ceil(h * ps);
    const c = cv.getContext('2d'); c.scale(ps, ps); c.translate(-x, -y); c.lineJoin = 'round';
    L.draw(c);
    return { x, y, w, h, sortY: L.sortY, fade: !!L.fade, img: cv };
  }

  drawFloor(c, vx, vy, vw, vh) {
    const W = this.world, s = this.fs;
    const x0 = Math.max(0, Math.floor(vx)), y0 = Math.max(0, Math.floor(vy));
    const x1 = Math.min(W.w, Math.ceil(vx + vw)), y1 = Math.min(W.h, Math.ceil(vy + vh));
    if (x1 <= x0 || y1 <= y0) return;
    c.drawImage(this.floor, x0 * s, y0 * s, (x1 - x0) * s, (y1 - y0) * s, x0, y0, x1 - x0, y1 - y0);
  }

  // Cheap per-frame animation on top of the floor layer.
  drawLive(c, t, px, py, board) {
    const [wx, wy, ww, wh] = this.world.water;
    c.save(); c.beginPath(); c.roundRect(wx, wy, ww, wh, 60); c.clip();
    c.strokeStyle = 'rgba(255,255,255,.4)'; c.lineWidth = 3; c.lineCap = 'round';
    for (let k = 0; k < 6; k++) {
      const y0 = wy + 34 + k * 46, off = ((t * 26 + k * 70) % 140);
      for (let x = wx - 140 + off; x < wx + ww; x += 140) {
        c.beginPath(); c.moveTo(x, y0); c.quadraticCurveTo(x + 16, y0 - 7 + Math.sin(t * 2 + k) * 3, x + 34, y0); c.quadraticCurveTo(x + 50, y0 + 7, x + 66, y0); c.stroke();
      }
    }
    c.restore();
    for (const [i, e] of this.eyes.entries()) {
      const dx = px - e.x, dy = py - e.y, d = Math.hypot(dx, dy) || 1;
      const lid = ((t * 0.7 + i * 1.3) % 5) < 0.14 ? 0.12 : 1;
      drawEye(c, e.x, e.y, e.r, (dx / d) * Math.min(1, d / 160), (dy / d) * Math.min(1, d / 160), lid);
    }
    // living room TV: live TRP ratings
    const tx0 = this.tvX - 116;
    c.save(); c.beginPath(); c.rect(tx0, 350, 232, 66); c.clip();
    const meta = THEME_META[this.theme] || THEME_META.hindi;
    const g = c.createLinearGradient(tx0, 0, tx0 + 232, 0);
    g.addColorStop(0, meta.tvA); g.addColorStop(1, meta.tvB);
    c.fillStyle = g; c.fillRect(tx0, 350, 232, 66);
    txt(c, meta.tv, this.tvX, 360, 13, '#ffe14a');
    board.slice(0, 3).forEach((s, i) => txt(c, s, this.tvX, 376 + i * 13.5, 12, '#fff', { font: BODY, weight: 700 }));
    c.fillStyle = 'rgba(255,255,255,.07)'; c.fillRect(tx0, 350 + ((t * 30) % 66), 232, 5);
    c.restore();
    for (const [i, [lx, ly]] of LEDS.entries()) if ((t * 1.4 + i * 0.37) % 2 < 1) { c.fillStyle = '#ff2d4a'; c.beginPath(); c.arc(lx, ly, 2.6, 0, TAU); c.fill(); }
  }
}
