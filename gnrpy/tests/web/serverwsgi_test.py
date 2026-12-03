import argparse
import atexit

import pytest

from gnr.web import serverwsgi


class FakeHostdev:
    """Stands for the module gnr.web.gnrhostdev: hostdev needs Caddy on macOS."""

    def __init__(self, result):
        self.result = result
        self.registered = None

    def url(self, instance_name, label=None):
        return f'https://{label}.{instance_name}.localhost' if label \
            else f'https://{instance_name}.localhost'

    def register(self, instance_name, site_path, port, pid, label=None, lan=False):
        self.registered = dict(instance_name=instance_name, site_path=site_path, port=port,
                               label=label, lan=lan)
        return self.result

    def unregister(self, instance_name, label=None):
        return {'unregistered': instance_name}


def options(**kwargs):
    values = dict(hostdev=False, lan=False, hostdev_label=None, ssl=False, ssl_cert=None,
                  ssl_key=None)
    values.update(kwargs)
    return argparse.Namespace(**values)


def server(hostdev=True, **kwargs):
    """A Server with the attributes that the hostdev code reads, and no site."""
    result = serverwsgi.Server.__new__(serverwsgi.Server)
    result.options = options(hostdev=hostdev, **kwargs)
    result.hostdev = hostdev
    result.site_name = 'mysite'
    result.site_path = '/tmp/mysite'
    result.app_scheme = 'http'
    result.app_host = '127.0.0.1'
    result.app_port = 8200
    return result


@pytest.fixture
def at_exit(monkeypatch):
    calls = []
    monkeypatch.setattr(atexit, 'register', lambda *args: calls.append(args))
    return calls


def test_hostdev_options_are_right_with_no_hostdev_option():
    assert serverwsgi.hostdev_options_error(options()) is None
    assert serverwsgi.hostdev_options_error(options(ssl=True)) is None


def test_lan_and_as_need_hostdev():
    expected = '--lan and --as have an effect only with --hostdev'
    assert serverwsgi.hostdev_options_error(options(lan=True)) == expected
    assert serverwsgi.hostdev_options_error(options(hostdev_label='v1')) == expected


def test_hostdev_needs_the_hostdev_package(monkeypatch):
    monkeypatch.setattr(serverwsgi, 'gnrhostdev', None)
    assert serverwsgi.hostdev_options_error(options(hostdev=True)) == \
        '--hostdev requires hostdev: pip install hostdev'


def test_hostdev_refuses_the_ssl_options(monkeypatch):
    monkeypatch.setattr(serverwsgi, 'gnrhostdev', FakeHostdev({}))
    assert serverwsgi.hostdev_options_error(options(hostdev=True, lan=True)) is None
    for ssl_option in (dict(ssl=True), dict(ssl_cert='c.pem'), dict(ssl_key='k.pem')):
        error = serverwsgi.hostdev_options_error(options(hostdev=True, **ssl_option))
        assert error.startswith('--hostdev does not work with --ssl')


def test_app_url_is_the_hostdev_address_with_hostdev(monkeypatch):
    monkeypatch.setattr(serverwsgi, 'gnrhostdev', FakeHostdev({}))
    assert server().app_url == 'https://mysite.localhost'
    assert server(hostdev_label='v1').app_url == 'https://v1.mysite.localhost'
    assert server(hostdev=False).app_url == 'http://127.0.0.1:8200'


def test_publish_hostdev_registers_the_server_and_unregisters_it_at_exit(monkeypatch, at_exit):
    fake = FakeHostdev({'url': 'https://v1.mysite.localhost/', 'lan_url': None,
                        'caddy_error': None})
    monkeypatch.setattr(serverwsgi, 'gnrhostdev', fake)
    server(hostdev_label='v1', lan=True).publish_hostdev()
    assert fake.registered == dict(instance_name='mysite', site_path='/tmp/mysite', port=8200,
                                   label='v1', lan=True)
    assert at_exit == [(fake.unregister, 'mysite', 'v1')]


def test_publish_hostdev_stops_the_server_when_hostdev_gives_an_error(monkeypatch, at_exit):
    monkeypatch.setattr(serverwsgi, 'gnrhostdev',
                        FakeHostdev({'error': "'mysite.localhost' is in use."}))
    with pytest.raises(SystemExit) as stop:
        server().publish_hostdev()
    assert stop.value.code == 1
    assert at_exit == []
