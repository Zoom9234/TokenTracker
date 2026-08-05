#!/usr/bin/env python3
"""
Token Tracker Watcher - lokaler Hintergrund-Daemon
Liest Claude-Code-JSONL-Logs und sendet Token-Statistiken
an den zentralen CF-Server.

Konfiguration via .env-Datei (token-tracker/.env):
  TOKEN_TRACKER_URL      URL der CF-App
  TOKEN_TRACKER_KEY      API-Schluessel (muss mit CF-App uebereinstimmen)
  TOKEN_TRACKER_EMAIL    Deine E-Mail (Identifikation im Team-Dashboard)
  TOKEN_TRACKER_DIR      JSONL-Pfad (Standard: ~/.claude/projects)
  TOKEN_TRACKER_INTERVAL Sekunden zwischen Sendungen (Standard: 300)

Start:    python3 watcher.py
Einmalig: python3 watcher.py --once
"""
import json, os, sys, time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import http.client, urllib.parse
import ssl

# ── SSL-Kontext (robust ueber verschiedene Python-Installationen) ───────────────
def _ssl_context():
    """Verwendet bevorzugt certifi (falls installiert), sonst den
    Standard-Zertifikatsspeicher. Loest den 'CERTIFICATE_VERIFY_FAILED'-Fehler
    der python.org-Version auf macOS, ohne dass Nutzer etwas installieren muessen."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()

_SSL_CTX = _ssl_context()

# ── Konfiguration ──────────────────────────────────────────────────────────────
def _load_dotenv():
    env = Path(__file__).parent / '.env'
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, _, v = line.partition('=')
                os.environ.setdefault(k.strip(), v.strip())

_load_dotenv()
CF_URL      = os.getenv('TOKEN_TRACKER_URL', '').rstrip('/')
API_KEY     = os.getenv('TOKEN_TRACKER_KEY', '')
USER_EMAIL  = os.getenv('TOKEN_TRACKER_EMAIL', '')
CLAUDE_DIR  = Path(os.getenv('TOKEN_TRACKER_DIR',
                  str(Path.home()/'.claude'/'projects'))).expanduser()
INTERVAL    = int(os.getenv('TOKEN_TRACKER_INTERVAL', '300'))
# Nur Sessions ab diesem Datum senden (ISO, z.B. 2026-08-11). Leer = alle.
# Trennt die Messphasen t1/t2 im Pre-Post-Design sauber voneinander.
START_DATE  = os.getenv('TOKEN_TRACKER_START', '').strip()
CHECKPOINT  = Path.home() / '.token_tracker_checkpoint.json'

# ── Preise (USD / 1M Tokens, Aug 2026) ────────────────────────────────────────
_PRICES = {
    'claude-sonnet-4-6': (3.00, 15.00, 0.30),
    'claude-sonnet-4-5': (3.00, 15.00, 0.30),
    'claude-sonnet-4':   (3.00, 15.00, 0.30),
    'claude-opus-4-8':   (5.00, 25.00, 0.50),
    'claude-opus-4-7':   (5.00, 25.00, 0.50),
    'claude-opus-4-6':   (5.00, 25.00, 0.50),
    'claude-opus-4':     (5.00, 25.00, 0.50),
    'claude-haiku-4-5':  (1.00,  5.00, 0.10),
    'claude-haiku-4':    (1.00,  5.00, 0.10),
}
_DEF = (3.00, 15.00, 0.30)

def _price(model):
    if not model: return _DEF
    m = model.lower().strip()
    if m in _PRICES: return _PRICES[m]
    for k, v in _PRICES.items():
        if m.startswith(k): return v
    return _DEF

def calc_cost(i, o, c, model):
    p = _price(model)
    return (i*p[0] + o*p[1] + c*p[2]) / 1_000_000

# ── JSONL-Parsing ──────────────────────────────────────────────────────────────
def parse_sessions(root):
    sm = defaultdict(lambda: {'inp':0,'out':0,'cache':0,'cost':0.0,'model':None,'ts':None})
    if not Path(root).exists(): return sm
    for fp in Path(root).rglob('*.jsonl'):
        sid = fp.stem
        try:
            for line in open(fp, encoding='utf-8'):
                line = line.strip()
                if not line: continue
                try: obj = json.loads(line)
                except: continue
                usage = model = ts = None
                if 'usage' in obj:
                    usage, model, ts = obj['usage'], obj.get('model'), obj.get('timestamp')
                elif 'message' in obj and isinstance(obj['message'], dict):
                    m = obj['message']
                    if 'usage' in m:
                        usage, model = m['usage'], m.get('model')
                        ts = obj.get('timestamp') or m.get('timestamp')
                elif 'response' in obj and isinstance(obj['response'], dict):
                    r = obj['response']
                    if 'usage' in r:
                        usage, model, ts = r['usage'], r.get('model'), obj.get('timestamp')
                if not usage: continue
                i = int(usage.get('input_tokens',0) or 0)
                o = int(usage.get('output_tokens',0) or 0)
                c  = int(usage.get('cache_creation_input_tokens',0) or 0) + \
                     int(usage.get('cache_read_input_tokens',0) or 0)
                if i==0 and o==0: continue
                s = sm[sid]
                s['inp']+=i; s['out']+=o; s['cache']+=c
                s['cost']+=calc_cost(i,o,c,model)
                if model and model!='unknown': s['model']=model
                if ts and (not s['ts'] or ts>s['ts']): s['ts']=ts
        except: pass
    return sm

# ── Checkpoint ─────────────────────────────────────────────────────────────────
def load_cp():
    try: return json.loads(CHECKPOINT.read_text()) if CHECKPOINT.exists() else {}
    except: return {}

def save_cp(data):
    CHECKPOINT.write_text(json.dumps(data, indent=2))

# ── HTTP-Versand ──────────────────────────────────────────────────────────────
def send_batch(sessions):
    if not sessions: return True
    parsed = urllib.parse.urlparse(CF_URL)
    host   = parsed.netloc
    path   = (parsed.path or '').rstrip('/') + '/api/ingest'
    is_ssl = parsed.scheme == 'https'
    body   = json.dumps({
        'user_email': USER_EMAIL,
        'sessions':   sessions,
        'sent_at':    datetime.now(timezone.utc).isoformat(),
    }).encode()
    try:
        conn = http.client.HTTPSConnection(host, timeout=15, context=_SSL_CTX) if is_ssl \
               else http.client.HTTPConnection(host, timeout=15)
        conn.request('POST', path, body, {
            'Content-Type': 'application/json',
            'X-API-Key':    API_KEY,
        })
        resp = conn.getresponse()
        ok = resp.status == 200
        print(f'  {"OK" if ok else "FEHLER"}  {len(sessions)} Sessions gesendet (HTTP {resp.status})')
        conn.close()
        return ok
    except Exception as e:
        print(f'  FEHLER  {e}', file=sys.stderr)
        return False

# ── Main ────────────────────────────────────────────────────────────────────────
def validate():
    errs = [k for k, v in {
        'TOKEN_TRACKER_URL': CF_URL,
        'TOKEN_TRACKER_KEY': API_KEY,
        'TOKEN_TRACKER_EMAIL': USER_EMAIL,
    }.items() if not v]
    if errs:
        print('Fehlende Konfiguration:', ', '.join(errs))
        print('Bitte token-tracker/.env anlegen. Vorlage: .env.example')
        sys.exit(1)

def run_once():
    print(f'[{datetime.now().strftime("%H:%M:%S")}] Scanne {CLAUDE_DIR} ...')
    cur = parse_sessions(CLAUDE_DIR)
    # Vollen Stand senden (idempotent per UPSERT auf dem Server).
    # So fuellt sich die zentrale DB nach einem CF-Neustart automatisch wieder,
    # da die Laptops die eigentliche Datenquelle sind.
    to_send, skipped = [], 0
    for sid, s in cur.items():
        # Messphasen-Filter: nur Sessions ab START_DATE senden
        if START_DATE and s['ts'] and s['ts'][:10] < START_DATE:
            skipped += 1
            continue
        to_send.append({
            'session_id':    sid,
            'model':         s['model'] or 'unknown',
            'input_tokens':  s['inp'],
            'output_tokens': s['out'],
            'cache_tokens':  s['cache'],
            'cost_usd':      round(s['cost'], 6),
            'last_ts':       s['ts'],
        })
    if START_DATE and skipped:
        print(f'  --  {skipped} Sessions vor {START_DATE} uebersprungen')
    if to_send:
        send_batch(to_send)
    else:
        print('  --  Keine Daten zu senden')

def run_loop():
    validate()
    print('=' * 52)
    print(f'  Token Tracker Watcher')
    print(f'  Nutzer   : {USER_EMAIL}')
    print(f'  Server   : {CF_URL}')
    print(f'  Intervall: {INTERVAL}s')
    print('=' * 52)
    while True:
        run_once()
        time.sleep(INTERVAL)

if __name__ == '__main__':
    if '--once' in sys.argv:
        validate(); run_once()
    else:
        run_loop()
