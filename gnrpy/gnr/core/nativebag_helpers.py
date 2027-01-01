# SPDX-License-Identifier: LGPL-2.1-or-later
"""GenroPy Bag classes built on the genro-bag library.

``gnr.core.nativebag`` publishes these classes as ``gnr.core.gnrbag`` when the
instance selects ``experimental/bag@implementation="genro-bag"``.

The classes are subclasses. The library classes stay unchanged for the code of
the same process that uses genro_bag directly.

Partly adapted from ``gnr.core.gnrbag``.
Copyright (c) 2004-2026 Softwell sas/srl and the GenroPy contributors.
"""

from __future__ import annotations

import linecache
import os
import pickle
import re
import sys
import urllib.parse
import urllib.request
import warnings
from xml import sax
from xml.sax import saxutils

import requests
import genro_bag
from genro_bag._legacy_codec import _LegacyXmlHandler
from genro_bag._resolver_wire import _encode_sign_key, encode_attrs, encode_resolver
from genro_bag.bag import BagException
from genro_bag.resolver import BagResolver
from genro_bag.resolvers import DirectoryResolver as LibraryDirectoryResolver
from genro_bag.resolvers import UrlResolver
from genro_tytx import to_tytx

from gnr.core.gnrbagdiff import BagDiff, BagNodeDiff
from gnr.core.gnrclasses import GnrClassCatalog
from gnr.core.gnrlang import serializedFuncName
from gnr.core.gnrstring import expandTemplate

BRANCH_MARKER = "::X"
NONE_MARKER = "::NN"
RESOLVER_PREFIX = "::RSLV:"

_PICKLE_EXTENSIONS = {"pckl", "pkl", "pik"}
_XML_EXTENSIONS = {"xml", "html", "xhtml", "htm", "xsd"}


class _FacadeType(type):
    """Accept the instances of a library class as instances of its facade.

    Library code can return its own Bag or BagNode. A framework check such as
    ``isinstance(value, Bag)`` must be true for them. The rule applies only to
    the facade class itself, not to its subclasses.
    """

    def __instancecheck__(cls, instance):
        library_class = cls.__dict__.get("_library_class")
        return super().__instancecheck__(instance) or (
            library_class is not None and isinstance(instance, library_class)
        )


class _XmlHandler(_LegacyXmlHandler):
    """Library reader of the GenRoBag XML, with the attribute rules of GenroPy."""

    def startElement(self, tag, attributes):
        """Decode the entities of an attribute once, and accept ``_T="bag"``.

        The parser has already decoded the entities and the library decodes them
        again: the escape here keeps a text such as ``&lt;`` as it was written.
        The library writer escapes ``_tag`` two times, so ``_tag`` needs both."""
        super().startElement(tag, {name: value if name == "_tag" else saxutils.escape(value)
                                   for name, value in attributes.items()})
        frame = self.frames[-1]
        if frame.type_code and frame.type_code.upper() == "BAG":
            frame.type_code = "BAG"


class BagNode(BagNodeDiff, genro_bag.BagNode, metaclass=_FacadeType):
    """Library node with the GenroPy ``diff`` contract."""

    _library_class = genro_bag.BagNode


