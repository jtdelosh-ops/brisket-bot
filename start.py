"""Local interactive sign-in. No token files, command-line secrets or HTTP service."""
import asyncio
import logging
import os
import sys
import tkinter as tk
from tkinter import ttk
import webbrowser
import discord
from bot import Bot, LOCAL, PERMS, register, report


def window(title):
    w = tk.Tk()
    w.title('Brisket Bot')
    w.resizable(False,False)
    w.configure(background='#152129')
    w.attributes('-topmost', True)
    w.after(800,lambda:w.attributes('-topmost',False))
    tk.Label(w,text=title,fg='#ffae72',bg='#152129',font=('Segoe UI',17,'bold')).pack(anchor='w',padx=24,pady=(20,8))
    return w


def note(w,text):
    tk.Label(w,text=text,justify='left',wraplength=438,fg='#edf2f4',bg='#152129',font=('Segoe UI',10)).pack(anchor='w',padx=24,pady=(0,14))


def token_prompt():
    report('Waiting for local Discord bot token.')
    w = window('Connect Brisket Bot')
    note(w,'Paste the bot token from Developer Portal → Bot → Reset Token. Use a dedicated app. The token stays in memory and goes only to Discord.')
    field = ttk.Entry(w,show='*',width=59,exportselection=False)
    field.pack(fill='x',padx=24,pady=(0,12),ipady=5)
    field.focus_set()
    result = []
    def submit(event=None):
        value = field.get().strip()
        if not value or not value.isascii() or not value.isprintable() or ' ' in value:
            w.bell()
            return
        result.append(value)
        field.delete(0,'end')
        w.destroy()
    field.bind('<Return>', submit)
    note(w,'Next, choose your server. Nothing is posted until you run /setup or resume a previously shared cook.')
    ttk.Button(w,text='Connect to Discord',command=submit).pack(fill='x',padx=24,pady=(0,22),ipady=5)
    w.mainloop()
    return result.pop() if result else None


async def pick(client):
    report('Signed in. Waiting for local server selection.')
    invite = discord.utils.oauth_url(client.application_id,permissions=PERMS,scopes=('bot','applications.commands'))
    w = window('Choose your server')
    note(w,'Add this app to a server you manage, then choose it below. Registering updates this app’s slash commands in that server.')
    ttk.Button(w,text='Open Discord invite',command=lambda:webbrowser.open(invite)).pack(fill='x',padx=24,ipady=4,pady=(0,14))
    field = ttk.Combobox(w,state='readonly',width=58)
    field.pack(fill='x',padx=24,ipady=4,pady=(0,14))
    note(w,'New servers appear automatically. Use /setup in a regular text channel to share the current cook and enable alerts.')
    result = []
    def accept():
        if field.get() in options:
            result.append(options[field.get()])
        else:
            w.bell()
    button = ttk.Button(w,text='Register commands on selected server',command=accept)
    button.pack(fill='x',padx=24,pady=(0,24),ipady=5)
    w.protocol('WM_DELETE_WINDOW',lambda:result.append(None))
    options = None
    try:
        while not result and not client.is_closed():
            current = {f'{g.name}   ({g.id})':g for g in client.guilds if not g.unavailable}
            if current != options:
                options = current
                field['values'] = list(current)
                if field.get() not in current:
                    field.set(next(iter(current)) if len(current)==1 else '')
                button.configure(state='normal' if current else 'disabled')
            w.update()
            await asyncio.sleep(0.1)
    finally:
        w.destroy()
    return result[0] if result else None


def main():
    logging.disable(logging.CRITICAL)
    LOCAL.mkdir(exist_ok=True,parents=True)
    if os.name == 'nt':
        import msvcrt
        lock = (LOCAL/'running.lock').open('a+b')
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            print('Brisket Bot is already open.')
            return
    while True:
        value = token_prompt()
        if not value:
            report('Canceled.')
            return
        b = Bot(pick)
        register(b)
        try:
            b.run(value,log_handler=None)
            return
        except discord.LoginFailure:
            report('Discord rejected that token. Copy the bot token from the Bot tab and try again.')
        except KeyboardInterrupt:
            return
        except Exception as e:
            report('Discord connection failed: '+type(e).__name__+'. Check network access and restart.')
            return
        finally:
            value = None


if __name__=='__main__':
    main()
