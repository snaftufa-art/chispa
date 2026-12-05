#!/usr/bin/env python3
"""Clean clip playback: no snippets of the neighbouring line at the start or end.

Why: every line lives inside one long MP3 per unit. The player used to jump to the
line's position, play, and pause when currentTime passed the end (checked every
25 ms). On Android (Vanadium/Chrome) the jump and the pause are not exact: audio
already buffered from the old position plays first, and the pause comes late, so
a bit of the line before/after leaks in.

Fix:
  1. index.html: Voice.clipUrl() decodes the file once (22.05 kHz, one file kept
     in memory), cuts exactly this line (+0.1 s before, +0.12 s after, inside the
     0.45 s of silence between lines, with 4 ms fades) into a small WAV and plays
     that. The WAV holds nothing else, so nothing else can be heard. Slow mode
     still uses playbackRate with preservesPitch. The old seek player stays as a
     fallback if decoding fails.
  2. index.html: AUDIO manifest start/length re-measured from the real audio
     (the gaps between lines are digital silence). Most lines move by a few ms;
     grammar lines (ga1/ga2/gb1) by ~57 ms (MP3 encoder delay). Keys unchanged.
  3. sw.js: remove the git conflict markers left in by the Grabarme push (the
     service worker didn't parse, so phones never got that update).

Safe to re-run. Usage: python3 tools/patch_audio.py .
"""
import json, os, re, subprocess, sys
import numpy as np

ROOT = sys.argv[1] if len(sys.argv) > 1 else '.'
IDX = os.path.join(ROOT, 'index.html')
SW = os.path.join(ROOT, 'sw.js')
s = open(IDX, encoding='utf-8').read()

# ---------- 1. player ----------
MARK = 'async clipUrl(c, o)'
OLD_HEAD = "  async playClip(c, slow, my) {\n    const [fi, start, dur] = c, el = this.el, o = await this.blob(fi); if (my !== this.tok) return;\n"
NEW_HEAD = OLD_HEAD + """    // exact cut of this one line (no neighbours), see clipUrl
    const cu = await this.clipUrl(c, o).catch(() => null); if (my !== this.tok) return;
    if (cu) { try { await this.playCut(cu, slow, my, dur); return; } catch (e) { if (my !== this.tok) return; } }
"""
HELPERS = """  // Decode a whole audio file once (22.05 kHz mono, only the latest file is kept in memory).
  async decoded(fi, o) {
    if (this.dec && this.dec.fi === fi) return this.dec.buf;
    let buf = null;
    try {
      const OC = window.OfflineAudioContext || window.webkitOfflineAudioContext; if (!OC || !o.buf) return null;
      const ctx = new OC(1, 1, 22050);
      buf = await new Promise((res, rej) => { const p = ctx.decodeAudioData(o.buf.slice(0), res, rej); if (p && p.then) p.then(res, rej); });
    } catch (e) { buf = null; }
    this.dec = {fi, buf}; return buf;
  },
  // A small WAV with exactly one line: nothing before or after it can leak in.
  async clipUrl(c, o) {
    const key = c.join('|'); if (this.cuts[key]) return this.cuts[key];
    const buf = await this.decoded(c[0], o); if (!buf) return null;
    const sr = buf.sampleRate, d = buf.getChannelData(0), a = Math.max(0, Math.floor((c[1] - 0.1) * sr)), b = Math.min(d.length, Math.ceil((c[1] + c[2] + 0.12) * sr)), n = b - a;
    if (n < sr * 0.05) return null;
    const ab = new ArrayBuffer(44 + n * 2), v = new DataView(ab), str = (p, t) => { for (let i = 0; i < t.length; i++) v.setUint8(p + i, t.charCodeAt(i)); };
    str(0, 'RIFF'); v.setUint32(4, 36 + n * 2, true); str(8, 'WAVE'); str(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, sr, true); v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, 'data'); v.setUint32(40, n * 2, true);
    const fade = Math.floor(sr * 0.004);
    for (let i = 0; i < n; i++) { let x = d[a + i]; if (i < fade) x *= i / fade; else if (n - 1 - i < fade) x *= (n - 1 - i) / fade; v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, x)) * 32767, true); }
    const url = URL.createObjectURL(new Blob([ab], {type: 'audio/wav'}));
    this.cuts[key] = url; this.cutOrder.push(key);
    if (this.cutOrder.length > 60) { const k = this.cutOrder.shift(); try { URL.revokeObjectURL(this.cuts[k]); } catch (e) {} delete this.cuts[k]; }
    return url;
  },
  async playCut(url, slow, my, dur) {
    const el = this.el, rate = slow ? 0.72 : 1;
    this.cur = -1; el.src = url;
    await new Promise((res, rej) => { const t = setTimeout(rej, 8000); el.onloadedmetadata = () => { clearTimeout(t); res(); }; el.onerror = () => { clearTimeout(t); rej(); }; });
    if (my !== this.tok) return;
    el.defaultPlaybackRate = rate; el.playbackRate = rate; el.currentTime = 0; await el.play(); this.unlocked = true;
    await new Promise(res => {
      let done = false; const max = setTimeout(() => fin(), (dur + 0.3) / rate * 1000 + 1500);
      let iv = 0; const fin = () => { if (done) return; done = true; clearTimeout(max); clearInterval(iv); if (this.iv === iv) this.iv = 0; if (el.onended === fin) el.onended = null; res(); };
      el.onended = fin; iv = this.iv = setInterval(() => { if (my !== this.tok || el.paused || el.ended) fin(); }, 50);
    });
  },
"""
if MARK not in s:
    assert s.count(OLD_HEAD) == 1, 'playClip head not found'
    s = s.replace(OLD_HEAD, NEW_HEAD)
    s = s.replace("  async playClip(c, slow, my) {", HELPERS + "  async playClip(c, slow, my) {", 1)
    old_state = "blobs: {}, bufs: {}, tok: 0, cur: -1, iv: 0, node: null,"
    assert s.count(old_state) == 1
    s = s.replace(old_state, "blobs: {}, bufs: {}, tok: 0, cur: -1, iv: 0, node: null, cuts: {}, cutOrder: [], dec: null,")
    print('player patched')
