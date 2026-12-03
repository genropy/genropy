"""Serve a GenroPy development server through hostdev.

``gnr web serve <instance> --hostdev`` calls this module. hostdev gives the server the
address ``https://<instance>.localhost``. With ``--lan``, the devices of the local
network get ``https://<instance>.local``. hostdev runs on macOS only.

Each instance has its own host. Thus the cookies of two instances stay separate.
"""
from hostdev.core import HostDev, host_name


def url(instance_name, label=None):
    """The address that hostdev gives to an instance."""
    return f'https://{host_name(instance_name, label)}'


def register(instance_name, site_path, port, pid, label=None, lan=False):
    """Serve the server that the process ``pid`` started on ``port``."""
    return HostDev().register(port, pid, cwd=site_path, name=instance_name, instance=label,
                              lan=lan)


def unregister(instance_name, label=None):
    """Remove the host of an instance. The server continues to run."""
    return HostDev().unregister(host_name(instance_name, label))
