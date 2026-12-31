"""Per-channel cook records and scores. The current session owns the archive."""
from collections import defaultdict
from copy import deepcopy

import discord

CHECKS = {'firm': ('Still firm', 20), 'close': ('Almost there', 10), 'tender': ('Probe tender', 0)}
MEATS = ('Brisket', 'Pork shoulder', 'Ribs', 'Chicken', 'Other')
MILESTONES = (150, 165, 180, 195, 203)


def thresholds(s):
    if s.get('meat', 'Brisket') == 'Brisket':
        return MILESTONES
    return (s['check_at'],) if s.get('check_at') else ()


def clean(text):
    # Keep user-entered titles and notes plain, including on old dashboards.
    text = ' '.join(text.split()).replace('<', '‹').replace('>', '›').replace('@', '＠')
    return discord.utils.escape_markdown(text)


def title(s):
    return s.get('details', {}).get('name') or s.get('meat', 'Brisket')


def snapshot(s):
    return deepcopy({k: v for k, v in s.items() if k != 'archive'})


def rollover(old):
    if not old:
        return []
    archive = list(old.get('archive', []))
    if old.get('finished'):
        record = snapshot(old)
        record['channel'] = old.get('channel') or old.get('paused_channel')
        record['archived'] = True
        archive.append(record)
    return archive


def records(s):
    """Oldest first. Include the current cook only once it has been pulled."""
    history = [r for r in s.get('archive', []) if r['channel'] == s['channel']]
    if s.get('finished'):
        history.append(s)
    return history


def stage(s):
    if s.get('revealed'):
        return 'The reveal'
    if s.get('finished'):
        return 'Resting' if s.get('rest_started') and not s.get('archived') else 'Cook complete'
    check_at = 195 if s.get('meat','Brisket') == 'Brisket' else s.get('check_at')
    checking = s.get('checks') or check_at in s.get('milestones', [])
    return 'Checking tenderness' if checking else 'Smoking'


def record_check(s, kind, now, probe):
    label, minutes = CHECKS[kind]
    s.setdefault('checks', []).append(dict(at=now, result=label, probe=probe))
    s['due'] = now + 60 * minutes if minutes else None
    return minutes


def finish_record(s, now, feed, manual=None):
    s.update(finished=now, rest_started=True, due=None)
    if manual is not None:
        s.update(final=manual, final_source='Host')
    elif feed.get('cook') == s['cook'] and feed.get('probe') is not None:
        s.update(final=feed['probe'], final_source='Probe', final_at=feed.get('probe_at'))
    else:
        s['final'] = None


def reveal_record(s, now, minutes=None):
    if minutes is not None:
        if s['finished'] + minutes * 60 > now:
            raise ValueError('Rest time cannot exceed time since the pull.')
        s['rest_seconds'] = minutes * 60
    elif not s.get('revealed') and s.get('rest_started'):
        s['rest_seconds'] = now - s['finished']
    s.setdefault('revealed', now)


def winners(s):
    if not s.get('finished') or not s['guesses']:
        return [], None
    errors = {uid: abs(stamp - s['finished']) for uid, stamp in s['guesses'].items()}
    best = min(errors.values())
    return [uid for uid, error in errors.items() if error == best], best


def champion(s):
    ids, diff = winners(s)
    if not ids:
        return 'No guesses this cook.'
    names = ', '.join(f'<@{int(uid)}>' for uid in ids[:4])
    if len(ids) > 4:
        names += f' and {len(ids)-4} more'
    return f'🏆 {names} · off by {diff//60}m {diff%60:02d}s'


def scores(s):
    stats = defaultdict(lambda: dict(played=0, wins=0, best=None))
    for r in records(s):
        ids, _ = winners(r)
        won = set(ids)
        for uid, t in r['guesses'].items():
            row = stats[uid]
            row['played'] += 1
            row['wins'] += int(uid in won)
            diff = abs(t-r['finished'])
            if row['best'] is None or diff < row['best']:
                row['best'] = diff
    return sorted(stats.items(), key=lambda pair: (-pair[1]['wins'], pair[1]['best'], int(pair[0])))


def badges(row):
    return [name for name, earned in (
        ('🎯 Sharpshooter', row['best'] <= 60),
        ('🏆 Closest guess', row['wins'] > 0),
        ('👑 Repeat champion', row['wins'] >= 2),
        ('🔥 Regular', row['played'] >= 3),
    ) if earned]


def rating_text(s):
    votes = s.get('votes', {})
    if not votes:
        return 'Be the first to rate this cook.'
    return f'★ {sum(votes.values()) / len(votes):.1f} / 5 · {len(votes)} rating(s)'


def describe(s):
    d = s.get('details', {})
    lines = []
    if d.get('name') or s.get('meat', 'Brisket') != 'Brisket':
        lines.append('**' + title(s) + '**')
    items = [f'{key.title()} · {d[key]}' for key in ('cut', 'weight', 'wood', 'wrap') if d.get(key)]
    if items:
        lines.append('   |   '.join(items))
    if d.get('notes'):
        lines.append(d['notes'])
    if stage(s) == 'Checking tenderness' and not s.get('checks'):
        lines.append('Host · use **/check** to record tenderness.')
    if s.get('checks'):
        last = s['checks'][-1]
        probe = f" · {last['probe']:g}°F" if last['probe'] is not None else ''
        lines.append(f"Last check · {last['result']}{probe} · <t:{last['at']}:t>")
    if s.get('due') and not s['finished']:
        lines.append(f"Next check <t:{s['due']}:R>")
    if s['finished']:
        lines.append(champion(s))
        if s.get('verdict'):
            lines.append('**Pitmaster** · ' + s['verdict'])
        if s.get('revealed'):
            lines.append(rating_text(s))
    return '\n'.join(lines) or None
