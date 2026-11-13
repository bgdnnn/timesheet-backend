"""Read-only mailbox verification before committing account settings."""
import imaplib
from ..utils.security import decrypt_value


def verify_mailbox(user):
    password = decrypt_value(user.auto_upload_app_password)
    if not user.auto_upload_email or not password:
        raise ValueError('Mailbox email and app password are required')
    host = {'gmail': 'imap.gmail.com', 'yahoo': 'imap.mail.yahoo.com'}.get(user.auto_upload_provider)
    if host is None:
        raise ValueError('Unsupported mailbox provider')
    folder = user.auto_upload_folder or 'INBOX'
    if any(c in folder for c in '\r\n\x00'):
        raise ValueError('Invalid mailbox folder')
    with imaplib.IMAP4_SSL(host, 993, timeout=20) as mail:
        mail.login(user.auto_upload_email, password.replace(' ', '').strip())
        quoted = '"' + folder.replace('\\', '\\\\').replace('"', '\\"') + '"'
        status, _ = mail.select(quoted, readonly=True)
        if status != 'OK':
            raise ValueError('Mailbox folder is unavailable')
