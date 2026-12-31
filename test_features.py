"""Offline lifecycle tests with generated photos and isolated journal files."""
import json
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from PIL import Image

import bot
import chart
import cook
import cook_clock
import features
import journal
import photos
import test_bot as base

NOW = base.NOW


def upload(color='orange'):
    pixel = Image.new('RGB',(80,60),color)
    exif = Image.Exif()
    exif[270] = 'private metadata'
    fp = BytesIO()
    pixel.save(fp,'JPEG',exif=exif)
    raw = fp.getvalue()
    return SimpleNamespace(size=len(raw),read=AsyncMock(return_value=raw))


class FeatureFlow(unittest.IsolatedAsyncioTestCase):
    call = base.Commands.call

    async def asyncSetUp(self):
        await base.Commands.asyncSetUp(self)
        self.i.edit_original_response = AsyncMock()
        self.i.message = SimpleNamespace(id=500)
        self.b.is_ready = lambda:True
        self.b.get_channel = lambda cid:self.i.channel
        self.clock = self.enterContext(patch('time.time',return_value=NOW))
        self.enterContext(patch('bot.start_epoch',return_value=NOW-3000))
        self.series = [[NOW-120,170,255],[NOW,173,None]]
        self.enterContext(patch('chart.samples',return_value=self.series))
        await self.call('setup','05:00')

    def reload(self):
        self.b.session = json.loads(self.b.file.read_text())
        self.b.last_card = None

    async def panel(self):
        await self.call('check')
        return self.i.response.send_message.await_args.kwargs['view']

    async def test_reminder_restart_retry_replace(self):
        view = await self.panel()
        await view.firm.callback(self.i)
        self.assertEqual(self.b.session['due'],NOW+1200)
        await view.close_check.callback(self.i)
        self.assertEqual(len(self.b.session['checks']),1)
        await (await self.panel()).close_check.callback(self.i)
        self.assertEqual(self.b.session['due'],NOW+600)
        self.reload()
        self.f['probe'] = None
        self.clock.return_value = NOW+599
        await self.b.update_board()
        self.i.channel.send.assert_awaited_once()
        self.clock.return_value += 1
        self.i.channel.send.side_effect = [OSError('offline'),None]
        await self.b.update_board()
        self.assertEqual(self.b.session['due'],NOW+600)
        await self.b.update_board()
        await self.b.update_board()
        self.assertEqual(self.i.channel.send.await_count,3)
        args = self.i.channel.send.await_args
        self.assertIn('<@20>',args.args[0])
        self.assertEqual(args.kwargs['allowed_mentions'].to_dict(),{'users':[20],'parse':[]})
        self.reload()
        self.assertIsNone(self.b.session['due'])

    async def test_check_buttons_scoped_and_confirmed(self):
        view = await self.panel()
        self.i.user.id = 123
        await view.tender.callback(self.i)
        self.assertNotIn('checks',self.b.session)
        self.i.user.id = 20
        await view.tender.callback(self.i)
        self.assertEqual(journal.stage(self.b.session),'Checking tenderness')
        self.assertFalse(self.b.session['finished'])
        confirm = self.i.edit_original_response.await_args.kwargs['view']
        self.i.channel_id = 31
        await confirm.pull.callback(self.i)
        self.assertFalse(self.b.session['finished'])
        self.i.channel_id = 30
        await confirm.pull.callback(self.i)
        self.assertEqual(self.b.session['final'],173)
        self.assertEqual(journal.stage(self.b.session),'Resting')
        await confirm.pull.callback(self.i)
        self.assertEqual(self.i.channel.send.await_count,2)

    async def test_milestones_and_other_meats(self):
        for temp,ping in [(180,False),(195,True),(203,True)]:
            self.f['probe'] = temp
            await self.b.update_board()
            self.assertEqual('<@20>' in self.i.channel.send.await_args.args[0],ping)
        self.f.update(cook='cook-20270116-070000.csv',probe=120)
        await self.call('setup','05:00','Chicken',160)
        self.f['probe'] = 151
        await self.b.update_board()
        self.assertEqual(self.b.session['milestones'],[])
        self.f['probe'] = 165
        await self.b.update_board()
        self.assertEqual(self.b.session['milestones'],[160])
        self.assertIn('<@20>',self.i.channel.send.await_args.args[0])
        self.assertIn('Chicken',self.edit.await_args.kwargs['embed'].title)

    async def test_recap_reveal_votes_and_archive(self):
        await self.call('details','Sunday','Point','5 lb','Oak','Foil','@everyone <@42>')
        await self.call('guess',1)
        await (await self.panel()).firm.callback(self.i)
        self.clock.return_value = NOW+60
        await self.call('finish',True,202)
        self.assertIsNone(self.b.session['due'])
        self.clock.return_value += 3600
        await self.b.update_board()
        text = str(self.edit.await_args.kwargs['embed'].to_dict())
        for fragment in ('Resting','1h 00m','202°F','Oak','🏆','Point','Still firm'):
            self.assertIn(fragment,text)
        self.assertNotIn('<@42>',text)
        await self.call('reveal',upload(),upload('red'),'Excellent')
        self.reload()
        s = self.b.session
        self.assertEqual(s['rest_seconds'],3600)
        self.assertEqual(journal.stage(s),'The reveal')
        args = self.edit.await_args.kwargs
        self.assertEqual([f.filename for f in args['attachments']],['brisket.png','whole.jpg','sliced.jpg'])
        self.assertEqual(len(args['embeds']),3)
        self.assertEqual(args['allowed_mentions'].to_dict(),{'parse':[]})
        self.assertFalse(Image.open(args['attachments'][1].fp).getexif())
        self.assertNotIn('private metadata',self.b.file.read_text())
        self.assertTrue(args['view'].is_persistent())
        self.clock.return_value += 90
        await self.call('reveal',upload('green'))
        self.assertEqual(s['rest_seconds'],3600)
        self.assertEqual(set(s['photos']),{'whole','sliced'})
        self.i.user.id = 42
        buttons = bot.AllGuesses(self.b,s).children
        self.assertEqual(len(buttons),5)
        self.i.message.id = 999
        await buttons[0].callback(self.i)
        self.assertNotIn('votes',s)
        self.i.message.id = 500
        await buttons[0].callback(self.i)
        await buttons[4].callback(self.i)
        self.assertEqual(s['votes'],{'42':5})
        self.i.user.id = 20
        await buttons[2].callback(self.i)
        self.assertIn('4.0 / 5',journal.rating_text(s))
        self.f['cook'] = 'cook-20270116-070000.csv'
        self.i.channel.send.return_value = SimpleNamespace(id=501)
        await self.call('setup','05:00')
        self.reload()
        await buttons[1].callback(self.i)
        self.assertNotIn('votes',self.b.session)
        self.assertEqual(len(journal.records(self.b.session)),1)
        await self.call('history')
        self.assertIn('Sunday',self.i.response.send_message.await_args.kwargs['embed'].description)
        await self.call('history',1)
        res = self.i.followup.send.await_args_list[-2].kwargs
        self.assertEqual(len(res['files']),3)
        self.assertTrue(res['ephemeral'])
        self.assertIn('Excellent',res['embeds'][0].description)
        await self.call('compare',1)
        self.assertEqual(self.i.followup.send.await_args.kwargs['file'].filename,'comparison.png')
        for command in ('alltime','badges'):
            await self.call(command)
            self.assertTrue(self.i.response.send_message.await_args.kwargs['ephemeral'])
        self.assertIn('Sharpshooter',self.i.response.send_message.await_args.args[0])
        await self.call('stop')
        self.i.channel_id = 35
        await self.call('setup','05:00')
        self.assertFalse(journal.records(self.b.session))
        self.assertFalse(journal.scores(self.b.session))
        await self.call('history',1)
        self.assertNotIn('Sunday',str(self.i.response.send_message.await_args))

    async def test_bad_upload_and_rest_correction(self):
        await self.call('reveal',upload())
        self.assertFalse(self.b.session.get('revealed'))
        self.f['probe'] = None
        await self.call('finish',True)
        self.assertIsNone(self.b.session['final'])
        await self.call('reveal',upload(),None,None,60)
        self.assertFalse(self.b.session.get('revealed'))
        bad = SimpleNamespace(size=4,read=AsyncMock(return_value=b'nope'))
        await self.call('reveal',upload(),bad)
        self.assertFalse(self.b.session.get('revealed'))
        bad.size = photos.LIMIT + 1
        await self.call('reveal',bad)
        bad.read.assert_awaited_once()
        self.assertFalse(self.b.media.exists())
        self.clock.return_value += 3600
        await self.call('reveal',None,None,'Great',45,201)
        self.assertEqual(self.b.session['rest_seconds'],2700)
        self.assertEqual(self.b.session['final'],201)
        self.assertEqual(cook_clock.project(self.b.session,{},NOW+5000)['state'],'SERVED')

    async def test_resume_finished_without_monitor(self):
        await self.call('guess',10)
        await self.call('finish',True)
        start = self.b.session['start']
        await self.call('stop')
        self.f['online'] = False
        self.i.channel_id = 31
        await self.call('setup','02:00')
        self.assertIsNone(self.b.session['channel'])
        self.i.channel_id = 30
        await self.call('setup','02:00')
        self.assertEqual(self.b.session['channel'],30)
        self.assertEqual(self.b.session['start'],start)
        self.assertEqual(self.b.session['finished'],NOW)
        self.assertIn('20',self.b.session['guesses'])
        await self.call('reveal',upload())
        self.assertIn('whole',self.b.session['photos'])
        await self.call('stop')
        self.f.clear()
        self.i.channel_id = 31
        await self.call('setup')
        self.assertIsNone(self.b.session['channel'])
        self.i.channel_id = 30
        await self.call('setup')
        self.assertEqual(journal.stage(self.b.session),'The reveal')
        self.assertEqual(len(journal.records(self.b.session)),1)

    async def test_legacy_upgrade(self):
        legacy = self.b.session
        legacy['finished'] = NOW
        for k in ('archive','meat','check_at'):
            legacy.pop(k)
        self.clock.return_value = NOW + 20000
        await self.b.capture(legacy)
        self.assertEqual(legacy['final'],173)
        self.assertIn('Unrecorded',str(cook.card(legacy,{}).to_dict()))
        await self.call('reveal')
        self.assertNotIn('rest_seconds',legacy)
        clock_path = self.b.file.parent/'clock.json'
        cook_clock.save(legacy,clock_path)
        clock = cook_clock.project(cook_clock.load(clock_path),{},NOW+20000)
        self.assertEqual(clock['state'],'SERVED')
        self.assertIn('unrecorded',clock['note'])
        await self.call('reveal',None,None,None,120)
        self.assertEqual(legacy['rest_seconds'],7200)


