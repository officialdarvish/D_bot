"""Build and validate the frontend export that belongs to this backend build.

The stamp detects stale or mixed output, not authenticity. Build the export from
trusted source and verify the release ZIP's checksum before installation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from functools import lru_cache
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = 'dbot-build.json'
SOURCE_DIRS = ('app', 'components', 'lib', 'public')
SOURCE_FILES = ('package.json', 'package-lock.json', 'next.config.mjs',
                'postcss.config.mjs', 'tailwind.config.ts', 'tsconfig.json')
REQUIRED_OUTPUTS = ('index.html', 'login.html', 'admin.html',
                    'admin/discounts.html', 'admin/licence.html', 'admin/theme.html', 'miniapp.html', 'admin-miniapp.html',
                    'happ-launch.html', 'd-bot-logo.png',
                    'fonts/Vazirmatn-Regular.woff2')
ERROR_DETAIL = ('Frontend export is missing, outdated or invalid. '
                'Rebuild with python -m app.core.frontend_artifact build '
                'from the project root, or rebuild the Docker image.')


def metadata(root: Path) -> tuple[str, int]:
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    update = json.loads((root / 'update.json').read_text(encoding='utf-8'))
    build = update.get('build')
    if (not re.fullmatch(r'\d+\.\d+\.\d+', version) or
            update.get('version') != version or type(build) is not int or build < 1):
        raise ValueError('Invalid backend version/build metadata')
    return version, build


def file_digest(root: Path, files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        if path.is_symlink() or not path.is_file():
            raise ValueError('Artifact input is not a regular file')
        digest.update(path.relative_to(root).as_posix().encode('utf-8') + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def tree_files(directory: Path) -> list[Path]:
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError('Artifact directory is missing or invalid')
    files = []
    for path in directory.rglob('*'):
        if path.is_symlink():
            raise ValueError('Artifact directory contains a symbolic link')
        if not path.is_dir():
            files.append(path)
    return files


def source_digest(root: Path) -> str:
    frontend = root / 'frontend'
    files = [frontend / name for name in SOURCE_FILES]
    for name in SOURCE_DIRS:
        files.extend(tree_files(frontend / name))
    if not files:
        raise ValueError('Frontend source is missing')
    return file_digest(frontend, files)


def export_digest(output: Path) -> str:
    for name in REQUIRED_OUTPUTS:
        path = output / name
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f'Export is missing required output: {name}')
    if not any((output / '_next/static/chunks').glob('*.js')):
        raise ValueError('Export contains no JavaScript chunks')
    return file_digest(output, [p for p in tree_files(output) if p != output / MANIFEST])


def stamp(root: Path, output: Path, built_source_digest: str | None = None) -> None:
    """Stamp freshly built output. Docker calls this after its clean build."""
    version, build = metadata(root)
    source = source_digest(root)
    if built_source_digest is not None and source != built_source_digest:
        raise ValueError('Frontend source changed during build')
    marker = {'schema': 1, 'version': version, 'build': build,
              'source_sha256': source, 'export_sha256': export_digest(output)}
    (output / MANIFEST).write_text(json.dumps(marker, sort_keys=True) + '\n', encoding='utf-8')


def validate(root: Path, output: Path) -> None:
    version, build = metadata(root)
    marker = json.loads((output / MANIFEST).read_text(encoding='utf-8'))
    if (marker.get('schema') != 1 or marker.get('version') != version
            or type(marker.get('build')) is not int or marker['build'] != build):
        raise ValueError('Frontend build does not match backend version/build')
    for key in ('source_sha256', 'export_sha256'):
        if not isinstance(marker.get(key), str) or not re.fullmatch('[a-f0-9]{64}', marker[key]):
            raise ValueError('Invalid frontend artifact digest')
    # Production runtime image contains only the static export and the
    # Mini App copy catalog; a complete source checkout must match its inputs.
    frontend = root / 'frontend'
    if (frontend / 'package.json').exists() or (frontend / 'app').exists():
        if source_digest(root) != marker['source_sha256']:
            raise ValueError('Frontend source changed since the export was built')
    if export_digest(output) != marker['export_sha256']:
        raise ValueError('Frontend output changed or is incomplete')


@lru_cache(maxsize=1)
def runtime_error() -> str | None:
    """Check once per API process; restart it after rebuilding the export."""
    try:
        validate(ROOT, ROOT / 'frontend_out')
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return str(exc)
    return None


def build(root: Path, skip_install: bool) -> None:
    frontend = root / 'frontend'
    if not skip_install:
        subprocess.run(['npm', 'ci', '--include=dev', '--no-audit', '--no-fund'],
                       cwd=frontend, check=True)
    source = source_digest(root)
    output = frontend / 'out'
    if output.exists():
        shutil.rmtree(output)
    subprocess.run(['npm', 'run', 'build'], cwd=frontend, check=True)
    stamp(root, output, source)
    # Copy before replacing; never mix a new export with old chunks.
    with tempfile.TemporaryDirectory(prefix='.frontend-artifact-', dir=root) as tmp:
        staged = Path(tmp) / 'new'
        shutil.copytree(output, staged)
        validate(root, staged)
        target = root / 'frontend_out'
        previous = Path(tmp) / 'previous'
        if target.exists():
            target.rename(previous)
        try:
            staged.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise
    print(f'Frontend export verified: {root / "frontend_out"}')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('build', 'stamp', 'verify'))
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--skip-install', action='store_true',
                        help='For a checkout where npm ci already succeeded')
    args = parser.parse_args()
    root = args.root.resolve()
    output = (args.output or root / 'frontend_out').resolve()
    try:
        if args.command == 'build':
            if args.output is not None:
                parser.error('build always installs to frontend_out')
            build(root, args.skip_install)
        elif args.command == 'stamp':
            stamp(root, output)
        else:
            validate(root, output)
            print(f'Frontend artifact verified: {output}')
    except (OSError, ValueError, TypeError, AttributeError, subprocess.CalledProcessError) as exc:
        print(f'[dbot-frontend] {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
