# -*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# package       : GenroPy core - see LICENSE for details
# module gnrstring : gnr string implementation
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


import re
import pickle
import zipfile
import io
import datetime
import json
import math
import unicodedata
from decimal import Decimal
from string import Template
from xml.sax.saxutils import escape as xml_escape
from gnr.utils.fonts import string_width as _font_string_width

import unidecode

from gnr.core import logger
from gnr.core.gnrlocale import localize, parselocal


CONDITIONAL_PATTERN = re.compile("\\${([^}]*)}",flags=re.S)
FLATTENER = re.compile(r'\W+')
NARROW_CHARACTERS = ["i", "I","l","t", ",", ".", " ","!", "1","[", "]", "-", ";", ":","?","f","j","'","(",")","{","}","|"]

TEMPLATE_PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')
XML_QUOTE_ENTITIES = {'"': '&quot;', "'": '&apos;'}

def expandTemplate(source, template_kwargs):
    unresolved = set()

    def replace(match):
        key = match.group(1)
        if key in template_kwargs:
            return xml_escape(str(template_kwargs[key]), XML_QUOTE_ENTITIES)
        if not key.startswith('GNR_'):
            unresolved.add(key)
        return match.group(0)

    result = TEMPLATE_PLACEHOLDER.sub(replace, source)
    if unresolved:
        logger.warning("Unresolved template placeholders left as is: %s", ', '.join(sorted(unresolved)))
    return result

class BagTemplate(Template):
    idpattern = r'[_a-z\@][_a-z0-9\.\@^]*'

class NoneIsBlankMapWrapper(object):

    def __init__(self,data):
        self.data=data
        
    def __getitem__(self,k):
        value= self.data[k]
        if value is None:
            value= ''
        return value

VALUEMAP_WILDCARD = '*'

def valueMapFormat(format_choice, value):
    """Resolve a text/enum ``value`` through a ``key:label,key:label,*:default``
    value map carried by the template editor's ``format`` column.

    Server-side counterpart of the client-side value map already applied in
    ``gnrjs/gnr_d11/js/gnrlang.js`` (``objectFromString(valueattr.values)[value]``),
    reusing the ``,``-separated ``key:value`` convention of ``objectFromString``
    and the section-fallback idea of :func:`gnr.core.gnrlocale.localize_boolean`.

    Returns ``None`` when ``format_choice`` does not look like a value map (no
    ``:`` pairs, or it contains a ``#`` mask placeholder), so callers can fall
    back to the standard dtype-based formatting. A real format string that does
    parse as a map — ``'auto:.5'``, ``'HH:mm'`` — also returns ``None``, but
    only because no value equals one of its keys and it declares no wildcard.

    :class:`LocalizedWrapper` maps any ``str`` value whatever its dtype, while
    the client reaches the map only inside ``format_T``: the two sides agree
    today for the same accidental reason, no ``P`` format of this shape ever
    matching a value.

    A label may carry the ``%s`` token of the ``mask`` column to keep the raw
    value visible, which is what makes a ``*`` wildcard usable without losing
    the codes it collapses.

    >>> valueMapFormat('A:Approvato,R:Respinto,*:In esame', 'A')
    'Approvato'
    >>> valueMapFormat('A:Approvato,R:Respinto,*:In esame', 'Z')
    'In esame'
    >>> valueMapFormat('A:Approvato,R:Respinto,*:Altro [%s]', 'Z')
    'Altro [Z]'
    >>> valueMapFormat('A:Approvato,R:Respinto', 'Z') is None
    True
    """
    if not format_choice or '#' in format_choice or ':' not in format_choice:
        return None
    valuemap = {}
    lastkey = None
    for chunk in format_choice.split(','):
        if ':' not in chunk:
            if lastkey is None:
                return None
            # a label may contain the separator: rejoin what the split took apart
            valuemap[lastkey] = '%s,%s' % (valuemap[lastkey], chunk)
            continue
        key, _, label = chunk.partition(':')
        key = key.strip()
        if not key:
            return None
        valuemap[key] = label.strip()
        lastkey = key
    label = valuemap[value] if value in valuemap else valuemap.get(VALUEMAP_WILDCARD)
    if label is None:
        return None
    return label.replace('%s', value)

