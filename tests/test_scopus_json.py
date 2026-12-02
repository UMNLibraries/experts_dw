import dotenv_switch.auto

import re

import pytest

from experts_dw import db
from experts_dw.scopus_json import \
    document_exists, \
    scopus_ids_to_download
from experts_dw.scopus_json_collection_meta import \
    get_collection_meta_by_local_name

@pytest.fixture
def conn():
    with db.oracledb_connection() as conn:
        yield conn

def test_document_exists(conn):
    abstract_meta = get_collection_meta_by_local_name(
        conn=conn,
        local_name='abstract',
    )
    assert document_exists(
        conn,
        scopus_id='85092720354',
        meta=abstract_meta,
    ) is True
    assert document_exists(
        conn,
        scopus_id='bogus',
        meta=abstract_meta,
    ) is False

    citation_meta = get_collection_meta_by_local_name(
        conn=conn,
        local_name='citation',
    )
    assert document_exists(
        conn,
        scopus_id='44949207640',
        meta=citation_meta,
    ) is True
    assert document_exists(
        conn,
        scopus_id='bogus',
        meta=citation_meta,
    ) is False

def test_scopus_ids_to_download(conn):
    abstract_meta = get_collection_meta_by_local_name(
        conn=conn,
        local_name='abstract',
    )
    scopus_ids = scopus_ids_to_download(
        conn,
        meta=abstract_meta,
    )
    # This will often be an empty list:
    assert len(scopus_ids) >= 0
    if len(scopus_ids) > 0:
        assert isinstance(scopus_ids[0], str)
        assert re.fullmatch(r'^\d+$', scopus_ids[0])
