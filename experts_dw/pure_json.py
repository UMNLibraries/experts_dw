from collections.abc import Mapping
from datetime import datetime
import functools
import json

import oracledb

from experts_dw import db
from experts_dw.exceptions import ExpertsDwException
from experts_dw.oracledb_helpers import select_scalar, select_list_of_scalars
from experts_dw.pure_json_collection_meta import ChangeMeta, CollectionMeta

iso_8601_format = '%Y-%m-%dT%H:%M:%S.%f%z'

def document_exists(
    conn: oracledb.Connection,
    *,
    uuid: str,
    meta: CollectionMeta,
    staging: bool = False,
):
    collection_table_name = meta.staging_table_name if staging else meta.canonical_table_name
    count = select_scalar(
        conn,
        f'SELECT count(*) FROM {collection_table_name} WHERE uuid = :uuid',
        {'uuid': uuid},
    )
    if count and count > 0:
        return True
    else:
        return False

def insert_sql(
    *,
    meta: CollectionMeta,
    staging: bool = False,
):
    collection_table_name = meta.staging_table_name if staging else meta.canonical_table_name
    primary_key_column_names = 'uuid'
    primary_key_predicate = 'uuid = :uuid'
    if staging:
        primary_key_column_names = primary_key_column_names + ', pure_modified'
        primary_key_predicate = primary_key_predicate + ' AND pure_modified = :pure_modified'
    return f'''
        INSERT /*+ ignore_row_on_dupkey_index({collection_table_name}({primary_key_column_names})) */ 
        INTO {collection_table_name}
        (
          uuid,
          pure_created,
          pure_modified,
          inserted,
          updated,
          json_document
        ) VALUES (
          :uuid,
          :pure_created,
          :pure_modified,
          :inserted,
          :updated,
          :json_document
        )
    '''

def insert_document(
    conn: oracledb.Connection,
    *,
    document: Mapping,
    meta: CollectionMeta,
    staging: bool = False,
):
    sql = insert_sql(
        meta=meta,
        staging=staging,
    )
    cursor = conn.cursor()
    cursor.execute(sql, document)

def insert_documents(
    conn: oracledb.Connection,
    *,
    documents: list[Mapping],
    meta: CollectionMeta,
    staging: bool = False,
):
    sql = insert_sql(
        meta=meta,
        staging=staging,
    )
    cursor = conn.cursor()
    cursor.executemany(sql, documents)

def max_change_history_inserted_date(
    conn: oracledb.Connection,
    *,
    meta: ChangeMeta,
):
    return select_scalar(
        conn,
        f'SELECT MAX(inserted) FROM {meta.history_table_name}'
    )

def max_change_inserted_date(
    conn: oracledb.Connection,
    *,
    meta: ChangeMeta,
):
    return select_scalar(
        conn,
        f'SELECT MAX(inserted) FROM {meta.buffer_table_name}'
    )

def max_pure_version_for_change_history_uuid(
    conn: oracledb.Connection,
    *,
    uuid: str,
    meta: ChangeMeta,
):
    return select_scalar(
        conn,
        f'SELECT MAX(pure_version) FROM {meta.history_table_name} WHERE uuid = :uuid',
        {'uuid': uuid},
    )

def max_pure_version_for_change_uuid(
    conn: oracledb.Connection,
    *,
    uuid: str,
    meta: ChangeMeta,
):
    return select_scalar(
        conn,
        f'SELECT MAX(pure_version) FROM {meta.buffer_table_name} WHERE uuid = :uuid',
        {'uuid': uuid},
    )

def change_document_exists(
    conn: oracledb.Connection,
    *,
    uuid: str,
    pure_version: str,
    meta: ChangeMeta,
):
    count = select_scalar(
        conn,
        f'SELECT count(*) FROM {meta.buffer_table_name} WHERE uuid = :uuid AND pure_version = :pure_version',
        {'uuid': uuid, 'pure_version': pure_version},
    )
    if count and count > 0:
        return True
    else:
        return False

def change_history_exists(
    conn: oracledb.Connection,
    *,
    uuid: str,
    pure_version: str,
    meta: ChangeMeta,
):
    count = select_scalar(
        conn,
        f'SELECT count(*) FROM {meta.history_table_name} WHERE uuid = :uuid AND pure_version = :pure_version',
        {'uuid': uuid, 'pure_version': pure_version},
    )
    if count and count > 0:
        return True
    else:
        return False

def insert_change_sql(
    *,
    meta: ChangeMeta,
):
    return f'''
        INSERT /*+ ignore_row_on_dupkey_index({meta.buffer_table_name}(uuid, pure_version)) */ 
        INTO {meta.buffer_table_name}
        (
          uuid,
          pure_version,
          change_type,
          family_system_name,
          inserted,
          json_document
        ) VALUES (
          :uuid,
          :pure_version,
          :change_type,
          :family_system_name,
          :inserted,
          :json_document
        )
    '''

