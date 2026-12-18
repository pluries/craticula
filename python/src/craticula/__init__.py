"""Craticula for Python: turns AG Grid server-side row model requests into native, injection-safe queries.

Compile only: the library never runs a query. `compile_request` takes a GridSchema and an AG Grid request (both parsed JSON, as
`craticula.jsonio.read_json` reads them) and returns an artifact for PostgreSQL, SQL Server, MySQL, Oracle or SQLite; `compile_mongo`
and `compile_search` do the same for MongoDB and OpenSearch; `write_csv` writes an export file. Values are always bound parameters
and names only come from the schema.
"""

from .compiler import Artifact, compile_request
from .errors import CompileError
from .export.csv import write_csv
from .agrid.request import parse_request
from .mongo.compile import compile_mongo
from .protocol import SPEC_VERSION
from .schema import parse_schema
from .search.compile import compile_search

__version__ = "0.1.0"

__all__ = [
    "Artifact",
    "CompileError",
    "SPEC_VERSION",
    "__version__",
    "compile_mongo",
    "compile_request",
    "compile_search",
    "parse_request",
    "parse_schema",
    "write_csv",
]
