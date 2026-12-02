import dotenv_switch.auto

import datetime
import oracledb

from pydantic import ValidationError
import pytest

from experts_dw import db
from experts_dw.oracledb_helpers import \
    select_scalar, \
    select_list_of_scalars, \
    select_list_of_dicts, \
    select_keyed_lists_of_dicts, \
    select_unique_essential_dict, \
    refresh_materialized_views_params_string, \
    InvalidKeyColumn, \
    NonexistentUniqueEssentialResult, \
    MultipleUniqueEssentialResults

@pytest.fixture
def conn() -> oracledb.Connection:
    with db.oracledb_connection() as conn:
        yield conn

def test_select_scalar(conn):
    count = select_scalar(conn, 'SELECT count(*) FROM pure_sync_staff_org_association')
    assert isinstance(count, int)

    impossible_count = select_scalar(conn, 'SELECT count(*) FROM pure_sync_staff_org_association WHERE 1=2')
    assert impossible_count == 0

    created = select_scalar(
        conn,
        'SELECT created FROM pure_sync_person_data WHERE person_id=:person_id',
        {'person_id': '1717940'},
    )
    assert isinstance(created, datetime.datetime)

    last_name = select_scalar(
        conn,
        'SELECT last_name FROM pure_sync_person_data WHERE internet_id=:internet_id',
        {'internet_id': 'naughton'},
    )
    assert isinstance(last_name, str)
    assert last_name == 'Naughton'

    sql_to_execute_twice = 'SELECT first_name FROM pure_sync_person_data WHERE emplid=:emplid'

    first_name_for_bogus_bind_var = select_scalar(
        conn,
        sql_to_execute_twice,
        {'emplid': 'bogus'},
    )
    assert first_name_for_bogus_bind_var is None

    # We execute this query twice because we noticed something counter-intuitive: 
    # Re-using a cursor to execute a query that requires bind variables, the first
    # time with bind variables and the second time without, will cause the cursor
    # to re-use the bind variables passed on the first execution. We expected the
    # database to raise this exception:
    # oracledb.exceptions.DatabaseError: DPY-4010: a bind variable replacement value for placeholder ":EMPLID" was not provided
    # The way to get that behavior is to use a different cursor for each execution,
    # which we accomplish now by passing a connection to all these helper functions
    # and creating a new cursor for every function call, instead of passing a cursor
    # that we re-use.
    with pytest.raises(oracledb.DatabaseError):
        first_name_for_missing_bind_var = select_scalar(
            conn,
            sql_to_execute_twice,
        )

def test_select_list_of_scalars(conn):
    versions = select_list_of_scalars(
        conn,
        'SELECT DISTINCT(api_version) FROM pure_json_collection_meta'
    )
    print(versions)
    assert isinstance(versions, list)
    assert all(isinstance(version, str) for version in versions)

    person_versions = select_list_of_scalars(
        conn,
        'SELECT DISTINCT(api_version) FROM pure_json_collection_meta where local_name=:local_name',
        {'local_name': 'person'},
    )
    assert isinstance(person_versions, list)
    assert all(isinstance(person_version, str) for person_version in person_versions)

    no_versions = select_list_of_scalars(
        conn,
        'SELECT DISTINCT(api_version) FROM pure_json_collection_meta WHERE api_name=:api_name',
        {'api_name': 'bogus'},
    )
    assert isinstance(no_versions, list)
    assert len(no_versions) == 0

def test_select_list_of_dicts(conn):
    all_metadata = select_list_of_dicts(
        conn,
        'SELECT * FROM pure_json_collection_meta',
    )
    assert isinstance(all_metadata, list)
    for collection in all_metadata:
        assert isinstance(collection, dict)
        assert set(collection.keys()) == {'API_NAME','API_VERSION','FAMILY_SYSTEM_NAME','LOCAL_NAME'}
        assert all(isinstance(value, str) for value in collection.values())

    empty_metadata = select_list_of_dicts(
        conn,
        'SELECT * FROM pure_json_collection_meta WHERE api_name=:api_name',
        {'api_name': 'bogus'},
    )
    assert isinstance(empty_metadata, list)
    assert len(empty_metadata) == 0

