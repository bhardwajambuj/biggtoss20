// Portal script: draws the animated eye + host previews and shows live counts.

import { drawAvatar } from './avatar.js?v=editions-7';
import { drawEye } from './house.js?v=editions-7';
import { setupNavMenu } from './nav-menu.js?v=editions-7';

const $ = (s) => document.querySelector(s);
setupNavMenu($('.portal-menu'));

async function initPortal() {
  // Forward only the forced touch layout; invite codes and other params must not follow.
  if (new URLSearchParams(location.search).has('mobile')) {
    for (const a of document.querySelectorAll('#chooseHindi, #chooseMarathi')) a.href = `${a.pathname}?mobile=1`;
  }

  const eye = $('#logoEye');
  if (eye) drawEye(eye.getContext('2d'), 110, 60, 42);

  try {
    const [hi, mr] = await Promise.all([
      fetch('/data/cast.json', { cache: 'no-cache' }).then((r) => r.json()),
      fetch('/data/marathi_cast.json', { cache: 'no-cache' }).then((r) => r.json()),
    ]);
    const renderPreview = (id, host) => {
      const cv = $(id);
      if (!cv || !host) return;
      const c = cv.getContext('2d');
      c.clearRect(0, 0, cv.width, cv.height);
      c.save();
      c.translate(cv.width / 2, cv.height - 14);
      c.scale(2.15, 2.15);
      drawAvatar(c, host, { t: 1.4, f: 1, talk: true });
      c.restore();
    };
    renderPreview('#previewHindi', hi.host);
    renderPreview('#previewMarathi', mr.host);
  } catch (e) { /* non-fatal preview error */ }

  const refreshLive = async () => {
    try {
      const res = await fetch('/api/editions');
      if (!res.ok) return;
      const data = await res.json();
      const upd = (id, info) => {
        const el = $(id);
        if (!el || !info) return;
        el.textContent = info.ready === false
          ? 'Not ready to play yet'
          : info.online > 0
          ? `${info.online} playing · ${info.houses} room${info.houses === 1 ? '' : 's'}`
          : 'Open & ready to play';
      };
      upd('#liveHindi', data.hindi);
      upd('#liveMarathi', data.marathi);
    } catch (e) { /* ignore transient network error */ }
  };
  refreshLive();
  setInterval(refreshLive, 10000);
}

initPortal();
