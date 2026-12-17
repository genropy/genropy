"""Grid column filters on a virtual grid work on its frozen selection.

A virtual grid pages a selection frozen on the server. Its column filters are
applied there: getSelection freezes under the selection name the rows the
filters leave visible, so paging, sort, export and pkeys read them with no
change, and keeps the whole selection as ``<name>_cfbase`` for the next
filter and for the values of the filter popup. No query runs when a filter
changes.

The database is real (``test_invoice`` on sqlite, with its CSV data); only the
HTTP page context is a stand-in.
"""

import datetime
import os
from collections import Counter

import pytest

from core.common import BaseGnrTest
from sql.conftest import db_sqlite, sqlite_temp_dir        # noqa: F401  (fixtures)

from apphandler_legacy_common import _StandInPage

from gnr.web._gnrbasewebpage import GnrBaseWebPage
from gnr.web.gnrwebpage_proxy.apphandler import GnrWebAppHandler
from gnr.web.gnrwebpage_proxy.apphandler.get_selection import _columnFilterParts

COLUMNS = '$inv_number,$date,$total,$customer_id,$customer_state,@customer_id.account_name'


def setup_module(module):
    if not os.environ.get('GENRO_GNRFOLDER'):
        BaseGnrTest.setup_class()
        module._owns_config = True


def teardown_module(module):
    if getattr(module, '_owns_config', False):
        BaseGnrTest.teardown_class()


class _VirtualGridPage(_StandInPage):
    sourcepage_id = None
    getUserSelection = GnrBaseWebPage.getUserSelection


@pytest.fixture
def page(db_sqlite, tmp_path):                              # noqa: F811
    page = _VirtualGridPage(db_sqlite, str(tmp_path))
    page.app = GnrWebAppHandler(page)
    return page


@pytest.fixture
def invoices(page):
    return page.db.table('invc.invoice').query(columns=COLUMNS).fetch()


def _load(page, **kwargs):
    """The first query of a virtual store."""
    return page.app.getSelection(table='invc.invoice', columns=COLUMNS, selectionName='*grid',
                                 row_count=20, **kwargs)


def _filter(page, columnFilters, **kwargs):
    """What the store asks when a column filter changes: the frozen selection, by its plain name."""
    return page.app.getSelection(table='invc.invoice', columns=COLUMNS, selectionName='grid',
                                 row_count=20, columnFilters=columnFilters, **kwargs)


def _frozen(page, name='grid'):
    return page.unfreezeSelection(page.db.table('invc.invoice'), name)


def _two_states(invoices):
    return [state for state, _ in Counter(r['customer_state'] for r in invoices).most_common(2)]


def test_a_filter_freezes_the_visible_rows_under_the_selection_name(page, invoices):
    _load(page)
    states = _two_states(invoices)
    expected = [r['pkey'] for r in invoices if r['customer_state'] in states]
    rows, attrs = _filter(page, [dict(key='customer_state', values=states)])
    assert 0 < len(expected) < len(invoices)
    assert attrs['totalrows'] == len(expected)
    assert attrs['unfilteredRows'] == len(invoices)
    assert attrs['selectionName'] == 'grid' and attrs['method'] == 'app.getSelection'
    assert [r.attr['rowidx'] for r in rows] == list(range(20))
    assert sorted(_frozen(page).output('pkeylist')) == sorted(expected)
    assert sorted(page.freezedPkeys(page.db.table('invc.invoice'), 'grid')) == sorted(expected)
    assert len(_frozen(page, 'grid_cfbase')) == len(invoices)


def test_paging_and_export_read_the_visible_rows(page, invoices):
    _load(page)
    state = _two_states(invoices)[0]
    _, attrs = _filter(page, [dict(key='customer_state', values=[state])])
    chunk, _ = page.app.getSelection(table='invc.invoice', selectionName='grid',
                                     row_start=20, row_count=20, recordResolver=False)
    assert {r.attr['customer_state'] for r in chunk} == {state}
    assert [r.attr['rowidx'] for r in chunk] == list(range(20, 20 + len(chunk)))
    picked = page.getUserSelection(selectionName='grid', selectedRowidx=[0, attrs['totalrows'] - 1])
    assert [r['customer_state'] for r in picked.output('dictlist')] == [state, state]


def test_the_next_filter_starts_from_the_whole_selection(page, invoices):
    _load(page)
    first, second = _two_states(invoices)
    _filter(page, [dict(key='customer_state', values=[first])])
    _, attrs = _filter(page, [dict(key='customer_state', values=[second])])
    assert attrs['totalrows'] == len([r for r in invoices if r['customer_state'] == second])


def test_filters_on_two_columns_are_anded(page, invoices):
    _load(page)
    state = _two_states(invoices)[0]
    customer = next(r['customer_id'] for r in invoices if r['customer_state'] == state)
    _, attrs = _filter(page, [dict(key='customer_state', values=[state]),
                              dict(key='customer_id', values=[customer])])
    assert attrs['totalrows'] == len([r for r in invoices if r['customer_id'] == customer])