class LocalizedWrapper(object):
    """Missin doc"""
    def __init__(self,data, locale=None,templates=None, formats=None,
                 masks=None,editcols=None,df_templates=None,dtypes=None,
                 localizer=None,urlformatter=None,noneIsBlank=None,emptyMode=None):
        self.data=data
        self.locale=locale
        self.formats=formats or dict()
        self.masks = masks or dict()
        self.editcols = editcols or dict()
        self.df_templates = df_templates or dict()
        self.templates=templates
        self.noneIsBlank=noneIsBlank
        self.isBag = hasattr(self.data, '_htraverse')
        self.localizer = localizer
        self.urlformatter = urlformatter
        self.dtypes = dtypes or dict()
        self.emptyMode=emptyMode

    def __getitem__(self,k):
        as_name = k.replace('@','_').replace('.','_')
        if '^' in k:
            k = k.split('^')
            as_name = k[1]
            k = k[0]
        value = self.data[k if k in self.data else as_name]
        format_choice = None
        mask = None
        formattedValue = None
        caption = ''
        if self.noneIsBlank and value is None:
            value= ''
        if self.isBag:
            if hasattr(value, '_htraverse'):
                templatename =  k.replace('.','_')
                templateNode = self.templates.getNode(templatename) if self.templates else None
                # an empty summary template (e.g. the default 'base') leaves the generic formatting
                df_template = self.data[self.df_templates[as_name]] if as_name in self.df_templates else None
                if templateNode:
                    template = templateNode.value
                    joiner = templateNode.getAttr('joiner','')
                    result = []
                    for v in list(value.values()):
                        result.append(templateReplace(template,v, locale=self.locale,
                                                      formats=self.formats,masks=self.masks,editcols=self.editcols,dtypes=self.dtypes, noneIsBlank=self.noneIsBlank))
                    return joiner.join(result)
                elif df_template:
                    result = templateReplace(df_template,value,locale=self.locale,
                                             formats=self.formats,masks=self.masks,
                                             editcols=self.editcols,dtypes=self.dtypes,
                                             noneIsBlank=self.noneIsBlank)
                    empty=templateReplace(df_template,value,locale=self.locale,
                                          formats=self.formats,editcols=self.editcols,
                                          masks=self.masks, dtypes=self.dtypes,
                                          noneIsBlank=self.noneIsBlank,emptyMode=True)
                    return result if result!=empty else ''
                else:
                    return value.getFormattedValue(joiner='<br/>')
            else:
                valueNode = self.data.getNode(k)
                if valueNode:
                    value = valueNode.attr.get('_displayedValue') or value
                    formattedValue = valueNode.attr.get('_formattedValue')
            attrs = self.data.getAttr(k) or dict()
            format_choice = attrs.get('format')
            mask = attrs.get('mask')
            caption = attrs.get('name_long','')
        format_choice = self.formats.get(as_name) or format_choice
        mask = self.masks.get(as_name) or mask
        mapped_value = valueMapFormat(format_choice, value) if isinstance(value, str) else None
        dtype = self.dtypes.get(as_name)
        if mapped_value is None:
            if dtype =='P' and value and not value.startswith('data:') and self.urlformatter:
                value = self.urlformatter(value)
            if (isinstance(value,str)) and dtype:
                value = '%s::%s' %(value,dtype)
        if mask and '#' in mask:
            caption = self.localizer.translate(caption) if self.localizer else caption.replace('!!','')
            mask = mask.replace('#',caption)
        elif not format_choice and formattedValue:
            value = formattedValue
        if mapped_value is not None:
            # the mask wraps the mapped label as gnrformatter.asText does on the client;
            # .replace, not %, because a label or a mask can carry a bare %
            value = mask.replace('%s', mapped_value) if mask else mapped_value
        else:
            value = toText(value,locale=self.locale, format=format_choice,mask=mask)
        return value if not self.emptyMode else ''


class SubtemplateMapWrapper(object):
    def __init__(self,data,templates=None, locale=None):
        self.data=data
        self.templates=templates
        self.locale=locale
        
    def __getitem__(self,k):
        value= self.data[k]
        if value is None:
            value= ''
        if hasattr(value, '_htraverse'):
            templateNode = self.templates.getNode(k)
            if templateNode:
                template = templateNode.value
                joiner = templateNode.getAttr('joiner','')
                result = []
                for k,v in list(value.items()):
                    result.append(templateReplace(template,v, locale=self.locale))
                value = joiner.join(result)
        return value

class JsonEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime.date):
            return '%04i/%02i/%02i'%(obj.year,obj.month,obj.day)
        if isinstance(obj, Decimal):
            return str(obj)
        try:
            result = json.JSONEncoder.default(self, obj)
        except Exception:
            result = '*not JSON serializable*'
        return result


class JsonEncoderJS(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime.time):
            return '%s::H' %str(obj)

        elif isinstance(obj, Decimal):
            return str(obj)
        elif isinstance(obj, datetime.datetime):
            return '%s::DH' %str(obj)
        elif isinstance(obj, datetime.date):
            return '%s::D' %str(obj)
        return json.JSONEncoder.default(self, obj)

class JSONTypedEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime.time):
            return '%s::H' %str(obj)
        elif isinstance(obj, Decimal):
            return f'{str(obj)}::N'
        elif isinstance(obj, datetime.datetime):
            return '%s::DH' %str(obj)
        elif isinstance(obj, datetime.date):
            return '%s::D' %str(obj)
        return json.JSONEncoder.default(self, obj)
    
class JSONTypedDecoder(json.JSONDecoder):
    def __init__(self, **kwargs):
        kwargs["object_pairs_hook"] = self.object_pairs_hook
        super().__init__(**kwargs)
        
    @property
    def gnrclasscatalog(self):
        if not hasattr(self,'_gnrclasscatalog'):
            # runtime import needed to avoid partial import errors
            from gnr.core.gnrclasses import GnrClassCatalog
            self._gnrclasscatalog = GnrClassCatalog()
        return self._gnrclasscatalog

    def object_pairs_hook(self, kv):
        logger.debug('inside object_hook %s',kv)
        return kv



REGEX_WRDSPLIT = re.compile(r'\W+')
BASE_ENCODE = {'/2': '01',
               '/8': '012345678',
               '/16': '0123456789ABCDEF',
               '/32': '0123456789ABCDEFGHLMNPQRSTUVWXYZ',
               '/36': '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
}

def getUntil(myString, chunk, returnOriginal=False):
    """Search in a string a chunk: if it is present, return all the characters before this chunk.
    If not, return an empty string (or the original one, if returnOriginal is ``True``).

    :param myString: the string to be checked
    :param chunk: substring that bounds the result string
    :param returnOriginal: if ``True``, return the entire string if the chunk is not present in the string.
                           Default value is ``False``.
    :returns: a string until a given chunk

    >>> getUntil('teststring', 'st')
    'te'
    >>> getUntil('teststring', 'te')
    ''
    >>> getUntil('teststring', 'co')
    ''
    >>> getUntil('teststring', 'co', returnOriginal=True)
    'teststring'
    """
    p = myString.find(chunk)
    if p > -1:
        return myString[0:p]
    else:
        if returnOriginal:
            return myString
        else:
            return ''

def getUntilLast(myString, chunk):
    """Return a string until last occurence of a given chunk

    :param myString: the string to be checked
    :param chunk: substring that bounds the result string
    :returns: a string until last occurence of a given chunk

    >>> getUntilLast('teststring', 'st')
    'test'
    >>> getUntilLast('teststring', 'te')
    ''
    >>> getUntilLast('teststring', 'co')
    ''
    """
    p = myString.rfind(chunk)
    if p > -1:
        return myString[0:p]
    else:
        return ''

def getFrom(myString, chunk):
    """Return a string after a given chunk

    :param myString: the string to be checked
    :param chunk: substring that bounds the result string
    :returns: a string after a given chunk

    >>> getFrom('teststring', 'st')
    'string'
    >>> getFrom('teststring', 'te')
    'ststring'
    >>> getFrom('teststring', 'co')
    ''
    """
    p = myString.find(chunk)
    if p > -1:
        return myString[p + len(chunk):]
    else:
        return ''

def getFromLast(myString, chunk):
    """Return a string after the last occurence of a given chunk.

    :param myString: the string to be checked
    :param chunk: substring that bounds the result string
    :returns: a string after the last occurence of a given chunk

    >>> getFromLast('teststring', 'st')
    'ring'
    >>> getFromLast('teststring', 'ng')
    ''
    >>> getFromLast('teststring', 'co')
    ''
    """
    p = myString.rfind(chunk)
    if p > -1:
        return myString[p + len(chunk):]
    else:
        return ''

def wordSplit(text):
    """Return a list that contains the words of the given ``text``

    :param text: text to be splitted
    :returns: a list that contains the words of the given text

    >>> wordSplit('hello, my dear friend')
    ['hello', 'my', 'dear', 'friend']
    """
    return REGEX_WRDSPLIT.split(text)

def splitLast(myString, chunk):
    """Return a tuple of two strings created by splitting the string at the last
    occurence of a given chunk. If the chunk is not included in the string, return
    a tuple of two strings, with ``myString`` as the first one and with an
    empty string as the second one.

    :param myString: string to be splitted
    :param chunk: substring that bounds the result string
    :returns: a tuple of two strings

    >>> splitLast('hello my dear friend', 'e')
    ('hello my dear fri', 'nd')

    >>> splitLast(a, 'w')
    ('Hello my dear friend', '')
    """
    p = myString.rfind(chunk)
    if p > -1:
        return myString[0:p], myString[p + len(chunk):]
    else:
        return myString, ''

