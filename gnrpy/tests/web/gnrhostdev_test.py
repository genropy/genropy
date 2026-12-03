import pytest

host_name = pytest.importorskip('hostdev.core').host_name

from gnr.web import gnrhostdev  # noqa: E402


def test_url_of_an_instance_with_underscores_is_a_valid_host():
    assert gnrhostdev.url('test_invoice_pg') == 'https://test-invoice-pg.localhost'
    assert gnrhostdev.url('test_invoice_pg', 'v1') == 'https://v1.test-invoice-pg.localhost'


def test_unregister_of_an_instance_that_is_not_registered_is_an_error():
    result = gnrhostdev.unregister('gnrhostdev_test_not_registered')
    assert result['error'] == f"No instance {host_name('gnrhostdev_test_not_registered')!r}."
