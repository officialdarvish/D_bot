"""Apply a high-severity threshold to pip-audit's otherwise ungraded JSON."""
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlencode


def advisory_levels(packages):
    query = urlencode({'ecosystem': 'pip', 'affects': ','.join(sorted(packages)), 'per_page': 100})
    output = subprocess.check_output(['gh', 'api', '--paginate', '--slurp', f'/advisories?{query}'])
    levels = {}
    for page in json.loads(output):
        for advisory in page:
            for identifier in advisory['identifiers']:
                levels.setdefault(identifier['value'], set()).add(advisory['severity'])
    return levels


def check(report, status):
    if not report['dependencies']:
        raise ValueError('Empty pip-audit report')
    findings = {}
    for dep in report['dependencies']:
        if dep.get('skip_reason'):
            raise ValueError(f"Skipped dependency: {dep['name']}")
        for vuln in dep['vulns']:
            ids = {vuln['id'], *vuln['aliases']}
            advisory = next((i for i in sorted(ids) if i.startswith('GHSA-')), vuln['id'])
            findings.setdefault((dep['name'], dep['version'], advisory), set()).update(ids)
    # Exit 1 can also mean that resolution or the audit itself failed.
    if status != int(bool(findings)):
        raise ValueError(f'Inconsistent pip-audit exit status: {status}')
    if not findings:
        return 0

    levels = advisory_levels({name for name, *_ in findings})
    failed = False
    for (name, version, advisory), ids in sorted(findings.items()):
        matches = set().union(*(levels.get(i, set()) for i in ids)) or {'unknown'}
        print(f"{name}=={version} {advisory} {', '.join(sorted(matches))}")
        if not matches <= {'low', 'medium', 'moderate'}:
            failed = True
    if failed:
        print('High, critical or unclassified vulnerabilities require review.', file=sys.stderr)
    return int(failed)


if __name__ == '__main__':
    sys.exit(check(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')), int(sys.argv[2])))
