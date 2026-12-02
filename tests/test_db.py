from experts_dw import db
from sqlalchemy.orm.session import Session
from sqlalchemy.engine import Engine
from experts_dw.models import PureJsonCollectionMeta

def test_engine():
  engine = db.engine('hotel')
  assert isinstance(engine, Engine)

def test_engine_with_no_args():
  engine = db.engine()
  assert isinstance(engine, Engine)

def test_session():
  with db.session('hotel') as session:
    assert isinstance(session, Session)

def test_session_with_no_args():
  with db.session() as session:
    assert isinstance(session, Session)
    # Exectue a statement to test that we can connect to the db
    # and get results:
    metadata = session.query(PureJsonCollectionMeta).all()
    assert metadata

def test_cx_oracle_connection():
    with db.cx_oracle_connection() as connection:
        # Execute sql to test that we have a connection and get results
        cur = connection.cursor()
        result = cur.execute(
            "SELECT COUNT(*) FROM umn_dept_pure_org_mvw"
        )
        assert result

def test_oracledb_connection():
    with db.oracledb_connection() as conn:
        # Execute sql to test that we have a connection and get results
        cursor = conn.cursor()
        result = cursor.execute(
            "SELECT COUNT(*) FROM umn_dept_pure_org_mvw"
        )
        assert result
