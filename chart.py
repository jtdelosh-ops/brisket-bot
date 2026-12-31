import csv
import math
from datetime import datetime
from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
from cook import DATA, LOG, epoch, number


def chart(name, data=DATA, end=None):
    if not LOG.fullmatch(name):
        raise ValueError('Invalid cook')
    with (data / name).open(encoding='utf-8',newline='') as fp:
        rows = [(epoch(r.get('timestamp')), number(r.get('probe_f')) if r.get('status')=='live' else None,
                 number(r.get('cavity_f')) if r.get('cavity_status')=='live' else None) for r in csv.DictReader(fp)]
    rows = [r for r in rows if r[0] and (not end or r[0]<=end)]
    if not any(p is not None or c is not None for _,p,c in rows):
        raise ValueError('No samples')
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
    label(52,52,'Brisket  /  Temperature history',33,bold=True)
    label(765,54,'●  Probe',22,orange,bold=True)
    label(919,54,'●  Cavity',22,green,bold=True)
    values=[n for row in rows for n in row[1:] if n is not None]
    low = max(0,math.floor((min(values+[150])-10)/25)*25)
    high = math.ceil((max(values+[225])+10)/25)*25
    x = lambda t: 102+925*(t-first)/span
    y = lambda v: 442-325*(v-low)/(high-low)
    for tick in range(low,high+1,25 if high-low<=200 else 50):
        d.line((102,y(tick),1027,y(tick)),fill='#323d4d',width=1)
        label(85,y(tick),f'{tick}°',19,muted,'rm')
    for i in range(6):
        t = first+span*i/5
        label(x(t),474,datetime.fromtimestamp(t).strftime('%H:%M'),19,muted,'mm')
    for idx,color in [(2,green),(1,orange)]:
        prev = None
        for row in rows:
            t,v = row[0],row[idx]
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
    label(52,530,'°F   /   '+datetime.fromtimestamp(last).astimezone().strftime('%b %d, %Y   •   Last poll %H:%M %z')+'   •   Gaps indicate missing or stale readings',18,muted)
    out = BytesIO()
    img.save(out,format='PNG')
    out.seek(0)
    return out
