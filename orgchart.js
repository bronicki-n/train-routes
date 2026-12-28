/* Log Editor: the org chart (27 Dec 2026): who holds which job, the bodyguards, who had which number on a trip. The page, its forms and what they mean are the engine's
   (orgchart.py), in the owner's private repository and shared with the Mac; here is only the frame. It is built once and a change puts in only the parts that differ. */
'use strict';
const OG = {put: {}, line: Promise.resolve(), can: null};
const canOrg = () => { if (OG.can === null && more) try { OG.can = !!(more.has_org && J('has_org')); } catch { return false; } return !!OG.can; };
document.head.insertAdjacentHTML('beforeend', `<style id="og_css"></style><style>#v-org,#oc_dlg{--oc-in:var(--plat);--oc-bg:var(--plat);--oc-h:40px}#oc_dlg{--oc-in:var(--bg)}body.desk #v-org,body.desk #oc_dlg{--oc-h:32px}#v-org{max-width:1500px}</style>`);
VIEWS.org = () => {
  const d = J('org_page'), box = $('#v-org');
  if (!$('#og_chart')) {
    OG.put = {}; $('#og_css').textContent = d.css; if (!window.__ocOn) (0, eval)(d.js);
    box.innerHTML = `<div class="oc-in" id="og"><div id="og_chart"></div><div id="og_guards"></div>${d.head}<div class="oc-w"><div id="og_turns"></div></div><div id="og_more"></div></div>`;
    $('#og').addEventListener('oc', e => { const what = JSON.parse(e.detail); wyDo(OG, 'org', {what}, ok => { if (!ok) { OG.put = {}; if (!box.hidden) VIEWS.org(); } }); });
  }
  for (const k in d.parts) wySet(OG.put, 'og', k, d.parts[k]);
};
