from collections.abc import Mapping
import datetime
import oracledb
from typing import Annotated

from pydantic import ConfigDict, Field, validate_call, ValidationError

from experts_dw.exceptions import ExpertsDwException

pydantic_config = ConfigDict(arbitrary_types_allowed=True)

type Scalar = datetime.datetime | bool | bytes | float | int | str

class InvalidKeyColumn(ValueError, ExpertsDwException):
    '''Raised when a query result that must include a key column for aggregation is missing that column.'''
    def __init__(self, *args, sql, key_column_name, bind_vars, **kwargs):
        message = f'Query result that must include key column {key_column_name} is missing that column. sql: {sql}'
        if bind_vars:
            message += f', {bind_vars=}'
        super().__init__(
            message,
            *args,
            **kwargs
        )

class NonexistentUniqueEssentialResult(ValueError, ExpertsDwException):
    '''Raised when a query that must return a single row returns zero rows.'''
    def __init__(self, *args, sql, bind_vars, **kwargs):
        message = f'Query that must return a single row returned zero rows. sql: {sql}'
        if bind_vars:
            message += f', {bind_vars=}'
        super().__init__(
            message,
            *args,
            **kwargs
        )

class MultipleUniqueEssentialResults(ValueError, ExpertsDwException):
    '''Raised when a query that must return a single row returns multiple rows.'''
    def __init__(self, *args, sql, bind_vars, **kwargs):
        message = f'Query that must return a single row returned multiple rows. sql: {sql}'
        if bind_vars:
            message += f', {bind_vars=}'
        super().__init__(
            message,
            *args,
            **kwargs
        )

def select_scalar(
    conn: oracledb.Connection,
    sql: str,
    bind_vars: Mapping | None = None,
) -> Scalar:
    _bind_vars = bind_vars if bind_vars else {}
    cursor = conn.cursor()
    cursor.execute(sql, _bind_vars)
    cursor.rowfactory = lambda *_tuple: _tuple[0]
    # The rowfactory will be executed only if the query returns results.
    # Otherwise, the following will return None.
    return cursor.fetchone()

def select_list_of_scalars(
    conn: oracledb.Connection,
    sql: str,
    bind_vars: Mapping | None = None,
) -> list[Scalar]:
    _bind_vars = bind_vars if bind_vars else {}
    cursor = conn.cursor()
    cursor.execute(sql, _bind_vars)
    cursor.rowfactory = lambda *_tuple: _tuple[0]
    # The rowfactory will be executed only if the query returns results.
    # Otherwise, the following will return an empty list.
    return cursor.fetchall()

def select_list_of_dicts(
    conn: oracledb.Connection,
    sql: str,
    bind_vars: Mapping | None = None,
) -> list[dict[str, Scalar]]:
    _bind_vars = bind_vars if bind_vars else {}
    cursor = conn.cursor()
    cursor.execute(sql, _bind_vars)
    cursor.rowfactory = lambda *_tuple: dict(
        zip([column[0] for column in cursor.description], _tuple)
    )
    # The rowfactory will be executed only if the query returns results.
    # Otherwise, the following will return an empty list.
    return cursor.fetchall()

def select_keyed_lists_of_dicts(
    conn: oracledb.Connection,
    sql: str,
    *,
    key_column_name: str,
    bind_vars: Mapping | None = None,
) -> list[dict[str, dict[str, Scalar]]]:
    _bind_vars = bind_vars if bind_vars else {}
    list_of_dicts = select_list_of_dicts(conn, sql, _bind_vars)

    # Oracle will return upper-caser column names:
    upper_key_column_name = key_column_name.upper()

    # We check only the first dict for the key column, since it should be in
    # all of them if it's in the first one:
    if len(list_of_dicts) > 0 and upper_key_column_name not in list_of_dicts[0]:
        raise InvalidKeyColumn(
            sql=sql,
            key_column_name=key_column_name,
            # TODO: Is this really what I want here?
            bind_vars=_bind_vars,
        )

    keyed_lists = {}
    for _dict in list_of_dicts:
        key = _dict[upper_key_column_name]
        if key not in keyed_lists:
            keyed_lists[key] = []
        keyed_lists[key].append(_dict)
    return keyed_lists

def select_unique_essential_dict(
    conn: oracledb.Connection,
    sql: str,
    bind_vars: Mapping | None = None,
) -> dict[str, Scalar]:
    _bind_vars = bind_vars if bind_vars else {}
    dicts = select_list_of_dicts(conn, sql, _bind_vars)
    dicts_count = sum(1 for _dict in dicts if isinstance(_dict, dict))
    if dicts_count == 0:
        raise NonexistentUniqueEssentialResult(
            sql=sql,
            bind_vars=_bind_vars,
        )
    elif dicts_count > 1:
        raise MultipleUniqueEssentialResults(
            sql=sql,
            bind_vars=_bind_vars,
        )
    return dicts[0]

@validate_call
def refresh_materialized_views_params_string(
    view_names: str | Annotated[list[str], Field(min_length=1)],
    *,
    method: str = 'C', # We mostly use this function to refresh raw-JSON based views, which require method 'C' (Complete).
    **kwargs,
) -> str:
    params = {
        'list': view_names if isinstance(view_names, list) else [view_names],
        'method': method,
        **kwargs,
    }

    boolean_params = [
        'atomic_refresh',
        'nested',
        'out_of_place',
        'push_deferred_rpc',
        'refresh_after_errors',
        'skip_ext_data',
    ]
    binary_integer_params = [
        'heap_size',
        'parallelism',
        'purge_option',
    ]

    def param_string(param, value):
        if param == 'list':
            # value will be a list:
            return "list => '" + ", ".join(value) + "'"
        elif param in boolean_params:
            return f'{param} => ' + ('TRUE' if value else 'FALSE')
        elif param in binary_integer_params:
            return f'{param} => ' + ('1' if value else '0')
        else:
            return f"{param} => '{value}'"

    return ', '.join([
        param_string(param, value) for param, value in params.items()
    ])

@validate_call(config=pydantic_config)
def refresh_materialized_views(
    conn: oracledb.Connection,
    view_names: str | Annotated[list[str], Field(min_length=1)],
    *,
    method: str = 'C', # We mostly use this function to refresh raw-JSON based views, which require method 'C' (Complete).
    **kwargs,
):
    params_string = refresh_materialized_views_params_string(
        view_names,
        method=method,
        **kwargs,
    )
    cursor = conn.cursor()
    cursor.execute(f'BEGIN DBMS_MVIEW.REFRESH({params_string}); END;')

@validate_call(config=pydantic_config)
def compile_materialized_views(
    conn: oracledb.Connection,
    view_names: str | Annotated[list[str], Field(min_length=1)],
):
    _view_names = view_names if isinstance(view_names, list) else [view_names]
    cursor = conn.cursor()
    for view_name in _view_names:
        cursor.execute(f'ALTER MATERIALIZED VIEW {view_name} COMPILE')
