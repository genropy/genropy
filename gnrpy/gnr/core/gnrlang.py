# -*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# package       : GenroPy core - see LICENSE for details
# module gnrlang : support funtions
# Copyright (c) : 2004 - 2007 Softwell sas - Milano
# Written by    : Giovanni Porcari, Michele Bertoldi
#                 Saverio Porcari, Francesco Porcari , Francesco Cavazzana
#--------------------------------------------------------------------------
#This library is free software; you can redistribute it and/or
#modify it under the terms of the GNU Lesser General Public
#License as published by the Free Software Foundation; either
#version 2.1 of the License, or (at your option) any later version.

#This library is distributed in the hope that it will be useful,
#but WITHOUT ANY WARRANTY; without even the implied warranty of
#MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
#Lesser General Public License for more details.

#You should have received a copy of the GNU Lesser General Public
#License along with this library; if not, write to the Free Software
#Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA


import sys
import importlib
import os.path
import _thread
import uuid
import base64
import inspect
from io import IOBase
from functools import total_ordering
from chardet.universaldetector import UniversalDetector

from genro_toolbox import mixins as _mixins
from genro_toolbox.mixins import cloneClass as cloneClass
from gnr.core import gnrdecorator as _decorators

extract_kwargs = _decorators.extract_kwargs

try:
    file_types = (file, IOBase)
except NameError:
    file_types = (IOBase,)

thread_ws = dict()
_mixincount = 0

@total_ordering
class MinType(object):
    def __le__(self, other):
        return True

    def __eq__(self, other):
        return (self is other)

MinValue = MinType()

def getmixincount():
    global _mixincount
    _mixincount+=1
    return '%015i' %_mixincount



def get_caller_info():
    """
    Get information about the actual caller, skipping decorator frames.
    """
    frame = sys._getframe(2)  # Start two levels up
    while frame:
        function_name = frame.f_code.co_name
        module_name = frame.f_globals["__name__"]
        if sys.platform == 'win32':
            # the "C:/" in the module path causes trouble in the
            # template, remove the semicolon accordingly
            module_name = module_name.replace(':', '_')
        
        # Check if the frame is a decorator
        # Skip frames where the function name is 'wrapper' (commonly used in decorators)
        if function_name != "wrapper":
            line_number = frame.f_lineno
            return {
                "line_number": line_number,
                "function_name": function_name,
                "module_name": module_name
            }
        
        # Move up the stack
        frame = frame.f_back

    return None  

class BaseProxy(object):
    def __init__(self, main):
        self.main=main

class FilterList(list):
    """TODO"""
    
    def __contains__old(self, item):
        return len([k for k in self if k == item or k.endswith('*') and item.startswith(k[0:-1])]) > 0

    def __contains__(self, item):
        # FIXME: if an element of the list is not a string will lead to AttributeError
        for my_item in self:
            if my_item == item or my_item.endswith('*') and item.startswith(my_item[0:-1]):
                return True
        return False

def thlocal():
    """TODO"""
    return thread_ws.setdefault(_thread.get_ident(), {})

def boolean(x):
    """Control if a string is "True" or "False" respect to Genro acceptable "True" and "False" strings
    and return ``True`` (or ``False``). The control is executed on the string uppercased

    * "True" strings: ``TRUE``, ``T``, ``Y``, ``YES``, ``1``
    * "False" strings: ``FALSE``, ``F``, ``N``, ``NO``, ``0``

    :param x: the string to be checked"""
    if isinstance(x, str):
        x = x.upper()
        if x in ('TRUE', 'T', 'Y', 'YES', '1'):
            return True
        if x in ('FALSE', 'F', 'N', 'NO', '0'):
            return False
    return bool(x)

def objectExtract(myobj, f,slicePrefix=True):
    """TODO

    :param myobj: TODO
    :param f: TODO"""
    lf = len(f)
    return {k[lf:] if slicePrefix else k: getattr(myobj, k) for k in dir(myobj) if k.startswith(f)}

def importModule(module):
    """TODO

    :param module: the module to be imported"""
    if module not in sys.modules:
        __import__(module)
    return sys.modules[module]

def getEncoding(docname):
    """Detect the encoding of a file using chardet.

    :param docname: path to the file to analyze

    :returns: encoding name as string, or None if not detectable
    """
    
    detector = UniversalDetector()
    detector.reset()
    finalChunk = False
    blockSize = 64 * 1024
    with open(docname, 'rb') as f:
        while (not finalChunk) and (not detector.done):
            chunk = f.read(blockSize)
            if len(chunk) < blockSize:
                finalChunk = True
            detector.feed(chunk)
    detector.close()
    return detector.result.get('encoding', None)
    
def getUuid():
    """Return a Python Universally Unique IDentifier 3 (UUID3) through the Python \'base64.urlsafe_b64encode\' method"""
    t_id = _thread.get_ident()
    t_id = str(t_id)
    uuid_to_encode = uuid.uuid3(uuid.uuid1(), t_id).bytes
    return base64.urlsafe_b64encode(uuid_to_encode)[0:22].replace(b'-', b'_').decode()

