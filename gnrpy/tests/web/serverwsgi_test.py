import argparse
import socket

import pytest

from gnr.web import serverwsgi


def server(port):
    """A Server with the attributes that resolve_port reads, and no site."""
    result = serverwsgi.Server.__new__(serverwsgi.Server)
    result.options = argparse.Namespace(port=port)
    return result


@pytest.fixture
def parent_process(monkeypatch):
    monkeypatch.delenv('WERKZEUG_RUN_MAIN', raising=False)
    monkeypatch.delenv(serverwsgi.AUTO_PORT_ENV, raising=False)


def test_resolve_port_gives_the_port_of_the_command_line(parent_process):
    assert server('8123').resolve_port() == 8123
    assert server(8080).resolve_port() == 8080


def test_resolve_port_auto_gives_a_free_port(parent_process):
    port = server('auto').resolve_port()
    assert port >= serverwsgi.wsgi_options['port']
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(('127.0.0.1', port))


def test_resolve_port_auto_skips_a_port_in_use(parent_process):
    first = server('auto').resolve_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(('127.0.0.1', first))
        busy.listen()
        assert server('auto').resolve_port() > first


def test_resolve_port_auto_in_the_reloader_child_takes_the_port_of_the_parent(monkeypatch):
    monkeypatch.setenv('WERKZEUG_RUN_MAIN', 'true')
    monkeypatch.setenv(serverwsgi.AUTO_PORT_ENV, '8155')
    assert server('auto').resolve_port() == 8155


def test_pick_free_port_does_not_give_an_excluded_port(parent_process):
    first = server('auto')._pick_free_port()
    assert server('auto')._pick_free_port(exclude=(first,)) != first
