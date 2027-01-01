"""Differences between two Bags, shared by the two Bag implementations.

The mixins read a Bag only through its public methods. ``gnr.core.gnrbag`` imports
this module, so ``Bag`` is imported inside the methods that need it.
"""
from xml.sax.saxutils import escape as xml_escape

from gnr.core import gnrstring


def _diffSameValue(oldvalue, newvalue):
    return type(oldvalue) is type(newvalue) and oldvalue == newvalue


def _diffCopy(value):
    return value.deepcopy() if isinstance(value, BagDiff) else value


def _diffRecord(event, path, node, changed_attribute=None, oldvalue=None, newvalue=None):
    return dict(event=event, path=path, label=node.label, changed_attribute=changed_attribute,
                oldvalue=oldvalue, newvalue=newvalue, attributes=dict(node.attr))


def _diffDuplicatedLabels(oldnodes, newnodes):
    duplicated = set()
    for nodes in (oldnodes, newnodes):
        seen = set()
        for node in nodes:
            if node.label in seen:
                duplicated.add(node.label)
            seen.add(node.label)
    return duplicated


def _diffPairs(oldnodes, newnodes):
    """(old, new) index pairs; same labels matched by order of appearance, None if unmatched."""
    oldbylabel = {}
    for idx, node in enumerate(oldnodes):
        oldbylabel.setdefault(node.label, []).append(idx)
    occurrences = {}
    matched = set()
    pairs = []
    for newidx, node in enumerate(newnodes):
        occurrence = occurrences.get(node.label, 0)
        occurrences[node.label] = occurrence + 1
        candidates = oldbylabel.get(node.label, [])
        oldidx = candidates[occurrence] if occurrence < len(candidates) else None
        if oldidx is not None:
            matched.add(oldidx)
        pairs.append((oldidx, newidx))
    pairs.extend((oldidx, None) for oldidx in range(len(oldnodes)) if oldidx not in matched)
    return pairs


def _diffJoin(prefix, node, idx, duplicated):
    label = node.label
    literal = label not in duplicated and '.' not in label and '?' not in label
    segment = label if literal else '#%i' % idx
    return '%s.%s' % (prefix, segment) if prefix else segment


_DIFFHTML_STYLES = dict(
    list='list-style:none;margin:0;padding-left:1.2em',
    added='color:#1a7f37;text-decoration:none',
    removed='color:#cf222e;text-decoration:line-through',
    empty='color:#8c959f',
    attributes='color:#57606a;font-size:.9em')


def _diffHtmlValue(value, locale):
    if isinstance(value, BagDiff):
        items = ''.join('<li>%s: %s</li>' % (xml_escape(node.label),
                                             _diffHtmlValue(node.getValue('static'), locale))
                        for node in value)
        return '<ul style="%s">%s</ul>' % (_DIFFHTML_STYLES['list'], items)
    text = gnrstring.toText(value, locale=locale)
    if not text:
        return '<span style="%s">&mdash;</span>' % _DIFFHTML_STYLES['empty']
    return xml_escape(text)


def _diffHtmlChange(oldvalue, newvalue, locale):
    oldtext = _diffHtmlValue(oldvalue, locale)
    newtext = _diffHtmlValue(newvalue, locale)
    if oldtext == newtext:
        oldtext = '%s (%s)' % (oldtext, type(oldvalue).__name__)
        newtext = '%s (%s)' % (newtext, type(newvalue).__name__)
    return '<del style="%s">%s</del> &rarr; <ins style="%s">%s</ins>' % (
        _DIFFHTML_STYLES['removed'], oldtext, _DIFFHTML_STYLES['added'], newtext)


def _diffHtmlTree(tree, locale):
    items = []
    for node in tree:
        attr = node.attr
        event = attr.get('event')
        value = node.getValue('static')
        label = xml_escape(node.label)
        segment = attr['path'].rsplit('.', 1)[-1]
        if segment.startswith('#'):
            label = '%s %s' % (label, segment)
        if event in ('added', 'removed'):
            content = value if isinstance(value, BagDiff) else attr.get(
                'newvalue' if event == 'added' else 'oldvalue')
            items.append('<li style="%s">%s %s: %s</li>' % (
                _DIFFHTML_STYLES[event], '+' if event == 'added' else '&minus;', label,
                _diffHtmlValue(content, locale)))
            continue
        line = label
        if 'oldvalue' in attr or 'newvalue' in attr:
            line += ': %s' % _diffHtmlChange(attr.get('oldvalue'), attr.get('newvalue'), locale)
        names = attr.get('changed_attributes')
        if names:
            line += ' <span style="%s">[%s]</span>' % (_DIFFHTML_STYLES['attributes'], '; '.join(
                '%s: %s' % (xml_escape(name), _diffHtmlChange(attr.get('old_%s' % name),
                                                              attr.get('new_%s' % name), locale))
                for name in names.split(',')))
        if isinstance(value, BagDiff):
            line += _diffHtmlTree(value, locale)
        items.append('<li>%s</li>' % line)
    return '<ul style="%s">%s</ul>' % (_DIFFHTML_STYLES['list'], ''.join(items))