class Bag(BagDiff, genro_bag.Bag, metaclass=_FacadeType):
    """Library Bag with the historical GenroPy constructor and helpers."""

    _library_class = genro_bag.Bag
    _node_class = BagNode

    def __init__(self, source=None, **kwargs):
        """Fill the Bag from the sources that the historical class accepts.

        :param source: mapping, list of ``(label, value[, attributes])``, Bag, open
                       file, XML text, or the path or URL of a document
        :param _template_kwargs: values for the ``{NAME}`` placeholders of an XML source
        :param kwargs: items of the new Bag, used only when there is no source"""
        super().__init__()
        template_kwargs = kwargs.pop("_template_kwargs", None)
        if source and template_kwargs and isinstance(source, (str, bytes)):
            source = _expanded_source(source, template_kwargs)
        source = source or kwargs
        if source:
            self.fillFrom(source)

    def _htraverse(self, path, *args, **kwargs):
        return super()._htraverse(_item_path(path), *args, **kwargs)

    def fillFrom(self, source):
        """Fill the Bag with the historical source rules."""
        if isinstance(source, (str, bytes)):
            _fill_from_text(self, source)
        elif hasattr(source, "read"):
            self.fillFrom(source.read())
        elif isinstance(source, genro_bag.Bag):
            self.replace(source)
        elif callable(getattr(source, "items", None)):
            for key, value in list(source.items()):
                if hasattr(value, "items") and not isinstance(value, genro_bag.Bag):
                    value = Bag(value)
                self.setItem(key, value)
        elif isinstance(source, (list, tuple)):
            if source and not isinstance(source[0], (list, tuple)):
                source = [source]
            for item in source:
                self.setItem(item[0], item[1], _attributes=item[2] if len(item) == 3 else None)

    def addItem(self, item_path, item_value, _attributes=None, _position=">",
                _validators=None, **kwargs):
        """Add a node; rename a label that exists. Dots in the last label are literal."""
        if _validators is not None:
            raise TypeError("Bag validators are no longer supported")
        target, requested = self._htraverse(item_path, write_mode=True)
        label, suffix = requested, 0
        while label in target._nodes:
            suffix += 1
            label = f"{requested}__dup_{suffix}"
        node = target.set_item([label], item_value, node_position=_position,
                               _attributes={**(_attributes or {}), **kwargs})
        if suffix:
            warnings.warn(f"addItem renamed duplicate {requested!r} to {label!r}",
                          DeprecationWarning, stacklevel=2)
            node.xml_tag = requested
        return self

    def toTree(self, group_by, caption=None, attributes="*"):
        """Return a hierarchical Bag from a flat Bag of rows.

        :param group_by: list of keys, or their names separated by commas
        :param caption: key of the leaf label; the default is the label of the row
        :param attributes: keys to copy as leaf attributes; ``*`` copies them all"""
        if isinstance(group_by, str):
            group_by = group_by.split(",")
        result = Bag()
        for key, item in self.items():
            path = [str(item[name]) for name in group_by]
            path.append(str(key if caption is None else item[caption]).replace(".", "_"))
            names = item.keys() if attributes == "*" else attributes
            result.addItem(".".join(path), None, {name: item[name] for name in names})
        return result

    def fromXml(self, source, catalog=None, bagcls=None, empty=None,
                attrInValue=None, avoidDupLabel=None):
        """Fill the Bag from XML text, or from the path or URL of an XML document."""
        text = _xml_text(source)
        for name, value in os.environ.items():
            if name.startswith("GNR_"):
                text = text.replace(f"{{{name}}}", value)
        handler = _XmlHandler(bagcls or type(self), catalog or GnrClassCatalog(), empty=empty,
                              attr_in_value=attrInValue, avoid_duplicate_label=avoidDupLabel)
        sax.parseString(text, handler)
        loaded = handler.outer
        if handler.is_genrobag:
            loaded = loaded.get_item("GenRoBag", static=True)
        if isinstance(loaded, genro_bag.Bag):
            self.replace(loaded)
        else:
            self.clear()

    def pickle(self, destination=None, bin=True):
        """Return the pickled Bag, or write it to a path or to an open file."""
        if not destination:
            return pickle.dumps(self, bin)
        if hasattr(destination, "write"):
            pickle.dump(self, destination, bin)
        else:
            with open(destination, mode="wb") as stream:
                pickle.dump(self, stream, bin)

    def unpickle(self, source):
        """Fill the Bag from the path of a pickled Bag."""
        kind, content = _read_document(source)
        if kind == "pickle":
            self.replace(pickle.loads(content))

    def asString(self, encoding="UTF-8", mode="weak"):
        """Return the printable text of the Bag as bytes."""
        return str(self).encode(encoding, "ignore")

    def walk(self, callback, _mode="static", **kwargs):
        """Visit the nodes with the historical callback contract."""
        warnings.warn("Bag.walk is deprecated; use for_each(..., deep=True)",
                      DeprecationWarning, stacklevel=2)

        def invoke(node, **context):
            # Legacy tracking lists describe ancestors, excluding the current node.
            for key in ("_pathlist", "_indexlist"):
                if key in context:
                    context[key] = context[key][:-1]
            return callback(node, **context)

        return self.for_each(invoke, static="static" in (_mode or ""), deep=True, **kwargs)

    def to_genropy_js(self, translator=None):
        """Return the Bag as the rows of the GenroPy TYTX envelope.

        A row is ``(parent, label, tag, value, attributes)``. ``parent`` is the list of
        the labels of the ancestors.

        :param translator: callable that localizes the strings of values and attributes"""
        return {"rows": list(_genropy_rows(self, translator))}

    @classmethod
    def from_library(cls, bag):
        """Return a copy of a library Bag where every level is of this class."""
        result = cls()
        for node in bag:
            value = node.static_value
            if node.resolver is None and isinstance(value, genro_bag.Bag):
                value = cls.from_library(value)
            copied = result._append_literal(node.label, value, dict(node.attr),
                                            node.resolver, node.node_tag)
            copied.xml_tag = node.xml_tag
        return result

    @classmethod
    def from_tytx(cls, data, transport="json", sign_key=None, **kwargs):
        """Read the standard TYTX format of the library."""
        return cls.from_library(genro_bag.Bag.from_tytx(data, transport, sign_key, **kwargs))

    def _node_flattener(self, sign_key=None, expires_in=None, condition=None):
        """Write the standard rows of the library, without a class marker.

        The library requires a registered name for each subclass. The classes of this
        module and the application subclasses are plain Bags for the reader."""
        for path, node, branch in _walk_static(self, condition):
            where = f"node {path!r}"
            if node.resolver is not None:
                value = encode_resolver(node.resolver, sign_key, expires_in, where)
            elif branch:
                value = BRANCH_MARKER
            elif node.static_value is None:
                value = NONE_MARKER
            else:
                value = self._wire_value(node.static_value)
            attr = encode_attrs(self._wire_value(node.attr), sign_key, expires_in, where)
            yield list(path[:-1]), node.label, node.node_tag, value, attr

    def _to_tytx_payload(self, sign_key=None, expires_in=None):
        if sign_key is None and _encode_sign_key.get() is not None:
            sign_key, expires_in = _encode_sign_key.get()
        return to_tytx({"rows": list(self._tytx_rows(sign_key, expires_in))})