def getBetween(myString, startChunk, endChunk):
    """Return a string between two given chunks.

    :param myString: the string to be checked
    :param startChunk: substring that bounds the result string from left
    :param endChunk: substring that bounds the result string from right

    :returns: a string between two given chunks

    >>> getBetween('teststring', 'st','in')
    'str'
    >>> getBetween('teststring', 'st','te')
    ''
    >>> getBetween('teststring', 'te','te')
    ''
    """
    p1 = myString.find(startChunk)
    if p1 < 0:
        return ''
    else:
        p2 = myString.find(endChunk, p1 + len(startChunk))
        if p2 < 0:
            return ''
        else:
            return myString[p1 + len(startChunk):p2]

def like(s1, s2, wildcard='%'):
    """Return ``True`` if ... Return ``False`` if ... TODO

    :param s1: first string
    :param s2: second string
    :wildcard: a special string. Default value is ``%``
    :returns: TODO

    >>> like('*dog*', 'adogert', '*')
    True
    >>> like('dog*', 'adogert', '*')
    False
    >>> like('*dog', '*adogert', '*')
    False
    """
    if s1.startswith('^'):
        s1 = s1[1:].upper()
        s2 = s2.upper()
    if s1 == wildcard or s1 == s2: return True
    elif not wildcard in s1: return False
    if s1.startswith(wildcard):
        if s1.endswith(wildcard): return bool(s1[1:-1] in s2)
        return bool(s2.endswith(s1[1:]))
    if s1.endswith(wildcard): return bool(s2.startswith(s1[:-1]))
    return False

def ilike(s1, s2, wildcard='%'):
    """Return ``True`` if ... Return ``False`` if ... TODO

    :param s1: first string
    :param s2: second string
    :wildcard: a special string. Default value is ``%``
    :returns: TODO
    """
    return like(s1.upper(), s2.upper(), wildcard)

def filter(item, include=None, exclude=None, wildcard='%'):
    """TODO

    :param item: TODO
    :param include: TODO.
    :param exclude: TODO.
    :param wildcard: TODO. Default value is ``%``
    :returns: TODO
    """
    if include and isinstance(include, str):
        include = include.split(',')
    if exclude and isinstance(exclude, str):
        exclude = exclude.split(',')
    if exclude:
        for excl in exclude:
            if like(excl, item, wildcard):
                return False
    if include:
        for incl in include:
            if like(incl, item, wildcard):
                return True
        return False
    return True

def regexDelete(myString, pattern):
    """Return a string obtained deleting from the given string any occurrency
    of the given pattern.

    :param myString: the string to be shortened
    :param pattern: pattern of chars that must be deleted from myString
    :returns: a string

    >>> regexDelete('When he turns the steering wheel', 'he')
    'Wn  turns t steering wel'
    """
    return re.sub(pattern, '', myString)


def flatten(myString,repchar='_'):
    return FLATTENER.sub(repchar,myString.lower())


def conditionalTemplate(myString,symbolDict=None):
    def cb(g):
        content = g.group(1)
        m = re.search("\\$([_a-zA-Z\\@][_a-zA-Z0-9\\.\\@]*)", content)
        if m and (m.group(1) in symbolDict) and (symbolDict[m.group(1)] not in (None,'')):
            return content
        return ''
    return re.sub(CONDITIONAL_PATTERN, cb,myString)


def templateReplace(myString, symbolDict=None, safeMode=False,noneIsBlank=True,locale=None,
                    formats=None,dtypes=None,masks=None,editcols=None,df_templates=None,localizer=None,
                    urlformatter=None,emptyMode=None,conditionalMode=True):
    """Allow to replace string's chunks.

    :param myString: template string or bag
    :param symbolDict: dictionary that links symbol and values. .
    :param safeMode: if ``True`` (``False``) uses the ``safe_substitute()`` (``substitute()``) Python method.
                     Default value is ``False``.
    :param noneIsBlank: TODO. Default value is ``True``

    >>> templateReplace('$foo loves $bar but she loves $aux and not $foo', {'foo':'John','bar':'Sandra','aux':'Steve'})
    'John loves Sandra but she loves Steve and not John'"""
    myString = myString or ''
    templateBag=None
    if hasattr(myString, '_htraverse'):
        templateBag = myString.deepcopy()
        myString = templateBag.pop('main')
    if not '$' in myString or not symbolDict: return myString

    if hasattr(symbolDict, '_htraverse'):
        Tpl = BagTemplate
        #if templateBag:
        #    symbolDict = SubtemplateMapWrapper(symbolDict,templateBag, locale=locale)
        #elif noneIsBlank:
        #    symbolDict=NoneIsBlankMapWrapper(symbolDict)
        #  above is replaced by LocalizedWrapper
    else:
        Tpl = Template
    if conditionalMode and '${' in myString:
        myString = conditionalTemplate(myString,symbolDict=symbolDict)
    symbolDict = LocalizedWrapper(symbolDict, locale=locale, templates=templateBag, noneIsBlank=noneIsBlank, formats=formats,dtypes=dtypes,
                                    masks=masks,editcols=editcols,
                                    df_templates=df_templates,localizer=localizer,
                                    urlformatter=urlformatter,emptyMode=emptyMode)

    if safeMode:
        return Tpl(myString).safe_substitute(symbolDict)
    else:
        return Tpl(myString).substitute(symbolDict)

