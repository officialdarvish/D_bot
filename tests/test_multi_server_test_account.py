from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def text(path: str) -> str:
    return (ROOT / path).read_text(encoding='utf-8')


def test_multi_server_setting_and_backward_compatibility_are_wired():
    defaults = text('app/database/defaults.py')
    api = text('app/api/admin_web.py')
    assert "'test_account_targets_json': '[]'" in defaults
    assert "targets_json: str = Form('')" in api
    assert "'test_account_targets_json': json.dumps(normalized_targets" in api
    assert "'test_account_server_id': str(first['server_id'])" in api
    assert "'targets': targets" in api


def test_all_multi_server_trial_services_keep_test_cleanup_policy():
    cleanup = text('app/jobs/service_cleanup.py')
    alerts = text('app/jobs/service_alerts.py')
    assert "ClientService.client_username.ilike('test_%')" in cleanup
    assert ".lower().startswith('test_')" in alerts


def test_telegram_quick_picker_writes_new_multi_server_setting():
    source = text('app/bot/handlers/admin/settings.py')
    assert "test_account_targets_json" in source
    assert "s.server_type in {'xui', 'pasarguard', 'nx', 'rebecca', 'mikrotik'}" in source
    assert 'Web Admin → Test Account' in source
