#!/usr/bin/env python3
"""Interactive NX1000 emulator in the browser: live screen + clickable camera buttons.

Runs emu_boot.py's emulator in a background thread and serves a small web page:
  http://localhost:8765/   screen (refreshes ~6x a second), buttons, mode dial, keyboard shortcuts, console
If the port is taken, the next free one is used. emulator/open.html finds the emulator on any of
ports 8765-8784, so a bookmark to that file keeps working whatever port was picked.

Usage: emulator/start.sh (sets everything up), or directly:
       .venv/bin/python emulator/tools/emu_gui.py [--port 8765] [--sd emulator/data/sd.img]
       [--flash emulator/data/flash_stock] [--image original-firmware/nx1000.bin]
       [--keep]   (write flash/SD changes back to the image files; default keeps them in memory)
       [--max-speed 1]  (cap camera time at real time; 0 = run as fast as the host allows)

Camera time is capped at real time. On busy screens the emulator can fall behind (roughly 0.5-1x);
boot to live view takes a few seconds.
"""
import argparse, collections, errno, io, json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import emu_boot as E
import buttons

HERE = os.path.dirname(os.path.abspath(__file__))
EMU_DIR = os.path.dirname(HERE)                       # emulator/
REPO = os.path.dirname(EMU_DIR)
PORTS = range(8765, 8785)                             # open.html looks for the emulator on these ports
# 1x1 PNG answered at /nx1000-emulator.png: open.html loads it as an image to find the running emulator
PING_PNG = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
                         '0000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082')

BLOCKS_PER_MS = 20_000            # emulator tick = 1 ms of camera time = 20,000 basic blocks


class Emulator:
    def __init__(self, a):
        class Args:
            tick = BLOCKS_PER_MS; timer_irq = 1; log = os.devnull; console = None; input = None
            interactive = False; max_exceptions = 50; poll_limit = 5000; onenand_id = 0x30
            call_at = None; screenshot = None; sd_size = 4 << 30; key = None; shot = None
            blocks = 10 ** 13
        Args.flash, Args.sd, Args.scratch = a.flash, a.sd, not a.keep
        Args.no_lens_release = a.no_lens_release
        image = open(a.image, 'rb').read()
        self.boot = E.Boot(image, Args)
        self.boot.emit = self.emit
        self.boot.periodic = self.safe_periodic
        self.queue = collections.deque()          # (key id, hold blocks) from the web thread
        self.lock = threading.Lock()
        self.png = None
        self.console = bytearray()
        self.started = time.time()
        self.ticks = 0
        self.rate = 0.0
        self._last = (time.time(), 0)
        self.held = set()
        self.max_speed = a.max_speed                 # camera seconds per real second (0 = as fast as possible)
        self.wall0 = None
        self.next_frame = 0

    # --- runs in the emulator thread -------------------------------------------------
    def emit(self, ch):
        if ch in (9, 10) or 32 <= ch < 127:
            self.console.append(ch)
            del self.console[:-6000]

    def safe_periodic(self):
        try:
            self.periodic()
        except Exception as e:                          # never let the GUI side stop the emulator
            print('gui hook error:', repr(e), file=sys.stderr, flush=True)

    def periodic(self):
        b = self.boot
        while self.queue:
            key, hold = self.queue.popleft()
            if key == 'dial':
                b.buttons.dial = hold
                b.keylog.append(f'blk#{b.icount} dial -> {buttons.DIAL_NAMES[hold]} ({hold})')
                continue
            if hold is None:                             # toggle a held key (shutter half press)
                if key in self.held:
                    self.held.discard(key); b.buttons.release(key); b.keylog.append(f'blk#{b.icount} release {key:#x}')
                else:
                    self.held.add(key); b.buttons.press(key); b.keylog.append(f'blk#{b.icount} hold {key:#x}')
                continue
            b.buttons.press(key)
            b.keylog.append(f'blk#{b.icount} press {buttons.NAMES.get(key, hex(key))}')
            b.events.append((b.icount + hold, 'release', key))
            b.events.sort(key=lambda e: e[0])
        now = time.time()
        if self.max_speed:                               # don't let camera time run ahead of the wall clock
            if self.wall0 is None:
                self.wall0 = now - b.icount / BLOCKS_PER_MS / 1000 / self.max_speed
            ahead = self.wall0 + b.icount / BLOCKS_PER_MS / 1000 / self.max_speed - now
            if ahead > 0.002:
                time.sleep(ahead)
            elif ahead < -0.1:                           # running slow: don't race to catch up later
                self.wall0 -= ahead + 0.1
        if b.icount >= self.next_frame:                  # new frame every 1M blocks (~50 ms camera time)
            self.next_frame = b.icount + 1_000_000
            img = b.screen_image()
            buf = io.BytesIO(); img.save(buf, 'PNG', compress_level=1)
            now = time.time()
            t0, c0 = self._last
            if now > t0:
                self.rate = (b.icount - c0) / (now - t0)
            self._last = (now, b.icount)
            with self.lock:
                self.png = buf.getvalue()

    def run(self):
        self.boot.run()

    # --- called from the web thread ---------------------------------------------------
    def press(self, name, hold_ms=100):
        key = buttons.parse_key(name)
        self.queue.append((key, None if hold_ms < 0 else int(hold_ms * BLOCKS_PER_MS)))

    def set_dial(self, pos):
        self.queue.append(('dial', buttons.parse_dial(pos)))

    def status(self):
        b = self.boot
        ui = [l for l in b.keylog if 'UI key event' in l][-1:]
        return {
            'blocks': b.icount,
            'camera_seconds': round(b.icount / BLOCKS_PER_MS / 1000, 2),
            'speed': round(self.rate / BLOCKS_PER_MS / 1000, 3),    # camera seconds per real second
            'held': [buttons.NAMES.get(k, hex(k)) for k in self.held],
            'dial': b.buttons.dial,
            'console': self.console.decode('latin1')[-1500:],
            'last_ui_key': ui[0] if ui else '',
            'booted': self.png is not None and b.icount > 30_000_000,
        }


