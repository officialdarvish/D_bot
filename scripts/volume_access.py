"""Access policy for the four private D BOT Compose volumes (Linux only).

Run with python -I -S -B. The repair job has no environment file, network,
Docker socket, host bind mounts or access to the database volumes.
"""
from contextlib import ExitStack, contextmanager
import errno
import fcntl
import os
import re
import secrets
import stat
import sys

UID = GID = 10001
BACKUP = '/var/lib/dbot/backup'
IDENTITY = '/var/lib/dbot/installation'
# Do not recurse into user content or take ownership of arbitrary files.
VOLUMES = {
    'backup_keys': (BACKUP, ('backup.key', 'backup.key.lock', 'recovery-keys.json', 'recovery-keys.json.lock')),
    'receipt_license': ('/var/lib/dbot/receipt-license', ('key.json', 'binding.json', 'pending.json')),
    'disposable_artifacts': ('/tmp/dbot-artifacts', ()),
    'installation_identity': (IDENTITY, ('token',)),
}
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class VolumeError(Exception):
    pass


@contextmanager
def context(label):
    try:
        yield
    except OSError as exc:
        # Never log file contents, configuration values or untrusted names.
        raise VolumeError(f'{label}: {errno.errorcode.get(exc.errno, "I/O")} during access') from None
    except VolumeError as exc:
        raise VolumeError(f'{label}: {exc}') from None


def hold(stack, fd):
    stack.callback(os.close, fd)
    return fd


def open_directory(stack, path):
    # Reject a symlink at any level, including the final mount point.
    parent = hold(stack, os.open('/', os.O_PATH | DIRECTORY))
    for part in path.split('/')[1:]:
        if part in ('', '.', '..'):
            raise VolumeError('unsafe directory component')
        parent = hold(stack, os.open(part, os.O_PATH | DIRECTORY, dir_fd=parent))
    return hold(stack, os.open('.', os.O_RDONLY | DIRECTORY, dir_fd=parent))


def mount_id(fd):
    with open(f'/proc/self/fdinfo/{fd}', encoding='ascii') as info:
        for line in info:
            if line.startswith('mnt_id:'):
                return line.split()[1]
    raise VolumeError('cannot identify mount')


def check_mount(fd, path, volume, readonly):
    # st_dev alone cannot distinguish bind mounts on the same filesystem.
    ident = mount_id(fd)
    with open('/proc/self/mountinfo', 'rb') as table:
        for line in table:
            fields = line.split()
            if fields[0] == ident.encode() and fields[4] == os.fsencode(path):
                source = os.fsdecode(fields[3])
                # Docker local driver, Compose project prefix, exact volume suffix.
                match = re.fullmatch(r'(?:.*/)?volumes/([a-z0-9][a-z0-9_.-]*)_' +
                                     re.escape(volume) + r'/_data', source)
                if not match:
                    raise VolumeError('expected a local Compose named volume, check mount source')
                if bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY) != readonly:
                    raise VolumeError('expected read-only mount' if readonly else 'expected writable mount')
                return ident, match[1]
    raise VolumeError('expected a dedicated Docker mount')


def check_owner(info):
    if info.st_uid not in (0, UID) or info.st_gid not in (0, GID):
        raise VolumeError('unexpected owner, only root or 10001 can be migrated')


def policy(fd, mode, repair):
    info = os.fstat(fd)
    check_owner(info)
    if mode == 0o600 and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise VolumeError('expected a single-link regular file')
    change_owner = (info.st_uid, info.st_gid) != (UID, GID)
    change_mode = stat.S_IMODE(info.st_mode) != mode
    if not repair and (change_owner or change_mode):
        raise VolumeError(f'expected owner {UID}:{GID} and mode {mode:04o}')
    if change_mode:
        os.fchmod(fd, mode)
    if change_owner:
        os.fchown(fd, UID, GID)
    if change_owner or change_mode:
        policy(fd, mode, False)


