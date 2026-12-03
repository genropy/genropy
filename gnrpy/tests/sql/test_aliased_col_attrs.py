"""Column attributes of a selection for columns carrying an explicit alias.

Covers issue #930: ``SqlSelection.colAttrs`` had no entry for a column
written as ``<field> AS <alias>`` (as ``th_hiddencolumns`` allows), so the
column lost ``_addClass``, dtype, label, format and permission overrides.
The compiler recorded the alias already quoted by the adapter, while the
selection looks it up by the bare name of the cursor description.

Runs against the SQLite and the PostgreSQL instances of the test_invoice
project.
"""

import pytest

from core.common import BaseGnrTest


def setup_module(module):
    BaseGnrTest.setup_class()


def teardown_module(module):
    BaseGnrTest.teardown_class()


@pytest.fixture(params=['db_sqlite', 'db_pg'])
def db(request):
    """Run every test on both implementations."""
    return request.getfixturevalue(request.param)


def _col_attrs(db, columns):
    tbl = db.table('invc.customer')
    return tbl.query(columns=columns, limit=1).selection().colAttrs


@pytest.mark.parametrize('field,alias,plain_key', [
    ('$account_name', 'customer', 'account_name'),
    ('$full_address', 'address', 'full_address'),
    ('@customer_type_code.description', 'ctype', '_customer_type_code_description'),
])
def test_aliased_column_has_the_attributes_of_the_plain_one(db, field, alias, plain_key):
    plain = _col_attrs(db, field)
    aliased = _col_attrs(db, '%s AS %s' % (field, alias))
    assert plain_key not in aliased
    assert aliased[alias] == plain[plain_key]


def test_quoted_alias_is_recorded_by_its_bare_name(db):
    aliased = _col_attrs(db, '$full_address AS "address"')
    assert aliased['address']['dataType'] == 'T'
    assert aliased['address']['label'] == 'Full Address'


def test_aliased_expression_gets_no_attributes(db):
    aliased = _col_attrs(db, "$account_name,@customer_type_code.description || 'x' AS expr")
    assert 'expr' not in aliased
    assert 'account_name' in aliased