class VObjectBag(Bag):
    """Bag filled from vCard or iCalendar text."""

    def fillFrom(self, source):
        if isinstance(source, bytes):
            source = source.decode()
        if isinstance(source, str):
            source = source.split("\r\n")
        self._read_rows(source)

    def _read_rows(self, rows):
        """Read the rows up to the END of this object; consume the list."""
        counters = {}
        label = value = None
        while rows:
            row = rows.pop(0)
            if ":" not in row:
                if row and label:
                    value = f"{value}{row}"
                    self.setItem(label, value)
                continue
            vtag, value = row.split(":", 1)
            if vtag == "BEGIN":
                vtag = value
                value = VObjectBag(rows)
            elif vtag == "END":
                return
            count = counters.get(vtag, 0)
            counters[vtag] = count + 1
            label = (f"{vtag}_{count}" if count else vtag).lower()
            self.setItem(label, value, vtag=vtag)


def _item_path(path):
    """Accept the numbers and other plain values that legacy callers use as labels."""
    return path if isinstance(path, (str, list, tuple)) else str(path).replace(".", "_")


def _is_xml(text):
    return text.startswith("<") or "<?xml" in text


def _read_document(source):
    """Return ``(kind, content)`` for the path or the URL of a document."""
    if len(source) > 300:
        raise BagException(f"invalid source: {source[:300]}")
    parsed = urllib.parse.urlparse(source)
    # A Windows drive letter is not a URL scheme.
    is_url = len(parsed.scheme) > 1 and parsed.scheme != "file"
    if is_url:
        with urllib.request.urlopen(source) as response:
            content_type = response.info().get_content_type().lower()
            if "xml" in content_type or "html" in content_type:
                return "xml", response.read()
        return "url", source
    path = parsed.path if parsed.scheme == "file" else source
    if os.path.isdir(path):
        return "directory", path.rstrip("/")
    if not os.path.isfile(path):
        raise BagException(f"invalid source: {source}")
    extension = os.path.splitext(path)[1][1:].lower()
    with open(path, "rb") as stream:
        content = stream.read()
    if extension in _PICKLE_EXTENSIONS:
        return "pickle", content
    if extension in _XML_EXTENSIONS or content.startswith(b"<") or b"<?xml" in content[:30]:
        return "xml", content
    raise BagException(f"invalid source: {source}")


