"""Windows notification area controls. Win32 runs in its own message thread."""
import asyncio
import threading
import webbrowser

import token_store
from cook import DATA, ROOT

try:
    import win32con as con
    import win32gui as gui
except (ImportError, OSError):
    gui = None


def dashboard_url(client):
    session = client.session or {}
    ids = client.chosen, session.get('channel'), session.get('message')
    if all(type(n) is int and n > 0 for n in ids):
        return 'https://discord.com/channels/' + '/'.join(map(str, ids))
    return None


def icon_path(local):
    """Package the existing bot artwork as a Windows icon in private app data."""
    from PIL import Image
    local.mkdir(exist_ok=True, parents=True)
    icon = local / 'Brisket-Bot.ico'
    source = ROOT / 'Brisket-Bot.png'
    if not icon.is_file() or icon.stat().st_mtime < source.stat().st_mtime:
        with Image.open(source) as art:
            art.save(icon, format='ICO', sizes=[(n,n) for n in (16,20,24,32,40,48,64,128,256)])
    return icon


class Tray:
    def __init__(self, client, local, save_current):
        self.client = client
        self.local = local
        self.save_current = save_current
        self.hwnd = self.icon = self.thread = None
        self.started = threading.Event()
        self.done = threading.Event()
        self.status = 'Connecting'
        self.failed = False

    def start(self):
        self.loop = asyncio.get_running_loop()
        self.thread = threading.Thread(target=self._run, name='Brisket tray', daemon=True)
        self.thread.start()

    def update(self, status):
        self.status = status
        self._signal(1)

    def _signal(self, offset):
        if self.hwnd:
            try:
                gui.PostMessage(self.hwnd, con.WM_APP + offset, 0, 0)
            except gui.error:
                pass  # Window already closed.

    def stop(self):
        self.done.set()
        self._signal(2)
        if self.thread:
            self.thread.join(timeout=2)
        self.save_current = None

    def _notify(self, operation):
        flags = gui.NIF_ICON | gui.NIF_MESSAGE | gui.NIF_TIP
        gui.Shell_NotifyIcon(operation, (self.hwnd, 1, flags, con.WM_APP+3,
                                         self.icon, 'Brisket Bot · '+self.status))

    def _run(self):
        if gui is None:
            self.failed = True
            self.started.set()
            return
        cls = gui.WNDCLASS()
        cls.lpszClassName = 'BrisketBotTray' + str(id(self))
        cls.hInstance = gui.GetModuleHandle(None)
        cls.lpfnWndProc = self._window
        registered = False
        try:
            self.taskbar = gui.RegisterWindowMessage('TaskbarCreated')
            self.icon = gui.LoadImage(0, str(icon_path(self.local)), con.IMAGE_ICON, 0, 0,
                                       con.LR_LOADFROMFILE | con.LR_DEFAULTSIZE)
            gui.RegisterClass(cls)
            registered = True
            self.hwnd = gui.CreateWindow(cls.lpszClassName, 'Brisket Bot tray', 0,
                                         0,0,0,0,0,0,cls.hInstance,None)
            self._notify(gui.NIM_ADD)
            self.started.set()
            if not self.done.is_set():
                gui.PumpMessages()
        except Exception:
            self.failed = True
        finally:
            self.started.set()
            if self.hwnd:
                try:
                    gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd,1))
                except gui.error:
                    pass
                if gui.IsWindow(self.hwnd):
                    gui.DestroyWindow(self.hwnd)
                self.hwnd = None
            if self.icon:
                gui.DestroyIcon(self.icon)
                self.icon = None
            if registered:
                gui.UnregisterClass(cls.lpszClassName, cls.hInstance)

    def _window(self, hwnd, msg, wp, lp):
        if msg == con.WM_APP+2:
            gui.PostQuitMessage(0)
        elif msg == con.WM_APP+1 or msg == self.taskbar:
            try:
                self._notify(gui.NIM_ADD if msg == self.taskbar else gui.NIM_MODIFY)
            except gui.error:
                pass
        elif msg == con.WM_APP+3 and not self.done.is_set():
            if lp == con.WM_RBUTTONUP:
                self._menu()
            elif lp == con.WM_LBUTTONDBLCLK:
                self.action('discord')
        elif msg == con.WM_CLOSE:
            self.action('shutdown')
        else:
            return gui.DefWindowProc(hwnd,msg,wp,lp)
        return 0

    def _menu(self):
        entries = [
            (None, 'Brisket Bot  ·  '+self.status),
            ('discord', 'Open Discord dashboard'),
            ('local', 'Open local dashboard'),
            ('restart', 'Restart bot…'),
            ('token', 'Manage saved token'),
            ('shutdown', 'Shut down bot…'),
        ]
        menu = gui.CreatePopupMenu()
        try:
            for i,(key,label) in enumerate(entries,1):
                if i in (2,4,6):
                    gui.AppendMenu(menu,con.MF_SEPARATOR,0,'')
                if key == 'token':
                    tokens = gui.CreatePopupMenu()
                    gui.AppendMenu(menu,con.MF_POPUP,tokens,label)
                    gui.AppendMenu(tokens,con.MF_STRING,7,'Save current token…')
                    gui.AppendMenu(tokens,con.MF_STRING,8,'Forget token…')
                else:
                    gui.AppendMenu(menu,con.MF_STRING if key else con.MF_GRAYED,i,label)
            x,y = gui.GetCursorPos()
            gui.SetForegroundWindow(self.hwnd)
            selected = gui.TrackPopupMenu(menu,con.TPM_RETURNCMD | con.TPM_RIGHTBUTTON,
                                          x,y,0,self.hwnd,None)
            gui.PostMessage(self.hwnd,con.WM_NULL,0,0)
        finally:
            gui.DestroyMenu(menu)
        if selected and not self.done.is_set():
            self.action({7:'save',8:'forget'}[selected] if selected in (7,8) else entries[selected-1][0])

    def _ask(self, text, buttons=0):
        return gui.MessageBox(self.hwnd, text, 'Brisket Bot', buttons | con.MB_SETFOREGROUND)

    def _manage(self,key):
        message = ('Save or replace the connected bot token in Windows Credential Manager? '
                   'Other applications running as your Windows user can access it.' if key == 'save' else
                   'Remove the saved copy? This session will stay connected.')
        if self._ask(message, con.MB_YESNO | con.MB_DEFBUTTON2) != con.IDYES or self.done.is_set():
            return
        try:
            if key == 'save':
                self.save_current()
                self._ask('Saved in Windows Credential Manager.')
            else:
                removed = token_store.forget()
                self._ask('Saved token removed.' if removed else 'No saved token found.')
        except token_store.VaultError:
            self._ask('Could not update Windows Credential Manager. Your session is still connected.')

    def action(self, key):
        if self.done.is_set():
            return
        if key in ('discord','local'):
            path = DATA / 'dashboard.html'
            url = dashboard_url(self.client) if key == 'discord' else (path.as_uri() if path.is_file() else None)
            if not url:
                self._ask('Use /setup to share a dashboard first.' if key=='discord'
                          else 'Start the smoker monitor to create a local dashboard.')
            elif not webbrowser.open(url):
                self._ask('Could not open the default browser.')
        elif key in ('save','forget'):
            self._manage(key)
        elif key in ('shutdown','restart'):
            text = ('Restart Brisket Bot on this server using the current sign-in?' if key == 'restart'
                    else 'Shut down Brisket Bot? Alerts and dashboard updates will stop until you start it again.')
            if self._ask(text+'\n\nThe smoker and its monitor will keep running.',
                         con.MB_YESNO | con.MB_DEFBUTTON2) == con.IDYES:
                if not self.done.is_set() and not self.loop.is_closed():
                    self.loop.call_soon_threadsafe(self._request_exit, key == 'restart')

    def _request_exit(self, restart):
        if not self.done.is_set():
            self.loop.create_task(self.client.request_exit(restart=restart))
