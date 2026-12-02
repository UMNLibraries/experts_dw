from datetime import datetime
from typing import Iterable, Mapping

import oracledb

from experts_dw import db, pure_json_collection_meta
from experts_dw.oracledb_helpers import select_scalar, select_list_of_scalars
from experts_dw.exceptions import ExpertsDwException
from experts_dw.scopus_json_collection_meta import CollectionMeta

def document_exists(
    conn: oracledb.Connection,
    *,
    scopus_id: str,
    meta: CollectionMeta,
    staging: bool = False,
):
    collection_table_name = meta.staging_table_name if staging else meta.canonical_table_name
    count = select_scalar(
        conn,
        f'SELECT count(*) FROM {collection_table_name} WHERE scopus_id = :scopus_id',
        {'scopus_id': scopus_id},
    )
    if count > 0:
        return True
    else:
        return False

def insert_sql(
    *,
    meta: CollectionMeta,
    staging: bool = False,
):
    collection_table_name = meta.staging_table_name if staging else meta.canonical_table_name
    primary_key_column_names = 'scopus_id'
    primary_key_predicate = 'scopus_id = :scopus_id'
    if staging:
        primary_key_column_names = primary_key_column_names + ', scopus_modified'
        primary_key_predicate = primary_key_predicate + ' AND scopus_modified = :scopus_modified'
    return f'''
        INSERT /*+ ignore_row_on_dupkey_index({collection_table_name}({primary_key_column_names})) */ 
        INTO {collection_table_name}
        (
          scopus_id,
          scopus_created,
          scopus_modified,
          inserted,
          updated,
          json_document
        ) VALUES (
          :scopus_id,
          :scopus_created,
          :scopus_modified,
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
        staging=staging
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
        staging=staging
    )
    cursor = conn.cursor()
    cursor.executemany(sql, documents)

def delete_scopus_ids_for_downloaded_records_from_to_download_list_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        DELETE
        FROM {meta.to_download_table_name}
        WHERE scopus_id IN (
          SELECT defunct.scopus_id
          FROM {meta.defunct_table_name} defunct
          UNION
          SELECT to_download.scopus_id
          FROM {meta.to_download_table_name} to_download
          JOIN {meta.staging_table_name} staging
          ON to_download.scopus_id = staging.scopus_id
          WHERE to_download.inserted < staging.inserted
          UNION
          SELECT to_download.scopus_id
          FROM {meta.to_download_table_name} to_download
          JOIN {meta.canonical_table_name} canonical
          ON to_download.scopus_id = canonical.scopus_id
          WHERE to_download.inserted < canonical.inserted
        )
    '''

