/*
 * water_leak.js - the three Water Leak (WL) tabs:
 *
 *   WL Analysis | WL History | WL Utility
 *
 * The tab buttons are made by history.js (next to Analysis | History | Utility); history.js
 * calls TAL_waterLeak.build(tab) the first time a WL tab is opened. Each tab gets its own
 * panel (#wlAnalysisPanel, #wlHistoryPanel, #wlUtilityPanel); history.js hides the rest of the
 * page while a WL tab is open, the same way as for History and Utility.
 *
 * WL Analysis is the Analysis page in water leak mode (/wl, wl_mode.js) in a frame: upload a water
 * leak incident file, choose the site / sensor group / sensor, set the parameters, run the
 * analysis, results, Generate report & chart - everything the Analysis tab has, with its own
 * data (the TS Analysis tab keeps its own file and results). The frame is as tall as its page.
 * WL History is the TS History page for water leak runs only (/wl?view=history), in a frame the same way.
 * WL Utility (/wl?view=utility, wl_utility.js): check an export and download its readings / incidents.
 */
(function () {
  'use strict';
  if (window.TAL_waterLeak) return;

  const PAGES = {
    wl_analysis: {
      id: 'wlAnalysisPanel',
      title: 'Water leak - Analysis',
      intro: 'Upload a water leak incident file: each sensor\'s leaks become one reading per time step ' +
        '(leak minutes, incidents), analyzed like the TS Analysis tab.',
      frame: '/wl',
    },
    wl_history: {
      id: 'wlHistoryPanel',
      title: 'Water leak - History',
      intro: 'Water leak analyses saved with Save to history on WL Analysis: choose the run date, site and sensor, ' +
        'click a run (or check several), choose the report period, then Show report & chart.',
      frame: '/wl?view=history',
    },
    wl_utility: {
      id: 'wlUtilityPanel',
      title: 'Water leak - Utility',
      intro: 'Convert an upstream system\'s leak export into the water leak template (downstream) for WL Analysis, ' +
        'then check the file and download its readings or incident list.',
      frame: '/wl?view=utility',
    },
  };
  const built = {};

  function css() {
    if (document.getElementById('waterLeakCss')) return;
    const st = document.createElement('style');
    st.id = 'waterLeakCss';
    st.textContent = `
      .wl-panel .wl-intro { color: var(--ti-muted, #5d6975); margin: 0 0 12px; }
      .wl-panel .wl-frame { display: block; width: 100%; height: 900px; border: 0; background: transparent; overflow: hidden; }
      .wl-panel .wl-todo { font-size: 13.5px; padding: 10px 12px; border-radius: var(--ti-radius, 6px);
        background: #f3f7fc; border: 1px solid #d8e3f0; color: #3a4753; }
    `;
    document.head.appendChild(st);
  }

  function panelFor(tab) {
    const page = PAGES[tab];
    const main = document.querySelector('main');
    if (!page || !main) return null;
    let panel = document.getElementById(page.id);
    if (!panel) {
      panel = document.createElement('section');
      panel.className = 'panel wl-panel';
      panel.id = page.id;
      main.appendChild(panel);
    }
    return panel;
  }

  function build(tab) {
    const panel = panelFor(tab);
    if (!panel || built[tab]) return;
    built[tab] = true;
    css();
    const page = PAGES[tab];
    panel.innerHTML = `
      <h2>${page.title}</h2>
      <p class="wl-intro">${page.intro}</p>` +
      (page.frame ? `<iframe class="wl-frame" title="${page.title}" src="${page.frame}"></iframe>`
        : '<div class="wl-todo">This page is being built.</div>');
    const frame = panel.querySelector('iframe');
    if (frame) fitFrame(frame, tab);
  }

  // The frame is as tall as its page, so the whole tab scrolls as one page (no box with its
  // own scroll bar). Its dialogs and progress cards (fixed inside the frame) are kept in the
  // part of the frame that is on screen: --wl-top / --wl-h / --wl-bottom (see wl_mode.js).
  function fitFrame(frame, tab) {
    const update = () => {
      let doc;
      try { doc = frame.contentDocument; } catch (e) { return; }
      if (!doc || !doc.body || !frame.offsetParent) return;      // not loaded / tab not shown
      const h = Math.ceil(doc.body.scrollHeight);
      if (h && Math.abs(frame.offsetHeight - h) > 1) frame.style.height = h + 'px';
      const r = frame.getBoundingClientRect();
      const top = Math.max(0, -r.top);
      const bottom = Math.min(r.height, window.innerHeight - r.top);
      const root = doc.documentElement.style;
      root.setProperty('--wl-top', top + 'px');
      root.setProperty('--wl-h', Math.max(0, bottom - top) + 'px');
      root.setProperty('--wl-bottom', Math.max(0, r.height - bottom) + 'px');
    };
    let ro = null;
    frame.addEventListener('load', () => {
      update();
      try {
        if (ro) ro.disconnect();
        ro = new ResizeObserver(update);
        ro.observe(frame.contentDocument.body);
      } catch (e) { /* the timer below */ }
    });
    window.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    document.querySelectorAll(`#talTabs [data-tab="${tab}"]`).forEach((b) => b.addEventListener('click', () => requestAnimationFrame(update)));
    setInterval(update, 700);
  }

  // WL Utility's "Open in WL Analysis": show the WL Analysis tab and hand the converted file to its page
  async function openInWlAnalysis(payload) {
    if (window.TAL_history) window.TAL_history.show('wl_analysis'); else build('wl_analysis');
    const frame = document.querySelector('#wlAnalysisPanel iframe');
    if (!frame) throw new Error('The WL Analysis tab is not available.');
    for (let i = 0; i < 100; i++) {                       // wait until its page is ready (up to 20 s)
      const w = frame.contentWindow;
      if (w && w.document && w.document.readyState === 'complete' && typeof w.onDataLoaded === 'function') {
        w.TAL_SOURCE_LABEL = '';
        w.onDataLoaded(payload, w.document.getElementById('uploadStatus'));
        window.scrollTo({ top: 0 });
        return true;
      }
      await new Promise((r) => setTimeout(r, 200));
    }
    throw new Error('The WL Analysis page did not open in time - upload the saved file there.');
  }

  window.TAL_waterLeak = { build, pages: Object.keys(PAGES) };
  window.TAL_openInWlAnalysis = openInWlAnalysis;
})();