PAGE = r'''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>NX1000 emulator</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #1b1c1e; color: #ddd; font: 14px -apple-system, system-ui, sans-serif; }
  .wrap { display: flex; gap: 28px; padding: 22px; align-items: flex-start; flex-wrap: wrap; }
  .body { background: linear-gradient(#2c2d30, #232427); border-radius: 26px; padding: 22px 26px;
          box-shadow: 0 10px 30px #0008, inset 0 1px 0 #ffffff14; display: flex; gap: 26px; align-items: center; }
  .screen { width: 640px; height: 480px; background: #000; border-radius: 6px; border: 10px solid #0d0d0e;
            image-rendering: auto; display: block; }
  .controls { display: grid; gap: 14px; justify-items: center; width: 230px; }
  .row { display: flex; gap: 10px; justify-content: center; }
  button { background: #3a3b3f; color: #eee; border: 1px solid #55575c; border-radius: 9px; padding: 9px 12px;
           font: 600 12px -apple-system, system-ui, sans-serif; letter-spacing: .4px; cursor: pointer; min-width: 62px; }
  button:hover { background: #46474c; } button:active, button.flash { background: #2f7de1; border-color: #5aa0ff; }
  button.held { background: #b8860b; border-color: #e0b040; }
  .dpad { position: relative; width: 176px; height: 176px; border-radius: 50%; background: #2a2b2e;
          border: 1px solid #45474b; }
  .dpad button { position: absolute; min-width: 0; width: 56px; height: 44px; border-radius: 10px; padding: 0; }
  .dpad .up { left: 60px; top: 6px; } .dpad .down { left: 60px; bottom: 6px; }
  .dpad .left { left: 6px; top: 66px; } .dpad .right { right: 6px; top: 66px; }
  .dpad .ok { left: 50px; top: 52px; width: 76px; height: 72px; border-radius: 50%; }
  .shutter { width: 74px; height: 74px; border-radius: 50%; background: #4a4b50; min-width: 0; }
  .rec { color: #ff5a5a; } .power { color: #8fd18f; }
  .side { max-width: 420px; }
  .status { font: 12px ui-monospace, Menlo, monospace; color: #9aa; margin-bottom: 8px; }
  pre { background: #111; border: 1px solid #333; border-radius: 6px; padding: 10px; height: 260px; overflow: auto;
        font: 11px ui-monospace, Menlo, monospace; color: #b6c; white-space: pre-wrap; margin: 0; }
  .keys { font-size: 12px; color: #999; line-height: 1.6; } kbd { background: #333; border-radius: 3px; padding: 1px 5px; }
  .boot { position: absolute; color: #888; font-size: 16px; }
  .dialbox { position: relative; width: 172px; height: 186px; user-select: none; }
  .dialmark { position: absolute; left: 81px; top: 0; width: 10px; height: 10px; border-radius: 50%; background: #e8e8e8;
              box-shadow: 0 0 4px #fff8; }
  .dial { position: absolute; left: 6px; top: 16px; width: 160px; height: 160px; border-radius: 50%; cursor: ns-resize;
          background: radial-gradient(circle, #d9dadc 0 52%, #c4c5c8 53% 62%, transparent 63%),
                      repeating-conic-gradient(#9c9da1 0 3deg, #e2e3e5 3deg 6deg);
          box-shadow: 0 4px 12px #0009, inset 0 0 0 1px #0006; transition: transform .18s ease-out; }
  .dial span { position: absolute; left: 50%; top: 50%; width: 46px; margin-left: -23px; text-align: center;
               font: 700 13px -apple-system, system-ui, sans-serif; color: #26272a; cursor: pointer; line-height: 16px; }
  .dial span.smart { color: #1f8ad6; font-size: 11px; } .dial span.small { font-size: 10px; }
  .dial span.tiny { font-size: 9px; } .dial span.cur { text-decoration: underline; }
  .dialname { position: absolute; left: 0; right: 0; bottom: -2px; text-align: center; font: 600 12px -apple-system, system-ui;
              color: #cfd2d6; }
</style></head><body>
<div class="wrap">
  <div class="body">
    <div style="position:relative">
      <img id="screen" class="screen" alt="camera screen">
    </div>
    <div class="controls">
      <div class="dialbox" title="Mode dial: scroll, click a mode, or press [ / ]">
        <div class="dialmark"></div>
        <div class="dial" id="dial"></div>
        <div class="dialname" id="dialname"></div>
      </div>
      <div class="row">
        <button class="power" data-key="POWER">POWER</button>
        <button data-key="SMARTLINK" title="Smart Link / Wi-Fi">SMART LINK</button>
      </div>
      <div class="row" style="align-items:center">
        <button id="half" data-hold="S1" title="Shutter half press (toggle)">HALF</button>
        <button class="shutter" data-key="S1,S2" title="Shutter (half + full press)">SHUTTER</button>
        <button class="rec" data-key="REC">● REC</button>
      </div>
      <div class="row">
        <button data-key="MENU">MENU</button>
        <button data-key="FN">Fn</button>
      </div>
      <div class="dpad">
        <button class="up" data-key="UP">▲</button>
        <button class="left" data-key="LEFT">◀</button>
        <button class="ok" data-key="OK">OK</button>
        <button class="right" data-key="RIGHT">▶</button>
        <button class="down" data-key="DOWN">▼</button>
      </div>
      <div class="row">
        <button data-key="PLAY">▶ PLAY</button>
        <button data-key="DEL">DEL</button>
      </div>
    </div>
  </div>
  <div class="side">
    <div class="status" id="status">starting…</div>
    <div class="keys">
      Keyboard: <kbd>↑</kbd><kbd>↓</kbd><kbd>←</kbd><kbd>→</kbd> navigate, <kbd>Enter</kbd> OK,
      <kbd>M</kbd> MENU, <kbd>F</kbd> Fn, <kbd>P</kbd> Play, <kbd>Del</kbd>/<kbd>D</kbd> Delete,
      <kbd>R</kbd> REC, <kbd>Space</kbd> shutter, <kbd>H</kbd> half-press toggle,
      <kbd>[</kbd> <kbd>]</kbd> or scroll over the dial: mode dial.<br>
      The emulated camera runs at up to real time (slower on busy screens; see the speed readout). Buttons marked with a “?” in the notes are guesses (REC, DEL, shutter).
    </div>
    <h4 style="margin:14px 0 6px">Serial console</h4>
    <pre id="console"></pre>
  </div>
</div>
<script>
const img = document.getElementById('screen');
let busy = false;
function refresh() {
  if (busy) return; busy = true;
  const n = new Image();
  n.onload = () => { img.src = n.src; busy = false; };
  n.onerror = () => { busy = false; };
  n.src = '/screen.png?t=' + Date.now();
}
setInterval(refresh, 160);
async function status() {
  try {
    const s = await (await fetch('/status')).json();
    document.getElementById('status').textContent =
      `camera time ${s.camera_seconds}s · speed ${s.speed}× real time · ${s.booted ? 'running' : 'booting…'}` +
      (s.held.length ? ` · holding ${s.held.join(', ')}` : '') + (s.last_ui_key ? `\nlast key: ${s.last_ui_key}` : '');
    const c = document.getElementById('console');
    const atEnd = c.scrollTop + c.clientHeight >= c.scrollHeight - 4;
    c.textContent = s.console; if (atEnd) c.scrollTop = c.scrollHeight;
  } catch (e) {}
}
setInterval(status, 1000);
function press(keys, el) {
  for (const k of keys.split(',')) fetch('/press?key=' + k, {method: 'POST'});
  if (el) { el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 250); }
}
function hold(key, el) {
  fetch('/press?key=' + key + '&hold=-1', {method: 'POST'});
  el.classList.toggle('held');
}
document.querySelectorAll('button[data-key]').forEach(b => b.onclick = () => press(b.dataset.key, b));
document.querySelectorAll('button[data-hold]').forEach(b => b.onclick = () => hold(b.dataset.hold, b));
const map = {ArrowUp: 'UP', ArrowDown: 'DOWN', ArrowLeft: 'LEFT', ArrowRight: 'RIGHT', Enter: 'OK',
             m: 'MENU', f: 'FN', p: 'PLAY', d: 'DEL', Delete: 'DEL', r: 'REC', ' ': 'S1,S2'};
document.addEventListener('keydown', e => {
  if (e.key === 'h') { hold('S1', document.getElementById('half')); e.preventDefault(); return; }
  const k = map[e.key] || map[e.key.toLowerCase()];
  if (k) { e.preventDefault();
    const el = document.querySelector(`button[data-key="${k}"]`); press(k, el); }
});
// Mode dial. Positions as the firmware numbers them (ADC ladder, see buttons.py); on the real dial
// they are printed in this order counter-clockwise.
const MODES = [['SMART', 'SMART', 'smart'], ['P', 'P'], ['A', 'A'], ['S', 'S'], ['M', 'M'],
               ['i', 'i-Function', 'small'], ['★', 'Magic'], ['SCN', 'Scene', 'small'], ['MOVIE', 'Movie', 'tiny'],
               ['Wi‑Fi', 'Wi-Fi', 'small']];
const dialEl = document.getElementById('dial');
let dialPos = 0, dialTurns = 0;            // dialTurns keeps rotating the same way past Wi-Fi/SMART
MODES.forEach(([label, name, cls], i) => {
  const s = document.createElement('span');
  s.textContent = label; s.title = name; if (cls) s.className = cls;
  const a = -i * 36 * Math.PI / 180;       // counter-clockwise from the top
  s.style.transform = `translate(${Math.sin(a) * 56}px, ${-Math.cos(a) * 56 - 8}px) rotate(${-i * 36}deg)`;
  s.onclick = e => { e.stopPropagation(); let d = ((i - dialPos) % 10 + 15) % 10 - 5; turnDial(d); };
  dialEl.appendChild(s);
});
function drawDial() {
  dialEl.style.transform = `rotate(${dialTurns * 36}deg)`;
  dialEl.querySelectorAll('span').forEach((s, i) => s.classList.toggle('cur', i === dialPos));
  document.getElementById('dialname').textContent = MODES[dialPos][1];
}
function turnDial(steps) {
  if (!steps) return;
  dialTurns += steps; dialPos = ((dialPos + steps) % 10 + 10) % 10;
  drawDial();
  fetch('/dial?pos=' + dialPos, {method: 'POST'});
}
let wheelAcc = 0;
document.querySelector('.dialbox').addEventListener('wheel', e => {
  e.preventDefault();
  wheelAcc += e.deltaY;
  while (Math.abs(wheelAcc) >= 60) { turnDial(wheelAcc > 0 ? 1 : -1); wheelAcc -= Math.sign(wheelAcc) * 60; }
}, {passive: false});
document.addEventListener('keydown', e => {
  if (e.key === ']') { turnDial(1); e.preventDefault(); }
  if (e.key === '[') { turnDial(-1); e.preventDefault(); }
});
fetch('/status').then(r => r.json()).then(s => { dialPos = dialTurns = s.dial || 0; drawDial(); });
drawDial();
refresh(); status();
</script></body></html>'''


