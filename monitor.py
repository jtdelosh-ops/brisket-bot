"""SmartHQ smoker monitor: local OAuth, read-only device polling, CSV + HTML reports."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import getpass
import html
import json
import math
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

AUTH = 'https://accounts.brillion.geappliances.com/oauth2'
API = 'https://client.mysmarthq.com/v2'
CALLBACK = 'http://127.0.0.1:8765/oauth/callback'
PREFIX = 'cloud.smarthq.'
DEVICE = PREFIX + 'device.smoker'
FIELDS = ['timestamp', 'probe_f', 'cavity_f', 'source_time', 'cavity_source_time', 'cavity_status', 'presence', 'status', 'rate_f_per_hour', 'eta_to_target_hours']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def json_request(url, *, form=None, token=None):
    headers = {'Accept': 'application/json', 'User-Agent': 'LocalSmokerMonitor/1.0'}
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode('utf-8')
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as resp:
        return json.load(resp)


def get_code(client_id, redirect_uri):
    state = secrets.token_urlsafe(32)
    link = AUTH + '/auth?' + urllib.parse.urlencode({
        'client_id': client_id, 'redirect_uri': redirect_uri, 'response_type': 'code',
        'access_type': 'offline', 'state': state,
    })
    target = urllib.parse.urlsplit(redirect_uri)
    if target.scheme != 'http' or target.hostname not in ('127.0.0.1', 'localhost'):
        raise ValueError('Use the exact registered HTTP loopback callback. No public callback is supported.')
    result = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log the OAuth code in a URL.

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.path != target.path:
                self.send_error(404)
                return
            query = urllib.parse.parse_qs(url.query)
            if not secrets.compare_digest(query.get('state', [''])[0], state):
                self.send_error(400, 'OAuth state mismatch')
                return
            code = query.get('code', [''])[0]
            if not code:
                result['error'] = 'SmartHQ authorization denied or missing code.'
            else:
                result['code'] = code
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(b'<h1>Authorization response received.</h1><p>Return to the monitor terminal. You may close this tab.</p>')

    with HTTPServer(('127.0.0.1', target.port or 80), Handler) as server:
        server.timeout = 1
        print('Opening SmartHQ sign-in. Review the permissions and authorize in your browser.')
        if not webbrowser.open(link):
            print('Open this authorization URL in your own browser:', link)
        deadline = time.monotonic() + 580
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if 'code' not in result:
        raise RuntimeError(result.get('error', 'Authorization timed out. Try again.'))
    return result['code']


class SmartHQ:
    def __init__(self, client_id, secret, redirect_uri):
        self.id, self.secret, self.redirect = client_id, secret, redirect_uri
        self.access = self.refresh = None
        self.expire = 0

    def token(self, params):
        data = json_request(AUTH + '/token', form={
            'client_id': self.id, 'client_secret': self.secret, **params,
        })
        self.access = data['access_token']
        self.refresh = data.get('refresh_token', self.refresh)
        self.expire = time.monotonic() + float(data.get('expires_in', 3600)) - 60

    def authorize(self):
        self.token({'grant_type': 'authorization_code', 'code': get_code(self.id, self.redirect), 'redirect_uri': self.redirect})

    def renew(self):
        if self.refresh:
            self.token({'grant_type': 'refresh_token', 'refresh_token': self.refresh})
        else:
            self.authorize()

    def get(self, path):
        # Only allow read-only Digital Twin device endpoints. Never issue commands.
        if path != '/device' and not path.startswith('/device/'):
            raise ValueError('Unsupported read path')
        if time.monotonic() >= self.expire:
            self.renew()
        try:
            return self._get(path)
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            self.renew()
            return self._get(path)

    def _get(self, path):
        try:
            return json_request(API + path, token=self.access)
        except urllib.error.HTTPError as exc:
            # SmartHQ examples also show the 1/ prefix. Retry once with it if absent.
            if exc.code != 401 or self.access.startswith('1/'):
                raise
            result = json_request(API + path, token='1/' + self.access)
            self.access = '1/' + self.access
            return result


def numeric(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        return float(v)
    return None


def service(device, service_type, domain, subdevice):
    return next((s for s in device.get('services', []) if
                 s.get('serviceType') == PREFIX+'service.'+service_type and
                 s.get('domainType') == PREFIX+'domain.'+domain and
                 s.get('serviceDeviceType') == PREFIX+'device.'+subdevice), {})


def temperature(s):
    state = s.get('state') or {}
    if state.get('disabled') is True:
        return None
    for key in ('fahrenheit', 'fahrenheitConverted', 'celsius', 'celsiusConverted'):
        v = numeric(state.get(key))
        if v is not None:
            result = v if key.startswith('fahrenheit') else v * 9 / 5 + 32
            return round(result, 1) if 0 <= result <= 500 else None
    return None


def timestamp(value):
    try:
        t = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return t.timestamp() if t.tzinfo is not None else None
    except (ValueError, AttributeError, TypeError):
        return None


def read_sample(device, now=None):
    now = now or dt.datetime.now().astimezone()
    probe = service(device, 'temperature', 'measurement', 'probe')
    cavity = service(device, 'temperature', 'measurement', 'smoker')
    source = probe.get('lastStateTime') or probe.get('lastSyncTime') or ''
    presence = str(device.get('presence', 'UNKNOWN')).upper()
    source_epoch = timestamp(source)
    age = None if source_epoch is None else now.timestamp() - source_epoch
    probe_f = temperature(probe)
    status = ('offline' if presence == 'OFFLINE' else
              'unverified presence' if presence != 'ONLINE' else
              'probe unavailable' if probe_f is None else
              'unverified timestamp' if age is None or age < -120 else
              'stale reading' if age > 600 else 'live')
    cavity_source = cavity.get('lastStateTime') or cavity.get('lastSyncTime') or ''
    cavity_epoch = timestamp(cavity_source)
    cavity_age = None if cavity_epoch is None else now.timestamp() - cavity_epoch
    cavity_f = temperature(cavity)
    cavity_status = ('unavailable' if cavity_f is None else
                     'unverified presence' if presence != 'ONLINE' else
                     'unverified timestamp' if cavity_age is None or cavity_age < -120 else
                     'stale reading' if cavity_age > 600 else 'live')
    return {'timestamp': now.isoformat(timespec='seconds'), 'probe_f': probe_f,
            'cavity_f': cavity_f, 'source_time': source, 'cavity_source_time': cavity_source,
            'cavity_status': cavity_status,
            'presence': presence, 'status': status, 'rate_f_per_hour': None,
            'eta_to_target_hours': None}


def trend(samples, target, interval=60):
    """Conservative heuristic: 30+ minutes of fresh samples; never call a stale feed a stall."""
    last = samples[-1]
    if last['status'] != 'live':
        return last['status'], None, None
    end = timestamp(last['timestamp'])
    points = []
    previous = end
    # Do not bridge missing, offline, stale, or otherwise discontinuous observations.
    for s in reversed(samples):
        when = timestamp(s['timestamp'])
        if (s['status'] != 'live' or s['probe_f'] is None or when is None or
                not end - 40 * 60 <= when <= end or previous - when > 3 * interval):
            break
        points.append(s)
        previous = when
    points.reverse()
    if not points or end - timestamp(points[0]['timestamp']) < 30 * 60 or len(points) < 4:
        return 'Collecting 30 minutes of live readings', None, None
    if timestamp(last['source_time']) <= timestamp(points[0]['source_time']):
        return 'Waiting for advancing source timestamps', None, None
    elapsed = (end - timestamp(points[0]['timestamp'])) / 3600
    rate = (last['probe_f'] - points[0]['probe_f']) / elapsed
    # Potential stall only in the typical brisket stall range, with very slow growth.
    if 145 <= last['probe_f'] <= 185 and -3 <= rate <= 3:
        return 'Possible stall: less than ~3°F/hour', round(rate, 1), None
    eta = (target - last['probe_f']) / rate if rate >= 5 and last['probe_f'] < target else None
    return ('Falling temperature' if rate < -3 else 'Temperature rising' if rate > 3 else 'Slow/flat trend',
            round(rate, 1), round(eta, 2) if eta is not None and 0 <= eta <= 12 else None)


def atomic_write(path, content):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(path)


def display(v, suffix=''):
    return '—' if v is None else f'{v:g}{suffix}'


def dashboard(samples, label, target, status, rate, eta, *, error=None, interval=60):
    last = samples[-1] if samples else {}
    esc = html.escape
    # SVG is a chart generated from logged values; no external scripts or images.
    chart = ''
    valid = [s for s in samples if s['probe_f'] is not None and s['status']=='live']
    if valid:
        x0, x1 = timestamp(valid[0]['timestamp']), timestamp(valid[-1]['timestamp'])
        low, high = 30, max(275, target + 15)
        def xy(s, field):
            x = 48 + 660 * (timestamp(s['timestamp']) - x0) / max(1, x1 - x0)
            y = 255 - 220 * (s[field] - low) / (high - low)
            return f'{x:.1f},{y:.1f}'
        for tick in (50, 100, 150, 200, 250):
            y = 255 - 220 * (tick-low)/(high-low)
            chart += f'<path d="M48 {y:.1f} H708" stroke="#39414b"/><text x="38" y="{y+4:.1f}" text-anchor="end" fill="#b3bdca" font-size="12">{tick}°</text>'
        for field, color in [('cavity_f','#f3ba69'),('probe_f','#53c5f2')]:
            pts = ' '.join(xy(s, field) for s in valid if s[field] is not None and
                           (field != 'cavity_f' or s.get('cavity_status')=='live'))
            chart += f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="3" stroke-linejoin="round"/>'
            if pts:
                cx,cy=pts.split()[-1].split(','); chart += f'<circle cx="{cx}" cy="{cy}" r="4" fill="{color}"/>'
        chart = '<svg viewBox="0 0 735 280" role="img" aria-label="Temperature chart">'+chart+'</svg>'
    warning = f'<p class="warning">{esc(error)}</p>' if error else ''
    updated = last.get('timestamp','No samples yet')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="30"><title>Brisket monitor</title>
<style>body{{background:#10171d;color:#edf3f7;font:16px system-ui,sans-serif;margin:0}}main{{max-width:940px;margin:auto;padding:32px}}header{{display:flex;justify-content:space-between;align-items:center}}h1{{font-size:29px;margin:4px 0}}small,p{{color:#aab8c4}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:24px 0}}section{{background:#1b2530;border:1px solid #33404b;border-radius:12px;padding:18px}}.value{{font-size:36px;font-weight:650;margin:10px 0}}.probe{{color:#53c5f2}}.cavity{{color:#f3ba69}}svg{{width:100%}}.warning{{color:#ffb78b}}.badge{{color:#a3cc9c}}footer{{margin-top:16px;color:#aab8c4;font-size:13px}}</style></head><body><main><header><div><h1>Brisket monitor</h1><small>{esc(label)} · read-only · SmartHQ</small></div><strong class="badge">{esc(status)}</strong></header>{warning}
<p id="freshness" class="warning" hidden>Monitor has not recorded a recent sample; readings and estimates may be outdated.</p><div class="grid"><section>Probe<div class="value probe">{display(last.get('probe_f'),'°F')}</div>Target {target:g}°F</section><section>Cavity<div class="value cavity">{display(last.get('cavity_f'),'°F')}</div>{esc(last.get('cavity_status','Not reported'))}</section><section>Recent rate<div class="value">{display(rate,'°F/h')}</div>30–40 min window</section><section>Trend ETA<div class="value">{display(eta,' h')}</div>Illustrative, not a finish promise</section></div>
<section><strong>Temperature history</strong><p><span class="probe">● Probe</span> &nbsp; <span class="cavity">● Cavity</span></p>{chart or '<p>Waiting for fresh readings.</p>'}</section><footer>Last sample: {esc(updated)} · Source timestamp: {esc(str(last.get('source_time','—')))} · Refreshes every 30 seconds. Do not use temperature alone to determine tenderness.</footer></main><script>const lastSample={json.dumps(updated)}; const maxAge={3*interval*1000}; if (!Number.isFinite(Date.parse(lastSample)) || Date.now()-Date.parse(lastSample)>maxAge) document.getElementById('freshness').hidden=false;</script></body></html>'''


def alert(message):
    print('\nALERT:', message, flush=True)
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except (ImportError, RuntimeError):
        print('\a', end='', flush=True)


def main(credential_prompt=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--redirect-uri', default=CALLBACK)
    ap.add_argument('--target', type=float, default=203)
    ap.add_argument('--alert-at', type=float, default=195)
    ap.add_argument('--interval', type=int, default=60)
    ap.add_argument('--output', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = ap.parse_args()
    if args.interval < 30:
        ap.error('Set an interval of at least 30 seconds.')
    if not 100 <= args.alert_at <= args.target <= 250:
        ap.error('Require 100 <= alert-at <= target <= 250 (F).')
    print('SmartHQ requires account-wide permissions. This app will only GET device state. No credentials or tokens are written to disk.')
    print('Register callback:', args.redirect_uri)
    print('Developer portal: https://developer.smarthq.com/')
    if credential_prompt is not None:
        client_id, secret = credential_prompt()
    else:
        client_id = input('Client ID: ').strip()
        secret = getpass.getpass('Client Secret (hidden): ').strip()
    if not client_id or not secret:
        ap.error('Client ID and Client Secret are required.')
    hq = SmartHQ(client_id, secret, args.redirect_uri)
    hq.authorize()
    result = hq.get('/device')
    smokers = [d for d in result.get('devices', []) if d.get('deviceType') == DEVICE]
    if not smokers:
        raise RuntimeError('No SmartHQ smoker was found. Verify your SmartHQ account and smoker connection.')
    if len(smokers) > 1:
        for i, d in enumerate(smokers, 1):
            print(f'{i}. {d.get("name") or d.get("nickname") or "Smoker"}')
        choice = int(input('Smoker number: ')) - 1
        if not 0 <= choice < len(smokers):
            raise ValueError('Invalid smoker selection.')
    else:
        choice = 0
    selected = smokers[choice]
    label = str(selected.get('name') or selected.get('nickname') or 'GE Profile indoor smoker')
    path = '/device/' + urllib.parse.quote(selected['deviceId'], safe='')
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    run = dt.datetime.now().strftime('%Y%m%d-%H%M%S')
    logfile = out / f'cook-{run}.csv'
    latest, page = out / 'latest.json', out / 'dashboard.html'
    print('Log:', logfile, '\nDashboard:', page, '\nPress Ctrl-C to stop. The smoker will continue unaffected.')
    samples, warned, stall_warned, opened = [], False, False, False
    with logfile.open('x', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader(); f.flush()
        try:
            while True:
                try:
                    row = read_sample(hq.get(path))
                    samples.append(row)
                    status, rate, eta = trend(samples, args.target, args.interval)
                    row['rate_f_per_hour'], row['eta_to_target_hours'] = rate, eta
                    writer.writerow(row); f.flush()
                    atomic_write(latest, json.dumps({'sample': row, 'trend': status, 'target_f': args.target,
                                 'csv': logfile.name, 'interval_seconds': args.interval, 'monitor_running': True}, indent=2))
                    atomic_write(page, dashboard(samples, label, args.target, status, rate, eta, interval=args.interval))
                    print(f'{row["timestamp"]}: probe {display(row["probe_f"],"°F")} | cavity {display(row["cavity_f"],"°F")} | {status}', flush=True)
                    if not opened:
                        webbrowser.open(page.as_uri()); opened = True
                    if row['status']=='live' and row['probe_f'] >= args.alert_at and not warned:
                        alert(f'Probe reached {args.alert_at:g}°F. Begin checking tenderness; do not pull based solely on temperature.'); warned = True
                    if status.startswith('Possible stall') and not stall_warned:
                        alert('Possible stall detected. Check graph and bark before deciding whether to wrap.'); stall_warned = True
                    elif row['status']=='live' and rate is not None and rate > 5:
                        stall_warned = False
                except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
                    # Avoid dumping headers, raw API responses, tokens, or account details.
                    detail = f'HTTP {exc.code}' if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
                    error = 'Connection/read failed (' + detail + '). Last sample may be outdated.'
                    print(error, flush=True)
                    atomic_write(latest, json.dumps({'sample': samples[-1] if samples else None, 'trend': 'connection error',
                                 'error': error, 'csv': logfile.name, 'interval_seconds': args.interval, 'monitor_running': True}, indent=2))
                    atomic_write(page, dashboard(samples, label, args.target, 'Connection error', None, None, error=error, interval=args.interval))
                time.sleep(args.interval)
        finally:
            last = samples[-1] if samples else None
            atomic_write(latest, json.dumps({'sample': last, 'trend': 'monitor stopped', 'csv': logfile.name,
                             'interval_seconds': args.interval, 'monitor_running': False}, indent=2))
            atomic_write(page, dashboard(samples, label, args.target, 'Monitor stopped', None, None, interval=args.interval))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nMonitor stopped. Your smoker settings were not changed.')
    except Exception as exc:
        # Exceptions may contain sensitive URLs; disclose only controlled messages and HTTP code.
        detail = f'HTTP {exc.code}' if isinstance(exc, urllib.error.HTTPError) else (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__)
        print('Setup failed:', detail, file=sys.stderr)
        sys.exit(1)