def test_clearing_the_filters_brings_the_whole_selection_back(page, invoices):
    _load(page)
    _filter(page, [dict(key='customer_state', values=_two_states(invoices)[:1])])
    _, attrs = _filter(page, [])
    assert attrs['totalrows'] == len(_frozen(page)) == len(invoices)
    assert 'unfilteredRows' not in attrs
    assert _frozen(page, 'grid_cfbase') is None


def test_the_sort_of_the_grid_survives_a_filter_change(page, invoices):
    _load(page)
    first, second = _two_states(invoices)
    _filter(page, [dict(key='customer_state', values=[first])], sortedBy='total:d')
    rows, _ = _filter(page, [dict(key='customer_state', values=[second])], sortedBy='total:d')
    totals = [r.attr['total'] for r in rows]
    assert totals == sorted(totals, reverse=True)


def test_a_reload_applies_the_filters_in_the_same_call(page, invoices):
    state = _two_states(invoices)[0]
    _, attrs = _load(page, columnFilters=[dict(key='customer_state', values=[state])])
    assert attrs['totalrows'] == len([r for r in invoices if r['customer_state'] == state])
    assert len(_frozen(page, 'grid_cfbase')) == len(invoices)
    _, attrs = _load(page)
    assert attrs['totalrows'] == len(invoices)
    assert _frozen(page, 'grid_cfbase') is None


def test_a_period_filters_a_date_column(page, invoices):
    _load(page)
    days = sorted(r['date'] for r in invoices)
    day_from, day_to = days[len(days) // 3], days[2 * len(days) // 3]
    period = dict(key='date', range={'from': day_from.isoformat(), 'to': day_to.isoformat()})
    _, attrs = _filter(page, [period])
    assert attrs['totalrows'] == len([d for d in days if day_from <= d <= day_to])
    _, attrs = _filter(page, [dict(period, values=[])])
    assert attrs['totalrows'] == 0


def test_a_date_value_sent_back_by_the_grid_matches_its_rows(page, invoices):
    _load(page)
    day = invoices[0]['date']
    _, attrs = _filter(page, [dict(key='date', values=[datetime.date(day.year, day.month, day.day)])])
    assert attrs['totalrows'] == len([r for r in invoices if r['date'] == day])


def test_a_number_sent_back_as_float_matches_its_decimal(page, invoices):
    _load(page)
    total = next(r['total'] for r in invoices if r['total'])
    _, attrs = _filter(page, [dict(key='total', values=[float(total)])])
    assert attrs['totalrows'] == len([r for r in invoices if r['total'] == total])


def test_the_popup_values_count_the_whole_selection(page, invoices):
    _load(page)
    _filter(page, [dict(key='customer_state', values=_two_states(invoices)[:1])])
    values = page.app.columnFilterValues(table='invc.invoice', selectionName='grid', field='customer_state')
    counts = {n.attr.get('cf_value'): n.attr['cf_count'] for n in values}
    assert counts == dict(Counter(r['customer_state'] for r in invoices))


def test_the_popup_counts_follow_the_other_columns_and_keep_the_empty_values(page, invoices):
    _load(page)
    state = _two_states(invoices)[0]
    values = page.app.columnFilterValues(table='invc.invoice', selectionName='grid', field='customer_id',
                                         caption_field='_customer_id_account_name',
                                         columnFilters=[dict(key='customer_state', values=[state])])
    items = {n.attr['cf_value']: n.attr for n in values}
    in_state = Counter(r['customer_id'] for r in invoices if r['customer_state'] == state)
    assert set(items) == {r['customer_id'] for r in invoices}
    assert {k: v['cf_count'] for k, v in items.items() if v['cf_count']} == dict(in_state)
    sample = invoices[0]
    assert items[sample['customer_id']]['cf_caption'] == sample['_customer_id_account_name']


def test_a_column_out_of_the_selection_is_refused(page):
    _load(page)
    with pytest.raises(ValueError):
        _filter(page, [dict(key='gross_total', values=[1])])
    with pytest.raises(ValueError):
        page.app.columnFilterValues(table='invc.invoice', selectionName='grid', field='gross_total')


def test_a_change_on_a_hidden_row_still_asks_for_a_reload(page, invoices):
    _load(page)
    first, second = _two_states(invoices)
    _filter(page, [dict(key='customer_state', values=[first])])
    hidden = next(r['pkey'] for r in invoices if r['customer_state'] == second)
    assert page.app.checkFreezedSelection(changelist=[dict(dbevent='D', pkey=hidden)],
                                          selectionName='grid', table='invc.invoice')


def test_the_values_of_an_aggregated_cell_are_filtered_one_by_one():
    assert _columnFilterParts('red, blue,red , ', ',') == ['red', 'blue']
    assert _columnFilterParts(' , ', ',') == [None]
    assert _columnFilterParts('red, blue', None) == ['red, blue']
