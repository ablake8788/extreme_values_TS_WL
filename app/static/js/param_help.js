/*
 * param_help.js - plain-language help on step 3 "Statistical calc parameters" (every user, TS and WL):
 *   - a notice at the top: what these settings are for, what "periods" means, defaults, and that
 *     the results are statistical signals to check before acting;
 *   - one line under each group heading and under each setting; hovering a setting shows what
 *     raising / lowering it does and the typical range.
 * Source: info_main/Statistical_calc_parameters/Statistical calc parameters descriptor.xlsx.
 */
(function () {
  'use strict';
  if (window.__paramHelp) return;
  window.__paramHelp = true;

  const HELP = {
    baselineMethod: ['How "normal" is worked out for each reading (the band a reading is compared with).',
      'Rolling Mean/Std suits most data; EWMA suits slowly drifting signals; Percentile and IQR suit skewed data or data with outliers; MAD suits noisy data; Same weekday & time ignores regular schedules (start-ups, setbacks).'],
    window: ['How many past readings define "normal" (the memory of the baseline).',
      'Higher: smoother baseline, slow drifts show up, fewer false alarms. Lower: follows the data closely, more sensitive to short spikes. Typical 20-96 (96 = 24 h of 15-min data).'],
    ewmaAlpha: ['EWMA method only: how fast the baseline follows new readings.',
      'Higher (towards 1): reacts faster, fewer flags. Lower: smoother and slower, more flags during drifts. Typical 0.05-0.3.'],
    kE: ['How far from normal (in standard deviations) a reading must be to count as Extreme.',
      'The main sensitivity setting. Higher: fewer, bigger extremes. Lower: more flags, including normal variation. Typical 2-3.'],
    kP: ['Lower bar that keeps an event open once it has started, so it is not split into pieces.',
      'Must be below K_E. Higher: events end sooner (more, shorter events). Lower: events last longer. Typical 1-1.5.'],
    percentileP: ['Percentile method only: the share of readings at each end treated as unusual.',
      'Higher: narrower normal band, more flags (0.05 flags about 10%). Lower: only the most extreme readings. Typical 0.01-0.05.'],
    kIqr: ['IQR method only: how wide the normal fences are around the middle half of the data.',
      'Higher: wider fences, fewer flags. Lower: tighter fences, more flags. 1.5 = usual outliers, 3 = far outliers.'],
    nP: ['How many readings in a row an event must last to be called Persistent.',
      'Separates lasting conditions from one-off spikes. Higher: only longer events. Lower: short events count too. Typical 3-8.'],
    nM: ['How many readings in a row (together with K_M) make a Confirmed Shift - a real change in operating level.',
      'Should be at least N_P. Higher: confirmed shifts are rarer and longer. Lower: shorter events are confirmed. Typical 7-24.'],
    kM: ['How large, on average, a long event must be to be a Confirmed Shift.',
      'Higher: only strong lasting deviations. Lower: weak but long deviations are confirmed too. Typical 1-2.'],
    nExit: ['How many normal readings in a row close an event.',
      'Tolerance for noise. Higher: a brief return to normal does not end the event. Lower: the event closes at once. Typical 1-4.'],
    rocWindow: ['Change channel: over how many readings the speed of change is measured.',
      '1 = reading to reading, the most sensitive to jumps. Higher: slower, smoothed changes; single jumps are diluted.'],
    rocBaselineWindow: ['Change channel: how many past readings define a normal speed of change.',
      'Higher: normal speed judged over a longer history, more stable. Lower: adapts quickly. Typical 20-96.'],
    rocK: ['Change channel: how unusual a change must be to count as an Abnormal Change.',
      'Higher: fewer, bigger abnormal changes. Lower: more flagged. Typical 2-3.'],
    frequencyWindow: ['Change channel: how many recent readings are looked at when counting repeated abnormal changes.',
      'Repeats suggest instability (hunting, cycling). Higher: repeats counted over a longer span. Lower: only tight clusters count.'],
    frequencyMinCount: ['How many abnormal changes within that span make a Material Change.',
      'Filters out single random jumps. Higher: needs more repeats. 1 = every abnormal change is material.'],
    maxGapMinutes: ['Removes a reading that comes after a long silence (e.g. a meter that was offline), so the gap does not look like an event.',
      'Removed readings are left out of every calculation, result and report. 0 = off.'],
    aiScore: ['A second opinion from a machine-learning model: 0 = ordinary, 1 = very unusual, for every reading.',
      'Shown as a column, red diamonds on the chart and a section in the reports. It does not change the rule-based results.'],
    wMagnitude: ['Share of the materiality score that comes from how big the deviation is.',
      'The three weights should add up to 1. Higher: big spikes rank higher.'],
    wDuration: ['Share of the materiality score that comes from how long the event lasted.',
      'Higher: long events rank higher.'],
    wFrequency: ['Share of the materiality score that comes from how often abnormal changes repeat.',
      'Higher: repeating behaviour ranks higher.'],
  };
  const GROUPS = {
    'Baseline method': 'Defines the normal range every reading is compared with.',
    'Extreme thresholds': 'How far outside normal a reading must be to be flagged.',
    'Persistence / materiality': 'Turns single flags into events and decides which events are lasting or a real shift.',
    'Change / Rate-of-Change': 'Looks at how fast the value moves (jumps, fast ramps), whatever its level.',
  };

  function css() {
    const st = document.createElement('style');
    st.textContent = `
      #paramsPanel .ph-note { margin: 0 0 14px; padding: 12px 14px; border: 1px solid #d8e3f0; border-left: 4px solid #2f6fed;
        border-radius: 6px; background: #f5f8fd; color: #334155; font-size: 13.5px; line-height: 1.5; }
      #paramsPanel .ph-note b { color: #1f2a33; }
      #paramsPanel .ph-note ul { margin: 6px 0 0 18px; padding: 0; } #paramsPanel .ph-note li { margin: 2px 0; }
      #paramsPanel .group-title { color: var(--accent2, #7c3aed) !important; }   /* section headings: the same colour as "Advanced: ..." */
      #paramsPanel .controls label { font-weight: 700 !important; color: #1f2a33 !important; }   /* setting names: bold */
      #paramsPanel .ph-group { margin: -4px 0 8px; color: #5d6975; font-size: 12.5px; }
      #paramsPanel .ph-help { display: block; margin-top: 4px; color: #5d6975; font-size: 12px; line-height: 1.35; font-weight: 400; }
      #paramsPanel .ph-help .ph-i { display: inline-block; width: 15px; height: 15px; border-radius: 50%; background: #e4ebf5; color: #2f6fed;
        font: 700 10.5px/15px Arial, sans-serif; text-align: center; margin-left: 4px; cursor: help; vertical-align: 1px; }`;
    document.head.appendChild(st);
  }

  function build() {
    const panel = document.getElementById('paramsPanel');
    if (!panel || panel.querySelector('.ph-note')) return;
    css();
    const note = document.createElement('div');
    note.className = 'ph-note';
    note.setAttribute('role', 'note');
    note.innerHTML = `<b>What these settings are for.</b> They decide which readings are flagged as unusual
      (Extreme), how flags become events (Persistent, Confirmed Shift), which fast movements count as abnormal
      changes, and how events are ranked (materiality score). They do not change your data.
      <ul>
        <li><b>The defaults are a good starting point</b> for most building data; change them only when the results show too many or too few flags.</li>
        <li><b>Periods = readings</b> (rows of data): with 15-minute data, 4 periods = 1 hour and 96 = 24 hours.</li>
        <li><b>The settings used are recorded</b> with every run, saved history and report, so results can be explained and repeated.</li>
        <li><b>Please note:</b> the results are statistical indicators that point to readings worth a closer look. They are not an
          engineering diagnosis; check the site and equipment before acting on them.</li>
      </ul>
      <span style="color:#5d6975">Hover <span class="ph-help" style="display:inline"><span class="ph-i">i</span></span> under a setting for what raising or lowering it does.</span>`;
    const h2 = panel.querySelector(':scope > h2');
    (h2 ? h2.nextSibling : panel.firstChild) ? panel.insertBefore(note, h2 ? h2.nextSibling : panel.firstChild) : panel.appendChild(note);

    panel.querySelectorAll('.group-title').forEach((g) => {
      const key = Object.keys(GROUPS).find((k) => g.textContent.trim().startsWith(k));
      if (!key || g.nextElementSibling?.classList.contains('ph-group')) return;
      const p = document.createElement('div');
      p.className = 'ph-group';
      p.textContent = GROUPS[key];
      g.after(p);
    });
    const sum = panel.querySelector('details > summary');
    if (sum && !sum.querySelector('.ph-help')) {
      const p = document.createElement('span');
      p.className = 'ph-help';
      p.textContent = 'Ranks events by significance (0-1): magnitude + duration + frequency. The three weights should add up to 1.';
      sum.appendChild(p);
    }
    Object.entries(HELP).forEach(([id, [short, more]]) => {
      const el = document.getElementById(id);
      if (!el || !el.parentElement || el.parentElement.querySelector('.ph-help')) return;
      const h = document.createElement('span');
      h.className = 'ph-help';
      h.textContent = short + ' ';
      const i = document.createElement('span');
      i.className = 'ph-i';
      i.textContent = 'i';
      i.title = more;
      i.setAttribute('aria-label', more);
      h.appendChild(i);
      el.parentElement.appendChild(h);
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', build); else build();
})();