def safe_dict(d):
    """Use the str method, coercing all the dict keys into a string type and return the dict
    with string-type keys

    :param d: a dict"""
    return dict([(str(k), v) for k, v in list(d.items())])

def position(v, list_or_string):
    try:
        return list_or_string.index(v)
    except ValueError:
        return -1

def uniquify(seq):
    """TODO

    :param seq: TODO"""
    def seen_function(seq):
        seen = set()
        for x in seq:
            if x in seen:
                continue
            seen.add(x)
            yield x

    return list(seen_function(seq))

def optArgs(**kwargs):
    """TODO"""
    return dict([(k, v) for k, v in list(kwargs.items()) if v != None])

def moduleDict(module, proplist):
    """TODO

    :param module: TODO
    :param proplist: TODO"""
    result = {}
    if isinstance(module, str):
        module = gnrImport(module)
    for prop in [x.strip() for x in proplist.split(',')]:
        modulelist = [getattr(module, x) for x in dir(module) if
                      hasattr(getattr(module, x), prop) and getattr(getattr(module, x), '__module__',
                                                                    None) == module.__name__]
        result.update(dict([(getattr(x, prop).lower(), x) for x in modulelist]))
    return result

def gnrImport(source, importAs=None, avoidDup=False, silent=True,avoid_module_cache=None):
    modkey = source
    path_sep = os.path.sep
    if path_sep in source:
        if avoidDup and not importAs:
            importAs = os.path.splitext(source)[0].replace(path_sep, '_').replace('.', '_')
        modkey = importAs or os.path.splitext(os.path.basename(source))[0]
    else:
        module = importlib.import_module(source)
        if importAs:
            sys.modules[importAs] = module
        return module
    if not avoid_module_cache:
        try:
            m = sys.modules[modkey]
            return m
        except KeyError:
            pass
    silent =False
    spec = importlib.util.spec_from_file_location(modkey, source)
    if not spec:
        return
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except SyntaxError:
        raise
    except ImportError:
        raise
    except Exception:
        if not silent:
            raise
        module = None
    if avoid_module_cache:
        # The caller explicitly asked for a fresh re-import: it must win over
        # (and replace) any previously cached module.
        sys.modules[modkey] = module
        return module
    # First-wins publication: two threads racing on the same not-yet-cached
    # file may both exec it; converging on the first published module keeps a
    # single class identity per module (isinstance checks depend on it).
    return sys.modules.setdefault(modkey, module)

class GnrException(Exception):
    """Standard Gnr Exception"""
    code = 'GNR-001'
    description = '!!Genro base exception'
    caption = """!!Error code %(code)s : %(description)s."""
    localizer = None
    # How the client shows the exception to the user: a dict of parameters
    # (title, level, sound, color, ...) that travels with the message.
    # None leaves the client defaults.
    feedback = None

    def __init__(self, description=None, localizer=None,**kwargs):
        if not description:
            st = inspect.stack()
            description = "%s:%i"%(st[1][1],st[1][2])
        self.description = description
        self.localizer = localizer
        self.msgargs = kwargs

    def __str__(self):
        msgargs = dict(code=self.code, description=self.description)
        if hasattr(self,'msgargs'):
            msgargs.update(self.msgargs)
        return self.localizedMsg(self.caption, msgargs)

    def setLocalizer(self, localizer):
        """TODO

        :param localizer: TODO"""
        self.localizer = localizer

    def localize(self, v):
        """TODO

        :param v: TODO"""
        return self.localizer.translate(v)

    def localizedMsg(self, msg, msgargs):
        """TODO

        :param msg: TODO
        :param msgargs: TODO"""
        if self.localizer:
            msg = self.localize(msg)
            for k, v in list(msgargs.items()):
                if isinstance(v, str) and v.startswith('!!'):
                    msgargs[k] = self.localize(msgargs[k])
        return msg % msgargs % msgargs # msgargs is use 2 times as we could have msgargs nested(max 1 level)

class GnrSilentException(GnrException):
    def __init__(self, topic=None,**kwargs):
        self.topic = topic
        self.parameters = kwargs

class GnrDebugException(GnrException):
    pass

class NotImplementedException(GnrException):
    pass

class MandatoryException(GnrException):
    pass

class GnrObject(object):
    """TODO"""
    def __init__(self):
        pass

    def mixin(self, cls, **kwargs):
        """TODO

        :param cls: the python class to mixin"""
        if isinstance(cls, str):
            drive, cls = os.path.splitdrive(cls)
            modulename, cls = cls.split(':')
            modulename = '%s%s'%(drive, modulename)
            m = gnrImport(modulename)
            if m != None:
                cls = getattr(m, cls)
            else:
                raise GnrException('cannot import module: %s' % modulename)
        return instanceMixin(self, cls, **kwargs)

def args(*args, **kwargs):
    """TODO"""
    return (args, kwargs)

def moduleClasses(m):
    """TODO

    :param m: TODO"""
    modulename = m.__name__
    return [x for x in dir(m) if (not x.startswith('__')) and  getattr(getattr(m, x), '__module__', None) == modulename]

