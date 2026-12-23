"""Regression coverage for stale/mixed frontend builds and release packaging."""
import json
from pathlib import Path
import subprocess
from unittest.mock import AsyncMock
from zipfile import ZipFile

import httpx
import pytest

from app.core.frontend_artifact import (
    REQUIRED_OUTPUTS, SOURCE_DIRS, SOURCE_FILES, MANIFEST, stamp, validate,
)
from scripts.package_release import package, release_tag


def put(root: Path, name: str, data: str = 'fixture') -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding='utf-8')
    return path


def project(root: Path) -> Path:
    put(root, 'VERSION', '1.5.0\n')
    put(root, 'update.json', json.dumps({'version': '1.5.0', 'build': 99}))
    put(root, 'docs/releases/v1.5.0-build.99.md', 'Release notes')
    for name in SOURCE_FILES:
        put(root, 'frontend/' + name)
    put(root, 'frontend/package.json', '{"version":"1.5.0"}')
    put(root, 'frontend/package-lock.json', '{"version":"1.5.0","packages":{"":{"version":"1.5.0"}}}')
    for name in SOURCE_DIRS:
        put(root, f'frontend/{name}/source.txt')
    output = root / 'frontend_out'
    for name in REQUIRED_OUTPUTS:
        put(output, name)
    put(output, '_next/static/chunks/current.js')
    return output


def test_artifact_missing_marker_wrong_build_source_and_mixed_assets(tmp_path):
    output = project(tmp_path)
    with pytest.raises(OSError):
        validate(tmp_path, output)
    stamp(tmp_path, output)
    validate(tmp_path, output)

    put(output, '_next/static/chunks/old.js')
    with pytest.raises(ValueError, match='output changed'):
        validate(tmp_path, output)
    (output / '_next/static/chunks/old.js').unlink()
    validate(tmp_path, output)

    put(tmp_path, 'frontend/app/source.txt', 'changed')
    with pytest.raises(ValueError, match='source changed'):
        validate(tmp_path, output)
    put(tmp_path, 'frontend/app/source.txt')
    validate(tmp_path, output)

    put(tmp_path, 'update.json', json.dumps({'version': '1.5.0', 'build': 100}))
    with pytest.raises(ValueError, match='version/build'):
        validate(tmp_path, output)


def test_runtime_only_output_still_verifies_exact_version_and_bytes(tmp_path):
    output = project(tmp_path)
    stamp(tmp_path, output)
    # Mimic the Docker runtime (only the copy catalog and fresh export).
    import shutil
    shutil.rmtree(tmp_path / 'frontend')
    put(tmp_path, 'frontend/lib/miniapp-copy-catalog.json', '{}')
    validate(tmp_path, output)
    put(output, 'index.html', 'wrong content')
    with pytest.raises(ValueError, match='output changed'):
        validate(tmp_path, output)


def test_release_package_excludes_both_old_trees_and_checks_archived_source(tmp_path):
    output = project(tmp_path)
    put(output, 'old.js', 'stale')
    put(tmp_path, 'frontend/out/old-two.js', 'stale')
    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True)
    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture'], cwd=tmp_path, check=True)
    (output / 'old.js').unlink()
    stamp(tmp_path, output)
    archive_path = package(tmp_path, tmp_path / 'dist')
    with ZipFile(archive_path) as archive:
        paths = archive.namelist()
        assert 'D-Bot-v1.5.0-build.99/frontend_out/' + MANIFEST in paths
        assert 'D-Bot-v1.5.0-build.99/frontend_out/_next/static/chunks/current.js' in paths
        assert not any(path.endswith(('old.js', 'old-two.js')) for path in paths)
    assert (tmp_path / 'dist/SHA256SUMS.txt').read_text().endswith(archive_path.name + '\n')

    # A locally modified source, even if stamped, cannot be packaged with
    # a different committed source under the same release tag.
    put(tmp_path, 'frontend/app/source.txt', 'dirty')
    stamp(tmp_path, output)
    with pytest.raises(ValueError, match='source changed'):
        package(tmp_path, tmp_path / 'dirty-dist')
    assert not list((tmp_path / 'dirty-dist').glob('*.zip'))


def test_exact_build_notes_required(tmp_path):
    project(tmp_path)
    assert release_tag(tmp_path) == 'v1.5.0-build.99'
    (tmp_path / 'docs/releases/v1.5.0-build.99.md').unlink()
    put(tmp_path, 'docs/releases/v1.5.0.md')
    with pytest.raises(ValueError, match='exact build notes'):
        release_tag(tmp_path)


@pytest.mark.asyncio
async def test_stale_frontend_blocks_assets_and_html_but_not_health_or_admin_auth(monkeypatch):
    from app.api import main
    monkeypatch.setattr(main, 'FRONTEND_ERROR', 'old export')
    lookup = AsyncMock(return_value='dbot')
    monkeypatch.setattr(main, 'read_web_path', lookup)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
        for path in ('/dbot/login', '/dbot/setup/options/discounts', '/miniapp',
                     '/happ-launch', '/admin-miniapp', '/_next/static/chunks/old.js',
                     '/fonts/Vazirmatn-Regular.woff2'):
            response = await client.get(path)
            assert response.status_code == 503, path
            assert 'Rebuild' in response.text
        assert (await client.get('/health')).status_code == 200
        assert (await client.get('/api/admin/service-types')).status_code == 401


def test_docker_artifact_stage_script_runs_in_preserved_source_layout(tmp_path):
    """Run the actual Docker staging commands on a fixture, without Docker."""
    import re
    import shutil
    import sys
    root = Path(__file__).resolve().parents[1]
    project(tmp_path)
    stage = (root / 'Dockerfile').read_text().split('AS frontend-artifact', 1)[1].split('FROM ', 1)[0]
    copy = re.search(r'^COPY app/core/frontend_artifact\.py (.+)$', stage, re.M)
    assert copy, 'Docker must copy the exact artifact helper'
    relative = Path(copy.group(1))
    assert not relative.is_absolute(), 'preserve source-relative helper layout'
    helper = tmp_path / relative
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / 'app/core/frontend_artifact.py', helper)
    for command in ('stamp', 'verify'):
        assert f'python {relative.as_posix()} {command} --root /artifact-source' in stage
        subprocess.run([sys.executable, str(helper), command, '--root', str(tmp_path)],
                       check=True, cwd=tmp_path)
    validate(tmp_path, tmp_path / 'frontend_out')
