#!/usr/bin/env python3
"""Version line + "Buscar actualización" button + sound-mode diagnostic in Progreso.

Why (6 Dec 2026): after the clean-audio update the user still heard snippets and
couldn't tell whether their phone had updated. Now Progreso shows:
  Versión <APP_BUILD> · Sonido: cortes exactos | modo antiguo
and a button that asks the service worker for an update and reloads once the new
version is active. Voice.mode is set by playCut ('cut') or by the old seek player
('seek'), so a phone where decoding fails shows "modo antiguo".

Safe to re-run. Usage: python3 tools/patch_ver.py . [build-label]
Bump the label with every published update (second argument), e.g. 2026-12-07.
"""
import os, re, sys
ROOT = sys.argv[1] if len(sys.argv) > 1 else '.'
BUILD = sys.argv[2] if len(sys.argv) > 2 else '2026-12-06'
p = os.path.join(ROOT, 'index.html'); s = open(p, encoding='utf-8').read()

if 'const APP_BUILD' not in s:
    a = "const IS_APP = typeof STANDALONE !== 'undefined' && STANDALONE;\n"
    assert s.count(a) == 1
    s = s.replace(a, a + f"const APP_BUILD = '{BUILD}';\n" + """async function checkUpdate(btn) {
  const say = t => { if (btn && btn.isConnected) btn.textContent = t; };
  try {
    const reg = await navigator.serviceWorker.getRegistration(); if (!reg) { say('Sin conexión al servicio'); return; }
    say('Buscando…'); await reg.update();
    const w = reg.installing || reg.waiting;
    if (!w) { say('Ya tienes la última versión'); return; }
    say('Descargando…');
    await new Promise(res => { if (w.state === 'activated') return res(); w.addEventListener('statechange', () => { if (w.state === 'activated' || w.state === 'redundant') res(); }); setTimeout(res, 120000); });
    location.reload();
  } catch (e) { say('No se pudo comprobar (¿sin internet?)'); }
}
""")
    # version line under the offline status
    b = """${IS_APP ? '<div class="sync cloud" id="offline"></div>' : ''}"""
    assert s.count(b) == 1
    s = s.replace(b, b + """${IS_APP ? '<div class="sync" id="ver"></div><button class="btn ghost" id="updbtn" style="margin-top:6px">Buscar actualización</button>' : ''}""")
    c = "  const o = $('#offline'); if (o && IS_APP) offlineStatus().then(t => { if (o.isConnected) o.innerHTML = t; });\n"
    assert s.count(c) == 1
    s = s.replace(c, c + """  const vr = $('#ver'); if (vr) vr.textContent = `Versión ${APP_BUILD} · Sonido: ${Voice.mode === 'seek' ? 'modo antiguo' : Voice.mode === 'cut' ? 'cortes exactos' : 'aún sin probar'}`;
  const ub = $('#updbtn'); if (ub && !ub.onclick) ub.onclick = () => checkUpdate(ub);
""")
    # sound mode
    d = "    if (cu) { try { await this.playCut(cu, slow, my, dur); return; } catch (e) { if (my !== this.tok) return; } }\n"
    assert s.count(d) == 1
    s = s.replace(d, "    if (cu) { try { await this.playCut(cu, slow, my, dur); this.mode = 'cut'; return; } catch (e) { if (my !== this.tok) return; } }\n    this.mode = 'seek';\n")
    e = "cuts: {}, cutOrder: [], dec: null,"
    assert s.count(e) == 1
    s = s.replace(e, e + " mode: '',")
    print('patched')
else:
    s = re.sub(r"const APP_BUILD = '[^']*';", f"const APP_BUILD = '{BUILD}';", s); print('build label set to', BUILD)
open(p, 'w', encoding='utf-8').write(s)
