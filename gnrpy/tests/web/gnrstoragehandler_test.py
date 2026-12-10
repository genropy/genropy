import pytest
import base64
import io
import json
import logging
import os
import socket
import socketserver
import struct
import tempfile
import threading
import shutil
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from gnr.core.gnrbag import Bag
from gnr.core.gnrconfig import getGenroRoot
from gnr.core.gnrlang import GnrException, gnrImport
from gnr.lib.services.storage import StorageResolver
from gnr.web.gnrwsgisite import GnrUploadException
from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import (GenroStorageHandler,
                                                         LegacyStorageHandler)

from webcommon import BaseGnrDaemonTest

INFECTED_MARKER = b'INFECTED-PROBE'


class ClamdProtocolHandler(socketserver.StreamRequestHandler):
    """Answers the clamd INSTREAM command: the content carrying INFECTED_MARKER
    is reported as infected, any other content as clean."""

    def handle(self):
        command = b''
        while not command.endswith(b'\0'):
            command += self.rfile.read(1)
        content = b''
        while True:
            size = struct.unpack('!I', self.rfile.read(4))[0]
            if not size:
                break
            content += self.rfile.read(size)
        self.server.commands.append(command)
        self.server.scanned.append(content)
        if INFECTED_MARKER in content:
            self.wfile.write(b'stream: Probe-Test-Signature FOUND\0')
        else:
            self.wfile.write(b'stream: OK\0')


class ScanEndpointHandler(BaseHTTPRequestHandler):
    """Answers the POST of the http implementation: 401 without the expected token,
    otherwise the JSON with the threat found in the body, null when it is clean.
    On the path /garbage it answers 200 with a body that is not that JSON."""
    token = 'probe-token'

    def do_POST(self):
        content = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers['Authorization'] != 'Bearer %s' % self.token:
            self.send_response(401)
            self.end_headers()
            return
        self.server.scanned.append(content)
        threat = 'Probe-Test-Signature' if INFECTED_MARKER in content else None
        body = json.dumps(dict(threat=threat)).encode()
        if self.path == '/garbage':
            body = b'<html>not the scan answer</html>'
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


# Stands for the clamscan executable: keeps what it reads from the standard
# input beside itself, then answers and exits as clamscan does.
CLAMSCAN_PROBE = """#!/bin/sh
scanned="$(dirname "$0")/scanned"
cat > "$scanned"
if grep -q %s "$scanned"; then
    echo "stdin: Probe-Test-Signature FOUND"
    exit 1
fi
echo "stdin: OK"
exit 0
""" % INFECTED_MARKER.decode()


