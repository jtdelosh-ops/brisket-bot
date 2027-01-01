"""Discord Gateway client. Only the bot's application owner can start or stop sharing."""
import asyncio
import json
import time
from datetime import datetime, timedelta
from copy import deepcopy
from io import BytesIO

import discord
from discord import app_commands as app
from discord.ext import tasks

import chart as graphs
import journal
import photos
from features import register_features, RatingButton, HOST_COMMANDS
from chart import chart
from cook import (ROOT, TEAL, INLINE_LIMIT, ROWS_PER_FIELD, read_feed, card,
                  alerts, new_session, ranking, duration, pace)

LOCAL = ROOT / '.local'
PERMS = discord.Permissions(view_channel=True, send_messages=True, embed_links=True, attach_files=True)
QUIET = discord.AllowedMentions.none()


def report(msg):
    print(msg,flush=True)
    LOCAL.mkdir(parents=True,exist_ok=True)
    (LOCAL/'status.txt').write_text(msg,encoding='utf-8')


def start_epoch(clock, now):
    today = datetime.fromtimestamp(now)
    hm = datetime.strptime(clock.strip(),'%H:%M')
    d = today.replace(hour=hm.hour,minute=hm.minute,second=0,microsecond=0)
    if d > today:
        d -= timedelta(days=1)
    return int(d.timestamp())


