"""Live cook clock. Reads the smoker and bot files, writes only its own local times."""
import argparse
import json
import os
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, simpledialog
from cook import ROOT, DATA, LOG, epoch, read_feed

LOCAL = ROOT / '.local'
CLOCK = LOCAL / 'clock.json'
BG, PANEL, WHITE, DIM, HEAT, MINT = '#111b21','#1c2c34','#f8f4ea','#abc1cc','#ffac72','#64dfc2'


def display(seconds):
    h, r = divmod(max(0,int(seconds)),3600)
    return f'{h:02}:{r//60:02}:{r%60:02}'


def load(path):
    try:
        d = json.loads(path.read_text(encoding='utf-8'))
        return d if isinstance(d,dict) else {}
    except (OSError,ValueError):
        return {}


def valid(s, now):
    return (isinstance(s.get('cook'),str) and LOG.fullmatch(s['cook']) is not None
            and type(s.get('start')) is int and 0 < s['start'] <= now
            and (s.get('finished') is None or
                 type(s['finished']) is int and s['start'] <= s['finished'] <= now))


def times(s):
    result = {k:s.get(k) for k in ('cook','start','finished')}
    if type(s.get('rest_seconds')) is int and s['rest_seconds'] >= 0:
        result['rest_seconds'] = s['rest_seconds']
    if s.get('revealed'):
        result['revealed'] = True
    return result


def save(s, path=CLOCK):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(times(s)),encoding='utf-8')
    tmp.replace(path)


def bot_clock(name, now, directory=LOCAL):
    # Never combine different server histories. Import timestamps only.
    sessions = []
    for path in directory.glob('*-*.json'):
        s = load(path)
        if s.get('cook') == name and s.get('channel') and valid(s,now):
            sessions.append(times(s))
    return sessions[0] if len(sessions)==1 else None


def project(s, f, now):
    end = s.get('finished')
    result = {'elapsed':display((end or now)-s['start']), 'probe':'—', 'cavity':'—'}
    if end and 'rest_seconds' in s:
        result.update(note='Rested   ·   '+display(s['rest_seconds']), state='SERVED')
    elif end and s.get('revealed'):
        result.update(note='Rest time unrecorded', state='SERVED')
    elif end:
        result.update(note='Resting   ·   '+display(now-end), state='PULLED')
    elif f.get('cook') and f['cook'] != s['cook']:
        result.update(note='New log detected. Choose Set start to use it.', state='PRIOR COOK')
    elif not f.get('online'):
        result.update(note='No recent poll. Clock continues locally.', state='CLOCK ONLY')
    else:
        for field in ('probe','cavity'):
            n = f[field]
            if n is not None:
                result[field] = f'{n:g}°F'
        sources = []
        for key in ('probe','cavity'):
            age = max(0,now-f[key+'_at'])//60
            sources.append(key.title()+' '+(f'{age}m ago' if f[key] is not None else 'unavailable'))
        result.update(note='    ·    '.join(sources),state='COOKING')
    return result


