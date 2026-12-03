import sys
import os
import atexit
import shutil
import subprocess
import webbrowser
import socket

from werkzeug.serving import make_server, is_running_from_reloader
from werkzeug._reloader import run_with_reloader
from werkzeug.debug.tbtools import render_console_html
try:
    from werkzeug.debug.tbtools import DebugTraceback
    def traceback_frames(e,show_hidden_frames):
        tb = DebugTraceback(e, skip=1, hide=not show_hidden_frames)
        return tb,tb.all_frames

    def render_tb(tb, *args, **kwargs):
        return tb.render_debugger_html(*args, **kwargs)

except ImportError:
    from werkzeug.debug.tbtools import get_current_traceback
    def traceback_frames(e,show_hidden_frames):
        tb = get_current_traceback(skip=1,
                show_hidden_frames=show_hidden_frames,
                ignore_system_exceptions=True)
        return tb, tb.frames

    def render_tb(tb, *args, **kwargs):
        return tb.render_full(*args, **kwargs)

from werkzeug.debug import DebuggedApplication,_ConsoleFrame
from werkzeug.wrappers import Response, Request

from gnr.core.cli import GnrCliArgParse
from gnr.core.gnrconfig import getGnrConfig, gnrConfigPath
from gnr.core.gnrdict import dictExtract
from gnr.core.gnrbag import Bag
from gnr.core.gnrstring import boolean, splitAndStrip
from gnr.app.pathresolver import PathResolver
from gnr.web.gnrwsgisite import GnrWsgiSite
from gnr.web import logger
HOSTDEV_PLATFORM = sys.platform == 'darwin' # hostdev runs on macOS only
gnrhostdev = None
if HOSTDEV_PLATFORM:
    try:
        from gnr.web import gnrhostdev
    except ImportError:
        pass

HOSTDEV_PORTS = (8200, 8300) # the range of the server port with --hostdev and no --port

wsgi_options = dict(
        port=8080,
        host='0.0.0.0',
        reload=False,
        debug=True,
        restore=False,
        source_instance=None,
        remote_edit=None,
        async_port=None
        )


class GnrDebuggedApplication(DebuggedApplication):

    def debug_application(self, environ, start_response):
        """Run the application and conserve the traceback frames."""
        app_iter = None
        if not hasattr(self,'tracebacks'):
            self.tracebacks = {}
        try:
            app_iter = self.app(environ, start_response)
            for item in app_iter:
                yield item
            if hasattr(app_iter, 'close'):
                app_iter.close()
        except Exception as e:
            if hasattr(app_iter, 'close'):
                app_iter.close()


            traceback, tb_frames = traceback_frames(e,self.show_hidden_frames)
            traceback_id = id(traceback)
            for frame in tb_frames:
                self.frames[id(frame)] = frame
            self.tracebacks[traceback_id] = traceback
            request = Request(environ)
            debug_url = '%sconsole?error=%i'%(request.host_url, traceback_id)

            logger.error(f"Error occurred, debug on {debug_url}")

            try:
                start_response('500 INTERNAL SERVER ERROR', [
                    ('Content-Type', 'text/html; charset=utf-8'),
                    # Disable Chrome's XSS protection, the debug
                    # output can cause false-positives.
                    ('X-XSS-Protection', '0'),
                    ('X-Debug-Url', debug_url)
                ])
            except Exception:
                # if we end up here there has been output but an error
                # occurred.  in that situation we can do nothing fancy any
                # more, better log something into the error log and fall
                # back gracefully.
                environ['wsgi.errors'].write(
                    'Debugging middleware caught exception in streamed '
                    'response at a point where response headers were already '
                    'sent.\n')
            else:
                is_trusted = bool(self.check_pin_trust(environ))
                yield render_tb(traceback,evalex=self.evalex,
                                            evalex_trusted=is_trusted,
                                            secret=self.secret) \
                    .encode('utf-8', 'replace')


    def display_console(self, request):
        """Display a standalone shell."""
        error = request.args.get('error', type=int)
        traceback = self.tracebacks.get(error)
        is_trusted = bool(self.check_pin_trust(request.environ))
        if traceback:
            return Response(render_tb(traceback,evalex=self.evalex,
                                            evalex_trusted=is_trusted,
                                            secret=self.secret) \
                    .encode('utf-8', 'replace'),
                        mimetype='text/html')
        if 0 not in self.frames:
            if self.console_init_func is None:
                ns = {}
            else:
                ns = dict(self.console_init_func())
            ns.setdefault('app', self.app)
            self.frames[0] = _ConsoleFrame(ns)
        return Response(render_console_html(secret=self.secret,
                                            evalex_trusted=is_trusted),
                        mimetype='text/html')