class StandingsPages(discord.ui.View):
    """A private snapshot. Navigating it never changes the public message."""
    def __init__(self, session):
        super().__init__(timeout=600)
        self.session = journal.snapshot(session)
        self.page = 0
        self.pages = max(1, (len(session['guesses'])+ROWS_PER_FIELD-1)//ROWS_PER_FIELD)

    def embed(self):
        self.back.disabled = self.page == 0
        self.forward.disabled = self.page == self.pages-1
        title = 'Final standings' if self.session['finished'] else 'Pull time leaderboard'
        e = discord.Embed(title=title,description=ranking(self.session,self.page),color=TEAL)
        if self.pages > 1:
            e.set_footer(text=f'Page {self.page+1} of {self.pages}')
        return e

    async def move(self,i,step):
        self.page = max(0,min(self.pages-1,self.page+step))
        await i.response.edit_message(embed=self.embed(),view=self,allowed_mentions=QUIET)

    @discord.ui.button(label='Previous',style=discord.ButtonStyle.secondary)
    async def back(self,i,button):
        await self.move(i,-1)

    @discord.ui.button(label='Next',style=discord.ButtonStyle.secondary)
    async def forward(self,i,button):
        await self.move(i,1)


async def show_standings(i,session):
    pages = StandingsPages(session)
    options = {'view':pages} if pages.pages>1 else {}
    await i.response.send_message(embed=pages.embed(),ephemeral=True,allowed_mentions=QUIET,**options)


class AllGuesses(discord.ui.View):
    def __init__(self,bot,session=None):
        super().__init__(timeout=None)
        self.bot = bot
        if session and len(session['guesses']) <= INLINE_LIMIT:
            self.remove_item(self.show)
        if session and session.get('revealed'):
            for stars in range(1,6):
                self.add_item(RatingButton(bot,stars))

    @discord.ui.button(label='All guesses',style=discord.ButtonStyle.secondary,custom_id='brisket:guesses')
    async def show(self,i,button):
        s = self.bot.session
        if (not s or i.guild_id!=self.bot.chosen or i.channel_id!=s['channel']
                or i.message.id!=s['message']):
            return await i.response.send_message('This dashboard is no longer active.',ephemeral=True)
        await show_standings(i,s)


class Bot(discord.Client):
    def __init__(self, select_server):
        super().__init__(intents=discord.Intents(guilds=True),allowed_mentions=QUIET,
                         max_messages=None, chunk_guilds_at_startup=False)
        self.tree = app.CommandTree(self)
        self.tree.interaction_check = self.gate
        self.tree.on_error = self.on_command_error
        self.select_server = select_server
        self.chosen = self.host = self.session = self.file = None
        self.lock = asyncio.Lock()
        self.booting = False
        self.last_card = None
        self.graph_key = self.graph_png = None
        self.exiting = self.restart_requested = False
        self.tray = None
        self.setup_error = None
        self.gateway_task = None

    async def connect(self, *, reconnect=True):
        # Discord's reconnect backoff can outlive the websocket. Make that wait
        # interruptible when the local user requests shutdown while offline.
        self.gateway_task = asyncio.create_task(super().connect(reconnect=reconnect))
        try:
            await self.gateway_task
        except asyncio.CancelledError:
            if not self.exiting:
                raise
        finally:
            self.gateway_task = None

    def status(self, text):
        if self.tray is not None:
            self.tray.update(text)

    async def on_disconnect(self):
        if not self.exiting:
            self.status('Disconnected · reconnecting')

    async def on_resumed(self):
        self.status('Connected')

    async def request_exit(self, restart=False):
        if self.exiting:
            return
        self.exiting = True
        self.restart_requested = restart
        self.status('Restarting' if restart else 'Shutting down')
        # Let any in-flight cook write finish before canceling the poll loop.
        async with self.lock:
            await self.close()
            if self.gateway_task and not self.gateway_task.done():
                self.gateway_task.cancel()
        report('Restarting bot.' if restart else 'Bot shut down.')

    async def on_ready(self):
        if self.booting:
            if not self.exiting:
                self.status('Connected')
            return
        self.booting = True
        try:
            self.host = (await self.application_info()).owner.id
            guild = await self.select_server(self)
            if guild is None:
                report('Server selection canceled.')
                await self.close()
                return
            self.chosen = guild.id
            self.file = LOCAL/f'{self.application_id}-{self.chosen}.json'
            if self.file.exists():
                self.session = json.loads(self.file.read_text(encoding='utf-8'))
            if self.session and self.session.get('finished') and not self.session.get('series'):
                await self.capture(self.session)
                self.save()
            if self.session and self.session.get('revealed') and self.session.get('channel'):
                self.add_view(AllGuesses(self,self.session), message_id=self.session['message'])
            self.tree.copy_global_to(guild=guild)
            names = {c.name for c in self.tree.get_commands(guild=guild)}
            previous = await self.tree.fetch_commands(guild=guild)
            # Let sync retire our former /eta command without removing unrelated commands.
            def managed(c):
                retired = c.name == 'eta' and c.description == 'Estimate time to target from the current trend.'
                return c.type == discord.AppCommandType.chat_input and (c.name in names or retired)
            if not all(managed(c) for c in previous):
                self.setup_error = 'Existing unrelated commands found. Please use a dedicated Brisket Bot application.'
                report(self.setup_error)
                await self.close()
                return
            synced = await self.tree.sync(guild=guild)
            if self.tray is not None:
                self.tray.start()
                if not await asyncio.to_thread(self.tray.started.wait, 6) or self.tray.failed:
                    raise RuntimeError('Tray unavailable')
            self.status('Connected')
            report(f'Connected. {len(synced)} commands registered. Type /setup in your Discord text channel.')
            self.update_board.start()
        except Exception as exc:
            self.setup_error = ('Could not start the Windows tray icon. Check setup and restart the bot.'
                                if self.tray is not None and self.tray.failed else
                                'Server setup failed. Check installation and server permissions.')
            report(self.setup_error)
            await self.close()

    def save(self):
        tmp = self.file.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.session),encoding='utf-8')
        tmp.replace(self.file)

    async def gate(self,i):
        name = i.data.get('name')
        error = None
        if self.exiting:
            error = 'Brisket Bot is shutting down.'
        elif not self.chosen or i.guild_id != self.chosen:
            error = 'This server is not configured.'
        elif name in HOST_COMMANDS and i.user.id != self.host:
            error = 'Only the app owner can manage this cook.'
        elif name not in ('setup','stop','help','shutdown') and (
                not self.session or i.channel_id != self.session['channel']):
            error = 'Use the host’s designated brisket channel. The host can run /setup there.'
        if error:
            await i.response.send_message(error,ephemeral=True)
            return False
        return True

    async def on_command_error(self,i,exc):
        kind = type(getattr(exc,'original',exc)).__name__
        report('Command failed: '+kind)
        reply = i.followup.send if i.response.is_done() else i.response.send_message
        await reply('Could not complete that command. Check channel permissions and the local monitor.',ephemeral=True)

    def feed(self):
        f = read_feed()
        return f if self.session and f.get('cook')==self.session['cook'] else {}

    @property
    def media(self):
        return self.file.parent / 'photos' / self.file.stem

    async def capture(self, session):
        if session.get('series') or not session.get('finished'):
            return
        try:
            session['series'] = await asyncio.to_thread(
                graphs.samples, session['cook'], end=session['finished'])
        except (OSError, ValueError):
            return
        # Legacy sessions have a pull timestamp but no saved pull reading.
        if 'final' not in session:
            for t, probe, _ in reversed(session['series']):
                if probe is not None and session['finished'] - t <= 180:
                    session.update(final=probe, final_source='Last live poll', final_at=t)
                    break

    async def history_image(self, session, feed):
        # Limit the plot to this message's sample or the host's actual pull time.
        end = session['finished']
        if not end and feed.get('cook') != session['cook']:
            return None
        cutoff = end or feed.get('at')
        if not cutoff:
            return None
        key = (session['cook'], cutoff)
        if self.graph_key != key:
            try:
                if end and session.get('series'):
                    graph = await asyncio.to_thread(graphs.draw, session['series'])
                else:
                    graph = await asyncio.to_thread(chart, session['cook'], end=cutoff)
            except (OSError, ValueError):
                return None
            self.graph_png = graph.getvalue()
            self.graph_key = key
        return self.graph_png

    async def post(self,channel,session,feed):
        embed = card(session,feed)
        # Compare only the text on the next tick. Attachment metadata would
        # otherwise force an edit every 30 seconds, even after the cook ends.
        snapshot = deepcopy(embed.to_dict())
        png = await self.history_image(session,feed)
        if png:
            embed.set_image(url='attachment://brisket.png')
        elif session['finished'] or feed.get('cook') == session['cook']:
            embed.add_field(name='Temperature history',value='No usable measurements to plot yet.',inline=False)
        interactive = len(session['guesses'])>INLINE_LIMIT or session.get('revealed')
        view = AllGuesses(self,session) if interactive else None

        def attachment():
            return discord.File(BytesIO(png), filename='brisket.png',
                                description='Probe and smoker cavity temperatures over time in °F. Gaps indicate unavailable readings.')

        def payload(edit):
            images = photos.gallery(self.media, session) if session.get('revealed') else []
            files = ([attachment()] if png else []) + [file for _,file in images]
            options = {'embeds':[embed]+[item for item,_ in images]} if images else {'embed':embed}
            if edit:
                options['attachments'] = files
            elif files:
                options.update({'file':files[0]} if len(files)==1 else {'files':files})
            return options

        if session['message']:
            try:
                await channel.get_partial_message(session['message']).edit(
                    **payload(True), view=view, allowed_mentions=QUIET)
            except discord.NotFound:
                session['message'] = None
        if not session['message']:
            # An edit can consume its file stream even if the message vanished.
            msg = await channel.send(allowed_mentions=QUIET,view=view,**payload(False))
            session['message'] = msg.id
        self.last_card = snapshot

    @tasks.loop(seconds=30)
    async def update_board(self):
        if not self.is_ready() or not self.session or not self.session['channel']:
            return
        try:
            async with self.lock:
                s = self.session
                if not s or not s['channel']:
                    return
                channel = self.get_channel(s['channel'])
                if not channel or channel.guild.id != self.chosen:
                    report('Channel unavailable. Check access and use /setup again.')
                    return
                f = self.feed()
                pending = dict(s, milestones=list(s['milestones']))
                lines = alerts(pending,f)
                new = set(pending['milestones']) - set(s['milestones'])
                important = ({195,203} if s.get('meat','Brisket')=='Brisket' else {s.get('check_at')})
                ping = bool(new & important) and s['baseline']
                if not s['finished'] and s.get('due') and s['due'] <= time.time():
                    lines.append('⏲️ Time to check tenderness again. Use **/check**.')
                    pending['due'] = None
                    ping = True
                if lines:
                    mentions = QUIET
                    if ping:
                        mentions = discord.AllowedMentions(everyone=False, roles=False, replied_user=False,
                                                           users=[discord.Object(id=self.host)])
                        lines[0] = f'<@{self.host}> ' + lines[0]
                    await channel.send('\n'.join(lines),allowed_mentions=mentions)
                if pending != s:
                    s.update(pending)
                    self.save()
                if card(s,f).to_dict() != self.last_card:
                    await self.post(channel,s,f)
                    self.save()
                    report('Dashboard updated.' if not s['finished'] else 'Cook finished.')
        except Exception as exc:
            report('Dashboard update failed: '+type(exc).__name__+'. Retrying.')

    async def finish_now(self, channel, final_f=None):
        # Caller holds the lock. Commit the pull before any network operations.
        s = self.session
        journal.finish_record(s, int(time.time()), self.feed(), final_f)
        self.save()
        await self.capture(s)
        self.save()
        await self.post(channel,s,{})
        self.save()
        await channel.send('🏁 Pulled! Rest timer started. '+journal.champion(s), allowed_mentions=QUIET)
        report('Cook finished. Standings locked.')

    async def close(self):
        if self.update_board.is_running():
            self.update_board.cancel()
        await super().close()


