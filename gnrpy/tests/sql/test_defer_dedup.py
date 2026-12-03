"""deferToCommit / deferAfterCommit deduplicate bound methods by _deferredId (issue #1992).

The queue used to key a callable on ``id(cb)``. Every ``obj.method`` access
builds a new bound-method object while the first one stays alive in the
queue, so a bound method, the common case, was queued and run once per call
instead of once per transaction.

Runs against the SQLite instance of the test_invoice project.
"""
from core.common import BaseGnrTest


def setup_module(module):
    BaseGnrTest.setup_class()


def teardown_module(module):
    BaseGnrTest.teardown_class()


class Recorder(object):
    """A target whose bound methods record every run."""

    def __init__(self):
        self.calls = []

    def notify(self, record=None):
        self.calls.append(('notify', record))

    def recalc(self, record=None):
        self.calls.append(('recalc', record))


def _open_transaction(db):
    """Run a query so that commit() finds a connection to commit."""
    db.table('adm.language').query().fetch()


def test_bound_method_runs_once_per_deferred_id(db_sqlite):
    db = db_sqlite
    recorder = Recorder()
    _open_transaction(db)
    kwargs = [db.deferToCommit(recorder.notify, record='K', _deferredId='notify_K')
              for i in range(3)]
    assert kwargs[0] is kwargs[1] is kwargs[2]
    db.commit()
    assert recorder.calls == [('notify', 'K')]


def test_bound_method_after_commit_runs_once(db_sqlite):
    db = db_sqlite
    recorder = Recorder()
    _open_transaction(db)
    for i in range(3):
        db.deferAfterCommit(recorder.notify, record='K', _deferredId='notify_K')
    db.commit()
    assert recorder.calls == [('notify', 'K')]


def test_function_runs_once_per_deferred_id(db_sqlite):
    db = db_sqlite
    calls = []

    def notify(record=None):
        calls.append(record)

    _open_transaction(db)
    for i in range(3):
        db.deferToCommit(notify, record='K', _deferredId='notify_K')
    db.commit()
    assert calls == ['K']


def test_distinct_callables_sharing_a_deferred_id_all_run(db_sqlite):
    db = db_sqlite
    first = Recorder()
    second = Recorder()
    _open_transaction(db)
    db.deferToCommit(first.notify, record='K', _deferredId='K')
    db.deferToCommit(first.recalc, record='K', _deferredId='K')
    db.deferToCommit(second.notify, record='K', _deferredId='K')
    db.commit()
    assert first.calls == [('notify', 'K'), ('recalc', 'K')]
    assert second.calls == [('notify', 'K')]