def clonedClassMixin(target_class, source_class, methods=None, only_callables=True,
               exclude='js_requires,css_requires,py_requires',**kwargs):
    target_class = cloneClass('CustomResource', target_class)
    classMixin(target_class,source_class,methods=methods,only_callables=only_callables,exclude=exclude,
                **kwargs)
    return target_class

def _mixinSources(address, *, allow_proxy):
    """Resolve component addresses with the same cache and errors as GenroPy."""
    drive, path = os.path.splitdrive(address)
    alias = None
    if allow_proxy and ' AS ' in path:
        path, alias = (part.strip() for part in path.split(' AS '))
    path, separator, member = path.partition(':')
    module_name = drive + path
    module = gnrImport(module_name, avoidDup=True)
    if module is None:
        raise GnrException('cannot import module: %s' % module_name)
    names = moduleClasses(module) if not separator or member == '*' else [member]
    for name in names:
        source = getattr(module, name, None)
        if alias:
            if not hasattr(source, 'is_proxy'):
                raise GnrException('%s is not a proxy' % name)
            original = source
            source = cloneClass(source.__name__, source)
            source.__mixin_source__ = original
            source.proxy_name = alias
        if source is not None:
            yield source


def classMixin(target_class, source_class, methods=None, only_callables=True,
               exclude='js_requires,css_requires,py_requires', **kwargs):
    """Compose Genro resources in loader order using Toolbox method history."""
    sources = (_mixinSources(source_class, allow_proxy=True)
               if isinstance(source_class, str) else (source_class,))
    kwargs.setdefault('seen_sources', set())
    for source in sources:
        _mixins.classMixin(target_class, source, methods=methods, only_callables=only_callables,
                           exclude=exclude, **kwargs)


def base_visitor(cls):
    """TODO

    :param cls: TODO"""
    yield cls
    for base in cls.__bases__:
        for inner_base in base_visitor(base):
            yield inner_base

def serializedFuncName(func, cls=None):
    funcName = func.__name__
    if funcName.startswith('rpc_'):
        funcName = funcName[4:]
    proxy_name=getattr(func, 'proxy_name', None)
    cls = cls or func.__self__.__class__
    _gnrPublicName = getattr(cls,'_gnrPublicName',None)
    if _gnrPublicName:
        proxy_name = _gnrPublicName
    if cls.__name__=='SqlTable':
        proxy_name = "_table.%s" % func.__self__.fullname
    if proxy_name:
        funcName = '%s.%s'%(proxy_name,funcName)
    __mixin_pkg = getattr(func, '__mixin_pkg', None)
    __mixin_path = getattr(func, '__mixin_path', None)
    is_websocket = getattr(func, 'is_websocket',None)
    if __mixin_path:
        if not __mixin_pkg:
            __mixin_pkg='*'
        funcName = '%s|%s;%s'%(__mixin_pkg, __mixin_path, funcName)
    if is_websocket:
        funcName =funcName
    return funcName

def instanceMixin(obj, source, methods=None, attributes=None, only_callables=True,
                  exclude='js_requires,css_requires,py_requires',
                  prefix=None, suffix=None, mangling_kwargs=None, _mixined=None, **kwargs):
    """Bind a component or a sequence of module exports to a single receiver."""
    if source is None:
        return None
    installed = [] if _mixined is None else _mixined
    sources = (_mixinSources(source, allow_proxy=False)
               if isinstance(source, str) else (source,))
    for component in sources:
        _mixins.instanceMixin(obj, component, methods=methods, attributes=attributes,
                              only_callables=only_callables, exclude=exclude,
                              prefix=prefix, suffix=suffix, mangling_kwargs=mangling_kwargs,
                              _mixined=installed, **kwargs)
    return installed


def safeStr(self, o):
    """Return a safe string

    :param o: the string to be checked"""
    if isinstance(o, str):
        return o.encode('UTF-8', 'ignore')
    else:
        return str(o)

#def checkGarbage():
#    gc.collect()
#    assert not gc.garbage

def instanceOf(obj, *args, **kwargs):
    """TODO

    :param obj: TODO"""
    if isinstance(obj, str):
        drive, obj = os.path.splitdrive(obj)
        modulename, clsname = obj.split(':')
        modulename = '%s%s'%(drive,modulename)
        m = gnrImport(modulename)
        return getattr(m, clsname)(*args, **kwargs)
    elif isinstance(obj, type): # is a class, not an instance
        return obj(*args, **kwargs)
    else:
        return obj




class ThreadedDict:
    """
    A dictionary-like object with automatic keys
    based on the current thread ident
    """
    def __init__(self):
        self._data = {}
        
    def get(self):
        """
        Retrieve the value associated to the current thread ident
        """
        return self._data.get(_thread.get_ident(), None)
    
    def set(self, value=None):
        """
        Set a value using the thred ident as hash
        """
        tid = _thread.get_ident()
        if value is None:
            self._data.pop(tid, None)
        else:
            self._data[tid] = value
        

    
