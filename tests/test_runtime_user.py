from pathlib import Path
import yaml


def test_nonroot_runtime_and_read_only_license():
    runtime = Path('Dockerfile').read_text().split('FROM runtime-base AS runtime\n')[1]
    assert '--uid 10001' in runtime and '--gid 10001' in runtime
    assert runtime.rsplit('USER ', 1)[1].startswith('appuser\n')
    assert runtime.index('USER appuser') < runtime.index('CMD [')
    services = yaml.safe_load(Path('docker-compose.yml').read_text())['services']
    assert 'receipt_license:/var/lib/dbot/receipt-license:ro' in services['bot']['volumes']
    for name in ('api', 'bot'):
        assert 'user' not in services[name]
        for volume in services[name]['volumes']:
            if not volume.endswith(':ro'):
                assert volume.split(':')[1] in runtime