def test_select_keyed_lists_of_dicts(conn):
    all_holders_by_award_id = select_keyed_lists_of_dicts(
        conn,
        "SELECT * FROM pure_sync_award_external_holder",
        key_column_name='AWARD_ID',
    )
    assert isinstance(all_holders_by_award_id, dict)
    assert len(all_holders_by_award_id) == select_scalar(conn, 'SELECT COUNT(DISTINCT award_id) FROM pure_sync_award_external_holder')

    all_holders_for_one_award = select_keyed_lists_of_dicts(
        conn,
        'SELECT * FROM pure_sync_award_external_holder WHERE award_id=:award_id',
        key_column_name='award_id', # key_column_name should be case-insensitive
        bind_vars={'award_id': 'CON000000001030'},
    )
    assert isinstance(all_holders_for_one_award, dict)
    assert len(all_holders_for_one_award) == 1

    impossible_holders = select_keyed_lists_of_dicts(
        conn,
        "SELECT * FROM pure_sync_award_external_holder WHERE 1=2",
        key_column_name='AWARD_ID',
    )
    assert isinstance(impossible_holders, dict)
    assert len(impossible_holders) == 0

    with pytest.raises(InvalidKeyColumn):
        all_holders_by_bogus_column = select_keyed_lists_of_dicts(
            conn,
            "SELECT * FROM pure_sync_award_external_holder",
            key_column_name='bogus',
        )

def test_select_unique_essential_dict(conn):
    metadata_524 = select_unique_essential_dict(
        conn,
        'SELECT * FROM pure_json_collection_meta WHERE api_name=:api_name and api_version=:api_version',
        {'api_name': 'persons', 'api_version': '524'},
    )
    assert isinstance(metadata_524, dict)

    with pytest.raises(NonexistentUniqueEssentialResult):
        metadata_bogus = select_unique_essential_dict(
            conn,
            'SELECT * FROM pure_json_collection_meta WHERE api_name=:api_name and api_version=:api_version',
            {'api_name': 'persons', 'api_version': 'bogus'},
        )

    with pytest.raises(MultipleUniqueEssentialResults):
        metadata_all = select_unique_essential_dict(
            conn,
            'SELECT * FROM pure_json_collection_meta WHERE api_name=:api_name',
            {'api_name': 'persons'},
        )

def test_refresh_materialized_views_params_string():
    assert(
        refresh_materialized_views_params_string('umn_dept_pure_org_mvw')
        == 
        "list => 'umn_dept_pure_org_mvw', method => 'C'"
    )
    assert(
        refresh_materialized_views_params_string(
            ['umn_dept_pure_org_mvw','some_other_mvw'],
            method='F',
        )
        == 
        "list => 'umn_dept_pure_org_mvw, some_other_mvw', method => 'F'"
    )
    assert(
        refresh_materialized_views_params_string(
            ['umn_dept_pure_org_mvw','some_other_mvw'],
            method='F',
            # boolean params, output values should be either TRUE or FALSE:
            nested=True,
            atomic_refresh=1,
            # binary integer params, output values should be either 0 or 1:
            heap_size=0,
            parallelism=None,
            purge_option='Yes',
        )
        == 
        "list => 'umn_dept_pure_org_mvw, some_other_mvw', method => 'F', nested => TRUE, atomic_refresh => TRUE, heap_size => 0, parallelism => 0, purge_option => 1"
    )
    with pytest.raises(ValidationError):
        refresh_materialized_views_params_string()

    with pytest.raises(ValidationError):
        refresh_materialized_views_params_string([])

    with pytest.raises(ValidationError):
        refresh_materialized_views_params_string({})

    with pytest.raises(ValidationError):
        refresh_materialized_views_params_string(method='F')

