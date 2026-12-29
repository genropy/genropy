#!/usr/bin/python
# -*- coding: utf-8 -*-

import html

from gnr.web.gnrbaseclasses import BaseComponent
from gnr.web.gnrwebstruct import struct_method
from gnr.core.gnrdecorator import public_method
from gnr.core.gnrbag import Bag

EVENT_KINDS = dict(I='!![en]Inserted', U='!![en]Modified', D='!![en]Deleted', A='!![en]Initial state')


class AuditHistory(BaseComponent):
    py_requires = 'gnrcomponents/framegrid:FrameGrid'
    css_requires = 'audit_components'

    @struct_method
    def audit_historyPalette(self, pane, paletteCode=None, **kwargs):
        """The history of the form record: the events of ``audit.event`` in a grid, the selected one in detail.

        The ``dockButton_*`` parameters reach the button: ``dockButton_label`` with
        ``dockButton_showLabel=True`` writes its label beside the icon."""
        if not self.audit_historyAllowed():
            return
        kwargs.setdefault('dockButton_iconClass', 'iconbox audit_history')
        palette = pane.palettePane(paletteCode=paletteCode, title='!![en]Record History',
                                   width='880px', max_width='96vw', height='560px', **kwargs)
        bc = palette.borderContainer(_anchor=True)
        bc.dataRpc('.history', self.audit_recordHistory, tbl='=#FORM.controller.table',
                   pkey='=#FORM.pkey', _loaded='^#FORM.controller.loaded',
                   _saved='^#FORM.controller.saved', _delay=100,
                   _if='pkey && pkey!="*newrecord*"', _else='SET .history = null;')
        bc.dataController("""var row = selected && history ? history.getItem(selected) : null;
                             SET .detail = row ? row.deepCopy() : null;""",
                          selected='^.selected', history='^.history')
        bc.contentPane(region='left', width='54%', splitter=True).bagGrid(
            frameCode='%s_events' % paletteCode, datapath='.events', storepath='#ANCHOR.history',
            struct=self.audit_eventStruct, grid_selected_key='#ANCHOR.selected',
            slots='5,searchOn,*', addrow=False, delrow=False, batchAssign=False,
            gridEditor=False)
        self.audit_detailPane(bc)

    @struct_method
    def audit_tableHistoryPalette(self, pane, paletteCode=None, table=None, **kwargs):
        """The history of a whole table: a TH on its events of ``audit.event``, the selected one in detail."""
        if not self.audit_historyAllowed():
            return
        palette = pane.palettePane(paletteCode=paletteCode, title='!![en]Table History',
                                   dockButton_iconClass='iconbox audit_history',
                                   width='1080px', max_width='96vw', height='600px', **kwargs)
        bc = palette.borderContainer(_anchor=True)
        thCode = '%s_th' % paletteCode
        bc.contentPane(region='left', width='63%', splitter=True).plainTableHandler(
            table='audit.event', nodeId=thCode, datapath='.th', viewResource='ViewTableHistory',
            condition='$tbl=:tbl', condition_tbl=table, virtualStore=False, configurable=False,
            extendedQuery=True, view_store__onStart=True)
        bc.dataRpc('.detail', self.audit_eventDetail, event_id='^.th.view.grid.selectedId',
                   _if='event_id', _else='SET .detail = null;')
        self.audit_detailPane(bc)

    def audit_detailPane(self, bc):
        detail = bc.contentPane(region='center', datapath='.detail', _class='audit_detail_pane')
        title = detail.div(_class='audit_detail_title')
        title.span('^.ts', dtype='DHZ', format='d MMMM yyyy|HH:mm')
        title.span('^.title', margin_left='6px')
        detail.div('!![en]You are not allowed to read the content of this record: the history shows only who changed it and when',
                   _class='audit_detail_reserved', hidden='^.reserved?=!#v')
        detail.div('!![en]Deleted record: the state before the deletion', _class='audit_detail_deleted',
                   hidden='^.op?=#v!="D"')
        changes = detail.div(hidden='^.changes_html?=!#v')
        changes.div('!![en]Changed fields', _class='audit_detail_section')
        changes.div('^.changes_html', _class='audit_changes')
        detail.div('!![en]Record', _class='audit_detail_section', hidden='^.state_html?=!#v')
        detail.div('^.state_html', _class='audit_kv')

    def audit_eventStruct(self, struct):
        r = struct.view().rows()
        r.cell('version', name='V', dtype='L', width='2em')
        r.cell('ts', name='!![en]Date', dtype='DH', width='9em', filterField=True)
        r.cell('kind', name='!![en]Event', width='6.5em', filterField=True)
        r.cell('username', name='!![en]User', width='7em', filterField=True)
        r.cell('changes', name='!![en]Changed fields', width='11em', filterField=True, filterField_aggr=', ')
        r.cell('key', hidden=True)

    @public_method
    def audit_recordHistory(self, tbl=None, pkey=None):
        """The events of a record as grid rows, with the detail of each one."""
        self.audit_checkHistoryAllowed('audit_recordHistory')
        result = Bag()
        for row in self.audit_eventRows(tbl, pkey):
            result.setItem(row['key'], row)
        return result

    @public_method
    def audit_eventDetail(self, event_id=None):
        """The detail of one event, as in the record history."""
        self.audit_checkHistoryAllowed('audit_eventDetail')
        event = self.db.table('audit.event').record(event_id, mode='dict')
        for row in self.audit_eventRows(event['tbl'], event['record_pkey']):
            if row['event_id'] == event['event_id']:
                return row

    def audit_historyAllowed(self):
        return self.application.packages['audit'].historyAllowed(self.userTags)

    def audit_checkHistoryAllowed(self, method):
        if not self.audit_historyAllowed():
            raise self.exception('user_not_allowed', method=method)

    def audit_eventRows(self, tbl, pkey):
        """The events of a record as grid rows with their detail.

        An insert or initial state shows the whole record; an update lists its
        changed fields, before and after, and highlights them in the record at
        that version; a delete shows the record as it was before the deletion.
        Of a record the user may not read, only who changed it and when."""
        eventtbl = self.db.table('audit.event')
        with self.application.packages['audit'].historyOpened():
            events = eventtbl.recordHistory(tbl, pkey)
            if not eventtbl.readablePkeys(tbl, [pkey]):
                return [self.audit_eventRow(event, reserved=True) for event in events]
            return [self.audit_eventRow(event, **display)
                    for event, display in zip(events, eventtbl.displayEvents(tbl, events))]

    def audit_eventRow(self, event, changes=None, state=None, reserved=False):
        version = str(event['version'])
        if event['expected_version'] is not None:
            version = '%s (%s %s)' % (version, self._('!![en]expected'), event['expected_version'])
        kind = self._(EVENT_KINDS[event['op']])
        labels = [label for label, before, after in changes or []]
        return Bag(dict(
            key='v_%s' % event['event_id'], event_id=event['event_id'], ts=event['ts'], op=event['op'],
            kind=kind, version=event['version'], username=event['username'], reserved=reserved,
            changes=', '.join(labels), title='· %s · v%s · %s' % (kind, version, event['username'] or ''),
            changes_html=self.audit_changesHtml(changes) if changes else '',
            state_html=self.audit_stateHtml(state, labels) if state else ''))

    def audit_changesHtml(self, changes):
        header = ''.join('<div class="audit_changes_header">%s</div>' % self._(caption)
                         for caption in ('!![en]Field', '!![en]Before', '!![en]After'))
        return header + ''.join(
            '<div class="audit_kv_label">%s</div><div class="audit_kv_value">%s</div>'
            '<div class="audit_kv_value audit_kv_changed">%s</div>' % tuple(html.escape(text) for text in line)
            for line in changes)

    def audit_stateHtml(self, state, changed):
        return ''.join('<div class="audit_kv_label">%s</div><div class="audit_kv_value%s">%s</div>'
                       % (html.escape(label), ' audit_kv_changed' if label in changed else '', html.escape(value))
                       for label, value in state)