def managed_file(stack, directory, ident, name, writable):
    # Pin before opening for I/O so even a device, FIFO or swapped link is safe.
    try:
        pinned = hold(stack, os.open(name, os.O_PATH | FILE, dir_fd=directory))
    except FileNotFoundError:
        return None  # The application alone creates new keys.
    info = os.fstat(pinned)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or mount_id(pinned) != ident:
        raise VolumeError('unsafe file, link or nested mount')
    check_owner(info)
    flags = os.O_RDWR if writable else os.O_RDONLY
    fd = hold(stack, os.open(f'/proc/self/fd/{pinned}', flags | os.O_CLOEXEC | os.O_NONBLOCK))
    if not os.path.samestat(info, os.fstat(fd)):
        raise VolumeError('file changed during check')
    return fd


def write_probe(directory):
    name = '.dbot-access-' + secrets.token_hex(16)
    fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_RDWR | FILE, 0o600, dir_fd=directory)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.write(fd, b'1') != 1 or os.pread(fd, 1, 0) != b'1':
            raise VolumeError('read/write probe failed')
        os.fsync(fd)
    finally:
        try:
            if not os.path.samestat(os.fstat(fd), os.stat(name, dir_fd=directory, follow_symlinks=False)):
                raise VolumeError('probe replaced during check')
            os.unlink(name, dir_fd=directory)
        finally:
            os.close(fd)


def check(role):
    repair = role == 'repair'
    if role not in ('repair', 'api', 'bot'):
        raise VolumeError('invalid role')
    if repair:
        if os.geteuid() != 0:
            raise VolumeError('repair requires the isolated initialization container')
    elif (os.geteuid(), os.getegid()) != (UID, GID):
        raise VolumeError('expected runtime UID:GID 10001:10001')

    project = None
    entries = []
    with ExitStack() as stack:
        # Validate all mounts and pin all managed files before the first change.
        for volume, (path, names) in VOLUMES.items():
            if role == 'api' and volume == 'installation_identity':
                continue
            readonly = role == 'bot' and volume == 'receipt_license'
            label = f'{volume} {path}'
            with context(label):
                if not repair and volume == 'backup_keys':
                    custom = os.getenv('BACKUP_ENCRYPTION_KEY_FILE', BACKUP + '/backup.key')
                    if custom != BACKUP + '/backup.key':
                        if not re.fullmatch(BACKUP + r'/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,120}\.key', custom):
                            raise VolumeError('unsupported BACKUP_ENCRYPTION_KEY_FILE, check key location')
                        # Custom key names can be checked but never chowned automatically.
                        name = custom.rsplit('/', 1)[1]
                        names = (*names, name, name + '.lock')
                if role == 'bot' and volume == 'installation_identity' and os.getenv('DBOT_INSTALLATION_DIR', IDENTITY) != IDENTITY:
                    raise VolumeError('unsupported DBOT_INSTALLATION_DIR')
                directory = open_directory(stack, path)
                ident, current = check_mount(directory, path, volume, readonly)
                if project is not None and current != project:
                    raise VolumeError('mixed Compose projects')
                project = current
                check_owner(os.fstat(directory))
                files = []
                for name in names:
                    display = name if name in VOLUMES[volume][1] else 'custom key'
                    with context(display):
                        fd = managed_file(stack, directory, ident, name, not repair and name.endswith('.lock'))
                        if fd is not None:
                            files.append((display, fd))
                entries.append((label, directory, files, readonly))

        for label, directory, files, readonly in entries:
            with context(label):
                policy(directory, 0o700, repair)
                for name, fd in files:
                    with context(name):
                        policy(fd, 0o600, repair)
                if not repair and not readonly:
                    write_probe(directory)


def main(args):
    if args == ['repair']:
        role = 'repair'
    elif len(args) >= 2 and args[0] in ('check', 'start') and args[1] in ('api', 'bot'):
        role = args[1]
    else:
        raise SystemExit('usage: volume_access.py repair | check api|bot | start api|bot COMMAND')
    try:
        check(role)
    except VolumeError as exc:
        print(f'DBOT_VOLUME_ERROR {role}: {exc}', file=sys.stderr, flush=True)
        return 73
    print(f'DBOT_VOLUME_OK {role}', flush=True)
    if args[0] == 'start':
        os.execvp(args[2], args[2:])
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
