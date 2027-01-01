"""Offline sign-in tests. Never access the real credential store or Discord."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, AsyncMock, patch

import discord
import start
import token_store as store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.win = SimpleNamespace(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2,
                                   CredWrite=Mock(), CredRead=Mock(), CredDelete=Mock())
        self.enterContext(patch.object(store,'win32cred',self.win))

    def test_specific_local_target(self):
        store.save('sample-only')
        record, flags = self.win.CredWrite.call_args.args
        self.assertEqual((record['Type'],record['Persist'],flags),(1,2,0))
        self.assertEqual(record['TargetName'],store.TARGET)
        self.assertEqual(record['CredentialBlob'],'sample-only')
        self.assertNotIn('sample-only',record['TargetName'])
        self.win.CredRead.return_value = {'CredentialBlob':b's\x00a\x00m\x00p\x00l\x00e\x00'}
        self.assertEqual(store.read(),'sample')
        self.win.CredRead.assert_called_once_with(store.TARGET,1,0)
        self.assertTrue(store.forget())
        self.win.CredDelete.assert_called_once_with(store.TARGET,1,0)

    def test_missing_and_malformed(self):
        absent = OSError()
        absent.winerror = 1168
        self.win.CredRead.side_effect = self.win.CredDelete.side_effect = absent
        self.assertIsNone(store.read())
        self.assertFalse(store.forget())
        self.win.CredRead.side_effect = None
        for blob in (b'',b'x',b'a\x00 \x00',b'a\x00\x00\x00'):
            self.win.CredRead.return_value = {'CredentialBlob':blob}
            with self.assertRaises(store.VaultError):
                store.read()
        for value in ('','two words','a\n','x'*1025,'é'):
            with self.assertRaises(store.VaultError):
                store.save(value)
        self.win.CredWrite.assert_not_called()

    def test_fixed_errors(self):
        for fn in (self.win.CredWrite,self.win.CredRead,self.win.CredDelete):
            fn.side_effect = RuntimeError('private detail')
        for op in (store.read,store.forget,lambda:store.save('private-value')):
            with self.assertRaises(store.VaultError) as exc:
                op()
            self.assertNotIn('private',str(exc.exception))
            self.assertIsNone(exc.exception.__context__)


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.save = self.enterContext(patch.object(store,'save'))
        self.pick = self.enterContext(patch.object(start,'pick',new_callable=AsyncMock))
        self.enterContext(patch.object(start,'register'))
        self.bot = self.enterContext(patch.object(start,'Bot'))

        def ready(value,log_handler):
            self.save.assert_not_called()
            self.assertIsNone(log_handler)
            picker = self.bot.call_args.args[0]
            asyncio.run(picker(self.bot.return_value))
        self.bot.return_value.run.side_effect = ready

    def test_opt_in_only_after_login(self):
        start.connect('sample',False)
        self.save.assert_not_called()
        start.connect('sample',True)
        self.save.assert_called_once_with('sample')
        self.assertNotIn('sample',self.pick.call_args.args[1])

    def test_failed_login_never_overwrites(self):
        self.bot.return_value.run.side_effect = discord.LoginFailure('rejected')
        with self.assertRaises(discord.LoginFailure):
            start.connect('sample',True)
        self.save.assert_not_called()
        self.pick.assert_not_called()

    def test_save_error_allows_session(self):
        self.save.side_effect = store.VaultError('private detail')
        start.connect('sample',True)
        notice = self.pick.call_args.args[1]
        self.assertIn('could not save',notice)
        self.assertNotIn('private',notice)