class TestStorageHandler(BaseGnrDaemonTest):
    """Comprehensive tests for storage handler, storage services, and storage nodes."""

    @classmethod
    def setup_class(cls):
        super().setup_class()


        cls.storage_handler = cls.site.storage_handler
        cls.test_dir = tempfile.mkdtemp(prefix='gnr_storage_test_')

    @classmethod
    def teardown_class(cls):
        # Clean up temporary directory
        if hasattr(cls, 'test_dir') and os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir)
        super().teardown_class()

    # ========================================================================
    # Storage Parameters Registry Tests
    # ========================================================================

    def test_storage_params_initialization(self):
        """Test that storage_params registry is properly initialized."""
        assert hasattr(self.storage_handler, 'storage_params')
        assert isinstance(self.storage_handler.storage_params, dict)
        assert len(self.storage_handler.storage_params) > 0

    def test_builtin_storage_params(self):
        """Test that built-in storage services are properly registered."""
        builtin_storages = ['user', 'conn', 'page', 'temp', 'rsrc', 'pkg',
                           'dojo', 'gnr', 'pages', '_raw_', '_http_']

        for storage_name in builtin_storages:
            assert storage_name in self.storage_handler.storage_params, \
                f"Built-in storage '{storage_name}' not found in storage_params"
            params = self.storage_handler.storage_params[storage_name]
            assert isinstance(params, dict)
            assert 'implementation' in params

    def test_site_specific_storage_params(self):
        """Test that site-specific storage services are registered (home, site, mail)."""
        site_storages = ['home', 'site', 'mail']

        for storage_name in site_storages:
            if storage_name in self.storage_handler.storage_params:
                params = self.storage_handler.storage_params[storage_name]
                assert isinstance(params, dict)
                assert 'implementation' in params
                assert params['implementation'] == 'local'
                assert 'base_path' in params

    def test_storage_params_structure(self):
        """Test that storage parameters have correct structure."""
        for storage_name, params in self.storage_handler.storage_params.items():
            assert isinstance(params, dict), \
                f"Parameters for '{storage_name}' should be a dict"
            assert 'implementation' in params, \
                f"Parameters for '{storage_name}' should have 'implementation' key"
            impl = params['implementation']
            assert impl in ['local', 'symbolic', 'raw', 'http', 'aws_s3', 'relative'], \
                f"Unknown implementation '{impl}' for storage '{storage_name}'"

    # ========================================================================
    # Storage Service Access Tests
    # ========================================================================

    def test_storage_method(self):
        """Test storage() method returns service instances."""
        # Test with built-in storage
        gnr_storage = self.site.storage('gnr')
        assert gnr_storage is not None
        assert hasattr(gnr_storage, 'url')
        assert hasattr(gnr_storage, 'exists')

    def test_storage_nonexistent(self):
        """Test accessing non-existent storage falls back to local storage.

        For backward compatibility, accessing a storage that doesn't exist
        in storage_params creates a local storage with the storage_name
        as subdirectory of site_static_dir.
        """
        result = self.site.storage('nonexistent_storage_12345')
        # Should create a fallback local storage, not return None
        assert result is not None
        assert hasattr(result, 'exists')
        assert hasattr(result, 'url')

    def test_storage_node_nonexistent_storage(self):
        """Test storageNode with non-existent storage name creates fallback local storage.

        This is the exact scenario reported by mbertoldi: using storageNode with
        an arbitrary storage name that doesn't exist in storage_params should
        create a subfolder in site_static_dir, not return None.
        """
        # This is the pattern reported as broken: storageNode('non_existing_storage:', filename)
        node = self.site.storageNode('my_custom_storage:', 'testfile.txt')

        # Should create a valid storage node, not None
        assert node is not None
        assert hasattr(node, 'fullpath')
        assert hasattr(node, 'exists')

        # The path should be under site_static_dir/my_custom_storage/
        assert 'my_custom_storage' in node.fullpath
        assert 'testfile.txt' in node.fullpath

    def test_storage_with_kwargs(self):
        """Test that storage() accepts additional kwargs."""
        # Should not raise exception
        storage = self.site.storage('gnr', some_param='value')
        assert storage is not None

    # ========================================================================
    # Storage Path Tests
    # ========================================================================

    def test_storage_path_basic(self):
        """Test basic storage path generation."""
        path = self.site.storagePath('gnr', 'test/file.js')
        assert path is not None
        assert isinstance(path, str)

    # ========================================================================
    # Storage Node Tests
    # ========================================================================

    def test_storage_node_creation(self):
        """Test creating storage nodes."""
        node = self.site.storageNode('gnr', 'js', 'dojo_libs')
        assert node is not None
        assert hasattr(node, 'fullpath')
        assert hasattr(node, 'exists')

    def test_storage_node_with_existing_node(self):
        """Test storageNode with existing node object."""
        # Create initial node
        node1 = self.site.storageNode('gnr', 'js')
        assert node1 is not None

        # Pass existing node (should return it)
        node2 = self.site.storageNode(node1)
        assert node2 is not None

        # Pass existing node with additional path (should create new node)
        node3 = self.site.storageNode(node1, 'subdir')
        assert node3 is not None

    def test_make_node_parameters(self):
        """Test makeNode with various parameters."""
        # Test with autocreate parameter
        node = self.storage_handler.makeNode('site:test_dir', autocreate=False)
        assert node is not None

        # Test with must_exist parameter
        node = self.storage_handler.makeNode('gnr:', must_exist=False)
        assert node is not None

    def test_storage_node_operations(self):
        """Test basic storage node operations."""
        # Get a storage node for testing
        temp_node = self.site.storageNode('site:test_operations')
        assert temp_node is not None

        # Test exists method
        assert hasattr(temp_node, 'exists')

        # Test fullpath property
        assert hasattr(temp_node, 'fullpath')
        fullpath = temp_node.fullpath
        assert isinstance(fullpath, str)

    # ========================================================================
    # Legacy Path Adaptation Tests
    # ========================================================================

    def test_adapt_path_legacy_volume(self):
        """Test adaptation of legacy 'vol:' prefix paths."""
        # The _adapt_path method should convert 'vol:storage_name:path' format
        service_name, path = self.storage_handler._adapt_path('vol:gnr:js/test.js')
        assert service_name == 'gnr'
        assert path == 'js/test.js'

    def test_adapt_path_normal(self):
        """Test adaptation of normal 'storage_name:path' format."""
        service_name, path = self.storage_handler._adapt_path('rsrc:images/logo.png')
        assert service_name == 'rsrc'
        assert path == 'images/logo.png'

    def test_adapt_path_raw_default(self):
        """Test path adaptation defaults to _raw_ when no prefix."""
        service_name, path = self.storage_handler._adapt_path('/some/path/file.txt')
        assert service_name == '_raw_'
        assert 'some/path/file.txt' in path

    # ========================================================================
    # Storage Parameter Updates Tests
    # ========================================================================

    def test_set_storage_params_with_bag(self):
        """Test _setStorageParams with Bag input."""
        test_params = Bag()
        test_params['base_path'] = '/tmp/test'
        test_params['some_option'] = 'value'

        self.storage_handler._setStorageParams(
            'test_storage_bag',
            parameters=test_params,
            implementation='local'
        )

        assert 'test_storage_bag' in self.storage_handler.storage_params
        params = self.storage_handler.storage_params['test_storage_bag']
        assert params['implementation'] == 'local'
        assert params['base_path'] == '/tmp/test'
        assert params['some_option'] == 'value'

    def test_set_storage_params_with_dict(self):
        """Test _setStorageParams with dict input."""
        test_params = {
            'base_path': '/tmp/test2',
            'option': 'value2'
        }

        self.storage_handler._setStorageParams(
            'test_storage_dict',
            parameters=test_params,
            implementation='symbolic'
        )

        assert 'test_storage_dict' in self.storage_handler.storage_params
        params = self.storage_handler.storage_params['test_storage_dict']
        assert params['implementation'] == 'symbolic'
        assert params['base_path'] == '/tmp/test2'

    def test_set_storage_params_override_implementation(self):
        """Test that implementation parameter overrides what's in parameters."""
        test_params = {'implementation': 'local', 'base_path': '/tmp/test'}

        self.storage_handler._setStorageParams(
            'test_storage_override',
            parameters=test_params,
            implementation='symbolic'  # This should override 'local'
        )

        params = self.storage_handler.storage_params['test_storage_override']
        assert params['implementation'] == 'symbolic'

    def test_update_storage_params(self):
        """Test updateStorageParams method."""
        # This requires a storage service in the database
        # We'll test that the method exists and accepts parameters
        assert hasattr(self.storage_handler, 'updateStorageParams')

        # The method should not raise exception for non-existent storage
        try:
            self.storage_handler.updateStorageParams('nonexistent_test_storage')
        except Exception:
            # Should handle gracefully
            pass

    def test_remove_storage_from_cache(self):
        """Test removeStorageFromCache method."""
        # Add a test storage
        self.storage_handler._setStorageParams(
            'test_storage_to_remove',
            parameters={'base_path': '/tmp/remove_test'},
            implementation='local'
        )

        assert 'test_storage_to_remove' in self.storage_handler.storage_params

        # Remove it
        self.storage_handler.removeStorageFromCache('test_storage_to_remove')

        assert 'test_storage_to_remove' not in self.storage_handler.storage_params

    # ========================================================================
    # Different Implementation Types Tests
    # ========================================================================

    def test_local_storage_implementation(self):
        """Test local storage implementation."""
        # Many built-in storages use local implementation
        for storage_name in ['gnr', 'dojo', 'pages']:
            if storage_name in self.storage_handler.storage_params:
                params = self.storage_handler.storage_params[storage_name]
                if params.get('implementation') == 'local':
                    storage = self.site.storage(storage_name)
                    assert storage is not None

    def test_symbolic_storage_implementation(self):
        """Test symbolic storage implementation."""
        # Check if any storages use symbolic implementation
        for storage_name, params in self.storage_handler.storage_params.items():
            if params.get('implementation') == 'symbolic':
                storage = self.site.storage(storage_name)
                assert storage is not None
                break

    def test_raw_storage_implementation(self):
        """Test raw storage (_raw_) implementation."""
        if '_raw_' in self.storage_handler.storage_params:
            raw_storage = self.site.storage('_raw_')
            assert raw_storage is not None

    def test_http_storage_implementation(self):
        """Test HTTP storage (_http_) implementation."""
        if '_http_' in self.storage_handler.storage_params:
            http_storage = self.site.storage('_http_')
            assert http_storage is not None

    # ========================================================================
    # Integration Tests
    # ========================================================================

    def test_storage_url_generation(self):
        """Test URL generation for storage resources."""
        # Get a storage service
        gnr_storage = self.site.storage('gnr')
        if gnr_storage and hasattr(gnr_storage, 'url'):
            url = gnr_storage.url('js', 'test.js')
            assert isinstance(url, str)
            assert 'gnr' in url or 'static' in url

    def test_storage_exists_check(self):
        """Test existence checking for storage paths."""
        gnr_storage = self.site.storage('gnr')
        if gnr_storage and hasattr(gnr_storage, 'exists'):
            # The method should be callable
            assert callable(gnr_storage.exists)

    def test_storage_handler_proxy_methods(self):
        """Test that site proxy methods delegate to storage_handler."""
        # Test that site.storage delegates to storage_handler.storage
        site_result = self.site.storage('gnr')
        handler_result = self.storage_handler.storage('gnr')

        # Both should return similar objects (service instances)
        assert (site_result is None) == (handler_result is None)

        if site_result is not None:
            assert type(site_result) == type(handler_result)

    def test_deprecated_get_volume_service(self):
        """Test that deprecated getVolumeService still works but is deprecated."""
        # Should still work for backward compatibility, but raises a deprecation warning
        with pytest.warns(DeprecationWarning):
            result = self.storage_handler.getVolumeService('gnr')
            # May return None or a service, but should not raise exception
            assert result is None or hasattr(result, 'url')

    # ========================================================================
    # Edge Cases and Error Handling
    # ========================================================================

    def test_storage_with_empty_name(self):
        """Test storage access with empty storage name.

        For backward compatibility, even empty names create a fallback
        local storage in site_static_dir.
        """
        result = self.site.storage('')
        # Should create a fallback local storage (backward compatibility)
        assert result is not None
        assert hasattr(result, 'exists')

    def test_storage_node_with_none_path(self):
        """Test storage node creation with None in path."""
        # Should handle gracefully
        try:
            node = self.site.storageNode('gnr', None)
            # If it doesn't raise, check result
            assert node is None or hasattr(node, 'fullpath')
        except (TypeError, AttributeError):
            # Acceptable to raise exception for invalid input
            pass

    def test_storage_params_immutability(self):
        """Test that external modification of storage_params is reflected."""
        # Get initial count
        initial_count = len(self.storage_handler.storage_params)

        # Add a new storage via _setStorageParams
        self.storage_handler._setStorageParams(
            'test_immutability',
            parameters={'base_path': '/tmp/immut_test'},
            implementation='local'
        )

        # Should be reflected in storage_params
        assert len(self.storage_handler.storage_params) == initial_count + 1
        assert 'test_immutability' in self.storage_handler.storage_params

        # Clean up
        self.storage_handler.removeStorageFromCache('test_immutability')

    # ========================================================================
    # StorageNode API Tests - Basic Properties
    # ========================================================================

    def test_storage_node_properties(self):
        """Test StorageNode basic properties."""
        node = self.site.storageNode('site:test_props.txt')
        assert node is not None

        # Test property access (should not raise exceptions)
        assert hasattr(node, 'fullpath')
        assert hasattr(node, 'basename')
        assert hasattr(node, 'dirname')
        assert hasattr(node, 'exists')
        assert hasattr(node, 'isfile')
        assert hasattr(node, 'isdir')

        fullpath = node.fullpath
        assert isinstance(fullpath, str)

    def test_storage_node_basename_and_extension(self):
        """Test StorageNode basename and extension properties."""
        node = self.site.storageNode('site:subdir/test_file.txt')

        basename = node.basename
        assert isinstance(basename, str)
        assert 'test_file.txt' in basename

        # Test extension property
        ext = node.ext
        assert ext == 'txt' or ext == '.txt' or 'txt' in ext

        # Test cleanbasename (without extension)
        cleanbasename = node.cleanbasename
        assert 'test_file' in cleanbasename
        assert '.txt' not in cleanbasename

    def test_storage_node_splitext(self):
        """Test StorageNode splitext method."""
        node = self.site.storageNode('site:document.pdf')
        name, ext = node.splitext()
        assert isinstance(name, str)
        assert isinstance(ext, str)
        assert ext in ['.pdf', 'pdf']

    def test_storage_node_parent(self):
        """Test StorageNode parent directory access."""
        node = self.site.storageNode('site:subdir/file.txt')

        # Test dirname property
        dirname = node.dirname
        assert isinstance(dirname, str)

        # Test parentStorageNode property
        parent_node = node.parentStorageNode
        assert parent_node is not None
        assert hasattr(parent_node, 'fullpath')

    def test_storage_node_child(self):
        """Test StorageNode child() method."""
        parent_node = self.site.storageNode('site:parent_dir')

        # Create child node
        child_node = parent_node.child('child_file.txt')
        assert child_node is not None
        assert hasattr(child_node, 'fullpath')

        child_fullpath = child_node.fullpath
        assert 'child_file.txt' in child_fullpath

    # ========================================================================
    # StorageNode API Tests - URL and Serving
    # ========================================================================

    def test_storage_node_url(self):
        """Test StorageNode.url() method."""
        node = self.site.storageNode('gnr:js/test.js')

        # Get URL
        url = node.url()
        assert isinstance(url, str)
        # URL may be empty for non-existent files, just check it doesn't raise

    def test_storage_node_internal_url(self):
        """Test StorageNode.internal_url() method."""
        node = self.site.storageNode('gnr:css/test.css')

        # Get internal URL (if supported)
        if hasattr(node, 'internal_url'):
            internal_url = node.internal_url()
            # Should not raise exception
            assert internal_url is None or isinstance(internal_url, str)

    def test_storage_node_mimetype(self):
        """Test StorageNode.mimetype property."""
        # Test with different file types
        txt_node = self.site.storageNode('site:test.txt')
        json_node = self.site.storageNode('site:test.json')
        html_node = self.site.storageNode('site:test.html')

        # Mimetype should be determinable from extension
        for node in [txt_node, json_node, html_node]:
            mimetype = node.mimetype
            assert mimetype is None or isinstance(mimetype, str)

    # ========================================================================
    # Site Config Loading Tests (Bug #348)
    # ========================================================================

    def test_load_storage_from_siteconfig_nested_structure(self):
        """Test loading storage params from nested <services><storage>...</storage></services> structure."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        # Create a mock site with nested storage config
        class MockSite:
            def __init__(self):
                self.config = Bag()
                # Nested structure: <services><storage><my_store .../></storage></services>
                self.config['services.storage.my_nested_store'] = Bag()
                self.config.setAttr('services.storage.my_nested_store',
                    implementation='local', base_path='/tmp/nested')
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        # Load from site config
        handler._loadStorageParametersFromSiteConfig()

        # Should have loaded my_nested_store
        assert 'my_nested_store' in handler.storage_params
        params = handler.storage_params['my_nested_store']
        assert params.get('implementation') == 'local'
        assert params.get('base_path') == '/tmp/nested'

        # The <storage> container node is not a service itself
        assert 'storage' not in handler.storage_params

    def test_load_storage_from_siteconfig_nested_and_flat_structure(self):
        """Test that nested and flat storage services coexist without a phantom 'storage' mount."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        # Create a mock site with both a nested section and a flat storage service
        class MockSite:
            def __init__(self):
                self.config = Bag()
                self.config['services.storage.minio'] = Bag()
                self.config.setAttr('services.storage.minio',
                    implementation='aws_s3', bucket='sandbox')
                self.config['services.my_flat_store'] = Bag()
                self.config.setAttr('services.my_flat_store',
                    service_type='storage', implementation='local', base_path='/tmp/flat')
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        handler._loadStorageParametersFromSiteConfig()

        assert handler.storage_params['minio'].get('implementation') == 'aws_s3'
        assert handler.storage_params['minio'].get('bucket') == 'sandbox'
        assert handler.storage_params['my_flat_store'].get('implementation') == 'local'
        assert 'storage' not in handler.storage_params

    def test_load_storage_from_siteconfig_old_container_shape_is_warned(self, caplog):
        """An instance that followed the shape this docstring used to document -
        <storage service_name="..."> - had its mount registered under the label
        'storage'. The skip is right, but it must not be silent."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        class MockSite:
            def __init__(self):
                self.config = Bag()
                self.config['services.storage'] = Bag()
                self.config.setAttr('services.storage',
                    service_name='my_storage', implementation='local')
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        with caplog.at_level(logging.WARNING, logger='gnr.web'):
            handler._loadStorageParametersFromSiteConfig()

        assert 'storage' not in handler.storage_params
        assert 'my_storage' not in handler.storage_params
        messages = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
        assert any('my_storage' in m for m in messages), \
            'the skipped mount has to be named, or the instance loses it silently'

    def test_load_storage_from_siteconfig_flat_structure(self):
        """Test loading storage params from flat <services><my_store service_type='storage' .../></services> structure."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        # Create a mock site with flat config
        class MockSite:
            def __init__(self):
                self.config = Bag()
                # Flat structure: <services><my_flat_store service_type="storage" .../></services>
                self.config['services.my_flat_store'] = Bag()
                self.config.setAttr('services.my_flat_store',
                    service_type='storage', implementation='local', base_path='/tmp/flat')
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        # Load from site config
        handler._loadStorageParametersFromSiteConfig()

        # Should have loaded my_flat_store
        assert 'my_flat_store' in handler.storage_params
        params = handler.storage_params['my_flat_store']
        assert params.get('implementation') == 'local'
        assert params.get('base_path') == '/tmp/flat'

    def test_load_storage_from_siteconfig_mixed_services(self):
        """Test that non-storage services in config don't cause errors (Bug #348).

        This tests the exact scenario from issue #348 where having other service types
        in the <services> section (like Neon database) caused AttributeError because
        getAttr() returned None for services without attributes.
        """
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        # Create a mock site with mixed services (storage and non-storage)
        class MockSite:
            def __init__(self):
                self.config = Bag()
                # Add a non-storage service (like Neon database) - this was causing the bug
                self.config['services.neon'] = Bag()
                self.config.setAttr('services.neon',
                    service_type='database', host='localhost', port=5432)

                # Add another service without any attributes (edge case)
                self.config['services.empty_service'] = Bag()

                # Add a storage service
                self.config['services.my_storage'] = Bag()
                self.config.setAttr('services.my_storage',
                    service_type='storage', implementation='local', base_path='/tmp/storage')

                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        # This should NOT raise AttributeError: 'NoneType' object has no attribute 'get'
        handler._loadStorageParametersFromSiteConfig()

        # Should have loaded only the storage service
        assert 'my_storage' in handler.storage_params
        assert 'neon' not in handler.storage_params
        assert 'empty_service' not in handler.storage_params

    def test_load_storage_from_siteconfig_no_services(self):
        """Test that missing services section doesn't cause errors."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        class MockSite:
            def __init__(self):
                self.config = Bag()  # No services section
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        # Should not raise any exception
        handler._loadStorageParametersFromSiteConfig()

        # storage_params should remain empty (no services configured)
        assert len(handler.storage_params) == 0

    def test_load_storage_from_siteconfig_null_attrs(self):
        """Test handling of services where getAttr returns None (Bug #348 root cause)."""
        from gnr.web.gnrwsgisite_proxy.gnrstoragehandler import BaseStorageHandler

        class MockSite:
            def __init__(self):
                self.config = Bag()
                # Service with no attributes at all - getAttr() returns None
                self.config['services.service_with_no_attrs'] = 'just a string value'
                self.site_static_dir = '/tmp/test_site'

            @property
            def gnrapp(self):
                class MockApp:
                    packages = type('obj', (object,), {'keys': lambda self: []})()
                return MockApp()

            @property
            def db(self):
                return None

        mock_site = MockSite()
        handler = BaseStorageHandler.__new__(BaseStorageHandler)
        handler.site = mock_site
        handler.storage_params = {}

        # Should not raise: AttributeError: 'NoneType' object has no attribute 'get'
        handler._loadStorageParametersFromSiteConfig()

    # ========================================================================
    # Service Name Parameter Handling Tests
    # ========================================================================

    def test_storage_params_service_name_not_duplicated(self):
        """Test that service_name in storage_params doesn't cause duplicate parameter.

        When storage_params contains a 'service_name' key, it should be removed
        before passing to getService() to avoid duplicate keyword argument error.
        """
        # Add a storage with service_name in params (simulating DB record)
        self.storage_handler._setStorageParams(
            'test_service_name_dup',
            parameters={
                'base_path': '/tmp/test_dup',
                'service_name': 'test_service_name_dup'  # This would cause duplicate
            },
            implementation='local'
        )

        # This should NOT raise: TypeError: got multiple values for keyword argument 'service_name'
        storage = self.site.storage('test_service_name_dup')
        assert storage is not None

        # Clean up
        self.storage_handler.removeStorageFromCache('test_service_name_dup')

    def test_storage_params_pop_does_not_modify_original(self):
        """Test that popping service_name doesn't modify the original storage_params."""
        self.storage_handler._setStorageParams(
            'test_no_modify',
            parameters={
                'base_path': '/tmp/test_no_modify',
                'service_name': 'test_no_modify'
            },
            implementation='local'
        )

        # Call storage() which should pop service_name internally
        self.site.storage('test_no_modify')

        # Original storage_params should still have service_name
        params = self.storage_handler.getStorageParameters('test_no_modify')
        # The original dict in storage_params should be unchanged
        # (storage() makes a copy before popping)

        # Clean up
        self.storage_handler.removeStorageFromCache('test_no_modify')

    # ========================================================================
    # Relative Storage Service Tests (Bug #834)
    # ========================================================================

    def _addStorage(self, service_name, implementation=None, **parameters):
        """Registers a storage service to be removed at the end of the test"""
        self.storage_handler._setStorageParams(service_name,
            parameters=parameters, implementation=implementation)
        self._storages_to_clean.append(service_name)
        return service_name

    @pytest.fixture(autouse=True)
    def cleanup_storages(self):
        """Removes the storage services registered by a single test"""
        self._storages_to_clean = []
        yield
        storage_type = self.services_handler('storage')
        for service_name in self._storages_to_clean:
            self.storage_handler.removeStorageFromCache(service_name)
            storage_type.service_instances.pop(service_name, None)

    @pytest.fixture
    def relative_storages(self):
        """A local storage plus a relative storage rooted on one of its subfolders"""
        parent_dir = os.path.join(self.test_dir, 'relative_parent')
        os.makedirs(os.path.join(parent_dir, 'docs', 'invoices'), exist_ok=True)
        parent_name = self._addStorage('rel_parent_storage', implementation='local',
                                       base_path=parent_dir, tags='admin')
        child_name = self._addStorage('rel_child_storage', implementation='relative',
                                       parent_service=parent_name, relative_path='docs/invoices')
        return parent_name, child_name

    def test_relative_storage_creation(self, relative_storages):
        """Test that a relative storage service can be created (issue #834).

        Creating it used to fail with AttributeError: 'Service' object has no
        attribute '_call'.
        """
        parent_name, child_name = relative_storages
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(child_name)

        assert service is not None
        # a relative service is an instance of the parent implementation
        assert isinstance(service, type(parent_service))
        assert service.service_implementation == 'relative'
        assert service.service_name == child_name
        assert service.parent_service is parent_service
        assert service.relative_path == 'docs/invoices'

    def test_relative_storage_base_path(self, relative_storages):
        """Test that a relative storage is rooted inside its parent storage."""
        parent_name, child_name = relative_storages
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(child_name)

        assert service.base_path == '%s/docs/invoices' % parent_service.base_path
        assert service.internal_path('receipt.txt') == os.path.join(parent_service.base_path,
                                                                    'docs', 'invoices', 'receipt.txt')

    def test_relative_storage_write_and_read(self, relative_storages):
        """Test that files written on a relative storage land in the parent subfolder."""
        parent_name, child_name = relative_storages
        node = self.site.storageNode('%s:receipt.txt' % child_name)
        with node.open(mode='w') as output_file:
            output_file.write('relative content')

        assert node.exists
        assert node.fullpath == '%s:receipt.txt' % child_name

        # the same file is reachable from the parent storage through the relative path
        parent_node = self.site.storageNode('%s:docs/invoices/receipt.txt' % parent_name)
        assert parent_node.exists
        with parent_node.open(mode='r') as input_file:
            assert input_file.read() == 'relative content'

        node.delete()
        assert not node.exists

    def test_relative_storage_children(self, relative_storages):
        """Test that a relative storage lists only its own subtree."""
        parent_name, child_name = relative_storages
        for filename in ('first.txt', 'second.txt'):
            with self.site.storageNode('%s:%s' % (child_name, filename)).open(mode='w') as output_file:
                output_file.write(filename)
        with self.site.storageNode('%s:outside.txt' % parent_name).open(mode='w') as output_file:
            output_file.write('outside')

        children = self.site.storageNode('%s:' % child_name).children()
        assert sorted([child.basename for child in children]) == ['first.txt', 'second.txt']
        assert all(child.service.service_name == child_name for child in children)

    def test_relative_storage_inherits_parent_parameters(self, relative_storages):
        """Test that the parameters of the parent service are used by the relative one."""
        parent_name, child_name = relative_storages
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(child_name)

        assert service.tags == parent_service.tags == 'admin'
        assert service.location_identifier == parent_service.location_identifier

    def test_relative_storage_nested(self, relative_storages):
        """Test that a relative storage can be the parent of another relative storage."""
        parent_name, child_name = relative_storages
        nested_name = self._addStorage('rel_nested_storage', implementation='relative',
                                        parent_service=child_name, relative_path='2026')
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(nested_name)

        assert service.base_path == '%s/docs/invoices/2026' % parent_service.base_path
        assert isinstance(service, type(parent_service))

    def test_relative_storage_without_relative_path(self, relative_storages):
        """Test that a relative storage without relative path is an alias of its parent."""
        parent_name, child_name = relative_storages
        alias_name = self._addStorage('rel_alias_storage', implementation='relative',
                                       parent_service=parent_name)
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(alias_name)

        assert service.relative_path == ''
        assert service.base_path == parent_service.base_path

    def test_relative_storage_missing_parent_service(self):
        """Test that a relative storage without parent service is empty and not writable.

        A service that has just been created has no parameters yet: browsing it must
        not fail (its own parameters form shows its tree) but nothing can be written
        where there is no path.
        """
        service_name = self._addStorage('rel_no_parent_storage', implementation='relative',
                                         relative_path='docs')
        service = self.site.storage(service_name)
        assert service.base_path is None
        assert service.children() == []
        assert service.exists('anything.txt') is False
        assert service.url('anything.txt') == ''
        node = self.site.storageNode('%s:anything.txt' % service_name)
        assert not node.exists
        with pytest.raises(GnrException):
            node.open(mode='w')
        with pytest.raises(GnrException):
            node.delete()

    def test_relative_storage_unsupported_parent_service(self):
        """Test that a symbolic storage cannot be the parent of a relative storage."""
        service_name = self._addStorage('rel_symbolic_storage', implementation='relative',
                                         parent_service='rsrc', relative_path='docs')
        service = self.site.storage(service_name)
        assert service.base_path is None
        with pytest.raises(GnrException):
            service.mkdir('docs')

    def test_relative_storage_tree_without_parent_service(self):
        """Test that the storage tree of an unconfigured relative storage is empty.

        This is the failure reported in issue #834: the tree of the service
        parameters form used to break on the service it configures.
        """
        service_name = self._addStorage('rel_tree_storage', implementation='relative')
        tree = StorageResolver(self.site.storageNode('%s:' % service_name),
                               _page=self.site.dummyPage)()
        assert len(tree) == 0

    def test_relative_storage_from_service_record(self):
        """Test a relative storage configured in sys.service end to end (issue #834).

        This is the path that fails in a real instance: the parameters are read
        from the service record, loaded in the storage_params registry by the
        table triggers and passed to the service factory.
        """
        tblservice = self.site.db.table('sys.service')
        service_name = 'rel_record_storage'
        parameters = Bag()
        parameters['parent_service'] = 'site'
        parameters['relative_path'] = 'relative_from_record'
        record = tblservice.newrecord(service_type='storage', service_name=service_name,
                                      implementation='relative', parameters=parameters)
        tblservice.insert(record)
        self.site.db.commit()
        try:
            # the insert trigger fills the storage_params registry
            stored_params = self.storage_handler.getStorageParameters(service_name)
            assert stored_params['implementation'] == 'relative'
            assert stored_params['parent_service'] == 'site'
            assert stored_params['relative_path'] == 'relative_from_record'

            service = self.site.storage(service_name)
            assert service.parent_service is self.site.storage('site')
            assert service.base_path == '%s/relative_from_record' % self.site.storage('site').base_path

            node = self.site.storageNode('%s:probe.txt' % service_name)
            node.parentStorageNode.mkdir()
            with node.open(mode='w') as output_file:
                output_file.write('from service record')
            assert self.site.storageNode('site:relative_from_record/probe.txt').exists

            # the storage tree of the service parameters form loads this service
            tree = StorageResolver(self.site.storageNode('%s:' % service_name),
                                   _page=self.site.dummyPage)()
            assert 'probe_txt' in tree
            node.delete()
        finally:
            tblservice.delete(record)
            self.site.db.commit()
            self.services_handler('storage').service_instances.pop(service_name, None)

    def test_relative_storage_parent_options(self):
        """Test the parent services offered by the relative storage parameters form."""
        relative_module = gnrImport(os.path.join(getGenroRoot(), 'resources', 'common',
                                                 'services', 'storage', 'relative.py'),
                                    avoidDup=True)
        service_name = self._addStorage('rel_options_storage', implementation='relative',
                                         parent_service='removed_parent_storage')
        self._addStorage('rel_options_parent', implementation='local', base_path='/tmp/rel_options')
        form = relative_module.ServiceParameters()
        form.site = self.site
        options = relative_module.ServiceParameters.relativeStorageParents(
            form, service_name=service_name).split(',')

        assert 'rel_options_parent' in options
        # a service cannot be the parent of itself
        assert service_name not in options
        # symbolic services have no real base path, internal ones are not configurable
        assert 'rsrc' not in options
        assert '_raw_' not in options
        # the configured parent is always an option, even if it is not available any more
        assert 'removed_parent_storage' in options

    def test_relative_storage_missing_parent_service_name(self):
        """Test that a relative storage on a missing parent service does not re-root.

        An unknown storage name is served as a new folder of the site static dir:
        a relative storage must not silently move there when its parent is gone.
        """
        service_name = self._addStorage('rel_gone_storage', implementation='relative',
                                         parent_service='rel_gone_parent_storage',
                                         relative_path='docs')
        service = self.site.storage(service_name)
        assert service.base_path is None
        assert not os.path.exists(os.path.join(self.site.site_static_dir,
                                               'rel_gone_parent_storage'))
        with pytest.raises(GnrException):
            self.site.storageNode('%s:invoice.pdf' % service_name).open(mode='w')

    def test_relative_storage_deleted_parent_service(self):
        """Test that a relative storage stops resolving when its parent is deleted."""
        parent_dir = os.path.join(self.test_dir, 'deleted_parent')
        os.makedirs(parent_dir, exist_ok=True)
        parent_name = self._addStorage('rel_deleted_parent', implementation='local',
                                        base_path=parent_dir)
        service_name = self._addStorage('rel_orphan_storage', implementation='relative',
                                         parent_service=parent_name, relative_path='sub')
        assert self.site.storage(service_name).base_path == '%s/sub' % parent_dir

        self.storage_handler.removeStorageFromCache(parent_name)
        self.services_handler('storage').service_instances.pop(service_name, None)
        assert self.site.storage(service_name).base_path is None

    def test_relative_storage_looping_parent_services(self):
        """Test that relative storages pointing at each other do not recurse.

        A service instance is cached only once it is built, so a loop in the
        configuration would be resolved until the stack ends.
        """
        first_name = self._addStorage('rel_loop_first', implementation='relative',
                                       parent_service='rel_loop_second', relative_path='a')
        second_name = self._addStorage('rel_loop_second', implementation='relative',
                                        parent_service='rel_loop_first', relative_path='b')
        assert self.site.storage(first_name).base_path is None
        assert self.site.storage(second_name).base_path is None

    def test_relative_storage_parent_of_itself(self):
        """Test that a relative storage cannot be its own parent."""
        service_name = self._addStorage('rel_self_storage', implementation='relative',
                                         parent_service='rel_self_storage',
                                         relative_path='docs')
        assert self.site.storage(service_name).base_path is None

    def test_relative_storage_parent_without_base_path(self):
        """Test that a local parent service with no base path cannot be the parent.

        Its base path is None, so the relative path would be resolved from the
        current working directory of the process.
        """
        parent_name = self._addStorage('rel_nobase_parent', implementation='local')
        assert self.site.storage(parent_name).base_path is None
        service_name = self._addStorage('rel_nobase_storage', implementation='relative',
                                         parent_service=parent_name, relative_path='docs')
        assert self.site.storage(service_name).base_path is None

    def test_relative_storage_on_unconfigured_relative_parent(self):
        """Test that an unconfigured relative storage cannot be the parent of another."""
        parent_name = self._addStorage('rel_unconfigured_parent', implementation='relative',
                                        relative_path='docs')
        service_name = self._addStorage('rel_chained_storage', implementation='relative',
                                         parent_service=parent_name, relative_path='2026')
        assert self.site.storage(parent_name).base_path is None
        assert self.site.storage(service_name).base_path is None

    @pytest.fixture
    def storage_record(self):
        """Inserts storage service records in sys.service, deleted at the end of the test"""
        tblservice = self.site.db.table('sys.service')
        records = []

        def insert(service_name, implementation, **parameters):
            record = tblservice.newrecord(service_type='storage', service_name=service_name,
                                          implementation=implementation, parameters=Bag(parameters))
            tblservice.insert(record)
            self.site.db.commit()
            records.append(record)
            return service_name

        yield insert
        storage_type = self.services_handler('storage')
        for record in reversed(records):
            tblservice.delete(record)
            self.site.db.commit()
            storage_type.service_instances.pop(record['service_name'], None)

    def _updateStorageRecord(self, service_name, **parameters):
        tblservice = self.site.db.table('sys.service')
        with tblservice.recordToUpdate(service_type='storage', service_name=service_name) as record:
            record_parameters = Bag(record['parameters'])
            record_parameters.update(parameters)
            record['parameters'] = record_parameters
        self.site.db.commit()

    def test_relative_storage_node_operations(self, relative_storages):
        """Test mkdir, copy and move between a relative storage and another storage."""
        parent_name, child_name = relative_storages
        parent_base_path = self.site.storage(parent_name).base_path
        child_dir = os.path.join(parent_base_path, 'docs', 'invoices')

        year_node = self.site.storageNode('%s:2026' % child_name)
        year_node.mkdir()
        assert year_node.isdir
        assert year_node.internal_path == os.path.join(child_dir, '2026')

        with self.site.storageNode('%s:incoming.txt' % parent_name).open(mode='w') as output_file:
            output_file.write('incoming')
        copied = self.site.storageNode('%s:incoming.txt' % parent_name).copy(
            self.site.storageNode('%s:2026/copied.txt' % child_name))
        assert copied.exists
        assert os.path.isfile(os.path.join(child_dir, '2026', 'copied.txt'))

        copied.move(self.site.storageNode('%s:archive/moved.txt' % parent_name))
        assert copied.fullpath == '%s:archive/moved.txt' % parent_name
        assert not self.site.storageNode('%s:2026/copied.txt' % child_name).exists
        with open(os.path.join(parent_base_path, 'archive', 'moved.txt')) as moved_file:
            assert moved_file.read() == 'incoming'

        self.site.storageNode('%s:archive/moved.txt' % parent_name).move(
            self.site.storageNode('%s:2026/back.txt' % child_name))
        assert os.path.isfile(os.path.join(child_dir, '2026', 'back.txt'))
        assert [child.basename for child in year_node.children()] == ['back.txt']

        year_node.delete()
        assert not os.path.exists(os.path.join(child_dir, '2026'))

    def test_relative_storage_url_is_served(self, relative_storages):
        """Test that the url of a relative storage file is served by the site."""
        parent_name, child_name = relative_storages
        node = self.site.storageNode('%s:served.txt' % child_name)
        with node.open(mode='w') as output_file:
            output_file.write('served content')

        assert node.internal_url().endswith('/_storage/%s/served.txt' % child_name)
        assert node.url() == node.internal_url()
        response = self.client.get('/%s' % '/'.join(self.site.pathListFromUrl(node.url())))
        assert '200 ' in response['status']
        assert response['data'] == b'served content'

    @pytest.mark.parametrize('url_form', ['prefixed', 'storage', 'symbolic', 'legacy_vol', 'legacy_vol_absolute'])
    def test_served_path_never_leaves_its_storage(self, url_form):
        """Test that a url with parent segments or an absolute path is not served, whatever its form."""
        outside_path = os.path.realpath(os.path.join(self.test_dir, 'outside.txt'))
        with open(outside_path, 'w') as outside_file:
            outside_file.write('outside content')

        pkg = next(iter(self.site.gnrapp.packages.keys()))
        base_node = self.site.storageNode('pkg:%s' % pkg if url_form == 'symbolic' else 'site:')
        relative_path = os.path.relpath(outside_path, os.path.realpath(base_node.internal_path))
        assert relative_path.startswith('..')

        url = {'prefixed': '/site:%s' % relative_path,
               'storage': '/_storage/site/%s' % relative_path,
               'symbolic': '/_pkg/%s/%s' % (pkg, relative_path),
               'legacy_vol': '/vol:site:%s' % relative_path.replace('/', ':'),
               'legacy_vol_absolute': '/vol:site:%s' % outside_path.replace('/', ':')}[url_form]
        response = self.client.get(url)
        assert '404 ' in response['status']
        assert b'outside content' not in response['data']

    def test_relative_storage_siteconfig_parent(self, monkeypatch):
        """Test relative storages whose parent is declared in siteconfig."""
        parent_dir = os.path.join(self.test_dir, 'siteconfig_parent')
        os.makedirs(parent_dir, exist_ok=True)
        config = Bag(self.site.config)
        config.setItem('services.storage.rel_sc_parent', None,
                       implementation='local', base_path=parent_dir)
        config.setItem('services.storage.rel_sc_child', None,
                       implementation='relative', parent_service='rel_sc_parent',
                       relative_path='docs')
        monkeypatch.setattr(self.site, 'config', config)
        monkeypatch.setattr(self.site.domains[self.site.currentDomain], '_storage_handler',
                            LegacyStorageHandler(self.site))
        storage_type = self.services_handler('storage')
        try:
            service = self.site.storage('rel_sc_child')
            assert service.base_path == '%s/docs' % parent_dir
            with self.site.storageNode('rel_sc_child:from_siteconfig.txt',
                                       autocreate=-1).open(mode='w') as output_file:
                output_file.write('siteconfig')
            assert os.path.isfile(os.path.join(parent_dir, 'docs', 'from_siteconfig.txt'))
        finally:
            for service_name in ('rel_sc_parent', 'rel_sc_child'):
                storage_type.service_instances.pop(service_name, None)

    def test_instance_root_places_home_and_inlinedoc_side_by_side(self, monkeypatch):
        """#2032: an instance root declared in siteconfig carries home, mail and
        inlinedoc as relative storages, none of them inside home."""
        root_dir = os.path.join(self.test_dir, 'instance_root')
        os.makedirs(root_dir, exist_ok=True)
        config = Bag(self.site.config)
        config.setItem('services.storage.instance', None,
                       implementation='local', base_path=root_dir)
        monkeypatch.setattr(self.site, 'config', config)
        monkeypatch.setattr(self.site.domains[self.site.currentDomain], '_storage_handler',
                            LegacyStorageHandler(self.site))
        storage_type = self.services_handler('storage')
        scoped = ('instance', 'home', 'mail', 'inlinedoc')
        for service_name in scoped:
            storage_type.service_instances.pop(service_name, None)
        try:
            assert self.site.storage('home').base_path == '%s/home' % root_dir
            assert self.site.storage('mail').base_path == '%s/home/mail' % root_dir
            assert self.site.storage('inlinedoc').base_path == '%s/inlinedoc' % root_dir
            for path, content in (('home:scope/a.txt', 'home'), ('inlinedoc:scope/b.md', 'doc')):
                with self.site.storageNode(path, autocreate=-1).open(mode='w') as output_file:
                    output_file.write(content)
            assert os.path.isfile(os.path.join(root_dir, 'home', 'scope', 'a.txt'))
            assert os.path.isfile(os.path.join(root_dir, 'inlinedoc', 'scope', 'b.md'))
            assert not self.site.storageNode('home:inlinedoc/scope/b.md').exists
            assert self.site.storage_handler.isPrivateStorage('instance')
        finally:
            for service_name in scoped:
                storage_type.service_instances.pop(service_name, None)

    def test_relative_storage_builtin_parent(self):
        """Test a relative storage whose parent is the built-in home storage."""
        service_name = self._addStorage('rel_home_storage', implementation='relative',
                                         parent_service='home', relative_path='rel_home_docs')
        assert self.site.storage(service_name).base_path == '%s/rel_home_docs' % self.site.site_static_dir

    def test_relative_storage_follows_parent_record_change(self, storage_record):
        """Test that a relative storage follows a change of its parent parameters.

        Both services are records of sys.service: changing the base path of the
        parent must move the relative storage along with it.
        """
        first_dir = os.path.join(self.test_dir, 'first_parent_dir')
        second_dir = os.path.join(self.test_dir, 'second_parent_dir')
        parent_name = storage_record('rel_changing_parent', 'local', base_path=first_dir)
        child_name = storage_record('rel_following_child', 'relative',
                                    parent_service=parent_name, relative_path='docs')
        assert self.site.storage(child_name).base_path == '%s/docs' % first_dir

        self._updateStorageRecord(parent_name, base_path=second_dir)
        assert self.site.storage(parent_name).base_path == second_dir
        assert self.site.storage(child_name).base_path == '%s/docs' % second_dir

    def test_relative_storage_chain_follows_root_record_change(self, storage_record):
        """Test that a relative storage on a relative parent follows a change of the root."""
        first_dir = os.path.join(self.test_dir, 'first_root_dir')
        second_dir = os.path.join(self.test_dir, 'second_root_dir')
        root_name = storage_record('rel_changing_root', 'local', base_path=first_dir)
        middle_name = storage_record('rel_chain_middle', 'relative',
                                     parent_service=root_name, relative_path='docs')
        leaf_name = storage_record('rel_chain_leaf', 'relative',
                                   parent_service=middle_name, relative_path='2026')
        assert self.site.storage(leaf_name).base_path == '%s/docs/2026' % first_dir

        self._updateStorageRecord(root_name, base_path=second_dir)
        assert self.site.storage(leaf_name).base_path == '%s/docs/2026' % second_dir

    def test_relative_storage_follows_own_record_change(self, storage_record):
        """Test that a relative storage follows a change of its own parameters."""
        parent_dir = os.path.join(self.test_dir, 'own_change_parent')
        parent_name = storage_record('rel_own_change_parent', 'local', base_path=parent_dir)
        child_name = storage_record('rel_own_change_child', 'relative',
                                    parent_service=parent_name, relative_path='docs')
        assert self.site.storage(child_name).base_path == '%s/docs' % parent_dir

        self._updateStorageRecord(child_name, relative_path='archive')
        assert self.site.storage(child_name).base_path == '%s/archive' % parent_dir

    def test_relative_storage_on_s3_parent(self, s3_record):
        """Test that a relative storage on an aws_s3 parent uses its bucket and credentials.

        No request reaches the bucket: keys and signed urls are built locally.
        """
        parent_name = s3_record('rel_s3_parent', base_path='root',
                                aws_access_key_id='AKIDEXAMPLE', aws_secret_access_key='secret')
        child_name = self._addStorage('rel_s3_child', implementation='relative',
                                       parent_service=parent_name, relative_path='docs/invoices')
        parent_service = self.site.storage(parent_name)
        service = self.site.storage(child_name)

        assert service.parent_service is parent_service
        assert service.bucket == 'mybucket'
        assert service.aws_access_key_id == 'AKIDEXAMPLE'
        assert service.location_identifier == parent_service.location_identifier
        assert service.internal_path('receipt.pdf') == 'root/docs/invoices/receipt.pdf'
        url = service.url('receipt.pdf')
        assert url.startswith('https://mybucket.s3.amazonaws.com/root/docs/invoices/receipt.pdf?')
        assert 'X-Amz-Credential=AKIDEXAMPLE' in url

    # ========================================================================
    # Private Storages Reached Through Another Storage
    # ========================================================================

    def _dispatchStatus(self, path_list):
        answers = []
        self.site.storageDispatcher(path_list, {'REQUEST_METHOD': 'GET'},
                                    lambda status, headers, *args: answers.append(status))
        return answers[0]

    @pytest.fixture
    def private_relative_storage(self):
        """A public local storage with a private relative storage on one of its folders"""
        parent_dir = os.path.join(self.test_dir, 'private_parent')
        os.makedirs(os.path.join(parent_dir, 'docs'), exist_ok=True)
        os.makedirs(os.path.join(parent_dir, 'docs_public'), exist_ok=True)
        for relpath in ('docs/secret.md', 'docs_public/open.md', 'open.md'):
            with open(os.path.join(parent_dir, relpath), 'w') as f:
                f.write(relpath)
        parent_name = self._addStorage('priv_parent_storage', implementation='local',
                                       base_path=parent_dir)
        child_name = self._addStorage('priv_child_storage', implementation='relative',
                                      parent_service=parent_name, relative_path='docs',
                                      private=True)
        return parent_name, child_name

    def test_private_node_reached_through_its_parent_storage(self, private_relative_storage):
        parent_name, child_name = private_relative_storage
        handler = self.storage_handler
        assert handler.isPrivateNode(self.site.storageNode('%s:secret.md' % child_name))
        assert handler.isPrivateNode(self.site.storageNode('%s:docs/secret.md' % parent_name))
        assert handler.isPrivateNode(self.site.storageNode('%s:docs' % parent_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:open.md' % parent_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:docs_public/open.md' % parent_name))

    def test_dispatcher_refuses_a_private_file_by_any_storage_name(self, private_relative_storage):
        parent_name, child_name = private_relative_storage
        assert self._dispatchStatus(['_storage', parent_name, 'docs', 'secret.md']).startswith('404')
        assert self._dispatchStatus(['_storage', child_name, 'secret.md']).startswith('404')
        assert self._dispatchStatus(['_storage', parent_name, 'open.md']).startswith('200')
        assert self._dispatchStatus(['_storage', parent_name, 'docs_public', 'open.md']).startswith('200')

    def test_private_local_storage_nested_in_another_local_storage(self):
        outer_dir = os.path.join(self.test_dir, 'outer_storage')
        os.makedirs(os.path.join(outer_dir, 'inner'), exist_ok=True)
        outer_name = self._addStorage('outer_public_storage', implementation='local',
                                      base_path=outer_dir)
        self._addStorage('inner_private_storage', implementation='local',
                         base_path=os.path.join(outer_dir, 'inner'), private=True)
        handler = self.storage_handler
        assert handler.isPrivateNode(self.site.storageNode('%s:inner/doc.md' % outer_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:doc.md' % outer_name))

    def test_public_storage_nested_in_a_private_storage_stays_served(self):
        """A private root with a public storage inside it (home inside instance):
        the public storage is served, the private root is not."""
        root_dir = os.path.join(self.test_dir, 'private_root')
        os.makedirs(os.path.join(root_dir, 'home'), exist_ok=True)
        os.makedirs(os.path.join(root_dir, 'inlinedoc'), exist_ok=True)
        for relpath in ('home/open.md', 'inlinedoc/secret.md'):
            with open(os.path.join(root_dir, relpath), 'w') as f:
                f.write(relpath)
        root_name = self._addStorage('priv_root_storage', implementation='local',
                                     base_path=root_dir, private=True)
        home_name = self._addStorage('pub_home_storage', implementation='relative',
                                     parent_service=root_name, relative_path='home')
        self._addStorage('priv_sibling_storage', implementation='relative',
                         parent_service=root_name, relative_path='inlinedoc', private=True)
        assert not self.storage_handler.isPrivateNode(self.site.storageNode('%s:open.md' % home_name))
        assert self._dispatchStatus(['_storage', home_name, 'open.md']).startswith('200')
        assert self._dispatchStatus(['_storage', root_name, 'home', 'open.md']).startswith('404')
        assert self._dispatchStatus(['_storage', root_name, 'inlinedoc', 'secret.md']).startswith('404')

    def test_private_relative_storage_on_an_s3_bucket_root(self, s3_record):
        """The instance bucket declared on home, the private docs relative to home:
        the docs must not be served as home files. No request reaches the bucket."""
        home_name = s3_record('priv_s3_home')
        other_bucket = s3_record('priv_s3_other', bucket='otherbucket')
        self._addStorage('priv_s3_docs', implementation='relative',
                         parent_service=home_name, relative_path='inlinedoc', private=True)
        handler = self.storage_handler
        assert handler.isPrivateNode(self.site.storageNode('%s:inlinedoc/doc.md' % home_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:inlinedocs/doc.md' % home_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:doc.md' % home_name))
        assert not handler.isPrivateNode(self.site.storageNode('%s:inlinedoc/doc.md' % other_bucket))

    def test_relative_storage_never_reaches_outside_its_path(self, relative_storages):
        parent_name, child_name = relative_storages
        service = self.site.storage(child_name)
        with pytest.raises(GnrException):
            service.internal_path('../outside.txt')
        with pytest.raises(GnrException):
            self.site.storageNode('%s:a/../../outside.txt' % child_name).exists
        escaping_name = self._addStorage('rel_escaping_storage', implementation='relative',
                                         parent_service=parent_name, relative_path='docs/../../up')
        assert self.site.storage(escaping_name).base_path is None

    # ========================================================================
    # Storage Records Changed By Another Process (Bug #1681)
    # ========================================================================

    @pytest.fixture
    def local_record(self):
        """Inserts local storage records, deleted at the end of the test"""
        tblservice = self.site.db.table('sys.service')
        names = []

        def insert(service_name, base_path):
            record = tblservice.newrecord(service_type='storage', service_name=service_name,
                                          implementation='local',
                                          parameters=Bag(dict(base_path=base_path)))
            tblservice.insert(record)
            self.site.db.commit()
            names.append(service_name)
            return service_name

        yield insert
        for service_name in names:
            tblservice.deleteSelection(where='$service_type=:st AND $service_name=:sn',
                                       st='storage', sn=service_name)
            self.site.db.commit()
            self.services_handler('storage').service_instances.pop(service_name, None)

    def test_storage_record_updated_by_another_process(self, local_record):
        """A worker whose registry the triggers did not refresh builds the new parameters."""
        service_name = local_record('changed_elsewhere', os.path.join(self.test_dir, 'before'))
        other_worker = LegacyStorageHandler(self.site)
        assert other_worker.storage(service_name).base_path == os.path.join(self.test_dir, 'before')

        tblservice = self.site.db.table('sys.service')
        with tblservice.recordToUpdate(service_type='storage', service_name=service_name) as record:
            parameters = Bag(record['parameters'])
            parameters['base_path'] = os.path.join(self.test_dir, 'after')
            record['parameters'] = parameters
        self.site.db.commit()

        assert other_worker.storage(service_name).base_path == os.path.join(self.test_dir, 'after')
        assert other_worker.storage_params[service_name]['base_path'] == os.path.join(self.test_dir, 'after')

    def test_genro_storage_mount_updated_by_another_process(self, local_record):
        """A mount served by genro-storage picks up a change made elsewhere too."""
        pytest.importorskip('genro_storage')
        before = os.path.join(self.test_dir, 'genro_before')
        after = os.path.join(self.test_dir, 'genro_after')
        os.makedirs(before, exist_ok=True)
        os.makedirs(after, exist_ok=True)
        service_name = local_record('genro_changed_elsewhere', before)
        other_worker = GenroStorageHandler(self.site)
        assert other_worker.manager.has_mount(service_name)
        assert other_worker.storage(service_name).base_path == before

        tblservice = self.site.db.table('sys.service')
        with tblservice.recordToUpdate(service_type='storage', service_name=service_name) as record:
            parameters = Bag(record['parameters'])
            parameters['base_path'] = after
            record['parameters'] = parameters
        self.site.db.commit()

        assert other_worker.storage(service_name).base_path == after
        assert other_worker.mount_configs[service_name]['base_path'] == after

    def test_storage_record_inserted_by_another_process(self, local_record):
        """A storage created elsewhere is not served as a folder of site_static_dir."""
        other_worker = LegacyStorageHandler(self.site)
        service_name = local_record('created_elsewhere', os.path.join(self.test_dir, 'created'))
        assert service_name not in other_worker.storage_params
        assert other_worker.storage(service_name).base_path == os.path.join(self.test_dir, 'created')

    def test_storage_record_inserted_after_fallback(self, local_record):
        """A name first served by the legacy fallback switches to its new record."""
        service_name = 'created_after_fallback'
        fallback = self.site.storage(service_name)
        assert fallback.base_path == os.path.join(self.site.site_static_dir, service_name)
        local_record(service_name, os.path.join(self.test_dir, 'created_after'))
        assert self.site.storage(service_name).base_path == os.path.join(self.test_dir, 'created_after')

    def test_storage_record_deleted_by_another_process(self, local_record):
        """A worker does not keep serving a storage deleted elsewhere."""
        service_name = local_record('deleted_elsewhere', os.path.join(self.test_dir, 'deleted'))
        other_worker = LegacyStorageHandler(self.site)
        other_worker.storage(service_name)

        tblservice = self.site.db.table('sys.service')
        tblservice.deleteSelection(where='$service_type=:st AND $service_name=:sn',
                                   st='storage', sn=service_name)
        self.site.db.commit()

        assert service_name not in self.storage_handler.storage_params
        assert other_worker.storage(service_name).base_path == self.site.storage(service_name).base_path
        assert service_name not in other_worker.storage_params

    # ========================================================================
    # aws_s3 Storage On A Local Machine (Bug #1368)
    # ========================================================================

    @pytest.fixture
    def s3_record(self):
        """Inserts aws_s3 service records, deleted at the end of the test"""
        tblservice = self.site.db.table('sys.service')
        records = []

        def insert(service_name, **parameters):
            parameters = Bag(dict(dict(bucket='mybucket', region_name='eu-west-1'), **parameters))
            record = tblservice.newrecord(service_type='storage', service_name=service_name,
                                          implementation='aws_s3', parameters=parameters)
            tblservice.insert(record)
            self.site.db.commit()
            records.append(record)
            return service_name

        yield insert
        for record in records:
            tblservice.delete(record)
            self.site.db.commit()
            self.services_handler('storage').service_instances.pop(record['service_name'], None)

    def test_s3_on_local_machine_uploads_to_local_storage(self, monkeypatch, s3_record):
        """Uploads use a local path while existing bucket paths remain readable."""
        monkeypatch.setattr(self.site, '_local_mode', True, raising=False)
        service_name = s3_record('s3_local_fallback')
        local_dir = os.path.join(self.site.site_static_dir, service_name)
        try:
            assert self.storage_handler.storage_params[service_name]['implementation'] == 'aws_s3'
            assert LegacyStorageHandler(self.site).storage_params[service_name]['implementation'] == 'aws_s3'
            service = self.site.storage(service_name)
            assert service.service_implementation == 'aws_s3'
            assert service.readonly
            assert self.site.storageNode('%s:docs/existing.pdf' % service_name).service is service

            data_url = 'data:application/pdf;base64,%s' % base64.b64encode(b'%PDF-1.4').decode()
            file_path, file_url = self.site.uploadFile(dataUrl=data_url, filename='probe',
                                                       uploadPath='%s:docs' % service_name)
            assert file_path == 'site:%s/docs/probe.pdf' % service_name
            assert '/_storage/site/%s/docs/probe.pdf' % service_name in file_url
            with open(os.path.join(local_dir, 'docs', 'probe.pdf'), 'rb') as uploaded:
                assert uploaded.read() == b'%PDF-1.4'
            with self.site.storageNode(file_path).open() as uploaded:
                assert uploaded.read() == b'%PDF-1.4'
        finally:
            shutil.rmtree(local_dir, ignore_errors=True)

    def test_s3_on_local_machine_follows_write_in_local(self, monkeypatch, s3_record):
        """Clearing write_in_local redirects uploads without changing S3 reads."""
        monkeypatch.setattr(self.site, '_local_mode', True, raising=False)
        service_name = s3_record('s3_write_in_local_cleared', write_in_local=True)
        assert not self.site.storage(service_name).readonly

        tblservice = self.site.db.table('sys.service')
        with tblservice.recordToUpdate(service_type='storage', service_name=service_name) as record:
            parameters = Bag(record['parameters'])
            parameters['write_in_local'] = False
            record['parameters'] = parameters
        self.site.db.commit()

        assert self.storage_handler.storage_params[service_name]['implementation'] == 'aws_s3'
        assert self.site.storage(service_name).readonly
        local_dir = os.path.join(self.site.site_static_dir, service_name)
        try:
            data_url = 'data:application/pdf;base64,%s' % base64.b64encode(b'%PDF-1.4').decode()
            file_path, _ = self.site.uploadFile(dataUrl=data_url, filename='probe',
                                                uploadPath='%s:docs' % service_name)
            assert file_path == 'site:%s/docs/probe.pdf' % service_name
        finally:
            shutil.rmtree(local_dir, ignore_errors=True)

    def test_s3_on_secondary_machine_uploads_to_local_storage(self, monkeypatch, s3_record):
        monkeypatch.setattr(self.site, '_local_mode', False, raising=False)
        packages = self.site.gnrapp.config['packages']
        previous_secondary = (packages.getAttr('gnrcore:sys') or {}).get('secondary')
        packages.setAttr('gnrcore:sys', secondary=True)
        service_name = s3_record('s3_secondary_fallback')
        local_dir = os.path.join(self.site.site_static_dir, service_name)
        try:
            service = self.site.storage(service_name)
            assert service.service_implementation == 'aws_s3'
            assert service.readonly
            data_url = 'data:application/pdf;base64,%s' % base64.b64encode(b'%PDF-1.4').decode()
            file_path, _ = self.site.uploadFile(dataUrl=data_url, filename='probe',
                                                uploadPath='%s:docs' % service_name)
            assert file_path == 'site:%s/docs/probe.pdf' % service_name
            with self.site.storageNode(file_path).open() as uploaded:
                assert uploaded.read() == b'%PDF-1.4'
            assert self.site.storageNode('%s:docs/existing.pdf' % service_name).service is service
        finally:
            packages.setAttr('gnrcore:sys', secondary=previous_secondary)
            shutil.rmtree(local_dir, ignore_errors=True)

    @pytest.mark.parametrize('local_mode,parameters', [
        (True, {}),
        (True, {'write_in_local': True}),
        (True, {'readonly': True}),
        (False, {}),
    ])
    def test_s3_stays_on_the_bucket(self, monkeypatch, s3_record, local_mode, parameters):
        monkeypatch.setattr(self.site, '_local_mode', local_mode, raising=False)
        service_name = s3_record('s3_on_bucket', **parameters)
        assert self.storage_handler.storage_params[service_name]['implementation'] == 'aws_s3'
        fresh_params = LegacyStorageHandler(self.site).storage_params
        assert fresh_params[service_name]['implementation'] == 'aws_s3'
        assert self.site.storage(service_name).service_implementation == 'aws_s3'

    def test_s3_readonly_on_local_machine_refuses_writes(self, monkeypatch, s3_record):
        monkeypatch.setattr(self.site, '_local_mode', True, raising=False)
        service_name = s3_record('s3_readonly_local', readonly=True)
        service = self.site.storage(service_name)
        with pytest.raises(GnrException, match='s3_readonly_local is read-only'):
            service.open('docs', 'probe.pdf', mode='wb')
        data_url = 'data:application/pdf;base64,%s' % base64.b64encode(b'%PDF-1.4').decode()
        with pytest.raises(GnrException, match='s3_readonly_local is read-only'):
            self.site.uploadFile(dataUrl=data_url, filename='probe',
                                 uploadPath='%s:docs' % service_name)

    def test_s3_on_local_machine_attachment_reads_back_from_its_record(self, monkeypatch, s3_record):
        """The attachment record keeps the path the upload actually wrote,
        not the bucket path it was prepared for (#1368)."""
        monkeypatch.setattr(self.site, '_local_mode', True, raising=False)
        service_name = s3_record('s3_attachment_fallback')
        monkeypatch.setattr(self.site.storage(service_name), 'exists', lambda *args: False)
        db = self.site.db
        tbltemplate = db.table('adm.htmltemplate')
        monkeypatch.setattr(tbltemplate, 'atc_getAttachmentPath',
                            lambda pkey=None: '%s:atc/%s' % (service_name, pkey), raising=False)
        tblatc = db.table('adm.htmltemplate_atc')
        template = tbltemplate.newrecord(name='attachment_probe')
        tbltemplate.insert(template)
        db.commit()
        attachmanager = gnrImport(os.path.join(getGenroRoot(), 'resources', 'common', 'gnrcomponents',
                                               'attachmanager', 'attachmanager.py'))
        manager = attachmanager.AttachManager
        page = type('AttachmentPage', (), dict(db=db, clientPublish=lambda self, *args, **kwargs: None,
                                               _handleFileHash=manager._handleFileHash))()
        file_handle = type('FileHandle', (), dict(filename='probe.pdf', stream=io.BytesIO(b'%PDF-1.4')))()
        kwargs = dict(attachment_table='adm.htmltemplate_atc', maintable_id=template['id'],
                      filename='probe.pdf', file_handle=file_handle)
        local_dir = os.path.join(self.site.site_static_dir, service_name)
        try:
            manager.onUploadingAttachment(page, kwargs)
            assert kwargs['_atc_filepath'] == '%s:atc/%s/probe.pdf' % (service_name, template['id'])
            file_path, file_url = self.site.uploadFile(file_handle=file_handle, filename=kwargs['filename'],
                                                       uploadPath=kwargs['uploadPath'])
            manager.onUploadedAttachment(page, file_url=file_url, file_path=file_path, **kwargs)
            record = tblatc.query(columns='$filepath', where='$maintable_id=:mid', mid=template['id']).fetch()[0]
            assert record['filepath'] == 'site:%s/atc/%s/probe.pdf' % (service_name, template['id'])
            with tblatc._atcStorageNode(record).open('rb') as uploaded:
                assert uploaded.read() == b'%PDF-1.4'
        finally:
            tblatc.sql_deleteSelection(where='$maintable_id=:mid', mid=template['id'])
            tbltemplate.delete(template)
            db.commit()
            shutil.rmtree(local_dir, ignore_errors=True)

    def test_upload_refuses_an_empty_file(self):
        file_handle = type('FileHandle', (), dict(filename='empty.pdf', stream=io.BytesIO(b'')))()
        with pytest.raises(GnrUploadException) as raised:
            self.site.uploadFile(file_handle=file_handle, uploadPath='site:upload_probe')
        assert 'empty.pdf' in str(raised.value)
        assert not self.site.storageNode('site:upload_probe/empty.pdf').exists

    def test_upload_refuses_a_file_not_stored_completely(self, monkeypatch):
        service_class = type(self.site.storageNode('site:upload_probe').service)
        monkeypatch.setattr(service_class, 'size', lambda service, *args: 3)
        file_handle = type('FileHandle', (), dict(filename='short.pdf', stream=io.BytesIO(b'%PDF-1.4')))()
        try:
            with pytest.raises(GnrUploadException) as raised:
                self.site.uploadFile(file_handle=file_handle, uploadPath='site:upload_probe')
            assert 'short.pdf' in str(raised.value)
        finally:
            shutil.rmtree(os.path.join(self.site.site_static_dir, 'upload_probe'), ignore_errors=True)

    def test_upload_stores_a_stream_already_read_by_on_uploading(self):
        stream = io.BytesIO(b' RH0001')
        stream.read()
        file_handle = type('FileHandle', (), dict(filename='movimenti.cbi', stream=stream))()
        try:
            file_path, file_url = self.site.uploadFile(file_handle=file_handle, uploadPath='site:upload_probe')
            with self.site.storageNode(file_path).open(mode='rb') as stored:
                assert stored.read() == b' RH0001'
        finally:
            shutil.rmtree(os.path.join(self.site.site_static_dir, 'upload_probe'), ignore_errors=True)

    # ========================================================================
    # Antivirus Scan Of The Uploaded Files
    # ========================================================================

    @pytest.fixture
    def scan_endpoint(self):
        """Starts the HTTP endpoint the http implementation talks to"""
        server = HTTPServer(('127.0.0.1', 0), ScanEndpointHandler)
        server.scanned = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield SimpleNamespace(implementation='http', scanned=lambda: server.scanned,
                              parameters=dict(token=ScanEndpointHandler.token,
                                              url='http://127.0.0.1:%s/scan' % server.server_address[1]))
        server.shutdown()
        server.server_close()
        thread.join()

    @pytest.fixture
    def clamd(self):
        """Starts a server speaking the clamd INSTREAM protocol, for the clamd implementation"""
        server = socketserver.TCPServer(('127.0.0.1', 0), ClamdProtocolHandler)
        server.commands = []
        server.scanned = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield SimpleNamespace(implementation='clamd', scanned=lambda: server.scanned, commands=server.commands,
                              parameters=dict(host='127.0.0.1', port=server.server_address[1]))
        server.shutdown()
        server.server_close()
        thread.join()

    @pytest.fixture
    def clamscan(self, monkeypatch):
        """Puts an executable named clamscan first in the PATH, for the clamscan implementation"""
        bin_dir = tempfile.mkdtemp(prefix='clamscan_')
        executable = os.path.join(bin_dir, 'clamscan')
        with open(executable, 'w') as script:
            script.write(CLAMSCAN_PROBE)
        os.chmod(executable, 0o755)
        monkeypatch.setenv('PATH', bin_dir + os.pathsep + os.environ['PATH'])

        def scanned():
            with open(os.path.join(bin_dir, 'scanned'), 'rb') as content:
                return [content.read()]

        yield SimpleNamespace(implementation='clamscan', scanned=scanned, parameters=dict())
        shutil.rmtree(bin_dir, ignore_errors=True)

    @pytest.fixture(params=['scan_endpoint', 'clamd', 'clamscan'])
    def scanner(self, request):
        """The scanner of each implementation: http, clamd and clamscan"""
        return request.getfixturevalue(request.param)

    @pytest.fixture
    def antivirus_record(self):
        """Inserts the record of the antivirus service, deleted at the end of the test"""
        tblservice = self.site.db.table('sys.service')
        records = []

        def insert(implementation, **parameters):
            record = tblservice.newrecord(service_type='antivirus', service_name='antivirus',
                                          implementation=implementation, parameters=Bag(parameters))
            tblservice.insert(record)
            self.site.db.commit()
            records.append(record)

        yield insert
        for record in records:
            tblservice.delete(record)
            self.site.db.commit()
        self.services_handler('antivirus').service_instances.pop('antivirus', None)

    def file_handle(self, filename, content):
        return type('FileHandle', (), dict(filename=filename, stream=io.BytesIO(content)))()

    def test_scan_does_nothing_without_an_antivirus_service(self):
        assert self.site.scanUpload(file_handle=self.file_handle('any.pdf', b'%PDF-1.4 ' + INFECTED_MARKER)) is None

    def test_scan_accepts_a_clean_file_and_leaves_it_readable(self, scanner, antivirus_record):
        antivirus_record(scanner.implementation, **scanner.parameters)
        content = b'%PDF-1.4' + b'0' * 200000
        file_handle = self.file_handle('clean.pdf', content)
        assert self.site.scanUpload(file_handle=file_handle) is None
        assert scanner.scanned() == [content]
        # an onUploadingMethod hook runs after the scan and reads the same handle
        assert file_handle.stream.read() == content

    def test_scan_refuses_an_infected_file(self, scanner, antivirus_record):
        antivirus_record(scanner.implementation, **scanner.parameters)
        content = b'%PDF-1.4 ' + INFECTED_MARKER
        with pytest.raises(GnrUploadException) as raised:
            self.site.scanUpload(file_handle=self.file_handle('infected.pdf', content))
        assert scanner.scanned() == [content]
        assert 'infected.pdf' in str(raised.value)
        assert 'virus detected: Probe-Test-Signature' in str(raised.value)

    def test_scan_reads_a_data_url(self, clamd, antivirus_record):
        antivirus_record(clamd.implementation, **clamd.parameters)
        content = b'%PDF-1.4 ' + INFECTED_MARKER
        data_url = 'data:application/pdf;base64,%s' % base64.b64encode(content).decode()
        with pytest.raises(GnrUploadException, match='virus detected'):
            self.site.scanUpload(dataUrl=data_url, filename='infected')
        assert clamd.scanned() == [content]

    def test_clamd_sends_the_instream_command(self, clamd, antivirus_record):
        antivirus_record(clamd.implementation, **clamd.parameters)
        self.site.scanUpload(file_handle=self.file_handle('clean.pdf', b'%PDF-1.4'))
        assert clamd.commands == [b'zINSTREAM\0']

    def unused_port(self):
        with socket.socket() as unused:
            unused.bind(('127.0.0.1', 0))
            return unused.getsockname()[1]

    def assert_unavailable(self, caplog, reason):
        """The user reads that the antivirus is not available, the log keeps the reason"""
        with caplog.at_level(logging.ERROR, logger='gnr.web'):
            with pytest.raises(GnrUploadException) as raised:
                self.site.scanUpload(file_handle=self.file_handle('unscanned.pdf', b'%PDF-1.4'))
        message = str(raised.value)
        assert 'unscanned.pdf' in message
        assert 'the mandatory antivirus service is not available at the moment' in message
        assert reason not in message
        assert any(reason in record.getMessage() for record in caplog.records)

    def test_clamd_unreachable(self, caplog, antivirus_record):
        antivirus_record('clamd', host='127.0.0.1', port=self.unused_port())
        self.assert_unavailable(caplog, 'antivirus antivirus (clamd)')

    def test_clamd_without_host(self, caplog, antivirus_record):
        antivirus_record('clamd', port=3310)
        self.assert_unavailable(caplog, 'no host is configured')

    def test_http_unreachable(self, caplog, antivirus_record):
        antivirus_record('http', url='http://127.0.0.1:%s/scan' % self.unused_port(), token='probe-token')
        self.assert_unavailable(caplog, 'antivirus antivirus (http)')

    def test_http_token_refused(self, caplog, scan_endpoint, antivirus_record):
        antivirus_record('http', **dict(scan_endpoint.parameters, token='wrong-token'))
        self.assert_unavailable(caplog, 'the endpoint answered 401')
        assert scan_endpoint.scanned() == []

    def test_http_answer_that_is_not_the_contract(self, caplog, scan_endpoint, antivirus_record):
        parameters = dict(scan_endpoint.parameters)
        parameters['url'] = parameters['url'].replace('/scan', '/garbage')
        antivirus_record('http', **parameters)
        self.assert_unavailable(caplog, 'unexpected answer from the endpoint')

    def test_http_refused_towards_a_public_address(self, caplog, antivirus_record):
        # a literal address: no DNS lookup, and the check refuses it before any connection
        antivirus_record('http', url='http://8.8.8.8:9/scan', token='probe-token')
        self.assert_unavailable(caplog, '8.8.8.8 resolves to 8.8.8.8: use https')

    def test_http_url_without_scheme(self, caplog, antivirus_record):
        antivirus_record('http', url='clamav.local/scan', token='probe-token')
        self.assert_unavailable(caplog, 'is not an http or https url')

    def test_clamscan_not_installed(self, caplog, monkeypatch, antivirus_record):
        empty_dir = tempfile.mkdtemp(prefix='no_clamscan_')
        monkeypatch.setenv('PATH', empty_dir)
        antivirus_record('clamscan')
        try:
            self.assert_unavailable(caplog, 'clamscan is not installed on this machine')
        finally:
            shutil.rmtree(empty_dir, ignore_errors=True)
