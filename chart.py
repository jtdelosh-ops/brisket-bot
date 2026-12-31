import csv
import math
from datetime import datetime
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from cook import DATA, LOG, epoch, number


def samples(name, data=DATA, end=None):
    if not LOG.fullmatch(name):
        raise ValueError('Invalid cook')
    with (data / name).open(encoding='utf-8',newline='') as fp:
        rows = [(epoch(r.get('timestamp')), number(r.get('probe_f')) if r.get('status')=='live' else None,
                 number(r.get('cavity_f')) if r.get('cavity_status')=='live' else None) for r in csv.DictReader(fp)]
    rows = [r for r in rows if r[0] and (not end or r[0]<=end)]
    return rows


def chart(name, data=DATA, end=None):
    return draw(samples(name, data, end))


def compare(left, right, left_label, right_label):
    rows = []
    for s in (left, right):
        raw = s.get('series') or samples(s['cook'], end=s['finished'])
        series = [(t-s['start'], p) for t,p,_ in raw if t >= s['start']]
        if not any(p is not None for _,p in series):
            raise ValueError('No probe samples')
        rows.append(series)
    return draw([], comparison=(rows, left_label, right_label))


def draw(rows, comparison=None):
    if not comparison and not any(p is not None or c is not None for _,p,c in rows):
        raise ValueError('No samples')
    if comparison:
        lines, left_label, right_label = comparison
        first, last = 0, max(line[-1][0] for line in lines)
    else:
        lines = [[(r[0],r[idx]) for r in rows] for idx in (1,2)]
        first,last = rows[0][0],rows[-1][0]
    span = max(300,last-first)
    img = Image.new('RGB',(1100,565),'#151a22')
    d = ImageDraw.Draw(img)
    def label(x,y,value,size,color='#f8f4ec',anchor='lm',bold=False):
        try:
            font = ImageFont.truetype('segoeuib.ttf' if bold else 'segoeui.ttf',size)
        except OSError:
            font = ImageFont.load_default(size=size)
        d.text((x,y),value,font=font,fill=color,anchor=anchor)
    orange,green,muted = '#ffa065','#61dfc1','#acb9cc'
    label(52,52,'Probe  /  Elapsed time' if comparison else 'Smoker  /  Temperature history',33,bold=True)
    label(720,54,'●  '+(left_label if comparison else 'Probe'),22,orange,bold=True)
    label(900,54,'●  '+(right_label if comparison else 'Cavity'),22,green,bold=True)
    values=[n for line in lines for _,n in line if n is not None]
    low = max(0,math.floor((min(values+[150])-10)/25)*25)
    high = math.ceil((max(values+[225])+10)/25)*25
    x = lambda t: 102+925*(t-first)/span
    y = lambda v: 442-325*(v-low)/(high-low)
    for tick in range(low,high+1,25 if high-low<=200 else 50):
        d.line((102,y(tick),1027,y(tick)),fill='#323d4d',width=1)
        label(85,y(tick),f'{tick}°',19,muted,'rm')
    for i in range(6):
        t = first+span*i/5
        tick = f'{int(t)//3600}:{int(t)//60%60:02d}' if comparison else datetime.fromtimestamp(t).strftime('%H:%M')
        label(x(t),474,tick,19,muted,'mm')
    for line,color in [(lines[1],green),(lines[0],orange)]:
        prev = None
        for t,v in line:
            if v is None:
                prev = None
                continue
            if prev and 0<t-prev[0]<=180:
                d.line((x(prev[0]),y(prev[1]),x(t),y(v)),fill=color,width=5)
            else:
                d.circle((x(t),y(v)),4,fill=color)
            prev = (t,v)
        if prev:
            d.circle((x(prev[0]),y(prev[1])),7,fill=color)
    stamp = 'Hours : minutes since each cook started' if comparison else datetime.fromtimestamp(last).astimezone().strftime('%b %d, %Y   •   Last poll %H:%M %z')
    label(52,530,'°F   /   '+stamp+'   •   Gaps indicate missing or stale readings',18,muted)
    out = BytesIO()
    img.save(out,format='PNG')
    out.seek(0)
    return out