def delete_scopus_ids_for_downloaded_records_from_to_download_list(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    sql = delete_scopus_ids_for_downloaded_records_from_to_download_list_sql(
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def truncate_staging(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    cursor = conn.cursor()
    cursor.execute(f'TRUNCATE TABLE {meta.staging_table_name}')

def merge_documents_from_staging_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        MERGE INTO {meta.canonical_table_name} canonical
        USING (
          SELECT scopus_id, inserted, json_document, updated, scopus_created, scopus_modified FROM ( 
            SELECT scopus_id, inserted, json_document, updated, scopus_created, scopus_modified,
              RANK() OVER (PARTITION BY scopus_id ORDER BY scopus_modified DESC) latest
              FROM {meta.staging_table_name}
          ) WHERE latest = 1
        ) staging
        ON (staging.scopus_id = canonical.scopus_id)
        WHEN MATCHED
          THEN UPDATE SET
            canonical.scopus_modified = staging.scopus_modified,
            canonical.updated         = staging.updated,
            canonical.json_document   = staging.json_document
          WHERE
            staging.scopus_modified > canonical.scopus_modified
        WHEN NOT MATCHED
          THEN INSERT (canonical.scopus_id, canonical.inserted, canonical.json_document, canonical.updated, canonical.scopus_created, canonical.scopus_modified)
          VALUES (staging.scopus_id, staging.inserted, staging.json_document, staging.updated, staging.scopus_created, staging.scopus_modified)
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
        delete_scopus_ids_for_downloaded_records_from_to_download_list(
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

def delete_documents_matching_scopus_ids_sql(
    *,
    scopus_ids: list[str],
    meta: CollectionMeta,
    # Should we support this for staging tables, too?
):
    bind_vars = ','.join(f':{i}' for i in range(len(scopus_ids)))
    return f'''
        DELETE FROM {meta.canonical_table_name}
        WHERE scopus_id IN ({bind_vars})
    '''

def delete_documents_matching_scopus_ids(
    conn: oracledb.Connection,
    *,
    scopus_ids: list[str],
    meta: CollectionMeta,
    # Should we support this for staging tables, too?
):
    sql = delete_documents_matching_scopus_ids_sql(
        scopus_ids=scopus_ids,
        meta=meta,
    )
    cursor = conn.cursor()
    cursor.execute(sql, scopus_ids)

def insert_defunct_scopus_ids_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        INSERT /*+ ignore_row_on_dupkey_index({meta.defunct_table_name}(scopus_id)) */
        INTO {meta.defunct_table_name}
        (
          scopus_id,
          inserted
        ) VALUES (
          :scopus_id,
          :inserted
        )
    '''

def insert_defunct_scopus_ids(
    conn: oracledb.Connection,
    *,
    scopus_ids: Iterable[str],
    meta: CollectionMeta,
):
    cursor = conn.cursor()
    cursor.executemany(
        insert_defunct_scopus_ids_sql(
            meta=meta,
        ),
        [
            {
                'scopus_id': scopus_id,
                'inserted': datetime.now(),
            }
            for scopus_id in scopus_ids
        ],
    )

def scopus_ids_to_download(
    conn: oracledb.Connection,
    *,
    meta: CollectionMeta,
):
    return select_list_of_scalars(
        conn,
        f'SELECT scopus_id FROM {meta.to_download_table_name}'
    )

def insert_scopus_ids_to_download_sql(
    *,
    meta: CollectionMeta,
):
    return f'''
        INSERT /*+ ignore_row_on_dupkey_index({meta.to_download_table_name}(scopus_id)) */
        INTO {meta.to_download_table_name}
        (
          scopus_id,
          inserted
        ) VALUES (
          :scopus_id,
          :inserted
        )
    '''

def insert_scopus_ids_to_download(
    conn: oracledb.Connection,
    *,
    scopus_ids: Iterable[str],
    meta: CollectionMeta,
):
    cursor = conn.cursor()
    cursor.executemany(
        insert_scopus_ids_to_download_sql(
            meta=meta,
        ),
        [
            {
                'scopus_id': scopus_id,
                'inserted': datetime.now(),
            }
            for scopus_id in scopus_ids
        ],
    )

def update_abstract_to_download_sql(
    *,
    # Maybe create something like the following, to make the types more specific?
    #abstract_meta:AbstractCollectionMeta,
    abstract_meta: CollectionMeta,
    citation_meta: CollectionMeta,
    pure_ro_meta: pure_json_collection_meta.CollectionMeta,
    past_months_limit: int=36, # Past 36 months, 3 years is our default reporting window
):
    return f'''
        MERGE INTO {abstract_meta.to_download_table_name} to_download
        USING (
          WITH scopus_id_to_exclude AS (
            SELECT scopus_id FROM {abstract_meta.defunct_table_name}
            UNION
            SELECT scopus_id FROM {citation_meta.defunct_table_name}
          )
          SELECT
            ro_json.scopus_id
          FROM
            -- pure json research output:
            {pure_ro_meta.canonical_table_name} ro_table
            CROSS APPLY JSON_TABLE(
              ro_table.json_document, '$' COLUMNS (
                scopus_id       PATH '$.externalId',
                external_source PATH '$.externalIdSource',
                type_           PATH '$.type.uri',
                NESTED PATH '$.publicationStatuses[*]' COLUMNS (
                  year_    PATH '$.publicationDate.year',
                  current_ PATH '$.current',
                  status   PATH '$.publicationStatus.uri'
                )
              )
            ) ro_json
          LEFT JOIN scopus_id_to_exclude exclude
            ON ro_json.scopus_id = exclude.scopus_id
          WHERE exclude.scopus_id IS NULL
            AND ro_json.external_source = 'Scopus'
            AND ro_json.type_ LIKE '/dk/atira/pure/researchoutput/researchoutputtypes/contributiontojournal/%'
            AND ro_json.current_ = 'true'
            AND ro_json.status = '/dk/atira/pure/researchoutput/status/published'
            AND TO_DATE(ro_json.year_, 'YYYY') >= ADD_MONTHS(SYSDATE, - {past_months_limit})
            AND (
              -- This includes all the new and modified articles...
              ro_table.pure_modified >= (SELECT MAX(scopus_modified) FROM {abstract_meta.canonical_table_name})
              OR
              -- ...while this includes any older articles missing from scopus_json_abstract:
              ro_json.scopus_id NOT IN (SELECT scopus_id FROM {abstract_meta.canonical_table_name})
            )
        ) pure_ro
        ON (pure_ro.scopus_id = to_download.scopus_id)
        WHEN NOT MATCHED THEN
          INSERT (to_download.scopus_id, to_download.inserted)
          VALUES (pure_ro.scopus_id, SYSDATE)
    '''

def update_abstract_to_download(
    conn: oracledb.Connection,
    *,
    abstract_meta: CollectionMeta,
    citation_meta: CollectionMeta,
    pure_ro_meta: pure_json_collection_meta.CollectionMeta,
    past_months_limit: int=36, # Past 36 months, 3 years is our default reporting window
):
    sql = update_abstract_to_download_sql(
        abstract_meta=abstract_meta,
        citation_meta=citation_meta,
        pure_ro_meta=pure_ro_meta,
        past_months_limit=past_months_limit,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def update_citation_to_download_sql(
    *,
    # Maybe create something like the following, to make the types more specific?
    #abstract_meta:AbstractCollectionMeta,
    abstract_meta: CollectionMeta,
    citation_meta: CollectionMeta,
    past_months_limit: int=36, # Past 36 months, 3 years is our default reporting window
):
    return f'''
        MERGE INTO {citation_meta.to_download_table_name} to_download
        USING (
          WITH scopus_id_to_exclude AS (
            SELECT scopus_id FROM {citation_meta.canonical_table_name}
            UNION
            SELECT scopus_id FROM {citation_meta.defunct_table_name}
            UNION
            SELECT scopus_id FROM {abstract_meta.defunct_table_name}
          )
          SELECT DISTINCT abstract_json.ref_id AS scopus_id
          FROM {abstract_meta.canonical_table_name} abstract_table
          CROSS APPLY JSON_TABLE(
            abstract_table.json_document, '$."abstracts-retrieval-response".item.bibrecord.tail' COLUMNS (
              NESTED PATH '$.bibliography.reference[*]' COLUMNS (
                NESTED PATH '$."ref-info"."refd-itemidlist".itemid[*]' COLUMNS (
                  ref_id_type PATH '$."@idtype"',
                  ref_id PATH '$."$"'
                ),
                publication_year PATH '$."ref-info"."ref-publicationyear"."@first"'
              )
            )
          ) abstract_json
          LEFT JOIN scopus_id_to_exclude exclude
            ON abstract_json.ref_id = exclude.scopus_id
          WHERE exclude.scopus_id IS NULL
            AND abstract_json.ref_id_type = 'SGR'
            AND TO_DATE(abstract_json.publication_year, 'YYYY') >= ADD_MONTHS(SYSDATE, - {past_months_limit})
        ) cited
        ON (cited.scopus_id = to_download.scopus_id)
        WHEN NOT MATCHED THEN
          INSERT (to_download.scopus_id, to_download.inserted)
          VALUES (cited.scopus_id, SYSDATE)
    '''

def update_citation_to_download(
    conn: oracledb.Connection,
    *,
    abstract_meta: CollectionMeta,
    citation_meta: CollectionMeta,
    past_months_limit: int=36, # Past 36 months, 3 years is our default reporting window
):
    sql = update_citation_to_download_sql(
        abstract_meta=abstract_meta,
        citation_meta=citation_meta,
        past_months_limit=past_months_limit,
    )
    cursor = conn.cursor()
    cursor.execute(sql)

def refresh_and_compile_materialized_view(
    conn: oracledb.Connection,
    view_name: str,
):
    cursor = conn.cursor()
    cursor.execute(f"BEGIN DBMS_MVIEW.REFRESH('{view_name}', 'C'); END;")
    cursor.execute(f"ALTER MATERIALIZED VIEW {view_name} COMPILE")

def refresh_and_compile_collections_analysis_authored(
    conn: oracledb.Connection
):
    refresh_and_compile_materialized_view(conn, 'collections_analysis_authored_mvw')

def refresh_and_compile_collections_analysis_cited(
    conn: oracledb.Connection
):
    refresh_and_compile_materialized_view(conn, 'collections_analysis_cited_mvw')
