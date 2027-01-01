"""Optional TYTX transport for the Bags of an RPC call.

``experimental/bag_transport@format`` selects the format of the answer envelope and
of the Bag parameters: ``xml`` (default) or ``tytx``. The TYTX format needs the
genro-bag classes in the server process, the standalone library in the page, and the
``fetch`` HTTP transport.
"""
import secrets

from gnr._bag_mode import selected_bag_mode
from gnr.core.gnrbag import Bag
from gnr.web.gnrjsassets import bag_javascript_implementation

PARAMETER_SUFFIX = '::BAGTYTX'
CONTENT_TYPE = 'application/vnd.genro.bag+tytx'

# The server never sends a signed resolver. A key that nobody knows makes the
# library refuse every resolver that a client writes in a parameter.
_RESOLVER_GUARD_KEY = secrets.token_hex(32)


def transport_format(application, page=None):
    """Return the Bag transport of the instance, or of one page.

    :param application: the GnrApp that owns the configuration
    :param page: a page whose JavaScript classes can force the XML format
    :returns: ``xml`` or ``tytx``"""
    value = application.experimentalValue('bag_transport', 'format', default='xml')
    if value not in ('xml', 'tytx'):
        raise ValueError(f'Unsupported Bag transport: {value}')
    if value == 'xml':
        return value
    if page is not None and bag_javascript_implementation(page) != 'genro-bag-js-mixin':
        return 'xml'
    # The Bag classes are selected before the configuration overrides are known:
    # test the classes of the process, not the configured value.
    if selected_bag_mode() != 'genro-bag':
        raise ValueError('TYTX transport requires experimental/bag@implementation="genro-bag" '
                         'in the instance configuration')
    if application.experimentalValue('bag_js', 'implementation') != 'genro-bag-js-mixin':
        raise ValueError('TYTX transport requires '
                         'experimental/bag_js@implementation="genro-bag-js-mixin"')
    if application.experimentalValue('page', 'dojo_xhr_patch', default='fetch') != 'fetch':
        raise ValueError('TYTX transport requires the fetch HTTP transport')
    return value


def encode_envelope(envelope, localize):
    """Return the answer envelope as UTF-8 TYTX text."""
    # genro_tytx comes with the optional genro-bag dependency.
    from genro_tytx import to_tytx

    return to_tytx(envelope.to_genropy_js(translator=localize), transport=None).encode('utf-8')


def decode_parameter(value, application):
    """Return the Bag of a parameter that ends with ``::BAGTYTX``.

    A parameter that contains a resolver is refused: the client must not choose
    the class and the arguments of a server resolver."""
    if transport_format(application) != 'tytx':
        raise ValueError('TYTX Bag parameters are disabled')
    return Bag.from_tytx(value[:-len(PARAMETER_SUFFIX)], sign_key=_RESOLVER_GUARD_KEY)
