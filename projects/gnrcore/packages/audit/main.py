#!/usr/bin/env python
# encoding: utf-8
from contextlib import contextmanager

from gnr.app.gnrdbo import GnrDboTable, GnrDboPackage


class Package(GnrDboPackage):
    def config_attributes(self):
        return dict(comment='External audit', sqlschema='audit',
                    name_short='Audit', name_long='!!External audit',
                    name_full='External audit', history_tags='auditHistory')

    def packageTags(self, root):
        root.authTag('auditHistory', description='Audit history')

    def historyAllowed(self, userTags):
        """Whether a user may read the audit history: the ``history_tags`` of the
        package, which an instance may set on its package node in instanceconfig."""
        return self.application.checkResourcePermission(self.attributes.get('history_tags'), userTags)

    @contextmanager
    def historyOpened(self):
        """Let the current page select the audit tables, closed to it otherwise: only for the
        history methods, which decide record by record what the user reads."""
        page = self.application.db.currentPage
        previous = getattr(page, 'audit_historyOpened', False)
        page.audit_historyOpened = True
        try:
            yield
        finally:
            page.audit_historyOpened = previous

    def config_db(self, pkg):
        pkg.sqlCode(sql_file='audit.sql')

    def required_packages(self):
        return ['gnrcore:sys']


class Table(GnrDboTable):

    def getPartitionCondition(self, ignorePartition=None):
        """The audit tables hold the content of every audited record: whatever a page asks,
        it selects nothing from them outside ``historyOpened``."""
        page = self.db.currentPage
        if page and not getattr(page, 'audit_historyOpened', False):
            return 'FALSE'
