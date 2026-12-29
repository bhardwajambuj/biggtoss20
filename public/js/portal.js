// Portal script: draws the animated eye + host previews and shows live counts.

import { drawAvatar } from './avatar.js?v=editions-12';
import { drawEye } from './house.js?v=editions-12';

const $ = (s) => document.querySelector(s);

async function initPortal() {
  // Forward only the forced touch layout; invite codes and other params must not follow.
  if (new URLSearchParams(location.search).has('mobile')) {
    for (const a of document.querySelectorAll('#chooseHindi, #chooseMarathi, #chooseKannada, #chooseTelugu, [data-keep-touch]')) {
      a.href = `${a.pathname}?mobile=1`;
    }
  }

  const eye = $('#logoEye');
  if (eye) drawEye(eye.getContext('2d'), 110, 60, 42);

  const cards = [...document.querySelectorAll('[data-edition][data-cast-url]')];
  const renderPreview = (cv, host) => {
    if (!cv || !host) return;
    const c = cv.getContext('2d');
    c.clearRect(0, 0, cv.width, cv.height);
    c.save();
    c.translate(cv.width / 2, cv.height - 14);
    c.scale(2.15, 2.15);
    drawAvatar(c, host, { t: 1.4, f: 1, talk: true });
    c.restore();
  };

  try {
    await Promise.all(cards.map(async (card) => {
      const cast = await fetch(card.dataset.castUrl, { cache: 'no-cache' }).then((r) => r.json());
      renderPreview(card.querySelector('.edition-preview'), cast.host);
    }));
  } catch (e) { /* non-fatal preview error */ }

  const refreshLive = async () => {
    try {
      const res = await fetch('/api/editions');
      if (!res.ok) return;
      const data = await res.json();
      for (const card of cards) {
        const info = data[card.dataset.edition];
        const el = card.querySelector('.edition-live');
        if (!el || !info) continue;
        el.textContent = info.ready === false
          ? 'Not ready to play yet'
          : info.online > 0
          ? `${info.online} playing · ${info.houses} room${info.houses === 1 ? '' : 's'}`
          : 'Open & ready to play';
      }
    } catch (e) { /* ignore transient network error */ }
  };
  refreshLive();
  setInterval(refreshLive, 10000);
}

initPortal();