class BagNodeDiff(object):
    """Mixin with the difference methods of a BagNode."""

    def diff(self, other, path=None, otherpath=None):
        """The changes from this node to ``other``, as records like those of :meth:`Bag.diff`.

        :param other: the BagNode to compare with
        :param path: the path of this node in the records, default its label
        :param otherpath: the path of ``other`` in the records, default ``path``"""
        return self._diff(other, path=path, otherpath=otherpath)[0]

    def _diff(self, other, path=None, otherpath=None):
        path = path or self.label
        otherpath = otherpath or path
        records = []
        treeattr = dict(path=otherpath)
        changed_attributes = []
        for name in list(self.attr) + [name for name in other.attr if name not in self.attr]:
            oldvalue = self.attr.get(name)
            newvalue = other.attr.get(name)
            if name in self.attr and name in other.attr and _diffSameValue(oldvalue, newvalue):
                continue
            records.append(_diffRecord('changed', otherpath, other, changed_attribute=name,
                                       oldvalue=oldvalue, newvalue=newvalue))
            changed_attributes.append(name)
            treeattr['old_%s' % name] = oldvalue
            treeattr['new_%s' % name] = newvalue
        if changed_attributes:
            treeattr['event'] = 'changed'
            treeattr['changed_attributes'] = ','.join(changed_attributes)
        subtree = None
        oldvalue = self.getValue('static')
        newvalue = other.getValue('static')
        if isinstance(oldvalue, BagDiff) and isinstance(newvalue, BagDiff):
            childrecords, subtree = oldvalue._diff(newvalue, path=path, otherpath=otherpath)
            records.extend(childrecords)
        elif not _diffSameValue(oldvalue, newvalue):
            oldvalue = _diffCopy(oldvalue)
            newvalue = _diffCopy(newvalue)
            records.append(_diffRecord('changed', otherpath, other,
                                       oldvalue=oldvalue, newvalue=newvalue))
            treeattr.update(event='changed', oldvalue=oldvalue, newvalue=newvalue)
        if not records:
            return records, None
        return records, (subtree or None, treeattr)


class BagDiff(object):
    """Mixin with the difference methods of a Bag."""

    def diff(self, other):
        """The changes from this Bag to ``other``, matching nodes by label at every level.

        Nodes with the same label at the same level are matched by order of appearance.
        In a path, a label that appears more than once among its siblings, on either side,
        or that contains '.' or '?', is written as the node position ``#n``: the path
        resolves with ``bag[path]`` on ``other`` for added and changed records, on this
        Bag for removed ones.

        :param other: the Bag to compare with; None counts as an empty Bag
        :returns: a list of dicts with keys ``event`` ('added', 'removed' or 'changed'),
                  ``path``, ``label``, ``changed_attribute`` (the attribute name for an
                  attribute change, None otherwise), ``oldvalue``, ``newvalue`` and
                  ``attributes`` (the node attributes, taken from ``other`` except for
                  removed nodes). An added or removed node is one record, also when its
                  value is a Bag; values keep their type, Bag values are copied."""
        return self._diff(other)[0]

    def getDiffBag(self, other):
        """The changes from this Bag to ``other`` as a tree, for display.

        Every node touched by a change keeps its label and its place. Its attributes are
        ``path`` (as in :meth:`diff`), ``event`` when the node itself was added, removed
        or changed, ``oldvalue`` and ``newvalue`` for a changed value or an added or
        removed leaf, ``changed_attributes`` (comma separated) with ``old_<name>`` and
        ``new_<name>`` for each changed attribute. Its value is the tree of the changes
        below it, or the whole Bag of an added or removed node.

        :param other: the Bag to compare with; None counts as an empty Bag"""
        return self._diff(other)[1]

    def diffHtml(self, other, locale=None):
        """The changes from this Bag to ``other`` as an html fragment for a human reader.

        A nested list following the tree of :meth:`getDiffBag`: added nodes in green,
        removed nodes in red struck through, changed values and attributes as old → new;
        when old and new read the same, their types are shown. Styles are inline, so the
        fragment reads the same in a page, a print or an email.

        :param other: the Bag to compare with; None counts as an empty Bag
        :param locale: formats dates and numbers for this locale, as ``gnrstring.toText``
        :returns: the html string, empty when nothing changed"""
        tree = self.getDiffBag(other)
        return _diffHtmlTree(tree, locale) if len(tree) else ''

    def _diff(self, other, path=None, otherpath=None):
        from gnr.core.gnrbag import Bag

        if other is None:
            other = Bag()
        if not isinstance(other, BagDiff):
            raise TypeError('Bag.diff needs a Bag, not %s' % type(other).__name__)
        records = []
        tree = Bag()
        oldnodes = self.getNodes()
        newnodes = other.getNodes()
        duplicated = _diffDuplicatedLabels(oldnodes, newnodes)
        for oldidx, newidx in _diffPairs(oldnodes, newnodes):
            if oldidx is None or newidx is None:
                if oldidx is None:
                    event, side, node = 'added', 'newvalue', newnodes[newidx]
                    nodepath = _diffJoin(otherpath, node, newidx, duplicated)
                else:
                    event, side, node = 'removed', 'oldvalue', oldnodes[oldidx]
                    nodepath = _diffJoin(path, node, oldidx, duplicated)
                value = _diffCopy(node.getValue('static'))
                records.append(_diffRecord(event, nodepath, node, **{side: value}))
                treeattr = dict(path=nodepath, event=event)
                if not isinstance(value, BagDiff):
                    treeattr[side] = value
                    value = None
                tree.addItem([node.label], value, _attributes=treeattr)
                continue
            oldnode = oldnodes[oldidx]
            newnode = newnodes[newidx]
            noderecords, treenode = oldnode._diff(
                newnode, path=_diffJoin(path, oldnode, oldidx, duplicated),
                otherpath=_diffJoin(otherpath, newnode, newidx, duplicated))
            if treenode:
                records.extend(noderecords)
                tree.addItem([newnode.label], treenode[0], _attributes=treenode[1])
        return records, tree
