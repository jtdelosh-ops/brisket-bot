"""Offline tests. No Discord requests or real cook records."""
import json
import unittest
import tempfile
import datetime as dt
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch
from types import SimpleNamespace
from pathlib import Path
from PIL import Image
import discord
import cook
import bot
import chart

NOW = 1800000000
NAME = 'cook-20270115-070000.csv'


def iso(t):
    return dt.datetime.fromtimestamp(t,dt.timezone.utc).isoformat()


def sample():
    return dict(timestamp=iso(NOW),probe_f=173,cavity_f=255,source_time=iso(NOW),
                cavity_source_time=iso(NOW-701),status='live',cavity_status='stale reading',
                presence='ONLINE',rate_f_per_hour=6,eta_to_target_hours=5)


def doc():
    return dict(csv=NAME,sample=sample(),interval_seconds=60,monitor_running=True,trend='Temperature rising')


def project(d,now=NOW):
    with tempfile.TemporaryDirectory() as path:
        (Path(path)/'latest.json').write_text(json.dumps(d))
        return cook.read_feed(Path(path),now)


class Cook(unittest.TestCase):
    def test_feed(self):
        f = project(doc())
        self.assertEqual(f['probe'],173)
        self.assertIsNone(f['cavity'])
        self.assertNotIn('eta',f)
        for d in [dict(doc(),monitor_running=False),dict(doc(),error='network'),
                  dict(doc(),sample=dict(sample(),source_time=iso(NOW-620))),
                  dict(doc(),sample=dict(sample(),presence='OFFLINE'))]:
            self.assertIsNone(project(d)['probe'])
        self.assertIsNone(project(doc(),NOW+181)['probe'])
        self.assertFalse(project(dict(doc(),csv='../other.csv')))
        self.assertFalse(project({}))

    def test_alerts(self):
        f = project(doc())
        s = cook.new_session(f,22,NOW-1200)
        self.assertEqual([],cook.alerts(s,f))
        self.assertEqual([],cook.alerts(s,dict(f,cook='other',probe=196)))
        self.assertEqual([],cook.alerts(s,dict(f,probe=None,stall=True)))
        for updated in [dict(f,stall=True,rate=1),dict(f,probe=176),dict(f,probe=195),dict(f,probe=203)]:
            self.assertEqual(len(cook.alerts(s,updated)),1)
            self.assertFalse(cook.alerts(s,updated))
        self.assertFalse(cook.alerts(s,dict(f,probe=194)))
        self.assertFalse(cook.alerts(s,dict(f,probe=195)))

    def test_standings_and_card(self):
        f = project(doc())
        s = cook.new_session(f,22,NOW-100)
        card = str(cook.card(s,f).to_dict())
        self.assertIn('173°F',card)
        self.assertNotIn('255°F',card)
        self.assertNotIn(NAME,card)
        s.update(finished=NOW,guesses={'1':NOW-60,'2':NOW+5,'3':NOW-5})
        self.assertEqual(2,cook.ranking(s).count('🏆'))
        self.assertFalse(cook.alerts(s,dict(f,probe=203)))
        self.assertIn('pulled',cook.card(s,{}).title)

    def test_time(self):
        now = dt.datetime(2025,1,15,1,30).timestamp()
        self.assertEqual(now-bot.start_epoch('22:30',now),10800)
        with self.assertRaises(ValueError):
            bot.start_epoch('25:77',now)

    def test_dashboard_times(self):
        f = project(doc())
        s = cook.new_session(f,22,NOW-13920)
        def fields(feed, now=NOW):
            return {x.name:x.value for x in cook.card(s,feed,now=now).fields}
        result = fields(f)
        self.assertEqual(result['Elapsed time'],'**3h 52m**')
        self.assertNotIn('Estimated finish',result)
        self.assertNotIn(str(NOW+18000),str(result))
        self.assertEqual(fields(f,NOW+60)['Elapsed time'],'**3h 53m**')
        s['finished']=NOW
        final=fields({},NOW+600)
        self.assertEqual(final['Elapsed time'],result['Elapsed time'])
        self.assertIn(f'<t:{NOW}:f>',final['Actual finish'])
        self.assertNotIn('Estimated finish',final)

    def test_history(self):
        with tempfile.TemporaryDirectory() as path:
            p = Path(path)
            (p/NAME).write_text('timestamp,probe_f,cavity_f,status,cavity_status\n'+iso(NOW)+',160,220,live,live\n')
            im = Image.open(chart.chart(NAME,p))
            self.assertEqual(im.size,(1100,565))
            with self.assertRaises(ValueError):
                chart.chart(NAME,p,NOW-1)

    def test_public_standings_and_ties(self):
        f=project(doc())
        s=cook.new_session(f,22,NOW-1200)
        self.assertIn('Be first to guess',cook.card(s,f).fields[-1].value)
        s['guesses']={'22':NOW+70,'23':NOW+10,'24':NOW+50}
        rows=cook.card(s,f).fields[-1].value.splitlines()
        self.assertEqual([row.split()[-1] for row in rows],['<@23>','<@24>','<@22>'])
        self.assertIn(f'<t:{NOW+10}:T>',rows[0])
        s['finished']=NOW+60
        rows=cook.card(s,{}).fields[-1].value.splitlines()
        self.assertEqual(sum('🏆' in row for row in rows),2)
        self.assertTrue(all('off by 0m 10s' in row for row in rows[:2]))
        self.assertIn('<@23>',rows[-1])

    def test_embed_size_at_capacity(self):
        f=project(doc())
        s=cook.new_session(f,22,NOW-1200)
        s['guesses']={str(10000000000000000000+i):NOW+86400 for i in range(60)}
        for end in (None,NOW+1):
            s['finished']=end
            e=cook.card(s,f)
            text='\n'.join(field.value for field in e.fields)
            self.assertEqual(text.count('<@'),60)
            self.assertLess(len(str(e.to_dict()).encode('utf-16-le'))//2,6000)
            self.assertLess(len(e.fields),25)
            self.assertTrue(all(len(field.value.encode('utf-16-le'))//2 <= 1024 for field in e.fields))


class Commands(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        b = self.b = bot.Bot(None)
        bot.register(b)
        b.chosen,b.host = 10,20
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        b.file = Path(self.tmp.name)/'session.json'
        self.f = project(doc())
        self.i = SimpleNamespace(guild_id=10,user=SimpleNamespace(id=20),channel_id=30,
            data={'name':'setup'},response=AsyncMock(),followup=AsyncMock(),app_permissions=bot.PERMS,
            channel=MagicMock(spec=discord.TextChannel))
        self.i.channel.is_news.return_value=False
        self.i.channel.send=AsyncMock(return_value=SimpleNamespace(id=500))
        self.edit = self.i.channel.get_partial_message.return_value.edit = AsyncMock()
        self.i.channel.guild.id=10
        for name,value in [('read_feed',lambda:self.f),('report',lambda x:None)]:
            scope=patch.object(bot,name,value)
            scope.start()
            self.addCleanup(scope.stop)

    async def call(self,name,*args):
        self.i.data['name'] = name
        if await self.b.tree.interaction_check(self.i):
            await self.b.tree.get_command(name).callback(self.i,*args)
            return True
        return False

    async def test_access(self):
        self.assertEqual({c.name for c in self.b.tree.get_commands()},
                         {'setup','stop','finish','guess','graph','brisket','howlong','stall','leaderboard',
                          'help','check','details','reveal','history','compare','alltime','badges','shutdown'})
        self.assertIsNone(self.b.tree.get_command('eta'))
        self.assertEqual(self.b.intents.value,1)
        self.assertFalse(await self.call('brisket'))
        self.i.user.id=21
        for cmd in ('stop','setup','finish','details','check','reveal','shutdown'):
            self.assertFalse(await self.call(cmd))
        self.i.user.id=20
        self.assertTrue(await self.call('setup','05:00'))
        self.i.guild_id=11
        self.assertFalse(await self.call('brisket'))
        self.i.guild_id=10
        self.i.channel_id=31
        self.assertFalse(await self.call('graph'))

    async def test_lifecycle(self):
        self.assertTrue(await self.call('setup','05:00'))
        self.i.channel.send.assert_awaited_once()
        await self.call('setup','05:00')
        self.edit.assert_awaited_once()
        await self.call('guess',90)
        t = self.b.session['guesses']['20']
        await self.call('guess',20)
        self.assertEqual(t,json.loads(self.b.file.read_text())['guesses']['20'])
        for name in ('brisket','stall','howlong','help','leaderboard'):
            self.assertTrue(await self.call(name))
        await self.call('finish',False)
        self.assertFalse(self.b.session['finished'])
        await self.call('finish',True)
        self.assertTrue(self.b.session['finished'])
        await self.call('stop')
        self.assertFalse(await self.call('brisket'))

    async def test_loop(self):
        self.b.is_ready=lambda:True
        self.b.get_channel=lambda cid:self.i.channel
        await self.b.update_board()
        self.i.channel.send.assert_not_awaited()
        await self.call('setup','05:00')
        self.f['probe']=195
        await self.b.update_board()
        await self.b.update_board()
        self.assertEqual(self.i.channel.send.await_count,2)
        self.edit.assert_awaited_once()
        await self.call('stop')
        await self.b.update_board()
        self.assertEqual(self.i.channel.send.await_count,2)

    async def test_elapsed_edits_same_message(self):
        self.b.is_ready=lambda:True
        self.b.get_channel=lambda cid:self.i.channel
        with patch('cook.time.time',return_value=NOW), patch('bot.start_epoch',return_value=NOW-13920):
            await self.call('setup','05:00')
        with patch('cook.time.time',return_value=NOW+60):
            await self.b.update_board()
            await self.b.update_board()
        self.i.channel.send.assert_awaited_once()
        self.i.channel.get_partial_message.assert_called_once_with(500)
        self.edit.assert_awaited_once()
        fields={x.name:x.value for x in self.edit.await_args.kwargs['embed'].fields}
        self.assertEqual(fields['Elapsed time'],'**3h 53m**')
        self.assertNotIn('Estimated finish',fields)
        for name in ('howlong','brisket','help'):
            await self.call(name)
            reply=str(self.i.response.send_message.await_args)
            self.assertNotIn('/eta',reply)
            self.assertNotIn(str(NOW+18000),reply)
            self.assertNotIn('estimate',reply.lower())
    async def test_alert_retry(self):
        self.b.is_ready=lambda:True
        self.b.get_channel=lambda cid:self.i.channel
        await self.call('setup','05:00')
        self.f['probe']=195
        self.i.channel.send.side_effect=[OSError('temporary'),None]
        await self.b.update_board()
        self.assertNotIn(195,self.b.session['milestones'])
        await self.b.update_board()
        await self.b.update_board()
        self.assertIn(195,json.loads(self.b.file.read_text())['milestones'])
        self.assertEqual(self.i.channel.send.await_count,3)

    async def test_graph_inline_refresh_final_and_stop(self):
        self.b.is_ready=lambda:True
        self.b.get_channel=lambda cid:self.i.channel
        p=Path(self.tmp.name)
        log=p/NAME
        log.write_text('timestamp,probe_f,cavity_f,status,cavity_status\n'+iso(NOW)+',173,220,live,live\n')
        def plot(name,end):
            return chart.chart(name,p,end=end)
        with patch.object(bot,'chart',side_effect=plot) as render, patch('cook.time.time',return_value=NOW):
            await self.call('setup','05:00')
            sent=self.i.channel.send.await_args.kwargs
            self.assertEqual(sent['embed'].image.url,'attachment://'+sent['file'].filename)
            first=sent['file'].fp.getvalue()
            self.assertEqual(Image.open(BytesIO(first)).size,(1100,565))
            await self.b.update_board()
            self.edit.assert_not_awaited()
            with log.open('a') as fp:
                fp.write(iso(NOW+60)+',175,255,live,live\n')
            self.f['at']=NOW+60
            await self.b.update_board()
            edited=self.edit.await_args.kwargs
            self.assertEqual(len(edited['attachments']),1)
            new=edited['attachments'][0]
            self.assertEqual(edited['embed'].image.url,'attachment://'+new.filename)
            self.assertNotEqual(first,new.fp.getvalue())
            await self.call('guess',30)
            await self.b.update_board()
            self.assertEqual(render.call_count,2)
            self.i.channel.send.assert_awaited_once()
            self.b.session['finished']=NOW+90
            await self.b.update_board()
            self.assertEqual(render.call_args.kwargs['end'],NOW+90)
            self.assertEqual(len(self.edit.await_args.kwargs['attachments']),1)
            self.b.session['finished']=None
            await self.call('stop')
            self.assertEqual(self.edit.await_args.kwargs['attachments'],[])

    async def test_no_plot_when_history_unavailable_or_wrong_cook(self):
        with patch.object(bot,'chart',side_effect=ValueError('No samples')):
            await self.call('setup','05:00')
            sent=self.i.channel.send.await_args.kwargs
            self.assertNotIn('file',sent)
            self.assertIsNone(sent['embed'].image.url)
            self.assertIn('No usable measurements',str(sent['embed'].to_dict()))
            self.assertEqual(self.b.last_card,cook.card(self.b.session,self.f).to_dict())
        with patch.object(bot,'chart') as render:
            await self.b.post(self.i.channel,self.b.session,dict(self.f,cook='other.csv'))
            render.assert_not_called()
            self.assertEqual(self.edit.await_args.kwargs['attachments'],[])

    async def test_channel_move(self):
        await self.call('setup','05:00')
        await self.call('guess',90)
        await self.call('stop')
        await self.call('setup','05:00')
        self.assertIn('20',self.b.session['guesses'])
        await self.call('stop')
        self.i.channel_id=44
        await self.call('setup','05:00')
        self.assertFalse(self.b.session['guesses'])

    async def test_dashboard_guess_updates_without_ping(self):
        self.b.is_ready=lambda:True
        self.b.get_channel=lambda cid:self.i.channel
        await self.call('setup','05:00')
        await self.call('guess',90)
        self.i.user.id=88
        await self.call('guess',60)
        await self.b.update_board()
        self.i.channel.send.assert_awaited_once()
        self.edit.assert_awaited_once()
        updated=self.edit.await_args.kwargs
        self.assertEqual(updated['allowed_mentions'].to_dict(),{'parse':[]})
        self.assertIsNone(updated['view'])
        text=str(updated['embed'].to_dict())
        self.assertLess(text.index('<@88>'),text.index('<@20>'))
        self.assertNotIn('/leaderboard',text)

    async def test_all_guesses_button_and_access(self):
        self.b.get_channel=lambda cid:self.i.channel
        await self.call('setup','05:00')
        s=self.b.session
        s['guesses']={str(100+i):NOW+i for i in range(61)}
        await self.b.post(self.i.channel,s,self.f)
        overflow=self.edit.await_args.kwargs['view']
        self.assertTrue(overflow.is_persistent())
        self.i.message=SimpleNamespace(id=500)
        await overflow.show.callback(self.i)
        reply=self.i.response.send_message.await_args.kwargs
        self.assertTrue(reply['ephemeral'])
        pages=reply['view']
        self.assertTrue(pages.back.disabled)
        self.assertIn('<@100>',reply['embed'].description)
        for _ in range(5):
            await pages.forward.callback(self.i)
        self.assertTrue(pages.forward.disabled)
        self.assertIn('<@160>',self.i.response.edit_message.await_args.kwargs['embed'].description)
        await pages.back.callback(self.i)
        self.assertEqual(pages.page,4)
        self.i.message.id=501
        await overflow.show.callback(self.i)
        self.assertNotIn('embed',self.i.response.send_message.await_args.kwargs)
        self.i.message.id=500
        await self.call('stop')
        self.assertIsNone(self.edit.await_args.kwargs['view'])
        await overflow.show.callback(self.i)
        self.assertNotIn('embed',self.i.response.send_message.await_args.kwargs)


if __name__=='__main__':
    unittest.main()
