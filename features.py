"""Host controls, channel-scoped cook journal, and community interactions."""
import asyncio
import time
from io import BytesIO

import discord
from discord import app_commands as app

import chart
import journal
import photos
from cook import TEAL, card, duration

HOST_COMMANDS = {'setup', 'stop', 'finish', 'details', 'check', 'reveal', 'shutdown'}
QUIET = discord.AllowedMentions.none()
STALE = 'This control is no longer active. Use the current dashboard.'


def matches(bot, i, original):
    s = bot.session
    return (s and bot.chosen == i.guild_id and s['channel'] == i.channel_id and
            (s['cook'], s['message']) == original)


def identity(s):
    return s['cook'], s['message']


class ShutdownPanel(discord.ui.View):
    """Short-lived owner confirmation. No changes to the saved cook."""
    def __init__(self, bot, channel_id):
        super().__init__(timeout=45)
        self.bot = bot
        self.channel_id = channel_id

    async def decide(self, i, confirmed):
        if (self.is_finished() or self.bot.exiting or i.guild_id != self.bot.chosen
                or i.channel_id != self.channel_id or i.user.id != self.bot.host):
            return await i.response.send_message('This confirmation is unavailable.',ephemeral=True)
        self.stop()
        text = 'Shutting down Brisket Bot. The smoker monitor is unchanged.' if confirmed else 'Shutdown canceled.'
        await i.response.edit_message(content=text,view=None)
        if confirmed:
            await self.bot.request_exit()

    @discord.ui.button(label='Shut down bot', style=discord.ButtonStyle.danger)
    async def confirm(self,i,button):
        await self.decide(i,True)

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self,i,button):
        await self.decide(i,False)


