"""Masked Discord sign-in with optional Windows Credential Manager storage."""
import asyncio
import logging
import os
import tkinter as tk
from tkinter import messagebox, ttk
import webbrowser
import discord
import token_store
from tray import Tray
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


def token_prompt(rejected=False):
    report('Waiting for local Discord bot token.')
    w = window('Connect Brisket Bot')
    if rejected:
        note(w,'Discord rejected that token. Enter a valid token and select Remember to replace the saved one.')
    can_save = token_store.win32cred is not None
    if can_save:
        note(w,'Use the saved token for this installation or paste a bot token below.')
    else:
        note(w,'Windows Credential Manager support is unavailable. You can still paste a token for this session.')
    result = []

    def finish(value, save):
        result.append((value, save))
        field.delete(0,'end')
        w.destroy()

    def use_saved():
        try:
            value = token_store.read()
        except token_store.VaultError:
            return messagebox.showwarning('Brisket Bot','Could not read the saved token. Paste it below instead.',parent=w)
        if value is None:
            return messagebox.showinfo('Brisket Bot','No token saved here yet. Paste one and select Remember.',parent=w)
        finish(value, False)

    def forget():
        if not messagebox.askyesno('Forget saved token?',
                'Remove this installation’s token from Windows Credential Manager? It will still be valid in Discord.',parent=w):
            return
        try:
            removed = token_store.forget()
        except token_store.VaultError:
            return messagebox.showwarning('Brisket Bot','Removal failed. Check Windows Credential Manager.',parent=w)
        remember.set(False)
        messagebox.showinfo('Brisket Bot','Saved token removed.' if removed else 'No saved token found.',parent=w)

    if can_save:
        row = ttk.Frame(w)
        row.pack(fill='x',padx=24,pady=(0,14))
        ttk.Button(row,text='Connect with saved token',command=use_saved).pack(side='left',expand=True,fill='x',ipady=4)
        ttk.Button(row,text='Forget token',command=forget).pack(side='right',ipady=4)
    field = ttk.Entry(w,show='*',width=59,exportselection=False)
    field.pack(fill='x',padx=24,pady=(0,12),ipady=5)
    field.focus_set()
    remember = tk.BooleanVar(master=w,value=False)
    if can_save:
        tk.Checkbutton(w,text='Remember token in Windows Credential Manager',variable=remember,
                       bg='#152129',fg='#edf2f4',selectcolor='#152129',activebackground='#152129',
                       activeforeground='white').pack(anchor='w',padx=22,pady=(0,6))
        note(w,'Saving replaces the token for this folder after sign-in. Other apps running as your Windows user can access it.')
    def submit(event=None):
        value = field.get().strip()
        if not token_store.valid(value):
            w.bell()
            return
        finish(value, remember.get())
    field.bind('<Return>', submit)
    note(w,'Next, choose your server. Nothing is posted until you run /setup or resume a previously shared cook.')
    ttk.Button(w,text='Connect with entered token',command=submit).pack(fill='x',padx=24,pady=(0,22),ipady=5)
    w.mainloop()
    return result.pop() if result else None


async def pick(client, notice=None):
    report('Signed in. Waiting for local server selection.')
    invite = discord.utils.oauth_url(client.application_id,permissions=PERMS,scopes=('bot','applications.commands'))
    w = window('Choose your server')
    if notice:
        note(w, notice)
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


def connect(value, remember):
    previous_server = None
    # Bot.on_ready calls the picker only after Discord authentication succeeds.
    async def authenticated_picker(client):
        nonlocal remember
        if previous_server is not None:
            guild = client.get_guild(previous_server)
            if guild and not guild.unavailable:
                return guild
        notice = None
        if remember:
            remember = False
            try:
                token_store.save(value)
                notice = 'Token saved in Windows Credential Manager for this Windows account on this PC.'
            except token_store.VaultError:
                notice = 'Signed in, but Windows could not save this token. Keep your own copy.'
        return await pick(client, notice)

    try:
        while True:
            b = Bot(authenticated_picker)
            register(b)
            tray = Tray(b, LOCAL, lambda: token_store.save(value)) if os.name == 'nt' else None
            b.tray = tray
            try:
                b.run(value,log_handler=None)
            finally:
                if tray:
                    tray.stop()
            if isinstance(b.setup_error,str):
                messagebox.showerror('Brisket Bot', b.setup_error)
            if b.restart_requested is not True:
                return
            previous_server = b.chosen
    finally:
        value = None


def main():
    logging.disable(logging.CRITICAL)
    LOCAL.mkdir(exist_ok=True,parents=True)
    if os.name == 'nt':
        import msvcrt
        lock = (LOCAL/'running.lock').open('a+b')
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            messagebox.showinfo('Brisket Bot','The bot is already open. Check the notification area or the sign-in window.')
            return
    rejected = False
    while True:
        choice = token_prompt(rejected)
        if not choice:
            report('Canceled.')
            return
        try:
            connect(*choice)
            return
        except discord.LoginFailure:
            rejected = True
            report('Discord rejected that token. Copy the bot token from the Bot tab and try again.')
        except KeyboardInterrupt:
            return
        except Exception as e:
            report('Discord connection failed: '+type(e).__name__+'. Check network access and restart.')
            messagebox.showerror('Brisket Bot','Connection failed. Check network access and start the bot again.')
            return
        finally:
            choice = None


if __name__=='__main__':
    main()
