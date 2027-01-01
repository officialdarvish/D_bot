"""Select a validated D BOT build or verify a published release."""
import hashlib
import json
import re
import sys
import tempfile
import time
from urllib.parse import urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zipfile import ZipFile

REPO = 'officialdarvish/D_bot'
API = 'https://api.github.com/repos/' + REPO
TAG = re.compile(r'v(\d+\.\d+\.\d+)-build\.([1-9]\d*)')
HEX = re.compile(r'[0-9a-f]{64}')
SHA = re.compile(r'[0-9a-f]{40}')
MAX_ZIP = 256 * 1024**2
HOSTS = {'api.github.com', 'raw.githubusercontent.com', 'github.com',
         'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


class ReleaseError(ValueError):
    """Invalid or unavailable official release."""


def _safe_url(url):
    parsed = urlparse(url)
    return (parsed.scheme == 'https' and parsed.hostname in HOSTS
            and not parsed.username and not parsed.password and parsed.port in (None, 443))


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _safe_url(newurl):
            raise ReleaseError('Unsafe release redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url):
    if not _safe_url(url):
        raise ReleaseError('Unsafe release URL')
    return build_opener(_Redirects()).open(Request(url, headers={
        'User-Agent': 'D-BOT-official-updater', 'Accept': 'application/vnd.github+json',
    }), timeout=20)


def _bytes(url, maximum):
    payload = bytearray()
    deadline = time.monotonic() + 30
    with _open(url) as response:
        while True:
            if time.monotonic() >= deadline:
                raise ReleaseError('Release response deadline exceeded')
            block = response.read1(min(65536, maximum + 1 - len(payload)))
            if not block:
                return bytes(payload)
            payload.extend(block)
            if len(payload) > maximum:
                raise ReleaseError('Release response too large')


def _json(url):
    value = json.loads(_bytes(url, 1024**2))
    if not isinstance(value, dict):
        raise ReleaseError('Invalid release response')
    return value


def _asset(release, tag, name, maximum):
    assets = release.get('assets')
    if not isinstance(assets, list):
        raise ReleaseError('Official release assets are missing')
    rows = [a for a in assets if isinstance(a, dict) and a.get('name') == name]
    if len(rows) != 1:
        raise ReleaseError('Official release asset missing or ambiguous')
    row = rows[0]
    url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    size, digest = row.get('size'), row.get('digest')
    if (row.get('state') != 'uploaded' or row.get('browser_download_url') != url
            or type(size) is not int or not 0 < size <= maximum or not isinstance(digest, str)
            or not digest.startswith('sha256:') or not HEX.fullmatch(digest[7:])):
        raise ReleaseError('Official release asset metadata is invalid')
    return {'url': url, 'sha256': digest[7:], 'size': size}


def release_manifest(value, tag):
    match = TAG.fullmatch(tag)
    if (not match or not isinstance(value, dict) or value.get('schema') != 1
            or value.get('channel') != 'main' or value.get('version') != match.group(1)
            or type(value.get('build')) is not int or value['build'] != int(match.group(2))):
        raise ReleaseError('Release manifest mismatch')
    return value


def load_release():
    release = _json(API + '/releases/latest')
    tag = release.get('tag_name')
    if (release.get('draft') is not False or release.get('prerelease') is not False
            or not release.get('published_at') or not isinstance(tag, str) or not TAG.fullmatch(tag)):
        raise ReleaseError('Not a published stable D BOT release')
    # Resolve the tag itself (including annotated tags), never target_commitish
    # because GitHub also permits that field to contain a moving branch name.
    commit = _json(API + '/commits/' + tag).get('sha')
    if not isinstance(commit, str) or not SHA.fullmatch(commit):
        raise ReleaseError('Invalid official release commit')
    runs = _json(API + '/actions/workflows/release.yml/runs?head_sha=' + commit + '&status=success&per_page=20').get('workflow_runs')
    if not isinstance(runs, list) or not any(
            isinstance(run, dict) and run.get('head_sha') == commit
            and run.get('head_branch') == 'main' and run.get('status') == 'completed'
            and run.get('conclusion') == 'success' and run.get('event') in ('push', 'workflow_dispatch')
            for run in runs):
        raise ReleaseError('Official release validation not completed')
    name = f'D-Bot-{tag}.zip'
    archive = _asset(release, tag, name, MAX_ZIP)
    sums = _asset(release, tag, 'SHA256SUMS.txt', 4096)
    data = _bytes(sums['url'], 4096)
    if len(data) != sums['size'] or hashlib.sha256(data).hexdigest() != sums['sha256']:
        raise ReleaseError('Official checksum asset integrity failed')
    if data != f"{archive['sha256']}  {name}\n".encode('ascii'):
        raise ReleaseError('Official archive checksum mismatch')
    model = release_manifest(_json(f'https://raw.githubusercontent.com/{REPO}/{commit}/update.json'), tag)
    return {'tag': tag, 'commit': commit, 'manifest': model, 'archive': archive}


BUILD_RUNS = API + '/actions/workflows/release.yml/runs?branch=main&event=push&status=success&per_page=1'


def rank(model):
    return tuple(map(int, model['version'].split('.'))) + (model['build'],)


def load_update():
    """Use only the official validation workflow. Never install a moving ref."""
    rows = _json(BUILD_RUNS).get('workflow_runs')
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise ReleaseError('No validated build found')
    run = rows[0]
    sha = run.get('head_sha')
    if (not isinstance(run.get('head_repository'), dict) or run.get('head_branch') != 'main' or run.get('event') != 'push'
            or run.get('status') != 'completed' or run.get('conclusion') != 'success'
            or run.get('path') != '.github/workflows/release.yml'
            or run['head_repository'].get('full_name') != REPO
            or not isinstance(sha, str) or not SHA.fullmatch(sha)):
        raise ReleaseError('Invalid build provenance')
    model = _json(f'https://raw.githubusercontent.com/{REPO}/{sha}/update.json')
    mode = model.get('distribution', 'build')
    if mode == 'release':
        return load_release()
    if mode != 'build':
        raise ReleaseError('Unknown distribution')
    label = f"v{model.get('version')}-build.{model.get('build')}"
    release_manifest(model, label)
    return {'commit': sha, 'manifest': model, 'kind': 'build'}


def verify_archive(release):
    # The release workflow packages git archive HEAD; its ZIP comment is the
    # exact source commit. Verify bytes, digest and that binding before checkout.
    a = release['archive']
    with tempfile.TemporaryFile() as output:
        length = 0
        digest = hashlib.sha256()
        deadline = time.monotonic() + 180
        with _open(a['url']) as response:
            while True:
                if time.monotonic() >= deadline:
                    raise ReleaseError('Official archive download deadline exceeded')
                block = response.read1(1024**2)
                if not block:
                    break
                length += len(block)
                if length > a['size']:
                    raise ReleaseError('Official archive size mismatch')
                digest.update(block)
                output.write(block)
        if length != a['size'] or digest.hexdigest() != a['sha256']:
            raise ReleaseError('Official archive integrity failed')
        output.seek(0)
        with ZipFile(output) as archive:
            if archive.comment != release['commit'].encode('ascii'):
                raise ReleaseError('Official archive source commit mismatch')
            entry = archive.getinfo(f"D-Bot-{release['tag']}/update.json")
            if entry.file_size > 65536:
                raise ReleaseError('Invalid packaged manifest size')
            manifest = release_manifest(json.loads(archive.read(entry)), release['tag'])
            if manifest != release['manifest']:
                raise ReleaseError('Official packaged manifest mismatch')


def main():
    try:
        release = load_update()
        if release.get('kind') == 'build':
            print('build', release['commit'])
        else:
            verify_archive(release)
            print(release['tag'], release['commit'])
    except Exception:
        print('Validated update verification failed; update stopped.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