def insert_change_documents(
    conn: oracledb.Connection,
    *,
    documents: list[Mapping],
    meta: ChangeMeta,
):
    sql = insert_change_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.executemany(sql, documents)

def delete_documents_based_on_changes_sql(
    *,
    meta: CollectionMeta,
):
    # Not bothering to check for max(pure_version) here because historically
    # DELETEs have always been the max version.
    return f'''
        DELETE FROM {meta.canonical_table_name}
        WHERE uuid IN (
          SELECT uuid FROM {meta.change_meta.buffer_table_name}
          WHERE change_type = 'DELETE'
          AND family_system_name = '{meta.family_system_name}'
        )
    '''

def delete_documents_based_on_changes(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_documents_based_on_changes_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def insert_change_deletes_history_sql(
    *,
    meta:CollectionMeta,
):
    return f'''
        MERGE INTO {meta.change_meta.history_table_name} change_history
        USING (
          SELECT
            uuid,
            pure_version,
            family_system_name,
            change_type,
            inserted
          FROM {meta.change_meta.buffer_table_name}
          WHERE
            change_type = 'DELETE'
            AND family_system_name = '{meta.family_system_name}'
        ) change
        ON (change.uuid = change_history.uuid AND change.pure_version = change_history.pure_version)
        WHEN NOT MATCHED THEN
          INSERT (change_history.uuid, change_history.pure_version, change_history.family_system_name, change_history.change_type, change_history.inserted)
          VALUES (change.uuid, change.pure_version, change.family_system_name, change.change_type, change.inserted)
    '''

def insert_change_deletes_history(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = insert_change_deletes_history_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def delete_change_deletes_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        DELETE FROM {meta.change_meta.buffer_table_name}
        WHERE change_type = 'DELETE'
        AND family_system_name = '{meta.family_system_name}'
    '''

def delete_change_deletes(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_change_deletes_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def process_change_deletes(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    conn.begin()
    try:
        delete_documents_based_on_changes(
            conn,
            meta=meta,
        )

        insert_change_deletes_history(
            conn,
            meta=meta,
        )

        delete_change_deletes(
            conn,
            meta=meta,
        )
    except Exception as e:
        conn.rollback()
        raise e
    conn.commit()

def insert_change_history_matching_previous_uuids_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        MERGE INTO {meta.change_meta.history_table_name} change_history
        USING (
          SELECT
            uuid,
            pure_version,
            family_system_name,
            change_type,
            inserted
          FROM {meta.change_meta.buffer_table_name}
          WHERE uuid IN (
            SELECT collection_json.previous_uuid
            FROM {meta.canonical_table_name} collection_table
            CROSS APPLY JSON_TABLE(
              collection_table.json_document, '$' COLUMNS (
                uuid VARCHAR2(36) PATH '$.uuid',
                NESTED PATH '$.info.previousUuids[*]' COLUMNS (
                  previous_uuid VARCHAR2(36) PATH '$'
                )
              )
            )
            AS collection_json
            WHERE JSON_EXISTS(collection_table.json_document, '$.info.previousUuids') AND collection_json.previous_uuid IS NOT NULL
          )
        ) change
        ON (change.uuid = change_history.uuid AND change.pure_version = change_history.pure_version)
        WHEN NOT MATCHED THEN
          INSERT (change_history.uuid, change_history.pure_version, change_history.family_system_name, change_history.change_type, change_history.inserted)
          VALUES (change.uuid, change.pure_version, change.family_system_name, change.change_type, change.inserted)
    '''

def insert_change_history_matching_previous_uuids(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = insert_change_history_matching_previous_uuids_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def delete_changes_matching_previous_uuids_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        DELETE FROM {meta.change_meta.buffer_table_name}
        WHERE uuid IN (
          SELECT collection_json.previous_uuid
          FROM {meta.canonical_table_name} collection_table
          CROSS APPLY JSON_TABLE(
            collection_table.json_document, '$' COLUMNS (
              uuid VARCHAR2(36) PATH '$.uuid',
              NESTED PATH '$.info.previousUuids[*]' COLUMNS (
                previous_uuid VARCHAR2(36) PATH '$'
              )
            )
          )
          AS collection_json
          WHERE JSON_EXISTS(collection_table.json_document, '$.info.previousUuids') AND collection_json.previous_uuid IS NOT NULL
        )
    '''

def delete_changes_matching_previous_uuids(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_changes_matching_previous_uuids_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def process_changes_matching_previous_uuids(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    conn.begin()
    try:
        insert_change_history_matching_previous_uuids(
            conn,
            meta=meta,
        )

        delete_changes_matching_previous_uuids(
            conn,
            meta=meta,
        )
    except Exception as e:
        conn.rollback()
        raise e
    conn.commit()

def truncate_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    cursor = conn.cursor()
    cursor.execute(f'TRUNCATE TABLE {meta.staging_table_name}')

def distinct_change_uuids_for_collection(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    return select_list_of_scalars(
        conn,
        f'SELECT DISTINCT(uuid) FROM {meta.change_meta.buffer_table_name} WHERE family_system_name = :family_system_name',
        {'family_system_name': meta.family_system_name},
    )

def insert_change_history_matching_staging_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        MERGE INTO {meta.change_meta.history_table_name} change_history
        USING (
          SELECT
            uuid,
            pure_version,
            family_system_name,
            change_type,
            inserted
          FROM {meta.change_meta.buffer_table_name}
          WHERE uuid IN (
            SELECT uuid FROM {meta.staging_table_name}
          )
        ) change
        ON (change.uuid = change_history.uuid AND change.pure_version = change_history.pure_version)
        WHEN NOT MATCHED THEN
          INSERT (change_history.uuid, change_history.pure_version, change_history.family_system_name, change_history.change_type, change_history.inserted)
          VALUES (change.uuid, change.pure_version, change.family_system_name, change.change_type, change.inserted)
    '''

def insert_change_history_matching_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = insert_change_history_matching_staging_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def delete_changes_matching_staging_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        DELETE FROM {meta.change_meta.buffer_table_name}
        WHERE uuid IN (
          SELECT uuid FROM {meta.staging_table_name}
        )
    '''

def delete_changes_matching_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_changes_matching_staging_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def process_changes_matching_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    conn.begin()
    try:
        insert_change_history_matching_staging(
            conn,
            meta=meta,
        )

        delete_changes_matching_staging(
            conn,
            meta=meta,
        )
    except Exception as e:
        conn.rollback()
        raise e
    conn.commit()

def merge_documents_from_staging_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        MERGE INTO {meta.canonical_table_name} canonical
        USING (
          SELECT
            uuid,
            inserted,
            json_document,
            updated,
            pure_created,
            pure_modified
          FROM (
            SELECT
              uuid,
              inserted,
              json_document,
              updated,
              pure_created,
              pure_modified,
              RANK() OVER (PARTITION BY uuid ORDER BY pure_modified DESC) latest
            FROM {meta.staging_table_name}
          ) where latest = 1
        ) staging
        ON (staging.uuid = canonical.uuid)
        WHEN MATCHED
          THEN UPDATE SET
            canonical.pure_modified = staging.pure_modified,
            canonical.updated = staging.updated,
            canonical.json_document = staging.json_document
          WHERE
            staging.pure_modified > canonical.pure_modified
        WHEN NOT MATCHED
          THEN INSERT (canonical.uuid, canonical.inserted, canonical.json_document, canonical.updated, canonical.pure_created, canonical.pure_modified)
          VALUES (staging.uuid, staging.inserted, staging.json_document, staging.updated, staging.pure_created, staging.pure_modified)
    '''

def merge_documents_from_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = merge_documents_from_staging_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def delete_documents_matching_previous_uuids_sql(
    *,
    meta:CollectionMeta,
):
    return f'''
        DELETE FROM {meta.canonical_table_name}
        WHERE uuid IN (
          SELECT collection_json.previous_uuid
          FROM {meta.canonical_table_name} collection_table
          CROSS APPLY JSON_TABLE(
            collection_table.json_document, '$' COLUMNS (
              uuid VARCHAR2(36) PATH '$.uuid',
              NESTED PATH '$.info.previousUuids[*]' COLUMNS (
                previous_uuid VARCHAR2(36) PATH '$'
              )
            )
          )
          AS collection_json
          WHERE JSON_EXISTS(collection_table.json_document, '$.info.previousUuids') AND collection_json.previous_uuid IS NOT NULL
        )
    '''

def delete_documents_matching_previous_uuids(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_documents_matching_previous_uuids_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def load_documents_from_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    conn.begin()
    try:
        merge_documents_from_staging(
            conn,
            meta=meta,
        )
        delete_documents_matching_previous_uuids(
            conn,
            meta=meta,
        )
        truncate_staging(
            conn,
            meta=meta,
        )
    except Exception as e:
        conn.rollback()
        raise e
    conn.commit()

def delete_documents_matching_uuids_sql(
    *,
    uuids: list[str],
    meta: CollectionMeta,
    staging: bool = False,
):
    collection_table_name = meta.staging_table_name if staging else meta.canonical_table_name
    bind_vars = ','.join(f':{i}' for i in range(len(uuids)))
    return f'''
        DELETE FROM {collection_table_name}
        WHERE uuid IN ({bind_vars})
    '''

def delete_documents_matching_uuids(
    conn: oracledb.Connection,
    *,
    uuids: list[str],
    meta: CollectionMeta,
    staging: bool = False,
):
    sql = delete_documents_matching_uuids_sql(
        uuids=uuids,
        meta=meta,
        staging=staging,
    )
    cursor = conn.cursor()
    cursor.execute(sql, uuids)

def insert_change_history_matching_uuids_sql(
    *,
    uuids: list[str],
    meta: ChangeMeta,
):
    bind_vars = ','.join(f':{i}' for i in range(len(uuids)))
    return f'''
        MERGE INTO {meta.history_table_name} change_history
        USING (
          SELECT
            uuid,
            pure_version,
            family_system_name,
            change_type,
            inserted
          FROM {meta.buffer_table_name}
          WHERE uuid in ({bind_vars})
        ) change
        ON (change.uuid = change_history.uuid AND change.pure_version = change_history.pure_version)
        WHEN NOT MATCHED THEN
          INSERT (change_history.uuid, change_history.pure_version, change_history.family_system_name, change_history.change_type, change_history.inserted)
          VALUES (change.uuid, change.pure_version, change.family_system_name, change.change_type, change.inserted)
    '''

def insert_change_history_matching_uuids(
    conn: oracledb.Connection,
    *,
    uuids: list[str],
    meta: ChangeMeta,
):
    sql = insert_change_history_matching_uuids_sql(
        uuids=uuids,
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql, uuids)

def delete_changes_matching_uuids_sql(
    *,
    uuids: list[str],
    meta: ChangeMeta,
):
    bind_vars = ','.join(f':{i}' for i in range(len(uuids)))
    return f'''
        DELETE FROM {meta.buffer_table_name}
        WHERE uuid IN ({bind_vars})
    '''

def delete_changes_matching_uuids(
    conn: oracledb.Connection,
    *,
    uuids: list[str],
    meta: ChangeMeta,
):
    sql = delete_changes_matching_uuids_sql(
        uuids=uuids,
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql, uuids)

def delete_documents_and_changes_matching_uuids(
    conn: oracledb.Connection,
    *,
    uuids: list[str],
    meta: CollectionMeta,
):
    conn.begin()
    try:
        delete_documents_matching_uuids(
            conn,
            uuids=uuids,
            meta=meta,
        )
        insert_change_history_matching_uuids(
            conn,
            uuids=uuids,
            meta=meta.change_meta,
        )
        delete_changes_matching_uuids(
            conn,
            uuids=uuids,
            meta=meta.change_meta,
        )
    except Exception as e:
        conn.rollback()
        raise e
    conn.commit()

def research_output_scopus_ids_since_sql(
    *,
    meta: CollectionMeta, # Enforce this to be research-outputs somehow?
):
    return f'''
        SELECT
          ro_json.scopus_id
        FROM {meta.canonical_table_name} ro_table
        CROSS APPLY JSON_TABLE(
          ro_table.json_document, '$' COLUMNS (
            scopus_id       PATH '$.externalId',
            uuid            PATH '$.uuid',
            external_source PATH '$.externalIdSource',
            type            PATH '$.type.uri',
            NESTED PATH '$.publicationStatuses[*]' COLUMNS (
              pub_year PATH '$.publicationDate.year',
              pub_current PATH '$.current',
              pub_status PATH '$.publicationStatus.uri'
            )
          )
        ) ro_json
        WHERE JSON_EXISTS(ro_table.json_document, '$.uuid')
          AND ro_json.external_source = 'Scopus'
          AND ro_json.type LIKE '/dk/atira/pure/researchoutput/researchoutputtypes/contributiontojournal/%'
          AND ro_json.pub_current = 'true'
          AND ro_json.pub_status = '/dk/atira/pure/researchoutput/status/published'
          AND TO_DATE(ro_json.pub_year, 'YYYY') >= TO_DATE(:published_year, 'YYYY')
          AND (
            ro_table.pure_created >= :created_modified_datetime OR
            ro_table.pure_modified >= :created_modified_datetime
          )
    '''

def research_output_scopus_ids_since(
    conn: oracledb.Connection,
    *,
    published_year: str,
    created_modified_datetime: datetime,
    meta: CollectionMeta, # Enforce this to be research-outputs somehow?
):
    sql = research_output_scopus_ids_since_sql(
        meta=meta,
    )
    return select_list_of_scalars(
        conn,
        sql,
        {
            'published_year': published_year,
            'created_modified_datetime': created_modified_datetime,
        },
    )