def _decode_xml(content):
    """Decode XML bytes with their declared encoding."""
    if isinstance(content, str):
        return content
    declared = re.match(rb"""\s*<\?xml[^>]*encoding=['"]([\w.-]+)""", content)
    return content.decode(declared.group(1).decode() if declared else "utf-8-sig")


def _xml_text(source):
    """Return the text of an XML source: a string, a path, or a URL."""
    if isinstance(source, bytes):
        source = _decode_xml(source)
    if _is_xml(source):
        return source
    kind, content = _read_document(source)
    if kind != "xml":
        raise BagException(f"invalid source: {source}")
    return _decode_xml(content)


def _expanded_source(source, template_kwargs):
    """Expand the placeholders of an XML source; leave other sources unchanged."""
    text = _decode_xml(source)
    if not _is_xml(text):
        kind, content = _read_document(text)
        if kind != "xml":
            return source
        text = _decode_xml(content)
    return expandTemplate(text, template_kwargs)


def _fill_from_text(bag, source):
    text = source
    if isinstance(text, bytes):
        if not (text.startswith(b"<") or b"<?xml" in text):
            raise BagException("invalid source: bytes that are not XML")
        text = _decode_xml(text)
    if _is_xml(text):
        bag.fromXml(text)
        return
    kind, content = _read_document(text)
    if kind == "xml":
        bag.fromXml(_decode_xml(content))
    elif kind == "pickle":
        bag.replace(pickle.loads(content))
    elif kind == "directory":
        bag.setItem(os.path.basename(content), DirectoryResolver(content))
    else:
        bag.setItem([os.path.basename(content)], UrlResolver(content))


def _walk_static(bag, condition=None, prefix=()):
    """Yield ``(path, node, is_branch)`` in document order; never call a resolver."""
    for node in bag:
        if condition is not None and not condition(node):
            continue
        path = (*prefix, node.label)
        value = node.static_value
        branch = node.resolver is None and isinstance(value, genro_bag.Bag)
        yield path, node, branch
        if branch:
            yield from _walk_static(value, condition, path)


def _catalog_reference(value, catalog):
    """Return the typed text of a method or class, or None for other values."""
    value_type = catalog.getType(value)
    if value_type == "RPC" and not hasattr(value, "__self__"):
        return serializedFuncName(value, cls=type(value)) + "::RPC"
    if value_type in ("RPC", "CLS"):
        return catalog.asTypedText(value)


def _is_exported_attribute(value):
    """Tell if an attribute can travel: internal callables stay on the server."""
    return (not callable(value) or isinstance(value, (type, BagResolver))
            or hasattr(value, "is_rpc") or hasattr(value, "__safe__")
            or getattr(value, "__name__", "").startswith("rpc_"))


def _genropy_rows(bag, translator):
    catalog = GnrClassCatalog()

    def scalar(value):
        if isinstance(value, BagResolver):
            return encode_resolver(value)
        reference = _catalog_reference(value, catalog)
        if reference is not None:
            return reference
        if translator is not None and isinstance(value, str):
            return translator(value)
        return value

    def visible(node):
        return "__forbidden__" not in node.attr

    for path, node, branch in _walk_static(bag, visible):
        if node.resolver is not None:
            value = encode_resolver(node.resolver, where=f"node {path!r}")
        elif branch:
            value = BRANCH_MARKER
        elif node.static_value is None:
            value = NONE_MARKER
        else:
            value = scalar(node.static_value)
        attr = {key: scalar(item) for key, item in node.attr.items()
                if _is_exported_attribute(item)}
        yield list(path[:-1]), node.label, node.node_tag, value, attr


