"""Windows launcher for the bot, local smoker monitor and cook clock."""
from pathlib import Path
import runpy
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

from bot import LOCAL
from cook import ROOT
from tray import icon_path

MONITOR = ROOT / 'connect.py'
TOOLS = {
    'bot': ('Brisket Bot', 'Discord dashboard, reminders and tray controls'),
    'monitor': ('Smoker monitor', 'Sign in to SmartHQ and collect temperatures'),
    'clock': ('Cook clock', 'Show elapsed time and the latest readings'),
}


def command(key):
    directory = Path(sys.executable).parent
    if key == 'monitor':
        # The monitor needs a console for device selection and Ctrl+C.
        return [str(directory/'python.exe'),'-B',str(ROOT/'desktop.py'),'--monitor']
    script = {'clock':'cook_clock.py', 'bot':'start.py'}[key]
    return [str(directory/'pythonw.exe'),'-B',str(ROOT/script)]


def launch(key):
    return subprocess.Popen(command(key),cwd=ROOT,
                            creationflags=subprocess.CREATE_NEW_CONSOLE if key=='monitor' else 0)


def monitor():
    import msvcrt
    LOCAL.mkdir(exist_ok=True,parents=True)
    with (LOCAL/'monitor.lock').open('a+b') as lock:
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            return messagebox.showinfo('Smoker monitor','The monitor is already open. Check its console window.')
        sys.argv = [str(MONITOR)]
        sys.path.insert(0,str(MONITOR.parent))
        runpy.run_path(str(MONITOR),run_name='__main__')


def install():
    from win32com.client.dynamic import Dispatch
    shell = Dispatch('WScript.Shell')
    destination = Path(shell.SpecialFolders('Desktop')) / 'Brisket Bot.lnk'
    python = Path(sys.executable).with_name('pythonw.exe')
    arguments = subprocess.list2cmdline(['-B',str(ROOT/'desktop.py')])
    shortcut = shell.CreateShortcut(str(destination))
    if destination.exists() and (Path(shortcut.TargetPath) != python or shortcut.Arguments != arguments):
        raise FileExistsError('A different Brisket Bot shortcut already exists on this desktop.')
    shortcut.TargetPath = str(python)
    shortcut.Arguments = arguments
    shortcut.WorkingDirectory = str(ROOT)
    shortcut.Description = 'Open Brisket Bot, the smoker monitor or the cook clock'
    shortcut.IconLocation = str(icon_path(LOCAL)) + ',0'
    shortcut.Save()
    check = shell.CreateShortcut(str(destination))
    if not destination.is_file() or Path(check.TargetPath)!=python or check.Arguments!=arguments:
        raise OSError('Could not verify the desktop shortcut.')
    print('Brisket Bot desktop shortcut is ready.')


def launcher():
    root = tk.Tk()
    root.title('Brisket Bot')
    root.configure(bg='#112128',padx=24,pady=22)
    root.resizable(False,False)
    root.iconbitmap(str(icon_path(LOCAL)))
    header = tk.Frame(root,bg='#112128')
    header.pack(fill='x',pady=(0,16))
    logo = tk.PhotoImage(file=str(ROOT/'Brisket-Bot.png')).subsample(22)
    tk.Label(header,image=logo,bg='#112128').pack(side='left',padx=(0,12))
    tk.Label(header,text='Brisket Bot',font=('Segoe UI',19,'bold'),bg='#112128',
             fg='#ffae72').pack(side='left')
    note = tk.StringVar(value='Choose what to open. Each app runs independently.')

    def open_tool(key):
        try:
            launch(key)
            note.set('Opening '+TOOLS[key][0]+'…  You can close this launcher.')
        except OSError:
            messagebox.showerror('Brisket Bot','Could not launch the app. Check the installation.',parent=root)

    for key,(name,detail) in TOOLS.items():
        row = tk.Frame(root,bg='#1c343f')
        row.pack(fill='x',pady=4)
        button = tk.Button(row, text=name+'   ›',command=lambda key=key:open_tool(key),
                           font=('Segoe UI',12,'bold'),bg='#1c343f',fg='#f3f4ed',
                           activebackground='#28515a',activeforeground='#94f0d5',anchor='w',
                           relief='flat',bd=0,cursor='hand2',padx=14,pady=7)
        button.pack(fill='x')
        desc = tk.Label(row,text=detail,bg='#1c343f',fg='#bdd0d5',font=('Segoe UI',10),cursor='hand2')
        desc.pack(anchor='w',padx=15,pady=(0,12))
        desc.bind('<Button-1>',lambda event,key=key:open_tool(key))
        button.bind('<Return>',lambda event,key=key:open_tool(key))
    tk.Label(root,textvariable=note,font=('Segoe UI',10),bg='#112128',fg='#83e2cb',
             anchor='w',width=52).pack(fill='x',pady=(12,0))
    root.mainloop()


if __name__=='__main__':
    if '--install' in sys.argv:
        install()
    elif '--monitor' in sys.argv:
        monitor()
    else:
        launcher()