def make_handler(emu):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == '/':
                self.send(200, PAGE.encode(), 'text/html; charset=utf-8')
            elif path == '/screen.png':
                with emu.lock:
                    png = emu.png
                if png is None:
                    from PIL import Image, ImageDraw
                    im = Image.new('RGB', (640, 480)); ImageDraw.Draw(im).text((270, 230), 'booting...', fill=(140, 140, 140))
                    buf = io.BytesIO(); im.save(buf, 'PNG'); png = buf.getvalue()
                self.send(200, png, 'image/png')
            elif path == '/status':
                self.send(200, json.dumps(emu.status()).encode(), 'application/json')
            elif path == '/nx1000-emulator.png':          # "I am the emulator" probe for open.html
                self.send(200, PING_PNG, 'image/png')
            else:
                self.send(404, b'not found', 'text/plain')

        def do_POST(self):
            u = urlparse(self.path)
            if u.path == '/dial':
                try:
                    emu.set_dial(parse_qs(u.query)['pos'][0])
                    self.send(200, b'ok', 'text/plain')
                except Exception as e:
                    self.send(400, str(e).encode(), 'text/plain')
            elif u.path == '/press':
                q = parse_qs(u.query)
                try:
                    emu.press(q['key'][0], float(q.get('hold', ['100'])[0]))
                    self.send(200, b'ok', 'text/plain')
                except Exception as e:
                    self.send(400, str(e).encode(), 'text/plain')
            else:
                self.send(404, b'not found', 'text/plain')
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image', default=os.path.join(REPO, 'original-firmware', 'nx1000.bin'))
    ap.add_argument('--flash', default=os.path.join(EMU_DIR, 'data', 'flash_stock'))
    ap.add_argument('--sd', default=os.path.join(EMU_DIR, 'data', 'sd.img'))
    ap.add_argument('--port', type=int, default=PORTS[0],
                    help=f'first port to try; the next free one is used if it is taken (default {PORTS[0]})')
    ap.add_argument('--max-speed', type=float, default=1.0,
                    help='limit camera time to this multiple of real time (default 1; 0 = no limit)')
    ap.add_argument('--no-lens-release', action='store_true',
                    help='act as if the service option "NO LENS RELEASE ENABLE" is on (no "Check the lens." popup)')
    ap.add_argument('--keep', action='store_true', help='write flash and SD card changes back to the files')
    a = ap.parse_args()
    srv = None
    for port in range(a.port, a.port + 50):
        try:
            srv = ThreadingHTTPServer(('127.0.0.1', port), None)
            break
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
    if srv is None:
        sys.exit(f'no free port from {a.port} to {a.port + 49}')
    if port not in PORTS:
        print(f'note: port {port} is outside {PORTS[0]}-{PORTS[-1]}, so emulator/open.html will not find it', flush=True)
    emu = Emulator(a)
    srv.RequestHandlerClass = make_handler(emu)
    threading.Thread(target=emu.run, daemon=True).start()
    print(f'NX1000 emulator: http://localhost:{port}/', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
