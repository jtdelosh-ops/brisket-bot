"""Optional Windows Credential Manager storage for one Brisket Bot installation."""
from pathlib import Path

try:
    import win32cred
except (ImportError, OSError):
    win32cred = None


# A distinct generic credential for each installation. Never enumerate the vault.
TARGET = 'BrisketBot:Discord:' + str(Path(__file__).resolve().parent)
NOT_FOUND = 1168


class VaultError(Exception):
    """No native error or supplied value should reach the UI or a log."""


def valid(value):
    return (isinstance(value, str) and 0 < len(value) <= 1024
            and value.isascii() and value.isprintable() and ' ' not in value)


def read():
    try:
        item = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        value = item['CredentialBlob'].decode('utf-16-le')
        if valid(value):
            return value
    except Exception as exc:
        if getattr(exc, 'winerror', None) == NOT_FOUND:
            return None
    raise VaultError('Cannot read the saved bot token.')


def save(value):
    if not valid(value):
        raise VaultError('Invalid token format.')
    try:
        win32cred.CredWrite({
            'TargetName': TARGET,
            'Type': win32cred.CRED_TYPE_GENERIC,
            'Persist': win32cred.CRED_PERSIST_LOCAL_MACHINE,
            'UserName': 'Brisket Bot',
            # pywin32 accepts a string on write and returns UTF-16LE bytes on read.
            'CredentialBlob': value,
        }, 0)
        return
    except Exception:
        pass
    raise VaultError('Cannot save the bot token.')


def forget():
    try:
        win32cred.CredDelete(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        return True
    except Exception as exc:
        if getattr(exc, 'winerror', None) == NOT_FOUND:
            return False
    raise VaultError('Cannot remove the saved bot token.')
