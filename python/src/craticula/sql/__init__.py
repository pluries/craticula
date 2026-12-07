"""The SQL compiler: a dialect seam (`dialect`) and one builder over the IR (`builder`)."""

from __future__ import annotations

from .dialect import Dialect, DialectName
from .mssql import MssqlDialect
from .mysql import MysqlDialect
from .oracle import OracleDialect
from .postgres import PostgresDialect
from .sqlite import SqliteDialect

#: The dialects this port compiles, in the order the driver declares them: the same order the C# driver uses for its SQL dialects.
DIALECTS: dict[DialectName, Dialect] = {
    "postgres": PostgresDialect(),
    "mssql": MssqlDialect(),
    "mysql": MysqlDialect(),
    "oracle": OracleDialect(),
    "sqlite": SqliteDialect(),
}