def asDict(myString, itemSep=',', argSep='=', symbols=None):
    """Return a dict from a key-value like string (or an empty dict, if there is no string)

    :param myString: a string that represent a list of key-value pairs.
    :param itemSep: the separator char between each key-value pair. Default value is ``,``
    :param argSep: the separator between keys and values. Default value is ``=``
    :param symbols: a dictionary that eventually contains value for templates in myString.
                    Default value is ``False``
    :returns: a dict from a key-value like string (or an empty dict, if there is no string)

    >>> asDict('height=22, weight=73')
    {'weight': '73', 'height': '22'}

    >>> asDict('height=$myheight, weight=73', symbols={'myheight':55})
    {'weight': '73', 'height': '55'}
    """
    if not myString: return {}
    if myString.startswith('('): myString = myString[1:-1]
    result = {}
    itemList = split(myString, itemSep)
    for item in itemList:
        item = item.strip().strip(itemSep)
        key, value = split(item, argSep)

        key = key.strip()
        value = value.strip()
        if value.startswith("'"): result[key] = value.strip("'")
        elif value.startswith('"'): result[key] = value.strip('"')
        if value.startswith('(')and value.endswith(')'): result[key] = value[1:-1]
        else:
            if '$' in value: value = templateReplace(value, symbols)
            result[key] = value
    return result

def stringDict(myDict, itemSep=',', argSep='=',isSorted=False):
    """Return a string of key-value pairs taken from a dictionary.

    :param myDict: dictionary to transform in a string
    :param itemSep: the separator char between each key-value pair. Default value is ``,``
    :param argSep: the separator between keys and values. Default value is ``=``
    :returns: a string of key-value pairs taken from a dictionary

    >>> stringDict({'height':22,'width':33})
     'width=33,height=22'
    """
    keys = list(myDict.keys())
    if isSorted:
        keys = keys.sort()
    return itemSep.join([argSep.join((str(k), str(myDict[k]))) for k in keys])

def updateString(source, s, sep=','):
    """Append a new ``s`` string to the ``source`` string. The two strings are linked by
    a ``sep`` char. If there isn't ``source`` string, return the ``s`` string.

    :param source: initial string
    :param s: string to be added
    :param sep: separator string. Default value is ``,``

    >>> updateString('I drink cola', 'beer')
    'I drink cola,beer'

    >>> updateString('I drink cola', 'beer', ' and ')
    'I drink cola and beer'
    """
    if not source: return s
    splitted = split(source, sep)
    if s in splitted: return source
    return sep.join(splitted + [s])

def updateStringList(s1, s2, sep=','):
    """TODO

    :param s1: TODO
    :param s2: TODO
    :param sep: separator string. Default value is ``,``
    :returns: TODO
    """
    #what??
    l1 = set(splitAndStrip(s1))
    l2 = set(splitAndStrip(s2))
    s = set()

def unicodeTranslitterate(txt,char_mapping=None):

    char_mapping = dict(char_mapping or {u'€':u'&#128;', u"“":u'&#34;',u'–':'-',
                            u"”":u'&#34;', u"‘":u'&#39;',u"’":u'&#39;'})
    for i in range(161,255):
        replaced = chr(i)
        char_mapping[replaced] = u"&#{};".format(i)
    for to_change, replacement in char_mapping.items():
        txt = txt.replace(to_change, replacement)
    return unidecode.unidecode(txt)  

def makeSet(*args, **kwargs):
    """TODO
    """
    result = set()
    for myString in args:
        result.update(splitAndStrip(myString, sep=kwargs.get('sep', ',')))
    if not kwargs.get('keepEmpty', False):
        result.discard('')
    return result