class JournalTests(unittest.TestCase):
    def test_badges_over_ties(self):
        s = cook.new_session(dict(probe=145,cook=base.NAME),30,NOW-200)
        s.update(finished=NOW,guesses={'1':NOW+35,'2':NOW-35,'3':NOW-120})
        for n in range(2):
            s['archive'] = journal.rollover(s)
            s['cook'] = str(n)
        scores = dict(journal.scores(s))
        self.assertEqual(scores['1']['wins'],3)
        self.assertEqual(scores['2']['wins'],3)
        self.assertEqual(len(journal.badges(scores['1'])),4)
        self.assertEqual(journal.badges(scores['3']),['🔥 Regular'])
        self.assertTrue(all('archive' not in r for r in s['archive']))

    def test_comparison_alignment(self):
        a = dict(start=NOW,series=[[NOW-10,1,2],[NOW+10,170,None]])
        b = dict(start=NOW+990,series=[[NOW+1000,180,None],[NOW+1300,None,None]])
        with patch.object(chart,'draw',wraps=chart.draw) as draw:
            out = chart.compare(a,b,'#1','#2')
            self.assertEqual(draw.call_args.kwargs['comparison'][0], [[(10,170)],[(10,180),(310,None)]])
            self.assertEqual(Image.open(out).size,(1100,565))
        with self.assertRaises(ValueError):
            chart.compare(a,dict(b,series=[[NOW+1000,None,255]]),'#1','#2')

    def test_payload_limits(self):
        s = cook.new_session(dict(probe=145,cook=base.NAME),30,NOW-200)
        s.update(finished=NOW, revealed=NOW+60, verdict='🔥'*150, rest_seconds=60,
                 guesses={str(10000000000000000000+n):NOW+86400 for n in range(61)},
                 details={k:'🔥'*n for k,n in zip(('name','cut','weight','wood','wrap','notes'),(48,30,20,25,30,160))})
        journal.record_check(s,'tender',NOW,203)
        e = cook.card(s,{})
        parts = [e.title,e.description]+[v for f in e.fields for v in (f.name,f.value)]
        self.assertLess(sum(len(x.encode('utf-16-le'))//2 for x in parts)+120,6000)
        self.assertLessEqual(len(e.fields),24)
