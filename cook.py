"""Read-only views of the monitor log."""
import json
import math
import re
import time
from datetime import datetime
from pathlib import Path
import discord
from journal import describe, stage, thresholds

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
HOT, TEAL, GREY = 0xF79754, 0x51DCBB, 0x929DAF
LOG = re.compile(r'cook-\d{8}-\d{6}\.csv')


def epoch(value):
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return int(d.timestamp()) if d.tzinfo else 0
    except (AttributeError, ValueError, OverflowError, OSError):
        return 0


def number(n):
    try:
        x = float(n)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def read_feed(data=DATA, now=None):
    now = int(time.time()) if now is None else now
    try:
        doc = json.loads((data / 'latest.json').read_text(encoding='utf-8'))
        name = doc['csv']
        if not LOG.fullmatch(name):
            return {}
        row = doc.get('sample') or {}
        at = epoch(row.get('timestamp'))
        interval = int(doc['interval_seconds'])
        ok = (doc['monitor_running'] is True and not doc.get('error') and
              30 <= interval <= 600 and -30 <= now-at <= min(3*interval, 600))
        f = dict(cook=name, at=at, probe=None, cavity=None, rate=None, stall=False,
                 target=number(doc.get('target_f')) or 203, online=ok)
        for key, status, source in [('probe','status','source_time'),('cavity','cavity_status','cavity_source_time')]:
            n = number(row.get(key+'_f'))
            stamp = epoch(row.get(source))
            f[key+'_at'] = stamp
            if (ok and row.get(status)=='live' and row.get('presence')=='ONLINE' and
                    n is not None and 0 <= n <= 500 and -120 <= now-stamp <= 600):
                f[key] = n
        if f['probe'] is not None:
            f['rate'] = number(row.get('rate_f_per_hour'))
            f['stall'] = str(doc.get('trend','')).startswith('Possible stall')
        return f
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError):
        return {}


def new_session(feed, channel, start, meat='Brisket', check_at=None):
    temp = feed['probe']
    s = dict(cook=feed['cook'], channel=channel, start=start, message=None, guesses={},
             finished=None, baseline=temp is not None, stalled=False, meat=meat, check_at=check_at)
    s['milestones'] = [x for x in thresholds(s) if temp is not None and x <= temp]
    return s


def alerts(s, f):
    if s['finished'] or f.get('cook') != s['cook'] or f.get('probe') is None:
        return []
    messages = []
    n = f['probe']
    reached = [t for t in thresholds(s) if t <= n and t not in s['milestones']]
    if reached:
        s['milestones'].extend(reached)
        if s['baseline']:
            line = {150:'The smoke show is underway.',165:'The long wait begins.',180:'The home stretch.',
                    195:'Time for a tenderness check. Paging the pitmaster!',
                    203:'Target reached. The pitmaster gets the final say.'}.get(max(reached))
            if s.get('meat', 'Brisket') != 'Brisket':
                line = 'Your check temperature was reached.'
            messages.append(f'🔥 **{n:g}°F** · {line}')
    s['baseline'] = True
    if f['stall'] and not s['stalled']:
        s['stalled'] = True
        messages.append(f'⏳ **Possible stall at {n:g}°F.** Taking its sweet time.')
    elif s['stalled'] and (f['rate'] or 0) > 5:
        s['stalled'] = False
        messages.append(f'📈 **Moving again!** The probe is climbing at {f["rate"]:g}°F/h.')
    return messages


