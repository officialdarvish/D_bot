import json
from pathlib import Path

import pytest
import yaml

from scripts import check_pip_audit as audit


def test_audit_covers_both_manifests_and_runs_independently():
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / '.github/dependabot.yml').read_text())
    assert {(e['package-ecosystem'], e['directory'], e['schedule']['interval'],
             e['open-pull-requests-limit']) for e in config['updates']} == {
        ('pip', '/', 'weekly', 5), ('npm', '/frontend', 'weekly', 5),
        ('github-actions', '/', 'monthly', 5),
    }
    workflow = yaml.load((root / '.github/workflows/dependency-audit.yml').read_text(), Loader=yaml.BaseLoader)
    triggers = workflow['on']
    assert triggers['push'] == {'branches': ['main']}
    assert 'pull_request' in triggers and triggers['schedule'][0]['cron']
    jobs = workflow['jobs']
    assert all('needs' not in job for job in jobs.values())
    assert '-r requirements.txt -r requirements-test.txt' in str(jobs['python'])
    assert jobs['frontend']['defaults']['run']['working-directory'] == 'frontend'
    assert 'npm audit --audit-level=high' in str(jobs['frontend'])


@pytest.mark.parametrize('severity, status', [('low', 0), ('medium', 0), ('high', 1),
                                             ('critical', 1), ('unknown', 1), (None, 1)])
def test_python_threshold_and_aliases(monkeypatch, severity, status, capsys):
    def advisories(args):
        assert '--paginate' in args and 'affects=example' in args[-1]
        entry = {'identifiers': [{'value': 'GHSA-test'}], 'severity': severity}
        return json.dumps([[], [entry] if severity else []])

    monkeypatch.setattr(audit.subprocess, 'check_output', advisories)
    findings = [{'id': 'PYSEC-test', 'aliases': ['GHSA-test']}, {'id': 'GHSA-test', 'aliases': []}]
    dep = {'name': 'example', 'version': '1', 'vulns': findings}
    assert audit.check({'dependencies': [dep]}, 1) == status
    assert capsys.readouterr().out.count('GHSA-test') == 1


def test_scanner_errors_are_not_a_clean_report():
    clean = {'dependencies': [{'name': 'example', 'version': '1', 'vulns': []}]}
    assert audit.check(clean, 0) == 0
    for report, status in [(clean, 1), (clean, 2), ({'dependencies': []}, 0),
                           ({'dependencies': [{'name': 'example', 'skip_reason': 'error'}]}, 0)]:
        with pytest.raises(ValueError):
            audit.check(report, status)
