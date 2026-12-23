"""Package an exact Git source snapshot plus its verified fresh frontend export."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from app.core.frontend_artifact import metadata, tree_files, validate


def release_tag(root: Path) -> str:
    version, build = metadata(root)
    package = json.loads((root / 'frontend/package.json').read_text(encoding='utf-8'))
    lock = json.loads((root / 'frontend/package-lock.json').read_text(encoding='utf-8'))
    if any(v != version for v in (package['version'], lock['version'], lock['packages']['']['version'])):
        raise ValueError('Frontend and backend versions disagree')
    tag = f'v{version}-build.{build}'
    if not (root / f'docs/releases/{tag}.md').is_file():
        raise ValueError(f'Missing exact build notes: {tag}')
    return tag


def package(root: Path, destination: Path) -> Path:
    tag = release_tag(root)
    output = root / 'frontend_out'
    validate(root, output)
    destination.mkdir(parents=True, exist_ok=True)
    name = f'D-Bot-{tag}'
    # Never package files from a dirty working tree, and omit both historical
    # tracked exports from the Git snapshot. Only the validated export is added.
    with tempfile.TemporaryDirectory(prefix='.dbot-package-', dir=destination) as tmp:
        staged = Path(tmp) / (name + '.zip')
        subprocess.run(['git', 'archive', '--format=zip', f'--prefix={name}/',
                        f'--output={staged}', 'HEAD', '--', '.',
                        ':!frontend/out', ':!frontend_out'], cwd=root, check=True)
        with ZipFile(staged, 'a', ZIP_DEFLATED) as archive:
            for file in sorted(tree_files(output)):
                archive.write(file, name + '/frontend_out/' + file.relative_to(output).as_posix())
        # Re-read the completed deliverable, including the immutable Git source.
        # This catches a modified local source/manifest and ensures assets match
        # the source in the ZIP rather than merely the working directory.
        extracted = Path(tmp) / 'extracted'
        with ZipFile(staged) as archive:
            paths = archive.namelist()
            if len(paths) != len(set(paths)) or any(p.startswith(name + '/frontend/out/') for p in paths):
                raise ValueError('Package contains duplicate entries or old export')
            archive.extractall(extracted)
        project = extracted / name
        if release_tag(project) != tag:
            raise ValueError('Packaged release metadata disagrees with checkout')
        validate(project, project / 'frontend_out')
        archive_path = destination / staged.name
        staged.replace(archive_path)
    sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    (destination / 'SHA256SUMS.txt').write_text(f'{sha}  {archive_path.name}\n', encoding='utf-8')
    return archive_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output-dir', type=Path, default=Path('dist'))
    parser.add_argument('--tag-only', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if args.tag_only:
        print(release_tag(root))
    else:
        print(package(root, args.output_dir.resolve()))


if __name__ == '__main__':
    main()