def duration(seconds):
    minutes = max(0, int(seconds)//60)
    return f'{minutes//60}h {minutes%60:02d}m'


def pace(f):
    if f.get('probe') is None:
        return 'No fresh probe data'
    if f['rate'] is None:
        return 'Collecting trend data'
    return ('Possible stall' if f['stall'] else 'Recent trend') + f' · {f["rate"]:+g}°F/h'


# Keep even long Discord IDs and tied winners below Discord's field and embed limits.
ROWS_PER_FIELD = 12
INLINE_LIMIT = ROWS_PER_FIELD * 5


def ranking_rows(s):
    end = s['finished']
    rows = list(s['guesses'].items())
    rows.sort(key=lambda pair: abs(pair[1]-end) if end else pair[1])
    result = []
    for uid, stamp in rows:
        delta = abs(stamp-end) if end else None
        icon = '🏆 ' if end and delta == abs(rows[0][1]-end) else ''
        detail = f' · off by {delta//60}m {delta%60:02d}s' if end else ''
        result.append(f'{icon}<t:{stamp}:T>  ·  <@{int(uid)}>{detail}')
    return result


def ranking(s, page=0):
    rows = ranking_rows(s)
    offset = page * ROWS_PER_FIELD
    return '\n'.join(rows[offset:offset+ROWS_PER_FIELD]) or (
        'No guesses this cook.' if s['finished'] else 'Be first to guess with **/guess**.')


def add_standings(embed, s):
    rows = ranking_rows(s)
    title = 'Final standings' if s['finished'] else 'Pull time leaderboard'
    if not rows:
        embed.add_field(name=title, value=ranking(s), inline=False)
        return
    for start in range(0,min(len(rows),INLINE_LIMIT),ROWS_PER_FIELD):
        group = rows[start:start+ROWS_PER_FIELD]
        label = title if start == 0 else f'{title} · {start+1}–{start+len(group)}'
        embed.add_field(name=label, value='\n'.join(group), inline=False)
    if len(rows)>INLINE_LIMIT:
        embed.add_field(name=f'Showing {INLINE_LIMIT} of {len(rows)}',
                        value='Choose **All guesses** on the dashboard for the complete list.',inline=False)


def card(s, f, *, now=None):
    now = int(time.time()) if now is None else now
    end = s['finished']
    if end:
        meat = s.get('meat', 'Brisket')
        e = discord.Embed(title=f'🏁  {meat} pulled · {stage(s)}', color=TEAL, description=describe(s))
        e.add_field(name='Elapsed time', value=f'**{duration(end-s["start"])}**')
        e.add_field(name='Actual finish', value=f'<t:{end}:f>')
        rest = s.get('rest_seconds')
        if stage(s) == 'Resting':
            rest = now-end
        e.add_field(name='Rest time', value=duration(rest) if rest is not None else 'Unrecorded')
        final = s.get('final')
        reading = f"{final:g}°F · {s.get('final_source', 'Probe')}" if final is not None else 'Unrecorded'
        if s.get('final_at'):
            reading += f" <t:{s['final_at']}:T>"
        e.add_field(name='Pull temperature', value=reading)
        e.add_field(name='Started', value=f'<t:{s["start"]}:f>')
        add_standings(e,s)
        return e
    if f.get('cook') != s['cook']:
        return discord.Embed(title='🥩  Cook paused', color=GREY,
            description='Waiting for the original cooking log. The host can use /setup for a new cook.')
    live = f.get('probe') is not None
    label = s.get('meat', 'Brisket') if live else 'Waiting for a fresh probe reading'
    e = discord.Embed(title=f'🥩  {label} · {stage(s)}', description=describe(s),
                      color=HOT if live else GREY)
    e.add_field(name='Started', value=f'<t:{s["start"]}:t>')
    e.add_field(name='Elapsed time', value=f'**{duration(now-s["start"])}**')
    e.add_field(name='Trend', value=pace(f))
    for field in ('probe','cavity'):
        n = f[field]
        stamp = f[field+'_at']
        text = f'**{n:g}°F**' if n is not None else 'No fresh reading'
        if stamp:
            text += f'\nSource <t:{stamp}:R>'
        e.add_field(name=field.title(), value=text)
    e.add_field(name='Finish guesses', value=f'**{len(s["guesses"])}** · /guess')
    add_standings(e,s)
    e.set_footer(text='Last monitor poll')
    if f['at']:
        e.timestamp = datetime.fromtimestamp(f['at']).astimezone()
    return e
