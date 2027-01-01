"""Published-tag gate; no external traffic or actual installation in these tests."""
import hashlib
import io
import json
from zipfile import ZipFile
from unittest.mock import AsyncMock

import pytest

from scripts import dbot_release_gate as gate
from app.services import web_update

SHA='a'*40
TAG='v1.5.0-build.50'
NAME=f'D-Bot-{TAG}.zip'
MANIFEST={'distribution':'release','schema':1,'channel':'main','version':'1.5.0','build':50}


@pytest.fixture
def release_fixture(monkeypatch):
    archive=io.BytesIO()
    with ZipFile(archive,'w') as z:
        z.comment=SHA.encode()
        z.writestr(f'D-Bot-{TAG}/update.json',json.dumps(MANIFEST))
    zipdata=archive.getvalue()
    digest=hashlib.sha256(zipdata).hexdigest()
    sums=f'{digest}  {NAME}\n'.encode()
    assets={}
    blobs={}
    for name,payload in [(NAME,zipdata),('SHA256SUMS.txt',sums)]:
        url=f'https://github.com/{gate.REPO}/releases/download/{TAG}/{name}'
        blobs[url]=payload
        assets[name]={'name':name,'browser_download_url':url,'state':'uploaded','size':len(payload),'digest':'sha256:'+hashlib.sha256(payload).hexdigest()}
    release={'tag_name':TAG,'published_at':'2026-12-30T00:00:00Z','draft':False,'prerelease':False,'target_commitish':'main','assets':list(assets.values())}
    seen=[]
    def get_json(url):
        seen.append(url)
        if url == gate.BUILD_RUNS:
            return {'workflow_runs':[dict(head_sha=SHA,head_branch='main',event='push',status='completed',
                conclusion='success',path='.github/workflows/release.yml',head_repository={'full_name':gate.REPO})]}
        return {gate.API+'/releases/latest':release,gate.API+'/commits/'+TAG:{'sha':SHA},
                gate.API+'/actions/workflows/release.yml/runs?head_sha='+SHA+'&status=success&per_page=20':{'workflow_runs':[{'head_sha':SHA,'head_branch':'main','status':'completed','conclusion':'success','event':'push'}]},
                f'https://raw.githubusercontent.com/{gate.REPO}/{SHA}/update.json':MANIFEST}[url]
    monkeypatch.setattr(gate,'_json',get_json)
    monkeypatch.setattr(gate,'_open',lambda url:io.BytesIO(blobs[url]))
    return release,assets,blobs,seen


def test_release_is_bound_to_tag_and_actual_archive(release_fixture):
    release,assets,blobs,seen=release_fixture
    found=gate.load_release()
    assert found['commit']==SHA and found['tag']==TAG
    gate.verify_archive(found)
    assert all('/heads/main' not in url and '/commits/main' not in url for url in seen)


@pytest.mark.parametrize('bad',['draft','prerelease','missing_zip','no_digest','wrong_url','checksum_mismatch'])
def test_unvalidated_release_cannot_be_offered(release_fixture,bad):
    release,assets,blobs,_=release_fixture
    if bad in ('draft','prerelease'): release[bad]=True
    elif bad=='missing_zip': release['assets'].pop(0)
    elif bad=='no_digest': assets[NAME]['digest']=None
    elif bad=='wrong_url': assets[NAME]['browser_download_url']='https://example.com/archive'
    elif bad=='checksum_mismatch': assets[NAME]['digest']='sha256:'+'0'*64
    with pytest.raises(gate.ReleaseError):
        gate.load_release()


def test_asset_bytes_and_commit_must_match(release_fixture):
    release,assets,blobs,_=release_fixture
    found=gate.load_release()
    url=assets[NAME]['browser_download_url']
    blobs[url]=b'x'*len(blobs[url])
    with pytest.raises(gate.ReleaseError,match='integrity'):
        gate.verify_archive(found)


@pytest.mark.asyncio
async def test_web_checker_only_offers_verified_published_release(monkeypatch,release_fixture):
    monkeypatch.setattr(web_update,'_cache',None)
    monkeypatch.setattr(web_update,'local_manifest',lambda:{'version':'1.5.0','build':49})
    result=await web_update.check(force=True)
    assert result['available'] and result['commit']==SHA and result['latest']['build']==50
    release,*_=release_fixture
    release['prerelease']=True
    assert not (await web_update.check(force=True))['available']

def test_successful_ci_for_that_exact_commit_is_required(release_fixture,monkeypatch):
    original=gate._json
    monkeypatch.setattr(gate,'_json',lambda url: {'workflow_runs':[{'head_sha':'b'*40,'head_branch':'main','status':'completed','conclusion':'success','event':'push'}]} if '/actions/' in url else original(url))
    with pytest.raises(gate.ReleaseError,match='validation'):
        gate.load_release()


def test_valid_checksum_for_wrong_commit_is_not_enough(release_fixture):
    release,assets,blobs,_=release_fixture
    found=gate.load_release()
    found['commit']='b'*40
    with pytest.raises(gate.ReleaseError,match='source commit'):
        gate.verify_archive(found)


def test_archive_manifest_version_must_match_tag(release_fixture,monkeypatch):
    original=gate._json
    monkeypatch.setattr(gate,'_json',lambda url: {**MANIFEST,'build':49} if 'raw.githubusercontent.com' in url else original(url))
    with pytest.raises(gate.ReleaseError,match='manifest'):
        gate.load_release()
