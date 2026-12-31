"""Local SmartHQ sign-in. Keep input in memory and report only classified errors."""
import json
import tkinter as tk
from tkinter import ttk
from urllib.error import HTTPError
import monitor
error_names = ('invalid_client', 'invalid_grant', 'invalid_request', 'invalid_scope',
               'unsupported_grant_type', 'unauthorized_client', 'access_denied',
               'server_error', 'temporarily_unavailable', 'redirect_uri_mismatch')


def classify(exc):
    try:
        info = json.loads(exc.read(8192))
        if isinstance(info, dict):
            code = info.get("error")
            if code in error_names:
                return code
            msg = str(info.get('error_description', '') or info.get('message', '')).lower()
            for keyword, category in [('redirect', 'redirect URI'), ('callback', 'callback'),
                                      ('client secret', 'client secret'), ('client_id', 'client ID'),
                                      ('expired', 'expiration'), ('authorization code', 'authorization code'),
                                      ('invalid client', 'invalid client')]:
                if keyword in msg:
                    return category
    except Exception:
        pass
    return 'unspecified'


def validate(client, secret):
    if not client or not secret:
        return 'Fill in both fields.'
    if client == secret:
        return 'The same value was pasted into both fields.'
    if any(not value.isascii() or not value.isprintable() or ' ' in value
           or set(value) <= set('*xX.') for value in (client, secret)):
        return 'Masked text, spaces or unsupported characters detected. Check both fields.'
    return ''


def ask():
    win = tk.Tk()
    win.title('Connect SmartHQ | Brisket Monitor')
    win.resizable(False, False)
    box = ttk.Frame(win, padding=24)
    box.grid()
    ttk.Label(box, text='Connect SmartHQ', font=('Segoe UI', 16, 'bold')).grid(sticky='w')
    ttk.Label(box, text='Paste both values from your SmartHQ developer app.\nThey stay in memory and go only to SmartHQ.').grid(sticky='w', pady=(6,10))
    fields = []
    for name in ('Client ID', 'Client Secret'):
        ttk.Label(box, text=name).grid(sticky='w', pady=(6,2))
        field = ttk.Entry(box, show='*', width=52, exportselection=False)
        field.grid(sticky='ew', ipady=4)
        fields.append(field)
    warning = ttk.Label(box, text='', foreground='#a12817', wraplength=375)
    warning.grid(sticky='w', pady=6)
    ttk.Label(box, text='SmartHQ grants account-wide access. This monitor only\nreads device state. Approve access in your browser.').grid(sticky='w')
    result = []
    def submit(event=None):
        values = [field.get().strip() for field in fields]
        message = validate(*values)
        if message:
            warning.config(text=message)
            return
        result.extend(values)
        for field in fields:
            field.delete(0, 'end')
        win.destroy()
    ttk.Button(box, text='Continue to SmartHQ', command=submit).grid(sticky='ew', pady=(16,0), ipady=5)
    fields[0].focus_set()
    fields[0].bind('<Return>', lambda event: fields[1].focus_set())
    fields[1].bind('<Return>', submit)
    win.protocol('WM_DELETE_WINDOW', win.destroy)
    win.mainloop()
    if not result:
        raise KeyboardInterrupt
    return result


def run():
    while True:
        try:
            monitor.main(credential_prompt=ask)
            return
        except (EOFError, KeyboardInterrupt):
            print('Monitor stopped.')
            return
        except Exception as exc:
            # Avoid printing URLs, response bodies or credentials.
            detail = type(exc).__name__
            if isinstance(exc, HTTPError):
                detail = f'HTTP {exc.code} ({classify(exc)})'
            elif isinstance(exc, RuntimeError) and str(exc).startswith('No SmartHQ smoker'):
                detail = 'No smoker found on this account'
            print('Setup failed:', detail)
        try:
            input('Press Enter to retry, or close this window to stop. ')
        except (EOFError, KeyboardInterrupt):
            return


if __name__ == '__main__':
    run()
