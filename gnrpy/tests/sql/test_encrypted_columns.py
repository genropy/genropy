"""Tests for encrypted columns feature (issue #747).

Tests cover:
1. Encryptor — encrypt/decrypt/verify for all three modes (R, Q, X)
2. Column model — encrypted attribute and normalization
3. prepareRecordData — encryption on write
4. decrypt_row — decryption on read
5. Integration with test_invoice DB (customer table with encrypted columns)
"""

import pytest

from gnr.core.gnrcrypto import Encryptor
from gnr.sql.gnrsqldata.compiler import SqlCompiledQuery

from core.common import BaseGnrTest

TEST_ENCRYPTION_KEY = 'gnr_test_encryption_key_747'


@pytest.fixture(scope='module')
def enc_db(db_sqlite):
    """Ensure the db_sqlite fixture has encryption configured."""
    db_sqlite.encryption_key = TEST_ENCRYPTION_KEY
    if hasattr(db_sqlite, '_encryptor'):
        del db_sqlite._encryptor
    return db_sqlite


def setup_module(module):
    """Configure genro environment for GnrApp-based fixtures."""
    BaseGnrTest.setup_class()


def teardown_module(module):
    BaseGnrTest.teardown_class()


# ---------------------------------------------------------------------------
#  Shared implementation and historical import path


def test_shared_encryptor():
    from genro_toolbox.crypto import Encryptor as SharedEncryptor
    assert Encryptor is SharedEncryptor


class TestCompiledQueryEncryptedColumns:
    """encryptedColumns dict on SqlCompiledQuery."""

    def test_initial_empty(self):
        cpl = SqlCompiledQuery('test_table')
        assert cpl.encryptedColumns == {}


# ---------------------------------------------------------------------------
#  3. Integration tests with test_invoice DB (SQLite)
# ---------------------------------------------------------------------------

class TestEncryptedColumnsSqlite:
    """End-to-end encrypted columns on customer table (SQLite)."""

    def _insert_encrypted_customer(self, enc_db):
        """Insert a customer with encrypted fields and return the pkey."""
        tbl = enc_db.table('invc.customer')
        rec = dict(
            id=tbl.newPkeyValue(),
            account_name='Encrypted Test Customer',
            customer_type_code='RES',
            payment_type_code='BANK',
            state='NSW',
            bank_account='IT60X0542811101000000123456',
            registration_id='REG-2024-00042',
            access_token='tok_live_secret_9876',
        )
        tbl.insert(rec)
        enc_db.commit()
        return rec['id']

    def test_insert_and_fetch_decrypted(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        rows = tbl.query(
            columns='$account_name, $bank_account, $registration_id, $access_token',
            where='$id = :pk', pk=pkey,
        ).fetch()
        assert len(rows) == 1
        row = rows[0]
        assert row['account_name'] == 'Encrypted Test Customer'
        assert row['bank_account'] == 'IT60X0542811101000000123456'
        assert row['registration_id'] == 'REG-2024-00042'
        assert row['access_token'] is None  # mode X: not reversible

    def test_raw_db_stores_encrypted(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        raw_conn = enc_db.adapter.connect()
        raw_conn.row_factory = None
        raw_cur = raw_conn.cursor()
        raw_cur.execute(
            'SELECT bank_account, registration_id, access_token '
            'FROM invc_customer WHERE id = ?',
            (pkey,),
        )
        row = raw_cur.fetchone()
        raw_cur.close()
        assert row[0].startswith('$R$')
        assert row[1].startswith('$Q$')
        assert row[2].startswith('$X$')

    def test_mode_q_searchable_with_encrypt(self, enc_db):
        self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        encryptor = enc_db.encryptor
        encrypted_reg = encryptor.encrypt('REG-2024-00042', 'Q')
        rows = tbl.query(
            columns='$account_name',
            where='$registration_id = :reg', reg=encrypted_reg,
        ).fetch()
        assert len(rows) >= 1
        assert any(r['account_name'] == 'Encrypted Test Customer' for r in rows)

    def test_mode_x_verify(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        raw_conn = enc_db.adapter.connect()
        raw_conn.row_factory = None
        raw_cur = raw_conn.cursor()
        raw_cur.execute(
            'SELECT access_token FROM invc_customer WHERE id = ?',
            (pkey,),
        )
        stored = raw_cur.fetchone()[0]
        raw_cur.close()
        assert enc_db.encryptor.verify('tok_live_secret_9876', stored)
        assert not enc_db.encryptor.verify('wrong', stored)

    def test_record_output_bag(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        record = tbl.record(pkey).output('bag')
        assert record['bank_account'] == 'IT60X0542811101000000123456'
        assert record['registration_id'] == 'REG-2024-00042'
        assert record['access_token'] is None

    def test_record_output_dict(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        record = tbl.record(pkey).output('dict')
        assert record['bank_account'] == 'IT60X0542811101000000123456'
        assert record['registration_id'] == 'REG-2024-00042'

    def test_update_preserves_encryption(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        rec = tbl.record(pkey).output('dict')
        rec['bank_account'] = 'DE89370400440532013000'
        tbl.update(rec)
        enc_db.commit()
        raw_conn = enc_db.adapter.connect()
        raw_conn.row_factory = None
        raw_cur = raw_conn.cursor()
        raw_cur.execute(
            'SELECT bank_account FROM invc_customer WHERE id = ?',
            (pkey,),
        )
        raw = raw_cur.fetchone()[0]
        raw_cur.close()
        assert raw.startswith('$R$')
        reloaded = tbl.record(pkey).output('dict')
        assert reloaded['bank_account'] == 'DE89370400440532013000'

    def test_null_values_preserved(self, enc_db):
        tbl = enc_db.table('invc.customer')
        rec = dict(
            id=tbl.newPkeyValue(),
            account_name='Null Encrypted Test',
            customer_type_code='RES',
            payment_type_code='BANK',
            state='NSW',
            bank_account=None,
            registration_id=None,
            access_token=None,
        )
        tbl.insert(rec)
        enc_db.commit()
        reloaded = tbl.record(rec['id']).output('dict')
        assert reloaded['bank_account'] is None
        assert reloaded['registration_id'] is None
        assert reloaded['access_token'] is None

    def test_selection_output_decrypts(self, enc_db):
        pkey = self._insert_encrypted_customer(enc_db)
        tbl = enc_db.table('invc.customer')
        sel = tbl.query(
            columns='$account_name, $bank_account, $registration_id',
            where='$id = :pk', pk=pkey,
        ).selection()
        data = sel.output('dictlist')
        assert len(data) >= 1
        row = data[0]
        assert row['bank_account'] == 'IT60X0542811101000000123456'
        assert row['registration_id'] == 'REG-2024-00042'

    def test_column_model_attributes(self, enc_db):
        col_bank = enc_db.model.column('invc.customer.bank_account')
        col_reg = enc_db.model.column('invc.customer.registration_id')
        col_tok = enc_db.model.column('invc.customer.access_token')
        col_name = enc_db.model.column('invc.customer.account_name')
        assert col_bank.encrypted == 'R'
        assert col_reg.encrypted == 'Q'
        assert col_tok.encrypted == 'X'
        assert col_name.encrypted is None
