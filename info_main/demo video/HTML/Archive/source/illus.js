/* illus.js - vector illustrations shared by the demo page and the video (no images, no network). */
(function (root) {
  'use strict';
  const F0 = 3, NF = 20;                                     // floors 3..22
  const X0 = 196, W = 168, DX = 58, DY = 30, TOP = 92, BOT = 392;
  const RH = (BOT - TOP) / NF;

  function windowXY(floor, unit) {                           // centre of a front window (unit 1..6)
    const row = F0 + NF - 1 - floor;                         // top row = floor 22
    return [X0 + 9 + (unit - 1) * 26 + 10, TOP + row * RH + RH / 2];
  }

  function tower(o = {}) {
    const id = o.id || 'tw';
    const t = o.t == null ? 0 : o.t;                         // animation phase (seconds), 0 = still
    const pins = o.pins !== false, cards = o.cards !== false;
    const lit = new Set(o.lit || ['17-3', '19-4', '8-4', '14-3', '15-2', '6-5', '11-1']);
    let s = `<svg class="tower" viewBox="0 0 560 470" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Harbor Point Tower with leak and temperature sensors">
<defs>
 <linearGradient id="${id}f" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#e4ecf7"/></linearGradient>
 <linearGradient id="${id}s" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#c3d0e3"/><stop offset="1" stop-color="#d8e2ef"/></linearGradient>
 <linearGradient id="${id}g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#b9cff2"/><stop offset="1" stop-color="#8fb0e6"/></linearGradient>
 <linearGradient id="${id}r" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#2f6fed"/><stop offset="1" stop-color="#38bdf8"/></linearGradient>
 <radialGradient id="${id}h" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#dbe7ff"/><stop offset="1" stop-color="#dbe7ff" stop-opacity="0"/></radialGradient>
 <filter id="${id}d" x="-20%" y="-20%" width="140%" height="160%"><feDropShadow dx="0" dy="6" stdDeviation="8" flood-color="#142033" flood-opacity=".14"/></filter>
</defs>
<circle cx="285" cy="235" r="230" fill="url(#${id}h)"/>
<ellipse cx="300" cy="420" rx="210" ry="30" fill="#dfe8f5"/>
<path d="M120 420 L480 420" stroke="#cfdbea" stroke-width="2" stroke-dasharray="2 10" stroke-linecap="round"/>`;
    // side face and front face
    s += `<path d="M${X0 + W} ${TOP - 18} l${DX} ${-DY} V${BOT + 10 - DY} l${-DX} ${DY + 0} z" fill="url(#${id}s)"/>`;
    s += `<rect x="${X0}" y="${TOP - 18}" width="${W}" height="${BOT - TOP + 28}" fill="url(#${id}f)"/>`;
    s += `<path d="M${X0} ${TOP - 18} l${DX} ${-DY} h${W} l${-DX} ${DY} z" fill="#eef3fa"/>`;
    // rooftop air handler
    const ax = X0 + 34, ay = TOP - 46;
    s += `<path d="M${ax} ${ay} h70 v28 h-70z" fill="#ffffff" stroke="#c9d6e6"/><path d="M${ax + 70} ${ay} l22 -12 v28 l-22 12z" fill="#c9d6e6"/><path d="M${ax} ${ay} l22 -12 h70 l-22 12z" fill="#eef3fa"/>`;
    const spin = (t * 240) % 360;
    for (const cx of [ax + 18, ax + 46]) s += `<circle cx="${cx}" cy="${ay + 14}" r="9" fill="#e8eef7" stroke="#b7c6db"/><path d="M${cx} ${ay + 6} v16 M${cx - 8} ${ay + 14} h16" stroke="#8ea2bd" stroke-width="2" transform="rotate(${spin} ${cx} ${ay + 14})"/>`;
    // windows
    for (let f = F0; f < F0 + NF; f++) {
      for (let u = 1; u <= 6; u++) {
        const [cx, cy] = windowXY(f, u);
        const on = lit.has(`${f}-${u}`);
        s += `<rect x="${cx - 9}" y="${cy - RH / 2 + 3}" width="18" height="${RH - 6}" rx="1.5" fill="${on ? '#ffe8b8' : `url(#${id}g)`}" opacity="${on ? 1 : 0.85}"/>`;
      }
      const row = F0 + NF - 1 - f, y = TOP + row * RH;
      for (let k = 0; k < 3; k++) {
        const x = X0 + W + 8 + k * 17, yy = y + 3 - (8 + k * 17) * DY / DX;
        s += `<path d="M${x} ${yy + 2} l12 ${-12 * DY / DX} v${RH - 6} l-12 ${12 * DY / DX} z" fill="#a9bfe2" opacity=".75"/>`;
      }
    }
    // lobby
    s += `<rect x="${X0}" y="${BOT}" width="${W}" height="12" fill="#cfdaea"/><rect x="${X0 + 62}" y="${BOT - 8}" width="44" height="20" fill="#9fb7dd"/>`;
    s += `<g fill="#bcd3c4"><circle cx="160" cy="405" r="13"/><circle cx="178" cy="410" r="9"/><circle cx="455" cy="398" r="12"/></g>`;
    if (pins) {
      const pulse = (ph) => { const k = ((t + ph) % 1.6) / 1.6; return `r="${10 + k * 16}" opacity="${(1 - k) * 0.45}"`; };
      const drop = (x, y, c, ph, big) => `<g><circle cx="${x}" cy="${y}" ${pulse(ph)} fill="${c}"/><circle cx="${x}" cy="${y}" r="${big ? 11 : 9}" fill="${c}" stroke="#fff" stroke-width="2.5"/>
        <path d="M${x} ${y - 5.5} c3 4 4.5 5.6 4.5 7.6 a4.5 4.5 0 0 1 -9 0 c0 -2 1.5 -3.6 4.5 -7.6z" fill="#fff"/></g>`;
      const [ax1, ay1] = windowXY(17, 3), [bx, by] = windowXY(8, 4), [cx2, cy2] = windowXY(12, 6);
      s += drop(ax1, ay1, '#d9861c', 0, true) + drop(bx, by, '#2f6fed', 0.5) + drop(cx2, cy2, '#2f6fed', 1.0);
      const tx = ax + 92, ty = ay - 18;                                   // thermometer on the air handler
      s += `<circle cx="${tx}" cy="${ty}" ${pulse(0.3)} fill="#0f766e"/><circle cx="${tx}" cy="${ty}" r="11" fill="#0f766e" stroke="#fff" stroke-width="2.5"/>
        <path d="M${tx} ${ty - 6} v7" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/><circle cx="${tx}" cy="${ty + 3}" r="3" fill="#fff"/>`;
    }
    if (cards) {
      // temperature card (top left)
      s += `<g filter="url(#${id}d)"><rect x="8" y="40" width="168" height="92" rx="12" fill="#fff"/></g>
        <text x="22" y="62" font-size="11" font-weight="600" fill="#5d6975">AHU-2 supply air</text>
        <path d="M22 108 C40 106 52 110 66 107 S88 104 96 106" fill="none" stroke="#9aaec8" stroke-width="2"/>
        <path d="M96 106 L102 86 C114 84 128 88 140 85 S156 84 162 86" fill="none" stroke="url(#${id}r)" stroke-width="2.4"/>
        <circle cx="102" cy="86" r="4" fill="#d9861c" stroke="#fff" stroke-width="1.5"/>
        <text x="22" y="124" font-size="10.5" font-weight="600" fill="#2f6fed">Confirmed shift +3.6 °F</text>`;
      // leak card (bottom right)
      s += `<g filter="url(#${id}d)"><rect x="392" y="300" width="160" height="78" rx="12" fill="#fff"/></g>
        <circle cx="410" cy="322" r="6" fill="#d9861c"/>
        <text x="422" y="326" font-size="11" font-weight="700" fill="#142033">Leak alert</text>
        <text x="406" y="346" font-size="10.5" fill="#5d6975">1703-bath · 42 min</text>
        <text x="406" y="364" font-size="10.5" font-weight="600" fill="#c9372c">66 alerts this year</text>`;
    }
    return s + '</svg>';
  }

  root.TAIllus = { tower, windowXY };
  if (typeof module !== 'undefined') module.exports = root.TAIllus;
})(typeof globalThis !== 'undefined' ? globalThis : this);
