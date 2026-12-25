import string
from unittest.mock import patch

from app.services.mikrotik_service import MikroTikService


def test_password_uses_secure_choice_and_keeps_format():
    alphabet = string.ascii_letters + string.digits
    with patch('app.services.mikrotik_service.secrets.choice', return_value='Z') as choose:
        assert MikroTikService().generate_password() == 'Z' * 12
        assert choose.call_count == 12
        choose.assert_called_with(alphabet)
    password = MikroTikService().generate_password(21)
    assert len(password) == 21 and set(password) <= set(alphabet)
