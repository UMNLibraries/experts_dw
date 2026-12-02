import dotenv_switch.auto

import oracledb

from attrs import asdict
import pytest

from experts_dw import db
from experts_dw.scopus_json_collection_meta import \
    CollectionMeta, \
    InvalidCollectionLocalName, \
    InvalidCollectionApiName, \
    InvalidCollectionSchemaRecordName, \
    get_collection_meta_by_local_name, \
    get_collection_meta_by_api_name, \
    get_collection_meta_by_schema_record_name \

@pytest.fixture
def conn() -> oracledb.Connection:
    with db.oracledb_connection() as conn:
        yield conn

def test_get_collection_meta_by_local_name(conn):
    meta = get_collection_meta_by_local_name(
        conn=conn,
        local_name='abstract',
    )
    assert isinstance(meta, CollectionMeta)
    assert asdict(meta) == {
        'local_name': 'abstract',
        'api_name': 'abstract',
        'schema_record_name': 'abstracts-retrieval-response',
        'canonical_table_name': 'scopus_json_abstract',
        'staging_table_name': 'scopus_json_abstract_staging',
        'defunct_table_name': 'scopus_abstract_defunct',
        'to_download_table_name': 'scopus_abstract_to_download',
    } 
    with pytest.raises(InvalidCollectionLocalName):
        meta = get_collection_meta_by_local_name(
            conn=conn,
            local_name='bogus',
        )

def test_get_collection_meta_by_api_name(conn):
    meta = get_collection_meta_by_api_name(
        conn=conn,
        api_name='abstract/citations',
    )
    assert isinstance(meta, CollectionMeta)
    assert asdict(meta) == {
        'local_name': 'citation',
        'api_name': 'abstract/citations',
        'schema_record_name': 'abstract-citations-response',
        'canonical_table_name': 'scopus_json_citation',
        'staging_table_name': 'scopus_json_citation_staging',
        'defunct_table_name': 'scopus_citation_defunct',
        'to_download_table_name': 'scopus_citation_to_download',
    }
    with pytest.raises(InvalidCollectionApiName):
        meta = get_collection_meta_by_api_name(
            conn=conn,
            api_name='bogus',
        )

def test_get_collection_meta_by_schema_record_name(conn):
    meta = get_collection_meta_by_schema_record_name(
        conn=conn,
        schema_record_name='abstracts-retrieval-response',
    )
    assert isinstance(meta, CollectionMeta)
    assert asdict(meta) == {
        'local_name': 'abstract',
        'api_name': 'abstract',
        'schema_record_name': 'abstracts-retrieval-response',
        'canonical_table_name': 'scopus_json_abstract',
        'staging_table_name': 'scopus_json_abstract_staging',
        'defunct_table_name': 'scopus_abstract_defunct',
        'to_download_table_name': 'scopus_abstract_to_download',
    }
    with pytest.raises(InvalidCollectionSchemaRecordName):
        meta = get_collection_meta_by_schema_record_name(
            conn=conn,
            schema_record_name='bogus',
        )
