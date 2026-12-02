import dotenv_switch.auto

from datetime import datetime, timedelta
import re

import pytest

from experts_dw import db
from experts_dw.pure_json import \
    document_exists, \
    max_change_history_inserted_date, \
    research_output_scopus_ids_since
from experts_dw.pure_json_collection_meta import \
    ChangeMeta, \
    get_collection_meta_by_local_name

change_meta_524 = ChangeMeta(api_version='524')

@pytest.fixture
def conn():
    with db.oracledb_connection() as conn:
        yield conn

def test_document_exists(conn):
    meta = get_collection_meta_by_local_name(
        conn=conn,
        api_version='524',
        local_name='person',
    )
    assert document_exists(
        conn,
        # This only works because our test db pulls from Pure prod.
        # Otherise, sometimes UUIDs are different across environments.
        uuid='b912d3db-7958-4f76-afe9-433f31f4d57e', # David Naughton
        meta=meta,
    ) is True
    assert document_exists(
        conn,
        uuid='bogus',
        meta=meta,
    ) is False

def test_max_change_history_inserted_date(conn):
    inserted_date = max_change_history_inserted_date(
        conn,
        meta=change_meta_524,
    )
    assert isinstance(inserted_date, datetime)

def test_research_output_scopus_ids_since(conn):
    meta = get_collection_meta_by_local_name(
        conn=conn,
        api_version='524',
        local_name='research_output',
    )
    scopus_ids = research_output_scopus_ids_since(
        conn,
        meta=meta,
        published_year=datetime.now().strftime('%Y'),
        created_modified_datetime=datetime.now()-timedelta(days=7),
    )
    assert len(scopus_ids) > 0
    assert isinstance(scopus_ids[0], str)
    assert re.fullmatch(r'^\d+$', scopus_ids[0])
