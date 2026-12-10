"""Localized columns under a session language with no variant column (#2013).

A column declared ``localized=True`` gets one variant column per db language
after the first one.  Any other session language -- e.g. one taken from the
browser locale -- must read the base column, not a variant that does not
exist.
"""

import os

import pytest

from gnr.app.api_engine import ApiEngine
from gnr.app.gnrapp import GnrApp

CODE = 'LOC2013'


@pytest.fixture(scope='module')
def db(sqlite_temp_dir):
    app = GnrApp('test_invoice', db_attrs=dict(
        implementation='sqlite',
        dbname=os.path.join(sqlite_temp_dir, 'localized'),
        languages='it,en',
    ))
    db = app.db
    db.model.check(applyChanges=True)
    db.table('invc.payment_type').insert(
        dict(code=CODE, description='Base', description_en='English'))
    db.commit()
    return db


@pytest.mark.parametrize('language,expected', [
    ('fr', 'Base'),
    ('en', 'English'),
    ('EN', 'English'),
    ('it', 'Base'),
    (None, 'Base'),
])
def test_read_localized_column(db, language, expected):
    tbl = db.table('invc.payment_type')
    with db.tempEnv(current_language=language):
        assert tbl.readColumns(pkey=CODE, columns='$description') == expected
        rows = tbl.query(columns='$code,$description',
                         where='$code=:code', code=CODE).fetch()
    assert [r['description'] for r in rows] == [expected]


def test_filter_localized_column_under_unknown_language(db):
    tbl = db.table('invc.payment_type')
    with db.tempEnv(current_language='fr'):
        rows = tbl.query(columns='$code', where='$description=:d',
                         d='Base').fetch()
    assert [r['code'] for r in rows] == [CODE]


@pytest.mark.parametrize('language,expected', [
    ('EN', 'English'),
    ('en', 'English'),
    ('fr', 'Base'),
])
def test_api_query_reads_the_variant_regardless_of_case(db, language, expected):
    # the API passes its language through as received (#2025)
    result = ApiEngine(db.application).run_query(
        'invc.payment_type', columns='$code,$description',
        where='$code=:code', sqlparams=dict(code=CODE), language=language)
    assert result['error'] is None
    assert [r['description'] for r in result['rows']] == [expected]
