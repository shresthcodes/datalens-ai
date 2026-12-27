import pytest

from utils.validators import validate_file_extension, validate_sql_query


@pytest.mark.parametrize("sql", [
    "SELECT * FROM t",
    "select region, sum(revenue) from t group by region;",
    "WITH x AS (SELECT region FROM t) SELECT * FROM x",
    "SELECT REPLACE(name, 'a', 'b') FROM t",          # string function, not a write
    "-- top products\nSELECT product FROM t LIMIT 5",
])
def test_allows_read_only_queries(sql):
    assert validate_sql_query(sql) == (True, "")


@pytest.mark.parametrize("sql", [
    "DROP TABLE t",
    "DELETE FROM t",
    "SELECT 1; DROP TABLE t",
    "SELECT 1; -- hidden\n DELETE FROM t",
    "SELECT * FROM t /* */ ; UPDATE t SET a = 1",
    "PRAGMA table_info(t)",
    "ATTACH DATABASE 'x.db' AS x",
    "",
    "   ",
])
def test_blocks_writes_and_stacked_queries(sql):
    ok, msg = validate_sql_query(sql)
    assert not ok and msg


def test_file_extensions():
    assert validate_file_extension("Sales.CSV")
    assert validate_file_extension("a.xlsx")
    assert not validate_file_extension("a.csv.exe")
    assert not validate_file_extension("")