def register(bot):
    tree = bot.tree
    register_features(bot)

    @tree.command(name='setup',description='Host • Start sharing this cook here. Publishes a dashboard and automatic alerts.')
    @app.describe(started='Cook start on the smoker PC in HH:MM. Omit to resume a paused, finished cook here.')
    @app.choices(meat=[app.Choice(name=m, value=m) for m in journal.MEATS])
    @app.describe(check_at='Optional reminder in °F for non-brisket cooks. Brisket has built-in milestones.')
    async def setup(i:discord.Interaction, started:str=None, meat:str=None, check_at:app.Range[int,1,500]=None):
        if not isinstance(i.channel, discord.TextChannel) or i.channel.is_news():
            return await i.response.send_message('Use a regular server text channel.',ephemeral=True)
        if not i.app_permissions.is_superset(PERMS):
            return await i.response.send_message('Allow View Channel, Send Messages, Embed Links and Attach Files.',ephemeral=True)
        try:
            start = start_epoch(started,time.time()) if started else None
        except ValueError:
            return await i.response.send_message('Use 24-hour time, for example 05:00.',ephemeral=True)
        await i.response.defer(ephemeral=True)
        async with bot.lock:
            f = read_feed()
            old = bot.session
            if (old and old['finished'] and not old['channel'] and
                    (start is None or old['cook']==f.get('cook'))):
                if old.get('paused_channel') != i.channel_id:
                    return await i.followup.send('Resume this recap in its original channel.',ephemeral=True)
                s = dict(old,channel=i.channel_id)
                await bot.post(i.channel,s,{})
                bot.session = s
                bot.save()
                return await i.followup.send('Recap resumed. Guesses stay locked. Use /reveal to share photos.',ephemeral=True)
            if start is None:
                return await i.followup.send('Enter the cook start in 24-hour time, for example 05:00.',ephemeral=True)
            if not f.get('online'):
                return await i.followup.send('Start the monitor and wait for a current poll before sharing.',ephemeral=True)
            if old and old['channel'] and old['channel'] != i.channel_id:
                return await i.followup.send('Run /stop before moving to another channel.',ephemeral=True)
            if old and any(r['cook']==f['cook'] for r in old.get('archive',[])):
                return await i.followup.send('Already archived. Use a new log.',ephemeral=True)
            if old and old['cook']==f['cook']:
                if (meat and meat!=old.get('meat','Brisket')) or (check_at and check_at!=old.get('check_at')):
                    return await i.followup.send('Meat and check temperature are set on first setup.',ephemeral=True)
                if old['finished']:
                    return await i.followup.send('That cook is complete. Start a new monitor log for a new cook.',ephemeral=True)
                s = deepcopy(old)
                if not s['channel']:
                    s['message'] = None
                    if s.get('paused_channel') != i.channel_id:
                        for key in ('checks','due','details'):
                            s.pop(key,None)
                        s['guesses'] = {}
                s.update(channel=i.channel_id,start=start)
            else:
                if check_at and (meat or 'Brisket') == 'Brisket':
                    return await i.followup.send('Brisket already uses 195°F and 203°F alerts.',ephemeral=True)
                if old:
                    await bot.capture(old)
                s = new_session(f,i.channel_id,start, meat or 'Brisket', check_at)
                s['archive'] = journal.rollover(old)
            await bot.post(i.channel,s,f)
            bot.session = s
            bot.save()
            if old and old['finished'] and old.get('channel') and old.get('message'):
                try:
                    await i.channel.get_partial_message(old['message']).edit(view=None)
                except discord.HTTPException:
                    pass
            report('Dashboard published. Automatic alerts enabled.')
        await i.followup.send(f'Sharing here. Cook started <t:{start}:f>. Use /stop to pause or /finish to score guesses.',ephemeral=True)

    @tree.command(name='stop',description='Host • Stop sharing in Discord and leave the local smoker monitor alone.')
    async def stop(i:discord.Interaction):
        await i.response.defer(ephemeral=True)
        async with bot.lock:
            s = bot.session
            if s and s['channel']:
                ch = bot.get_channel(s['channel'])
                s['due'] = None
                s['paused_channel'] = s['channel']
                s['channel'] = None
                bot.save()
                report('Sharing paused.')
                if ch and s['message'] and s['finished']:
                    try:
                        await ch.get_partial_message(s['message']).edit(view=None)
                    except discord.HTTPException:
                        pass
                if ch and s['message'] and not s['finished']:
                    try:
                        await ch.get_partial_message(s['message']).edit(content='🥩 Sharing paused.',embed=None,attachments=[],view=None)
                    except discord.HTTPException:
                        pass
        await i.followup.send('Sharing stopped. Past posts may still be visible.',ephemeral=True)

    @tree.command(name='finish',description='Host • Mark the meat pulled right now, end the cook and announce the winners.')
    @app.describe(confirm='Choose True to finalize the cook and lock the standings.')
    @app.describe(final_f='Optional actual pull temperature in °F if a fresh reading is unavailable.')
    async def finish(i:discord.Interaction, confirm:bool, final_f:app.Range[int,1,500]=None):
        if not confirm:
            return await i.response.send_message('Cook still running.',ephemeral=True)
        await i.response.defer(ephemeral=True)
        async with bot.lock:
            s = bot.session
            if not s or s['channel']!=i.channel_id or s['finished']:
                return await i.followup.send('No active cook to finish.',ephemeral=True)
            await bot.finish_now(i.channel, final_f)
        await i.followup.send('Rest started. Use /reveal to stop the timer and share photos.',ephemeral=True)

    @tree.command(name='brisket',description='See probe, cavity, trend and source freshness.')
    async def brisket(i:discord.Interaction):
        await i.response.send_message(embed=card(bot.session,bot.feed()),ephemeral=True)

    @tree.command(name='graph',description='Plot measured temperatures from this cook. Missing readings leave gaps.')
    @app.checks.cooldown(1,10)
    async def graph(i:discord.Interaction):
        s = bot.session
        await i.response.defer(ephemeral=True)
        try:
            if s.get('series'):
                image = await asyncio.to_thread(graphs.draw, s['series'])
            else:
                image = await asyncio.to_thread(chart,s['cook'],end=s['finished'])
        except (OSError, ValueError):
            return await i.followup.send('No usable history yet.',ephemeral=True)
        await i.followup.send(file=discord.File(image,filename='brisket.png'),ephemeral=True)

    @tree.command(name='howlong',description='See how long the meat has been on the smoker.')
    async def howlong(i:discord.Interaction):
        s = bot.session
        elapsed = duration((s['finished'] or time.time())-s['start'])
        await i.response.send_message(f'**{elapsed}** on the smoker.',ephemeral=True)

    @tree.command(name='stall',description='Check the most recent 30–40 minute trend for a possible stall.')
    async def stall(i:discord.Interaction):
        f = bot.feed()
        text = pace(f)
        if bot.session['finished']:
            text = 'This cook is finished.'
        elif f.get('rate') is not None and not f['stall']:
            text = 'No stall detected · '+text
        await i.response.send_message(text,ephemeral=True)

    @tree.command(name='guess',description='Predict when the meat comes off. One guess per person, locked on submission.')
    @app.describe(minutes='Minutes until the pull. Your name and guessed time will appear on the shared dashboard.')
    async def guess(i:discord.Interaction, minutes:app.Range[int,1,1440]):
        await i.response.defer(ephemeral=True)
        async with bot.lock:
            s,uid = bot.session,str(i.user.id)
            if not s or s['channel'] != i.channel_id or s['finished'] or not bot.feed():
                text = 'This cook is closed or paused.'
            elif uid in s['guesses']:
                text = f'Your guess is already locked for <t:{s["guesses"][uid]}:t>.'
            else:
                stamp = int(time.time())+minutes*60
                s['guesses'][uid] = stamp
                bot.save()
                text = f'Locked in for <t:{stamp}:T>. Your guess will appear on the next dashboard update.'
        await i.followup.send(text,ephemeral=True)

    @tree.command(name='leaderboard',description='See all pull time guesses or final standings privately.')
    async def leaderboard(i:discord.Interaction):
        await show_standings(i,bot.session)

    @tree.command(name='help',description='Learn the brisket commands and guessing game.')
    async def help_command(i:discord.Interaction):
        await i.response.send_message('**Brisket Bot**\n/brisket · readings\n/graph · temperature history\n'
            '/howlong · cook clock\n/stall · trend\n'
            '/guess · minutes until the pull, one locked guess per person, shown on the dashboard\n/leaderboard · private copy of the standings\n'
            '/history · past cooks and recaps  /compare · overlay probe graphs\n'
            '/alltime · wins and badges  /badges · your achievements\n'
            'Host · /setup to share, /details for prep, /check for reminders, /finish to rest, '
            '/reveal to show photos and open star ratings, /stop to pause, /shutdown to disconnect.\n'
            'Check alerts mention the host. Photos, notes, IDs, guesses and votes are stored locally. '
            'Ratings show an aggregate. No smoker controls.',ephemeral=True)