class RatingButton(discord.ui.Button):
    def __init__(self, bot, stars):
        super().__init__(label=f'{stars} ★', custom_id=f'brisket:rate:{stars}',
                         row=1, style=discord.ButtonStyle.secondary)
        self.bot, self.stars = bot, stars

    async def callback(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        async with self.bot.lock:
            s = self.bot.session
            if (not s or not s.get('revealed') or not matches(self.bot,i,(s['cook'],i.message.id))):
                return await i.followup.send(STALE, ephemeral=True)
            s.setdefault('votes', {})[str(i.user.id)] = self.stars
            self.bot.save()
        await i.followup.send(f'Rated {self.stars}/5. Select another star to change your rating.', ephemeral=True)


class CheckPanel(discord.ui.View):
    def __init__(self, bot, confirm=False):
        super().__init__(timeout=600)
        self.bot = bot
        self.original = identity(bot.session)
        self.version = len(bot.session.get('checks', []))
        if confirm:
            self.remove_item(self.firm)
            self.remove_item(self.close_check)
            self.remove_item(self.tender)
        else:
            self.remove_item(self.pull)

    async def choose(self, i, kind):
        if i.user.id != self.bot.host:
            return await i.response.send_message('Only the host can check the meat.', ephemeral=True)
        await i.response.defer()
        async with self.bot.lock:
            s = self.bot.session
            if (not matches(self.bot,i,self.original) or s['finished'] or
                    self.version != len(s.get('checks',[]))):
                return await i.followup.send(STALE, ephemeral=True)
            panel = None
            if kind == 'pull':
                await self.bot.finish_now(i.channel)
                text = 'Pulled. Use /reveal when the rest is over.'
            else:
                delay = journal.record_check(s,kind,int(time.time()),self.bot.feed().get('probe'))
                self.bot.save()
                if delay:
                    text = f'{journal.CHECKS[kind][0]} recorded. I’ll mention you in {delay} minutes.'
                else:
                    panel = CheckPanel(self.bot,confirm=True)
                    text = 'Probe tender recorded. Confirm the pull to lock guesses and start resting, or keep cooking.'
            self.stop()
        await i.edit_original_response(content=text, view=panel)

    @discord.ui.button(label='Still firm · 20 min', style=discord.ButtonStyle.danger)
    async def firm(self, i, button):
        await self.choose(i,'firm')

    @discord.ui.button(label='Almost there · 10 min', style=discord.ButtonStyle.primary)
    async def close_check(self, i, button):
        await self.choose(i,'close')

    @discord.ui.button(label='Probe tender', style=discord.ButtonStyle.success)
    async def tender(self, i, button):
        await self.choose(i,'tender')

    @discord.ui.button(label='Confirm pull and start rest', style=discord.ButtonStyle.success)
    async def pull(self, i, button):
        await self.choose(i,'pull')


def page_embed(title, lines, page):
    offset = (page-1)*10
    e = discord.Embed(title=title, color=TEAL,
                      description='\n'.join(lines[offset:offset+10]) or 'No entries on this page yet.')
    e.set_footer(text=f'Page {page} of {max(1,(len(lines)+9)//10)}')
    return e


def check_log(s):
    lines = []
    for check in s.get('checks', []):
        value = f"{check['probe']:g}°F" if check['probe'] is not None else 'No fresh probe'
        lines.append(f"<t:{check['at']}:T> · {check['result']} · {value}")
    return lines


def register_features(bot):
    tree = bot.tree

    @tree.command(name='shutdown',description='Owner • Disconnect Brisket Bot on the host PC after confirmation.')
    async def shutdown(i:discord.Interaction):
        await i.response.send_message(
            'Shut down Brisket Bot? Updates and reminders will stop until the app is reopened. '
            'The cook stays saved. Confirm within 45 seconds.',
            view=ShutdownPanel(bot,i.channel_id),ephemeral=True)

    @tree.command(name='check', description='Host • Record tenderness and set a check reminder or confirm a pull.')
    async def check(i:discord.Interaction):
        if bot.session['finished']:
            return await i.response.send_message('Already pulled. Use /reveal when ready.', ephemeral=True)
        await i.response.send_message('How does the probe feel? A new check replaces the previous reminder.',
                                      view=CheckPanel(bot), ephemeral=True)

    @tree.command(name='details', description='Host • Add or edit the public cook title, cut, weight, wood, wrap and prep notes.')
    async def details(i:discord.Interaction, name:app.Range[str,1,48]=None, cut:app.Range[str,1,30]=None,
                      weight:app.Range[str,1,20]=None, wood:app.Range[str,1,25]=None,
                      wrap:app.Range[str,1,30]=None, notes:app.Range[str,1,160]=None):
        original = identity(bot.session)
        fields = dict(name=name,cut=cut,weight=weight,wood=wood,wrap=wrap,notes=notes)
        await i.response.defer(ephemeral=True)
        async with bot.lock:
            if not matches(bot,i,original):
                return await i.followup.send(STALE,ephemeral=True)
            data = bot.session.setdefault('details', {})
            for k,v in fields.items():
                if v is not None:
                    if v.strip() in ('','-'):
                        data.pop(k,None)
                    else:
                        data[k] = journal.clean(v)
            bot.save()
        await i.followup.send('Saved for the dashboard. Use a single dash to clear a field.',ephemeral=True)

    @tree.command(name='reveal', description='Host • End the rest, publish optional photos and verdict, and open ratings here.')
    @app.describe(whole='Public photo of the finished cook', sliced='Public photo of the slice',
                  rest_minutes='Actual rest duration if entered later. Omit to end the live timer now.',
                  verdict='Public tasting notes', final_f='Optional correction to the actual pull temperature in °F')
    async def reveal(i:discord.Interaction, whole:discord.Attachment=None, sliced:discord.Attachment=None,
                     verdict:app.Range[str,1,150]=None, rest_minutes:app.Range[int,0,10080]=None,
                     final_f:app.Range[int,1,500]=None):
        if not bot.session['finished']:
            return await i.response.send_message('Use /finish first to start resting.',ephemeral=True)
        original = identity(bot.session)
        now = int(time.time())
        await i.response.defer(ephemeral=True)
        try:
            images = await photos.prepare(whole,sliced)
            async with bot.lock:
                if not matches(bot,i,original):
                    return await i.followup.send(STALE,ephemeral=True)
                s = bot.session
                updated = journal.snapshot(s)
                journal.reveal_record(updated,now,rest_minutes)
                if verdict is not None:
                    updated['verdict'] = journal.clean(verdict)
                if final_f is not None:
                    updated.update(final=final_f,final_source='Host')
                    updated.pop('final_at',None)
                await bot.capture(updated)
                photos.store(bot.media,updated,images)
                s.update(updated)
                if final_f is not None:
                    s.pop('final_at',None)
                bot.save()
                bot.last_card = None
                await bot.post(i.channel,s,{})
                bot.save()
        except ValueError as exc:
            return await i.followup.send(str(exc),ephemeral=True,allowed_mentions=QUIET)
        await i.followup.send('Reveal posted on the dashboard. Star ratings are open.',ephemeral=True)

    @tree.command(name='history', description='Browse this channel’s completed cooks. Enter a cook number to see its recap.')
    @app.describe(number='Cook number from /history', page='Page of cooks, or page of checks for a selected cook')
    async def history(i:discord.Interaction, number:app.Range[int,1,100000]=None,
                      page:app.Range[int,1,10000]=1):
        items = journal.records(bot.session)
        if number is None:
            lines = [f"**#{n}** · {journal.title(r)} · <t:{r['start']}:d> · {duration(r['finished']-r['start'])}"
                     for n,r in reversed(list(enumerate(items,1)))]
            return await i.response.send_message(embed=page_embed('Cook history · /history number',lines,page),
                                                 ephemeral=True, allowed_mentions=QUIET)
        if number > len(items):
            return await i.response.send_message('Choose a number from /history.',ephemeral=True)
        s = journal.snapshot(items[number-1])
        await i.response.defer(ephemeral=True)
        embed = card(s,{})
        png = await bot.history_image(s,{})
        files = []
        if png:
            embed.set_image(url='attachment://brisket.png')
            files.append(discord.File(BytesIO(png),filename='brisket.png'))
        gallery = photos.gallery(bot.media,s)
        await i.followup.send(embeds=[embed]+[e for e,_ in gallery],
                              files=files+[f for _,f in gallery],ephemeral=True,allowed_mentions=QUIET)
        checks = check_log(s)
        if checks:
            await i.followup.send(embed=page_embed('Tenderness checks',checks,page),ephemeral=True)

    @tree.command(name='compare',description='Overlay two probe curves by elapsed time. Find cook numbers with /history.')
    @app.describe(number='Historical cook number', against='Other cook number. Defaults to the current cook.')
    async def compare(i:discord.Interaction, number:app.Range[int,1,100000],
                      against:app.Range[int,1,100000]=None):
        items = journal.records(bot.session)
        if number > len(items) or (against and against > len(items)):
            return await i.response.send_message('Choose numbers from /history.',ephemeral=True)
        left = journal.snapshot(items[number-1])
        right = journal.snapshot(items[against-1] if against else bot.session)
        if left['cook'] == right['cook']:
            return await i.response.send_message('Choose two different cooks.',ephemeral=True)
        await i.response.defer(ephemeral=True)
        labels = (f'#{number}', f'#{against}' if against else 'Current')
        try:
            png = await asyncio.to_thread(chart.compare,left,right,*labels)
        except (OSError,ValueError):
            return await i.followup.send('Both cooks need usable probe readings after their start times.',ephemeral=True)
        caption = '\n'.join(f"{label} · {journal.title(r)} · <t:{r['start']}:d>"
                            for label,r in zip(labels,(left,right)))
        await i.followup.send(caption,file=discord.File(png,filename='comparison.png'),
                              ephemeral=True,allowed_mentions=QUIET)

    @tree.command(name='alltime', description='See lifetime guessing wins, best guesses and badges in this channel.')
    async def alltime(i:discord.Interaction, page:app.Range[int,1,10000]=1):
        lines = []
        for n,(uid,row) in enumerate(journal.scores(bot.session),1):
            best = row['best']
            lines.append(f"**{n}.** <@{int(uid)}> · {row['wins']} wins / {row['played']} cooks"
                         f" · best {best//60}m {best%60:02d}s\n"+'  '.join(journal.badges(row)))
        await i.response.send_message(embed=page_embed('All-time standings',lines,page),
                                      ephemeral=True,allowed_mentions=QUIET)

    @tree.command(name='badges',description='View your earned guessing achievements in this channel.')
    async def badges(i:discord.Interaction):
        row = dict(journal.scores(bot.session)).get(str(i.user.id))
        earned = journal.badges(row) if row else []
        await i.response.send_message('**Your badges**\n'+('\n'.join(earned) or 'No badges yet.')+
            '\n\nGuess within 60 seconds, win a cook, win twice or enter three completed cooks.', ephemeral=True)