class Clock:
    def __init__(self,w):
        self.w = w
        self.s = load(CLOCK)
        self.last = 0
        self.f = {}
        self.bot = None
        w.title('Brisket Bot  |  Cook clock')
        w.configure(bg=BG,padx=22,pady=18)
        w.resizable(False,False)

        def label(parent,txt,size,color=WHITE,bold=False,face='Segoe UI'):
            return tk.Label(parent,text=txt,bg=parent['bg'],fg=color,bd=0,
                            font=(face,size,'bold' if bold else 'normal'))
        header=tk.Frame(w,bg=BG)
        header.pack(fill='x')
        label(header,'BRISKET   /   ELAPSED',10,HEAT,True).pack(side='left')
        self.state=label(header,'',10,MINT,True)
        self.state.pack(side='right')
        self.time=label(w,'00:00:00',48,WHITE,True,'Consolas')
        self.time.pack(pady=(6,0))
        self.info=label(w,'',10,DIM)
        self.info.pack(pady=(0,16))
        row=tk.Frame(w,bg=BG)
        row.pack(fill='x')
        self.temps={}
        for key,color in [('probe',HEAT),('cavity',MINT)]:
            box=tk.Frame(row,bg=PANEL,pady=9)
            box.pack(side='left',expand=True,fill='both',padx=(0,4) if key=='probe' else (4,0))
            label(box,key.title(),10,DIM).pack()
            self.temps[key]=label(box,'—',20,color,True)
            self.temps[key].configure(width=9)
            self.temps[key].pack()
        self.note=label(w,'',10,DIM)
        self.note.configure(width=45)
        self.note.pack(pady=(10,15))
        controls=tk.Frame(w,bg=BG)
        controls.pack(fill='x')
        def button(txt,cmd):
            b=tk.Button(controls,text=txt,command=cmd,bg=PANEL,fg=WHITE,activebackground=MINT,
                        activeforeground=BG,relief='flat',bd=0,padx=10,pady=6,cursor='hand2',
                        font=('Segoe UI',10))
            b.pack(side='left',expand=True,fill='x',padx=2)
            return b
        self.edit=button('Set start',self.configure)
        self.pull=button('Mark pulled',self.mark)
        button('Dashboard',self.dashboard)
        if not valid(self.s,int(time.time())):
            self.s = bot_clock(read_feed().get('cook'),int(time.time())) or {}
            if self.s:
                save(self.s)
            else:
                self.configure()
        if not self.s:
            w.destroy()
            return
        self.tick()

    def dashboard(self):
        page = DATA/'dashboard.html'
        if page.is_file():
            os.startfile(str(page))

    def configure(self):
        f = read_feed()
        if not f.get('cook'):
            messagebox.showinfo('Cook clock','Wait for the first monitor log, then try again.',parent=self.w)
            return
        now = int(time.time())
        current = bot_clock(f['cook'],now)
        if current:
            self.s = current
        else:
            suggested=datetime.fromtimestamp(self.s['start']) if self.s.get('cook')==f['cook'] else datetime.now()
            value = simpledialog.askstring('Cook start','Enter the date and local time the meat went on.\nYYYY-MM-DD HH:MM (24-hour time)',
                initialvalue=suggested.strftime('%Y-%m-%d %H:%M'),parent=self.w)
            if value is None:
                return
            try:
                stamp=int(datetime.strptime(value.strip(),'%Y-%m-%d %H:%M').timestamp())
                if not 0 < stamp <= time.time():
                    raise ValueError
            except (ValueError,OverflowError,OSError):
                messagebox.showerror('Cook start','Use a valid date and time in the past.',parent=self.w)
                return
            self.s=dict(cook=f['cook'],start=stamp,finished=None)
        save(self.s)
        self.last=0

    def mark(self):
        if self.bot or bot_clock(self.s['cook'],int(time.time())):
            messagebox.showinfo('Shared cook','Use /finish in Discord to end this shared cook.',parent=self.w)
            return
        if messagebox.askyesno('Mark pulled','Freeze the elapsed time and start the rest clock? This affects the local clock only.',parent=self.w):
            self.s['finished']=int(time.time())
            save(self.s)

    def tick(self):
        now = int(time.time())
        if now != self.last:
            self.f = read_feed(now=now)
            self.bot = bot_clock(self.s['cook'],now)
            if self.bot and self.bot != self.s:
                self.s = self.bot
                save(self.s)
            self.last=now
        view=project(self.s,self.f,now)
        start=datetime.fromtimestamp(self.s['start']).astimezone()
        self.info.configure(text='Started '+start.strftime('%b %d  ·  %I:%M %p %z')+('  ·  Discord' if self.bot else ''))
        self.time.configure(text=view['elapsed'])
        self.state.configure(text=view['state'])
        self.note.configure(text=view['note'])
        for key, widget in self.temps.items():
            widget.configure(text=view[key])
        self.edit.configure(state='disabled' if self.bot and self.f.get('cook')==self.s['cook'] else 'normal')
        self.pull.configure(text='/finish in Discord' if self.bot else 'Mark pulled',
                            state='disabled' if self.s.get('finished') else 'normal')
        self.w.after(500,self.tick)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--start',help='Offset-aware ISO start time for the current log')
    args=ap.parse_args()
    if os.name == 'nt':
        import msvcrt
        LOCAL.mkdir(exist_ok=True,parents=True)
        lock=(LOCAL/'clock.lock').open('a+b')
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            messagebox.showinfo('Cook clock','Already running. Use Alt+Tab to find the cook clock.')
            return
    if args.start:
        s=dict(cook=read_feed().get('cook'),start=epoch(args.start),finished=None)
        if not valid(s,int(time.time())):
            ap.error('An existing log and a valid start in the past are required.')
        save(s)
    w=tk.Tk()
    Clock(w)
    w.mainloop()


if __name__=='__main__':
    main()
