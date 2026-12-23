"""Interactive local setup and recovery; plaintext passwords are never command arguments."""
import argparse
from getpass import getpass
import sys
from sqlalchemy import delete, select, update

from .common import audit
from .database import Store
from .demo import populate
from .models import Pairing, RemoteConsent, User, WebSession
from .security import password_hash, username
from .services.consents import LIVE, cancel_related, expire_due, transition
from .settings import Settings


def ask_password(label):
    first = getpass(f'{label} (12-200 characters): ')
    if first != getpass('Confirm: '):
        raise ValueError('Passwords do not match.')
    return first


def initialize(store, login, name, password):
    store.create()
    with store.sessions() as db:
        if db.scalar(select(User.id).limit(1)):
            raise ValueError('Already initialized. To recover an account use reset-password.')
        if not 2 <= len(name.strip()) <= 90 or not name.isprintable():
            raise ValueError('Invalid display name.')
        manager = User(username=username(login), display_name=name.strip(), password_hash=password_hash(password), role='admin')
        db.add(manager)
        db.flush()
        audit(db, None, 'admin.initialized', f'user:{manager.id}', origin='cli')
        db.commit()


def main():
    parser = argparse.ArgumentParser(prog='python -m server.cli')
    parser.add_argument('operation', choices=['init', 'demo', 'backup', 'reset-password', 'after-restore'])
    args = parser.parse_args()
    settings = Settings.from_env()
    store = Store(settings)
    if args.operation == 'init':
        login = input('Initial admin username (Latin letters/digits): ')
        name = input('Display name: ')
        initialize(store, login, name, ask_password('Admin password'))
        print('Initialized. Start the service with the instructions in docs/INSTALL.md.')
        return
    store.ensure_ready()
    with store.sessions() as db:
        if args.operation == 'demo':
            print('TRAINING ONLY. Use an empty database containing just the administrator.')
            if input('Type DEMO to continue: ') != 'DEMO':
                raise ValueError('Cancelled.')
            tech = ask_password('New password for demo.tech')
            employee = ask_password('New password for demo.staff')
            populate(db, settings, tech, employee)
            print('Fictional training records ready. Start the service.')
        elif args.operation == 'reset-password':
            name = username(input('Account username: '))
            user = db.scalar(select(User).where(User.username == name))
            if not user:
                raise ValueError('No such user.')
            user.password_hash = password_hash(ask_password('New password'))
            db.execute(delete(WebSession).where(WebSession.user_id == user.id))
            cancel_related(db, None, user_id=user.id)
            audit(db, None, 'user.password_reset', f'user:{user.id}', origin='cli')
            db.commit()
            print('Password changed. The existing lockout window is preserved.')
        elif args.operation == 'after-restore':
            db.execute(delete(WebSession))
            db.execute(update(Pairing).values(token_hash=None))
            for consent in db.scalars(select(RemoteConsent).where(RemoteConsent.state.in_(LIVE))).all():
                transition(db, None, consent, LIVE, 'cancelled', 'أُلغي الإذن بسبب استعادة القاعدة.', optional=True)
            expire_due(db)
            db.execute(update(User).values(can_remote=False))
            audit(db, None, 'database.restored', 'database', 'Sessions, pairings and remote grants revoked.', origin='cli')
            db.commit()
            print('Review account status and passwords, then pair devices again.')
        else:
            path = store.backup()
            audit(db, None, 'backup.completed', path.name, origin='cli')
            db.commit()
            print('Verified SQLite snapshot:', path)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, EOFError, KeyboardInterrupt) as error:
        print(str(error) or 'Cancelled.', file=sys.stderr)
        sys.exit(1)