def install_resolver_serialization_bridge():
    """Honor legacy resolver overrides while callers migrate to serialize().

    The bridge changes only the resolver classes that override
    ``resolverSerialize``. Other resolvers keep the library behavior."""
    if getattr(BagResolver.serialize, "__genropy_legacy_bridge__", False):
        return
    native_serialize = BagResolver.serialize
    legacy_base = BagResolver.resolverSerialize

    def serialize(self):
        legacy_override = type(self).resolverSerialize
        if legacy_override is legacy_base:
            return native_serialize(self)
        warnings.warn(
            f"{type(self).__name__}.resolverSerialize() is deprecated for TYTX; "
            "move the serialization override to serialize()",
            DeprecationWarning,
            stacklevel=2,
        )
        # The legacy base builds its record directly, without calling serialize(),
        # so overrides using super().resolverSerialize() do not recurse.
        result = dict(legacy_override(self))
        result["resolver_module"] = result.pop("resolvermodule")
        result["resolver_class"] = result.pop("resolverclass")
        return result

    serialize.__genropy_legacy_bridge__ = True
    BagResolver.serialize = serialize


class XmlDocResolver(BagResolver):
    """Load an XML document when its node is read."""

    classKwargs = {"cacheTime": 500, "readOnly": True}
    classArgs = ["path"]

    def load(self):
        return Bag(self.path)


class DirectoryResolver(LibraryDirectoryResolver):
    """Library directory resolver with the captions of the historical class."""

    classKwargs = {"cacheTime": 500, "readOnly": True}
    classArgs = ["path", "relocate"]

    def load(self):
        result = Bag.from_library(super().load())
        for node in result:
            attr = node.attr
            if attr.get("caption") is None:
                attr["caption"] = _file_caption(attr["file_name"])
            attr["nodecaption"] = os.path.basename(attr["abs_path"])
        return result

    def processor_directory(self, path):
        return type(self)(path, os.path.join(self.relocate, os.path.basename(path)),
                          **self._instance_kwargs())

    def processor_xml(self, path):
        return XmlDocResolver(path, cacheTime=self.cacheTime, readOnly=self.readOnly)

    processor_xsd = processor_xml
    processor_html = processor_xml

    def processor_default(self, path):
        return None


def _file_caption(file_name):
    caption = file_name.replace("_", " ").strip()
    numbered = re.match(r"(\d+) (.*)", caption)
    if numbered:
        return f"!!{int(numbered.group(1))} {numbered.group(2).capitalize()}"
    return caption.capitalize()


class TraceBackResolver(BagResolver):
    classKwargs = {"cacheTime": 0, "limit": None}
    classArgs = []

    def load(self):
        result = Bag()
        limit = self.limit
        if limit is None:
            limit = getattr(sys, "tracebacklimit", None)
        count = 0
        traceback = sys.exc_info()[2]
        while traceback is not None and (limit is None or count < limit):
            frame = traceback.tb_frame
            line_number = traceback.tb_lineno
            code = frame.f_code
            linecache.checkcache(code.co_filename)
            line = linecache.getline(code.co_filename, line_number).strip() or None
            entry = Bag()
            entry["module"] = os.path.basename(os.path.splitext(code.co_filename)[0])
            entry["filename"] = code.co_filename
            entry["lineno"] = line_number
            entry["name"] = code.co_name
            entry["line"] = line
            entry["locals"] = Bag(
                {name: str(value) for name, value in frame.f_locals.items()}
            )
            result[f"{entry['module']} method: {code.co_name} line: {line_number}"] = (
                entry
            )
            traceback = traceback.tb_next
            count += 1
        return result


class NetBag(BagResolver):
    classKwargs = {"cacheTime": 300, "readOnly": True}
    classArgs = ["url", "method"]

    def init(self):
        self.converter = GnrClassCatalog()

    def load(self):
        try:
            declared = set(self.class_args) | set(self.class_kwargs)
            params = {
                key: self.converter.asTypedText(value)
                for key, value in self._kw.items()
                if key not in declared
            }
            response = requests.post(f"{self.url}/{self.method}", data=params)
            return Bag(response.text)
        except Exception as error:
            return Bag({"error": str(error)})