else:
    print('player already patched')

# ---------- 2. timings ----------
m = re.search(r'const AUDIO = (\{.*?\});\n', s, re.S)
A = json.loads(m.group(1)); SR = 22050; W = 110
remap = {}
for fi, name in enumerate(A['f']):
    clips = sorted({(st, du) for f, st, du in A['c'].values() if f == fi})
    x = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'quiet', '-i', os.path.join(ROOT, 'audio', name + '.mp3'), '-f', 'f32le', '-ac', '1', '-ar', str(SR), '-'], capture_output=True).stdout, dtype=np.float32)
    n = len(x) // W; q = np.sqrt((x[:n * W].reshape(n, W) ** 2).mean(1)) < 2e-4
    runs, j = [], 0
    while j < n:
        if q[j]:
            k = j
            while k < n and q[k]: k += 1
            runs.append((j, k)); j = k
        else: j += 1
    for thr in (0.38, 0.33, 0.30, 0.25):
        sp, prev = [], 0
        for a, b in runs:
            if (b - a) * W / SR >= thr:
                if a > prev: sp.append((prev, a))
                prev = b
        if prev < n: sp.append((prev, n))
        sp = [t for t in sp if (t[1] - t[0]) * W / SR > 0.05]
        if len(sp) == len(clips): break
    if len(sp) != len(clips):
        print('  keep old timings for', name, len(sp), '!=', len(clips)); continue
    for (st, du), (a, b) in zip(clips, sp):
        lo = max(0, a * W - W); seg = np.abs(x[lo:b * W + W]) > 1e-3
        on = lo + int(np.argmax(seg)); off = lo + len(seg) - int(np.argmax(seg[::-1]))
        ns, nd = round(on / SR, 3), round((off - on) / SR, 3)
        if abs(ns - st) < 0.2 and abs(nd - du) < 0.3: remap[(fi, st, du)] = [ns, nd]
moved = 0
for k, (f, st, du) in A['c'].items():
    if (f, st, du) in remap and remap[(f, st, du)] != [st, du]: A['c'][k] = [f, *remap[(f, st, du)]]; moved += 1
s = s[:m.start()] + 'const AUDIO = ' + json.dumps(A, ensure_ascii=False, separators=(',', ':')) + ';\n' + s[m.end():]
print(f'timings: {moved} of {len(A["c"])} lines adjusted')
open(IDX, 'w', encoding='utf-8').write(s)

# ---------- 3. sw.js ----------
w = open(SW, encoding='utf-8').read()
if '<<<<<<<' in w:
    w = re.sub(r'<<<<<<< [^\n]*\n(.*?)=======\n.*?>>>>>>> [^\n]*\n', r'\1', w, flags=re.S)
    open(SW, 'w', encoding='utf-8').write(w); print('sw.js conflict markers removed')