def splitAndStrip(myString, sep=',', n=-1, fixed=0):
    """Split a string in a list of n+1 items, striping white spaces.

    :param myString: the string to be splitted
    :param sep: separation character. Default value is ``,``
    :param n: how many split operations must be done on myString. Default value is ``-1``
    :param fixed: use ``fixed`` if the resulting list must have a fixed length. Default value is ``0``

    >>> splitAndStrip('cola, beer, milk')
    ['cola', 'beer', 'milk']
    >>> splitAndStrip('cola, beer, milk', n=2)
    ['cola', 'beer, milk']
    """
    myString = myString.strip()
    lensep = len(sep)
    if lensep==1:
        myString = myString.strip(sep)
    else:
        if myString.startswith(sep):
            myString = myString[lensep:]
        if myString.endswith(sep):
            myString = myString[:-lensep]
    r = myString.split(sep, n)
    result = [x.strip() for x in r]
    delta = abs(fixed) - len(result)
    if not fixed or delta == 0:
        return result
    if delta > 0:
        dlist = [''] * delta
        if fixed > 0:
            return result + dlist
        else:
            return dlist + result
    else:
        return result[0:abs(fixed)]

def countOf(myString, srcString):
    """Return the number of the recurrence of the ``srcString`` string
    into the ``myString`` string

    :param myString: the string to be compared with ``srcString``
    :param srcString: the string to compare
    :returns: the number of the recurrence of the ``srcString`` into ``myString``

    >>> a = 'hello hello heeeello hello helo hi'
    >>> b = 'hello'
    >>> countOf(a,b)
    3
    """
    return (len(myString) - len(myString.replace(srcString, '')))//len(srcString)

def split(path, sep='.'):
    """Return a list splitting a path string at any occurrency of separation character.

    :param path: the path string to be splitted
    :param sep: separation character. Default value is ``.``

    >>> split('first.second.third')
    ['first', 'second', 'third']
    """

    if not path: return ['']
    extendedsep = sep[1:]
    sep = sep[0]
    result = []
    start = 0
    end = len(path)
    myre = re.compile(r"([^\%s\'\"\(\[\)\]]*)(?:(?P<enditem>\%s|$)|(\')|(\")|(\()|(\[)|(\))|(\]))" % (sep, sep))
    wch = []
    nextPos = start
    while start < end:
        startpos = start
        foundsep = False
        while not foundsep or wch:
            res = myre.match(path, nextPos)
            gr = res.groups()
            nextPos = res.end()
            if gr[1] == "": #End of string
                if wch: raise  ValueError("wrong level: missing :" + wch.pop())
                foundsep = True
                blockLen = res.end()

            elif not wch and gr[1] != None:
                foundsep = True
                blockLen = res.end() - 1
                if extendedsep and res.group('enditem') == sep:
                    if path[nextPos:].startswith(extendedsep):
                        nextPos = nextPos + len(extendedsep)
                    else:
                        foundsep = False
            else:
                char = gr[2] or gr[3] or gr[4] or gr[5] or gr[6] or gr[7]
                if char:
                    if char in """\'\"""": nextPos = path.index(char, nextPos) + 1
                    elif char == '(': wch.append(')')
                    elif char == '[': wch.append(']')
                    elif char in '])':
                        if char == wch[-1]: wch.pop()
                        else: raise ValueError("wrong level: missing :" + wch.pop())

        result.append(path[startpos:blockLen])
        start = nextPos
    return result

def smartjoin(mylist, on):
    """Join a list with the separator substring ``on`` escaping each occurrency
    of ``on`` within the given list

    :param mylist: the list to be joined
    :param on: separator substring
    :returns: the joined string

    >>> smartjoin(['Hello, dog', 'you', 'are', 'yellow'], ',')
    'Hello\\, dog,you,are,yellow'
    """
    escape = "\\" + on
    return on.join([x.replace(on, escape) for x in mylist])

def smartsplit(path, on):
    """Split the string ``path`` with the separator substring ``on`` ignoring the
    escaped separator chars

    :param path: the path to be splitted
    :param on: separator substring
    """

    escape = "\\" + on
    if escape in path:
        path = path.replace(escape, chr(1))
        pathList = path.split(on)
        pathList = [x.replace(chr(1), escape) for x in pathList]
    else:
        pathList = path.split(on)
    return pathList

def concat(s1, s2, sep='.'):
    """join two strings through the separator attribute ``sep``. If the first string is ``None``,
    return the second string.

    :param s1: the first string
    :param s2: the second string
    :param sep: separation character. Default value is ``.``
    :returns: a string with the two strings joined
    """
    if s1:
        return '%s%s%s' % (s1, sep, s2)
    else:
        return s2

def dotEsc(txt):
    """Return a text with all dot char escaped

    :param txt: the text
    :returns: the text with all dot char escaped
    """
    return txt.replace('.', '\\.')

