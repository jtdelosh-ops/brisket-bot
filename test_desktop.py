"""Offline tests for Discord shutdown, restart, tray actions and launch routes."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
import bot
import desktop
import start
import tray
from cook import DATA


class Shutdown(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = bot.Bot(None)
        bot.register(self.client)
        self.client.chosen, self.client.host = 10, 20
        self.i = SimpleNamespace(guild_id=10,user=SimpleNamespace(id=20),
                                 channel_id=30,data={'name':'shutdown'},response=AsyncMock())
        self.enterContext(patch.object(bot,'report'))

    async def prompt(self):
        self.assertTrue(await self.client.gate(self.i))
        await self.client.tree.get_command('shutdown').callback(self.i)
        args = self.i.response.send_message.await_args.kwargs
        self.assertTrue(args['ephemeral'])
        return args['view']

    async def test_owner_check_cancel_and_replay(self):
        self.client.close = AsyncMock()
        view = await self.prompt()
        self.assertEqual(view.timeout,45)
        for name,value in (('guild_id',42),('channel_id',42)):
            old = getattr(self.i,name)
            setattr(self.i,name,value)
            await view.confirm.callback(self.i)
            setattr(self.i,name,old)
        self.i.user.id = 11
        await view.confirm.callback(self.i)
        self.client.close.assert_not_awaited()
        self.i.user.id = 20
        await view.cancel.callback(self.i)
        await view.confirm.callback(self.i)
        self.client.close.assert_not_awaited()
        view = await self.prompt()
        await view.confirm.callback(self.i)
        self.client.close.assert_awaited_once()
        self.assertFalse(self.client.restart_requested)
        self.assertIsNone(self.i.response.edit_message.await_args.kwargs['view'])
        self.assertFalse(await self.client.gate(self.i))

    async def test_shutdown_drains_writer_and_preserves_cook(self):
        self.client.session = {'channel':30,'guesses':{'21':123},'due':300}
        view = await self.prompt()
        async with self.client.lock:
            task = asyncio.create_task(view.confirm.callback(self.i))
            await asyncio.sleep(0)
            self.assertFalse(self.client.is_closed())
        await task
        self.assertTrue(self.client.is_closed())
        self.assertEqual(self.client.session,{'channel':30,'guesses':{'21':123},'due':300})

    async def test_exit_interrupts_gateway_backoff(self):
        started = asyncio.Event()
        async def wait_forever(*args,**kwargs):
            started.set()
            await asyncio.Event().wait()
        with patch.object(discord.Client,'connect',wait_forever):
            task = asyncio.create_task(self.client.connect())
            await started.wait()
            await self.client.request_exit(restart=True)
            await asyncio.wait_for(task,timeout=2)
            self.assertTrue(self.client.restart_requested)

    async def test_connection_states(self):
        self.client.tray = Mock()
        await self.client.on_disconnect()
        await self.client.on_resumed()
        self.assertEqual([c.args[0] for c in self.client.tray.update.call_args_list],
                         ['Disconnected · reconnecting','Connected'])

    async def test_tray_schedules_on_discord_loop(self):
        t = tray.Tray(self.client,Path('.'),None)
        t.loop = asyncio.get_running_loop()
        invoked = asyncio.Event()
        self.client.request_exit = AsyncMock(side_effect=lambda restart:invoked.set())
        with patch.object(t,'_ask',return_value=tray.con.IDYES):
            await asyncio.to_thread(t.action,'restart')
            await asyncio.wait_for(invoked.wait(),timeout=3)
        self.client.request_exit.assert_awaited_once_with(restart=True)


class WindowsControls(unittest.TestCase):
    def setUp(self):
        self.bot = SimpleNamespace(chosen=1,session={'channel':2,'message':3})
        self.save = Mock()
        self.tray = tray.Tray(self.bot,Path('.'),self.save)
        self.ask = self.enterContext(patch.object(self.tray,'_ask'))

    def test_dashboard_routes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tray,'DATA',Path(tmp)), \
                patch.object(tray.webbrowser,'open',return_value=True) as launch:
            self.tray.action('discord')
            launch.assert_called_once_with('https://discord.com/channels/1/2/3')
            self.bot.session['channel'] = None
            self.tray.action('discord')
            self.tray.action('local')
            self.assertEqual(launch.call_count,1)
            path = Path(tmp)/'dashboard.html'
            path.touch()
            self.tray.action('local')
            launch.assert_called_with(path.as_uri())

    def test_confirmation_and_vault_actions(self):
        with patch.object(tray.token_store,'forget') as forget:
            self.ask.return_value = tray.con.IDNO
            for action in ('save','forget','shutdown','restart'):
                self.tray.action(action)
            self.save.assert_not_called()
            forget.assert_not_called()
            self.ask.return_value = tray.con.IDYES
            self.tray.action('save')
            self.tray.action('forget')
            self.save.assert_called_once()
            forget.assert_called_once()
            self.tray.stop()
            self.tray.action('save')
            self.save.assert_called_once()

    def test_desktop_launcher_routes(self):
        with patch.object(desktop.subprocess,'Popen') as spawn:
            for key, filename in [('bot','start.py'),('monitor','desktop.py'),('clock','cook_clock.py')]:
                desktop.launch(key)
                cmd = spawn.call_args.args[0]
                self.assertEqual(Path(cmd[2]).name,filename)
                self.assertEqual(Path(cmd[0]).name,'python.exe' if key=='monitor' else 'pythonw.exe')
                self.assertEqual('--monitor' in cmd,key=='monitor')
                self.assertTrue((desktop.ROOT/filename).is_file())
        self.assertTrue(desktop.MONITOR.is_file())

    def test_monitor_launchers_share_lock(self):
        cmd = DATA.parent/'RUN-MONITOR.cmd'
        self.assertIn('desktop.py --monitor',cmd.read_text(encoding='utf8'))
        self.assertEqual(desktop.command('monitor')[-2:],[str(desktop.ROOT/'desktop.py'),'--monitor'])
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(desktop,'LOCAL',Path(folder)), \
                patch.object(desktop.messagebox,'showinfo') as warning, \
                patch.object(desktop.runpy,'run_path') as run, \
                patch.object(desktop.sys,'argv',[]),patch.object(desktop.sys,'path',list(desktop.sys.path)):
            # Simulate a second launch while the first monitor holds its lock.
            run.side_effect = lambda *a,**kw: desktop.monitor()
            desktop.monitor()
            run.assert_called_once()
            warning.assert_called_once()
            run.side_effect = None
            desktop.monitor()
            self.assertEqual(run.call_count,2)

    def test_restart_reuses_server_without_vault_access(self):
        guild = SimpleNamespace(id=42,unavailable=False)
        events = []
        def make_client(picker):
            client = SimpleNamespace(chosen=42,setup_error=None,restart_requested=not events)
            client.get_guild = lambda n:guild if n==42 else None
            def run(value,log_handler):
                self.assertIs(asyncio.run(picker(client)),guild)
                events.append('run')
            client.run = run
            return client
        with patch.object(start,'Bot',side_effect=make_client), patch.object(start,'register'), \
                patch.object(start,'pick',new=AsyncMock(return_value=guild)) as pick, \
                patch.object(start,'Tray') as icon, patch.object(start.token_store,'save') as save:
            start.connect('synthetic',False)
        self.assertEqual(len(events),2)
        self.assertEqual(icon.return_value.stop.call_count,2)
        pick.assert_awaited_once()
        save.assert_not_called()