class ServerException(Exception):
    pass

def experimentalConfig(xpr):
    """The ``<experimental>`` configuration described by a command-line string.

    ``xpr`` is a comma-separated list of ``group.name`` or ``group.name=value``
    items, optionally wrapped in square brackets: ``page.no_mako,db.x=next``
    gives ``<experimental><page no_mako="True"/><db x="next"/></experimental>``.
    An item with no value is a switch turned on. An item with no group raises
    ``ValueError``.
    """
    result = Bag()
    xpr = xpr.strip()
    if xpr.startswith('[') and xpr.endswith(']'):
        xpr = xpr[1:-1]
    for item in splitAndStrip(xpr, ','):
        key, _, value = item.partition('=')
        group, dot, name = key.strip().partition('.')
        if not dot or not group or not name:
            raise ValueError("experimental feature '%s' is not in the form group.name[=value]" % item)
        path = 'experimental.%s' % group
        if path not in result:
            result.setItem(path, None)
        result.setAttr(path, **{name: value.strip() if value else 'True'})
    return result


def host_binding_address(host):
    """
    Type validator for command line
    """
    try:
        socket.getaddrinfo(host, 1)
        return host
    except:
        raise ValueError(f"Invalid address: {host}")
    
def hostdev_options_error(options):
    """The error text for a wrong use of the hostdev options, or None."""
    if not options.hostdev:
        if options.lan or options.hostdev_label:
            return '--lan and --as have an effect only with --hostdev'
        return None
    if gnrhostdev is None:
        return '--hostdev requires hostdev: pip install hostdev'
    if options.ssl or options.ssl_cert or options.ssl_key:
        return ('--hostdev does not work with --ssl, --ssl_cert and --ssl_key: '
                'hostdev gives the HTTPS address')
    return None