#encoding and conversion functions


def baseEncode(number, base='/16', nChars=None):
    """Return a string that contains the given number in the specified base

    :param number: number to encode
    :param base: base of encoding. Default value is ``/16``
    :param nChar: number of characters of the result. """


    if base in BASE_ENCODE: base = BASE_ENCODE[base]
    b = len(base)
    result = []
    while (number >= 1):
        result.insert(0, base[int(math.fmod(number, b))])
        number = math.floor((number//b))

    if (len(result) > nChars): result = []
    elif (len(result) < nChars):
        for x in range(nChars - len(result)):
            result.insert(0, base[0])
    return ''.join(result)

def encode32(number, nChars=1):
    return baseEncode(number,'/32',nChars=nChars)

def encode36(number, nChars=1):
    return baseEncode(number,'/36',nChars=nChars)


def baseDecode(s, base='/16'):
    if base in BASE_ENCODE: base = BASE_ENCODE[base]
    result = 0
    n = len(base)
    for v in s:
        result = result*n + base.index(v)

    return result

def decode32(s):
    return baseDecode(s,'/32')

def decode36(s):
    return baseDecode(s,'/36')

def isOnlyAscii(s):
    return re.match('^[\x00-\x7F]+$', s) is not None

def fromIsoDate(datestring):
    """TODO

    :param datestring: TODO"""
    if datestring and datestring != '0000-00-00':
        return datetime.date(*[int(el) for el in wordSplit(datestring)])

def fromText(mystring, obj, locale=None):
    """TODO

    :param mystring: TODO
    :param obj: TODO
    :param locale: the current locale (e.g: en, en_us, it)"""
    #what?
    return parselocal(mystring, obj, locale=locale)

def toText(obj, locale=None, format=None, mask=None, encoding=None, currency=None):
    """Return a unicode string representing an object of any class

    If there are ``locale`` or ``format`` parameters Babel is used to format the value
    according to the given localization or format

    :param obj: the object to be transformed in a string
    :param locale: the current locale (e.g: en, en_us, it)
    :param format: TODO
    :param mask: TODO
    :param encoding: The multibyte character encoding you choose
    :param currency: TODO"""
    if hasattr(obj, '_htraverse') and format:
        return templateReplace(format,obj)
    if isinstance(obj, list) or isinstance(obj, tuple):
        return ','.join([toText(v) for v in obj])
        #what?
    if obj in (None,''): return u''
    if not (locale or format):
        result = str(obj)
    else:
        result = localize(obj, locale=locale, format=format, currency=currency)

    if mask:
        result = mask % result
    return result

def guessLen(dtype, locale=None, format=None, mask=None, encoding=None):
    """TODO

    :param dtype: the :ref:`datatype`
    :param locale: the current locale (e.g: en, en_us, it)
    :param format: TODO
    :param mask: TODO
    :param encoding: The multibyte character encoding you choose"""
    typeSamples = {'B': 'true', 'D': datetime.date(2005, 10, 10), 'H': datetime.time(4, 5),
                   'DH': datetime.datetime.now(),
                   'I': 1234, 'L': 48205294, 'R': 34567.67, 'serial': 123445566}
    result = 10
    if dtype in list(typeSamples.keys()):
        result = len(toText(typeSamples[dtype], format=format, mask=mask))
    return result

def boolean(obj):
    """Return ``False`` if the given ``obj`` string is one of the following values:

    * 'n'
    * 'no'
    * 'f'
    * 'false'
    * '0'

    (the ``obj`` is lowered before comparing it)

    :param obj: The given object"""
    if obj and isinstance(obj, str):
        if obj.lower() in ('n', 'no', 'f', 'false', '0'):
            obj = False
    return bool(obj)

def pickleObject(obj, zipfilename=None):
    """Return the Pickle string for the given object

    :param obj: The given object
    :param zipfilename: TODO"""
    objstr = pickle.dumps(obj)
    if zipfilename:
        objstr = zipString(objstr, zipfilename)
    return objstr

def unpickleObject(objstr, zipfilename=None):
    """Load an object from a pickle string and return it

    :param objstr: The given object string
    :param zipfilename: TODO"""
    if zipfilename:
        objstr = unzipString(objstr, zipfilename)
    return pickle.loads(objstr)

def zipString(mystring, filename):
    """Return a zip compressed version of the *mystring* string

    :param mystring: The given string
    :param filename: name of the zipped file"""
    zipresult = io.StringIO()
    zip = zipfile.ZipFile(zipresult, mode='w', compression=zipfile.ZIP_DEFLATED)
    zip.writestr(filename, mystring)
    zip.close()
    mystring = zipresult.getvalue()
    zipresult.close()
    return mystring

def unzipString(mystring, filename):
    """Extract a zip compressed string and return it

    :param mystring: the compressed string to decompress
    :param filename: the name of the unzipped file"""
    zipresult = io.StringIO(mystring)
    zip = zipfile.ZipFile(zipresult, mode='r', compression=zipfile.ZIP_DEFLATED)
    result = zip.read(filename)
    zip.close()
    zipresult.close()
    return result

def toJson(obj):
    """TODO

    :param obj: TODO"""
    #non so come testare
    return json.dumps(obj, cls=JsonEncoder)

def toJsonJS(obj):
    """TODO

    :param obj: TODO"""
    return json.dumps(obj, cls=JsonEncoderJS)

def toTypedJSON(obj):
    return json.dumps(obj, cls=JSONTypedEncoder)

def fromTypedJSON(obj):
    # runtime import needed to avoid partial import errors
    from gnr.core.gnrclasses import GnrClassCatalog
    catalog = GnrClassCatalog()
    return catalog.typedTextDeepConverter(json.loads(obj))


def toSecureJsonJS(obj, key=None):
    """TODO

    :param obj: TODO
    :param key: TODO"""
    result = json.dumps(obj, cls=JsonEncoderJS)
    if key:
        n = 0
        nmax = len(key)
        umax = len(result)
        t = nmax * umax
        for k in result:
            if n >= nmax:
                n = 0
            t = (t + (t + (ord(k) * ord(key[n]))) % umax)
            n = n + 1
        return '@%s_%s' % (str(t % 10000).zfill(4), result)
    else:
        return result

def slugify(value,sep='-'):
    """TODO

    :param value: TODO"""

    value = str(value)
    value = unicodedata.normalize('NFKD', value)#.encode('ascii', 'ignore')
    value = str(re.sub(r'[^\w\s-]', '', value).strip().lower())
    return re.sub(r'[-\s]+', sep, value)

def fromJson(obj):
    """TODO

    :param obj: TODO"""
    #non so come testare
    return json.loads(obj)

def anyWordIn(wordlist, mystring):
    """Return a list of all the elements included both in ``wordlist`` and in ``mystring``

    :param wordlist: the list of words to be searched in ``mystring``
    :param mystring: the string on which there will be executed the search"""
    return [k for k in wordlist if k in mystring]

def jsquote(str_or_unicode):
    """TODO

    :param str_or_unicode: the string to be quoted
    :returns: TODO

    >>> print jsquote('pippo')
    'pippo'
    >>> print jsquote(u'pippo')
    'pippo'"""
    return json.dumps(str_or_unicode)


def weightedLen(mystring, narrow_coeff=None, upper_coeff=None):
    """Since some characters are more narrow then others, this len consider them counting less than 1 by a coefficent
    :param mystring: string to measure
    :param narrow_coeff: the coefficent for narrow characters (default 0.5 -> narrow char is considered half)
    :param upper_coeff: the coefficent for uppercase characters that aren't narrow
        (default 1-> upper char aren't weighted by default)
    :returns: weightedLen (int)"""
    if not mystring:
        return 0
    narrow_coeff = narrow_coeff or 0.5
    upper_coeff = upper_coeff or 1
    normal=0
    narrow=0
    upper=0
    for c in mystring:
        if c in NARROW_CHARACTERS:
            narrow=narrow+1
        elif c.isupper():
            upper=upper+1
        else:
            normal=normal+1
    return math.ceil(narrow * narrow_coeff + normal + upper*upper_coeff)


def stringWidth(text, fontName='Helvetica', fontSize=10):
    """Return the width in points of *text* rendered in *fontName* at *fontSize* pt.

    Uses embedded AFM metrics from gnr.utils.fonts — no font files or external
    dependencies needed. Same signature as reportlab.pdfbase.pdfmetrics.stringWidth.
    """
    return _font_string_width(text, fontName, fontSize)


def cleanRst(text):
    """Clean RST/Markdown text for plain-text display, removing images, HTML tags,
    backslash escapes and formatting markers.

    :param text: RST or Markdown text to clean
    :returns: plain text string"""
    if not text:
        return ''
    # remove markdown inline images (including base64 data URIs): ![alt](url)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', text)
    # strip HTML tags but keep their text content
    text = re.sub(r'<[^>]+>', '', text)
    # unescape backslash-escaped markdown/RST chars e.g. \- \( \) \[ \]
    text = re.sub(r'\\(.)', r'\1', text)
    # remove bold/italic markers ** and *
    text = re.sub(r'\*+', '', text)
    # collapse excess whitespace
    text = re.sub(r'\s+', ' ', text).strip()
    return text