class Server(object):
    description = "This command serves a genropy web application."


    def __init__(self, site_script=None):
        parser = GnrCliArgParse(description=self.description)
        parser.add_argument('--reload',
                            dest='reload',
                            action='store_true',
                            help="Use auto-restart file monitor")
        parser.add_argument('--noreload',
                            dest='reload',
                            action='store_false',
                            help="Do not use auto-restart file monitor")
        parser.add_argument('--nodebug',
                            dest='nodebug',
                            action='store_true',
                            help="Don't use werkzeug debugger")
        parser.add_argument('--collect',
                            dest='collect',
                            action='store_true',
                            help="Record every request and every site register "
                                 "call into a run archive (requires gnrprobe)")
        parser.add_argument('-a', '--async-port',
                            dest='async_port',
                            type=int,
                            default=None,
                            help="Force the gnrasync subprocess to listen on this TCP port. "
                                 "When omitted, if siteconfig declares websockets=true the "
                                 "subprocess is auto-spawned on a free port.")
        
        parser.add_argument('-o','--open',
                            dest='open_browser',
                            action='store_true',
                            help="Automatically open the browser to this application")
        parser.set_defaults(hostdev=False, lan=False, hostdev_label=None)
        if HOSTDEV_PLATFORM:
            parser.add_argument('--hostdev',
                                dest='hostdev',
                                action='store_true',
                                help="Serve at https://<site>.localhost through hostdev "
                                     "(macOS, requires hostdev). Without --port, use a free port")
            parser.add_argument('--lan',
                                dest='lan',
                                action='store_true',
                                help="With --hostdev: serve also at https://<site>.local "
                                     "for the devices of the local network")
            parser.add_argument('--as',
                                dest='hostdev_label',
                                help="With --hostdev: serve at https://<label>.<site>.localhost, "
                                     "for a second copy of the same site")
        parser.add_argument('-c', '--config',
                            dest='config_path',
                            help="gnrserve directory path")
        parser.add_argument('-p', '--port',
                            dest='port',
                            help="Sets server listening port (Default: 8080)")
        parser.add_argument('-H', '--host',
                            dest='host',
                            type=host_binding_address,
                            help="Sets server listening address (Default: 0.0.0.0)")
        parser.add_argument('--restore',
                            dest='restore',
                            help="Restore from path")
        parser.add_argument('--source_instance',
                            dest='source_instance',
                            help="Import from instance")

        parser.add_argument('--remote_edit',
                            dest='remote_edit',
                            action='store_true',
                            help="Enable remote edit")
        parser.add_argument('--remotedb',
                            nargs="?",
                            const=True,
                            default=None,
                            dest='remotedb',
                            help="Use a remote db")
        parser.add_argument('site_name', nargs='?')
        parser.add_argument('-s', '--site',
                            dest='site_name_opt',
                            help="Use command on site identified by supplied name")

        parser.add_argument('--ssl_cert',
                            dest='ssl_cert',
                            help="SSL cert")

        parser.add_argument('--ssl_key',
                            dest='ssl_key',
                            help="SSL key")

        parser.add_argument('--ssl',
                            dest='ssl',
                            action='store_true',
                            help="SSL")
        
        parser.add_argument('--debugpy',
                    dest='debugpy',
                    action='store_true',
                    help="Enable Debugpy for remote debugging on port 5678, change port with --debugpy-port")
        
        parser.add_argument('--debugpy-port',
                dest='debugpy_port',
                type=int,
                help="Debugpy port (defaults to 5678)")

        parser.add_argument('--xpr',
                            dest='xpr',
                            help="Experimental features to switch on for this run, "
                                 "on top of the <experimental> tag of instanceconfig.xml: "
                                 "a comma-separated list of group.name or group.name=value, "
                                 "e.g. --xpr page.no_mako,db.next_sql_compiler")

        self.site_script = site_script
        self.app_scheme = 'http'
        self.app_host = '127.0.0.1'
        self.app_port = '8080'
        
        parser.set_defaults(loglevel="info")
        self.options = parser.parse_args()
        # parsed here, beside the argument that carries it: the site only receives the Bag
        self.options.experimental_config = experimentalConfig(self.options.xpr) if self.options.xpr else None
        self.hostdev = self.options.hostdev
        hostdev_error = hostdev_options_error(self.options)
        if hostdev_error:
            logger.error(hostdev_error)
            sys.exit(1)
        if self.hostdev:
            # init_options reads these defaults. The reloader child inherits the
            # environment, thus it gets the same port.
            # The port is free now, and serve() binds it later. Two servers that
            # start at the same moment can get the same port: the second one
            # stops with 'Address already in use'.
            os.environ.setdefault('GNR_WSGI_OPT_port', str(self._pick_free_port(*HOSTDEV_PORTS)))
            os.environ.setdefault('GNR_WSGI_OPT_host', '127.0.0.1')
        if hasattr(self.options, 'config_path') and self.options.config_path:
            self.config_path = self.options.config_path
        else:
            self.config_path = gnrConfigPath()
        self.gnr_config = getGnrConfig(config_path=self.config_path, set_environment=True)

        self.site_name = self.options.site_name_opt or self.options.site_name or os.getenv('GNR_CURRENT_SITE')
        if not self.site_name and not self.site_script:
            logger.error("site name is required")
            sys.exit(1)

        if not self.site_name:
            self.site_name = os.path.basename(os.path.dirname(site_script))
            
        # the use --remotedb options is defined, use the instance name
        # as a default remotedb name, if a value is provided, use it

        if self.options.remotedb:
            if self.options.remotedb is True:
                self.site_name = f"{self.site_name}:{self.site_name}"
            else:
                self.site_name = f"{self.site_name}:{self.options.remotedb}"
            
        self.remote_db = ''
        if self.site_name:
            if ':' in self.site_name:
                self.site_name,self.remote_db  = self.site_name.split(':',1)


            if not self.gnr_config:
                raise ServerException(
                        'Error: no ~/.gnr/ or /etc/gnr/ found')
            self.site_path = self.site_name_to_path(self.site_name)
            self.site_script = os.path.join(self.site_path, 'root.py')
            if not os.path.isfile(self.site_script):
                self.site_script = os.path.join(self.site_path, '..','root.py')
                if not os.path.exists(self.site_script):
                    raise ServerException(
                        'Error: no root.py in the site provided (%s)' % self.site_name)
        else:
            self.site_path = os.path.dirname(os.path.realpath(site_script))
        self.init_options()

    def start_probe(self):
        """Turn request collection on when --collect asked for it.

        Called before GnrWsgiSite is built, and that is a requirement rather
        than a preference: the site's __init__ forces its register into
        existence, so a recorder assigned afterwards would patch a name the
        site has already read.

        The import lives here, inside the branch the flag opens, so a server
        started without --collect imports nothing and genropy takes no
        dependency on gnrprobe.

        Under --reload the parent process never serves - it builds 'FakeApp' -
        so only the reloader child collects, and each restart is a new process
        attaching to the same archive.
        """
        if not getattr(self.options, 'collect', False):
            return None
        if self.reloader and not is_running_from_reloader():
            return None
        try:
            from gnrprobe.collector import Probe
        except ImportError:
            logger.error('--collect requires gnrprobe: pip install gnrprobe')
            return None
        return Probe.start(label='dev', sitename=self.site_name,
                           server='development', host=self.options.host,
                           port=self.options.port, debug=self.debug,
                           reload=bool(self.reloader))

    def site_name_to_path(self, site_name):
        return PathResolver().site_name_to_path(site_name)


    def init_options(self):
        self.siteconfig = self.get_config()
        options = self.options.__dict__
        envopt = dictExtract(os.environ,'GNR_WSGI_OPT_')
        for option in list(options.keys()):

            if not options.get(option, None): # not specified on the command-line
                option_value = wsgi_options.get(option)

                site_option_value = self.siteconfig['wsgi?%s' % option]
                if site_option_value is not None:
                    option_value = site_option_value
                if option in envopt:
                    option_value = envopt.get(option)

                self.options.__dict__[option] = option_value

    def get_config(self):
        return PathResolver().get_siteconfig(self.site_name)

    def run(self):
        try:
            import debugpy
            self.debugpy = self.options.debugpy or self.options.debugpy_port is not None
            self.debugpy_port = self.options.debugpy_port or 5678
        except ImportError:
            logger.error(f"Failed to import debugpy: {sys.exc_info()[1]}. Install debugpy or genropy's developer profile.")
            self.debugpy = False
            self.debugpy_port = None
            
        self.reloader = not self.debugpy and not (self.options.reload == 'false' or self.options.reload == 'False' or self.options.reload == False or self.options.reload == None)
        self.debug = not (self.options.debug == 'false' or self.options.debug == 'False' or self.options.debug == False or self.options.debug == None or self.options.nodebug)
        if self.debugpy:
            logger.debug("Starting debugpy service on port localhost:%s", self.debugpy_port)
            debugpy.listen(("localhost", self.debugpy_port))
        self.serve()

    @property
    def app_url(self):
        if self.hostdev:
            return gnrhostdev.url(self.site_name, self.options.hostdev_label)
        connect_host = '127.0.0.1' if self.app_host == '0.0.0.0' else self.app_host
        return f'{self.app_scheme}://{connect_host}:{self.app_port}'
        
    def serve(self):
        self.app_port = int(self.options.port)
        self.app_host = self.options.host
        site_name= f'{self.site_name}:{self.remote_db}' if self.remote_db else self.site_name

        if not is_running_from_reloader():
            async_port = self.options.async_port
            websockets_enabled = boolean(self.siteconfig['wsgi?websockets'])
            if async_port:
                # explicit CLI request: spawn on the user-chosen port
                if not self._async_server_already_running():
                    self._spawn_async_server(site_name, async_port)
            elif websockets_enabled:
                # siteconfig declares websockets=true: auto-spawn on a free port
                if not self._async_server_already_running():
                    async_port = self._pick_free_port()
                    self._spawn_async_server(
                        site_name, async_port,
                        reason='auto-spawned because siteconfig declares websockets=true')

        ssl_context = None
        probe = self.start_probe()
        if not self.debugpy and self.reloader and not is_running_from_reloader():
            gnrServer = 'FakeApp'
        else:
            gnrServer = GnrWsgiSite(self.site_script,
                                    site_name=site_name,
                                    _config=self.siteconfig,
                                    _gnrconfig=self.gnr_config,
                                    options=self.options,
                                    debugpy=self.debugpy)
            gnrServer._local_mode = True
            atexit.register(gnrServer.on_site_stop)
            extra_info = []
            if self.debugpy:
                extra_info.append(f'Debugpy on port {self.debugpy_port} on loopback interface')
            elif self.debug:
                gnrServer = GnrDebuggedApplication(gnrServer, evalex=True, pin_security=False)
                extra_info.append('Debug mode: On')
            else:
                extra_info.append('Debug mode: Off')
            if probe:
                gnrServer = probe.wrap(gnrServer)
                extra_info.append(f'Collecting into {probe.path}')

            if self.options.ssl:
                cert_path = os.path.join(self.config_path, 'localhost.pem')
                key_path = os.path.join(self.config_path, 'localhost-key.pem')
                if os.path.exists(cert_path) and os.path.exists(key_path):
                    ssl_context = (cert_path, key_path)
                extra_info.append('SSL mode: On')
                self.app_scheme = 'https'
                
            if self.options.ssl_cert and self.options.ssl_key:
                ssl_context = (self.options.ssl_cert, self.options.ssl_key)
                extra_info.append(f'SSL mode: On (Cert: {ssl_context[0]}, Key {ssl_context[1]}')
                self.app_scheme = 'https'

            logger.info(f"Started server on {self.app_host}:{self.app_port}\t%s", ",".join(extra_info))
            logger.info(f"Connect at {self.app_url}")

        if not is_running_from_reloader():
            fd = None
        else:
            fd = int(os.environ["WERKZEUG_SERVER_FD"])

        srv = make_server(
            self.app_host,
            self.app_port,
            gnrServer,
            threaded=True,
            processes=1,
            ssl_context=ssl_context,
            fd=fd)
        srv.socket.set_inheritable(True)
        os.environ["WERKZEUG_SERVER_FD"] = str(srv.fileno())

        if self.hostdev and not is_running_from_reloader():
            self.publish_hostdev()

        if self.options.open_browser and not os.environ.get("WERKZEUG_RUN_MAIN", None):
            logger.info(f'Opening browser to application on {self.app_url}')
            webbrowser.open(self.app_url)

        if self.reloader:
            # werkzeug reloader expects sys.argv without
            # spaces for the reloader on python3.8
            if " " in sys.argv[0]:
                cmd_name = sys.argv.pop(0).split()
                sys.argv = cmd_name + sys.argv

            run_with_reloader(
                srv.serve_forever,
                interval=1,
                reloader_type="auto",
            )
        else:
            try:
                srv.serve_forever()
            finally:
                srv.server_close()
        if not is_running_from_reloader():
            logger.info("Shutting down")

    def publish_hostdev(self):
        """Register this server in hostdev, and unregister it at exit.

        Called when the socket of the server listens: hostdev refuses a port
        with no listener. Under --reload only the parent process calls it. The
        parent holds the socket for the whole run, and each restart of the
        child serves on that same socket.
        """
        label = self.options.hostdev_label
        result = gnrhostdev.register(self.site_name, self.site_path, self.app_port,
                                     os.getpid(), label=label, lan=bool(self.options.lan))
        if 'error' in result:
            logger.error('hostdev: %s', result['error'])
            sys.exit(1)
        atexit.register(gnrhostdev.unregister, self.site_name, label)
        logger.info('hostdev: connect at %s', result['url'])
        if result['lan_url']:
            logger.info('hostdev: on the local network at %s', result['lan_url'])
        if result['caddy_error']:
            logger.error('hostdev: Caddy did not reload: %s', result['caddy_error'])

    def _spawn_async_server(self, site_name, async_port, reason=None):
        """Spawn the gnrasync server as a child process.

        Registers an atexit cleanup so SIGTERM is sent on parent exit.
        Skipped when running from the werkzeug reloader child to avoid
        spawning two gnrasync processes.
        """
        gnr_bin = shutil.which('gnr')
        if not gnr_bin:
            logger.error("'gnr' entrypoint not found on PATH; async subprocess disabled")
            return
        try:
            async_server_cmd = [gnr_bin, 'web', 'async', site_name, '-p', str(async_port)]
            if self.options.ssl_cert and self.options.ssl_key:
                async_server_cmd.extend(['-c', self.options.ssl_cert,
                                         '-k', self.options.ssl_key])
            child = subprocess.Popen(async_server_cmd)
        except Exception:
            logger.exception('failed to spawn gnr web async subprocess')
            return
        if reason:
            logger.info('gnr web async subprocess started on port %s (%s) - pid=%s, instance=%s',
                        async_port, reason, child.pid, site_name)
        else:
            logger.info('gnr web async subprocess started (pid=%s) for instance %s on port %s',
                        child.pid, site_name, async_port)

        def _cleanup():
            if child.poll() is None:
                try:
                    child.terminate()
                    child.wait(timeout=3)
                except Exception:
                    try:
                        child.kill()
                    except Exception:
                        pass
        atexit.register(_cleanup)

    def _async_server_already_running(self):
        """Return True if a gnrasync server is already listening on the
        site's unix socket. A lingering stale socket file (no listener) is
        treated as not-running: gnr web async itself replaces stale files
        on startup.
        """
        socket_path = os.path.join(self.site_path, 'sockets', 'async.sock')
        if not os.path.exists(socket_path):
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(0.2)
                s.connect(socket_path)
            return True
        except (OSError, socket.error):
            return False

    def _pick_free_port(self, start=8086, end=8200):
        """Pick a free TCP port for the auto-spawned gnrasync subprocess.

        Tries the [start, end) range in order, falls back to kernel
        ephemeral allocation (bind to 0) if nothing in the range is free.
        """
        for port in range(start, end):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(('127.0.0.1', port))
                except OSError:
                    continue
                return port
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]

