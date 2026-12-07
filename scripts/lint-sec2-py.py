#!/usr/bin/env python3
"""SEC-2 lint for the Python SQL builders: only a placeholder, a quoted identifier or a constant may be spliced into query text
(TRD SEC-2; feature 021, US4). The Python counterpart of scripts/lint-sec2.py and scripts/lint-sec2-ts.py, built on the `ast` module.

Usage: lint-sec2-py.py [--root <repo>] [--allowlist <file>] [paths...]   (stdlib, Python 3.10+)

Default scope: python/src/craticula/sql/**/*.py. Paths are files or folders relative to --root. Exit codes: 0 clean; 1 at least one
finding or one stale allowlist entry, each finding printed as `file:line: SEC-2: <expression> - <why>`; 2 usage or environment error
(a scope path missing or holding no Python file, a malformed allowlist, a file that does not parse: it fails closed).

WHAT COUNTS AS QUERY TEXT. Every f-string, every `+` or `+=` next to a string, every `"..." % x` and every `"...".format(...)` in a
scoped file. Exempt: a text that is an argument of an exception or of a message helper (`CompileError`, `_precondition`, ...), or that
sits in a `raise`: an error message.

WHEN A SPLICE IS SAFE. Checked by provenance, recursively, under this closed list:
  - a string, number, boolean or None literal;
  - an f-string whose own holes are all safe;
  - a CONSTANT_CASE name, an index of one, or `CONSTANT.get(key, default)`: compile-time text;
  - a call to a function or method declared in the scanned files, by name, when everything it returns is safe; or a method called on
    the dialect, the sink, the bag or `self` (`dialect.quote_identifier(...)`, `sink.bind(...)`). `output_name` and `column_id`
    return what the client named, so they are never safe; names that start with `escape`, `encode` or `normalize` are NOT safe:
    escaping a value does not make it query text, binding it does;
  - `a if c else b`, `a or b` whose branches are safe; a list or tuple of safe items; `sep.join(items)` with a constant separator
    and safe items (a list or generator expression, or a name whose every assignment and `.append` argument is safe);
  - a name whose every assignment (`=`, `+=`, a loop or tuple target, `.append`) is safe, unless the name is a parameter of the
    function it is used in: a parameter comes from a caller, so it is a finding unless an allowlist entry vouches for it.
Anything else is a finding: a parameter, a member of a runtime object (`request.value`), a call the scanner cannot see.

ALLOWLIST (scripts/sec2-py-allowlist.txt), one entry per line, '#' comments:
  `trust <file> | <expression> | <reason>`: a reviewed trust boundary, accepted as it stands. The key is the file and the exact
    expression (`ast.unparse` form, whitespace collapsed). Only for a value that is not a user value: a quoting or placeholder
    primitive's own input, a parameter that arrives quoted from the one caller that quotes it. A user value in query text is a
    defect to fix, never an entry.
  `trust <file>::<function> | <expression> | <reason>`: the same, but only inside that function, and for a local name too (a loop variable
    that walks the schema's own names); the narrowest way to vouch for a name that is not a parameter.
  `gate <file>::<function> | <reason>`: a function that refuses everything the schema does not declare and returns a name, so its
    result is safe whatever its arguments are (`_path_of`, `_resolve`): the one place a request's name meets the schema.
  `skip-file <file> | <reason>`: the file builds no query text (bound values, escaping of bound values, names).
An entry that matches nothing in the run fails it (exit 1), so the file cannot rot.
"""
import argparse
import ast
import re
import sys
from pathlib import Path

DEFAULT_SCOPE = ["python/src/craticula/sql", "python/src/craticula/mongo", "python/src/craticula/search"]
CONSTANT = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
TAINTED_PREFIXES = ("escape", "encode", "normalize", "_escape", "_encode", "_normalize")
UNQUOTED_NAMES = {"output_name", "column_id"}
DIALECT_RECEIVERS = {"dialect", "_dialect", "sink", "bag", "self"}
# The methods of the dialect seam: when the scanned files do not define one (a fixture, a partial scope), a call on the dialect is still the seam.
DIALECT_API = {"quote_identifier", "bind", "placeholder", "scalar", "substring", "set_membership", "sort_key", "paging", "row_limit"}
# Server-side script and write operators: a compile-only library has no use for them, and a value reaching one would run as code.
# `$lookup`, `$unionWith` and `$graphLookup` read another collection, which the schema's `source` does not name.
FORBIDDEN_OPERATORS = {
    "$where", "$function", "$accumulator", "$out", "$merge", "$lookup", "$unionWith", "$graphLookup",
    "script", "script_score", "scripted_metric", "script_fields",
}
MESSAGE_CALLS = {"CompileError", "_precondition", "_mismatch", "_invalid", "ValueError", "TypeError", "RuntimeError", "NotImplementedError"}


class ScanError(Exception):
    pass


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class Linter:
    def __init__(self, root: Path, allowlist: list[tuple[str, ...]]) -> None:
        self.root = root
        self.trust = {(entry[1], entry[2]): False for entry in allowlist if entry[0] == "trust"}
        self.gates = {entry[1]: False for entry in allowlist if entry[0] == "gate"}
        self.skipped = {entry[1]: False for entry in allowlist if entry[0] == "skip-file"}
        self.findings: list[tuple[str, int, str]] = []
        self.functions: dict[str, list[tuple[str, ast.FunctionDef]]] = {}
        self.trees: dict[str, ast.Module] = {}
        self.parents: dict[int, ast.AST] = {}
        self.returns_cache: dict[tuple[int, bool], bool] = {}
        self.module_constants: set[str] = set()
        self.consumed: dict[int, set[str]] = {}
        self.document_mode = False
        self.called: set[str] = set()
        self.visiting: set[tuple[int, str]] = set()
        self.file = ""

    def add_file(self, relative: str, text: str) -> None:
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            raise ScanError(f"{relative}: does not parse ({error.msg}, line {error.lineno})") from error
        self.trees[relative] = tree
        for statement in tree.body:
            if isinstance(statement, ast.Assign):
                self.module_constants.update(t.id for t in statement.targets if isinstance(t, ast.Name) and CONSTANT.match(t.id))
            elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name) and CONSTANT.match(statement.target.id):
                self.module_constants.add(statement.target.id)
            elif isinstance(statement, ast.ImportFrom):
                self.module_constants.update((a.asname or a.name) for a in statement.names if CONSTANT.match(a.asname or a.name))
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parents[id(child)] = node
            if isinstance(node, ast.FunctionDef):
                self.functions.setdefault(node.name, []).append((relative, node))
            elif isinstance(node, ast.Call):
                callee = node.func
                self.called.add(callee.id if isinstance(callee, ast.Name) else callee.attr if isinstance(callee, ast.Attribute) else "")

    # -- provenance ---------------------------------------------------------------------------------------------------------
    def enclosing_function(self, node: ast.AST) -> ast.FunctionDef | None:
        current = self.parents.get(id(node))
        while current is not None and not isinstance(current, ast.FunctionDef):
            current = self.parents.get(id(current))
        return current

    @staticmethod
    def parameters(function: ast.FunctionDef) -> set[str]:
        arguments = function.args
        names = {a.arg for a in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]}
        names.update(a.arg for a in (arguments.vararg, arguments.kwarg) if a is not None)
        return names

    def scoped_name(self, node: ast.AST) -> list[str]:
        """`file::function` for every function around a node, innermost first."""
        names = []
        function = self.enclosing_function(node)
        while function is not None:
            names.append(f"{self.file}::{function.name}")
            function = self.enclosing_function(function)
        return names

    def local_origin_ok(self, node: ast.Name) -> bool:
        """A local that a scoped entry vouches for must walk names (a loop variable) or hold what a scanned function returned, never a member of a runtime object."""
        function = self.enclosing_function(node)
        if function is None:
            return False
        values = self.assigned_values(node.id, function)
        if not values:
            return False
        for value in values:
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "__loop__":
                continue
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in self.functions:
                continue
            if isinstance(value, (ast.Constant, ast.JoinedStr)):
                continue
            return False
        return True

    def trusted(self, node: ast.AST) -> bool:
        text = collapse(ast.unparse(node))
        for scope in self.scoped_name(node):
            if (scope, text) in self.trust:
                if isinstance(node, ast.Name):
                    if self.is_parameter(node):
                        function = self.enclosing_function(node)
                        if function is not None:
                            self.consumed.setdefault(id(function), set()).add(node.id)  # the callers' arguments are checked
                    elif not self.local_origin_ok(node):
                        return False
                self.trust[(scope, text)] = True
                return True
        key = (self.file, text)
        if key not in self.trust:
            return False

        if isinstance(node, ast.Name):
            # A bare name is vouched for only as a parameter of a function the scanned files call (its callers' arguments are then checked);
            # a local is judged by what it is assigned.
            function = self.enclosing_function(node)
            if function is None or node.id not in self.parameters(function) or function.name not in self.called:
                return False
            self.consumed.setdefault(id(function), set()).add(node.id)
        self.trust[key] = True
        return True

    def is_parameter(self, node: ast.Name) -> bool:
        function = self.enclosing_function(node)
        return function is not None and node.id in self.parameters(function) and function.name in self.called

    def is_constant(self, name: str) -> bool:
        return name in self.module_constants

    def assigned_values(self, name: str, function: ast.AST) -> list[ast.AST]:
        values: list[ast.AST] = []
        for node in ast.walk(function):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    values.extend(self.bound_to(name, target, node.value))
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)) and node.value is not None:
                values.extend(self.bound_to(name, node.target, node.value))
            elif isinstance(node, ast.NamedExpr):
                values.extend(self.bound_to(name, node.target, node.value))
            elif isinstance(node, (ast.For, ast.comprehension)):
                values.extend(self.bound_to(name, node.target, ast.Call(func=ast.Name(id="__loop__"), args=[node.iter], keywords=[])))
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("append", "extend", "insert"):
                if isinstance(node.func.value, ast.Name) and node.func.value.id == name and node.args:
                    values.append(node.args[-1])
        return values

    def bound_to(self, name: str, target: ast.AST, value: ast.AST) -> list[ast.AST]:
        if isinstance(target, ast.Name):
            return [value] if target.id == name else []
        if isinstance(target, (ast.Tuple, ast.List)):
            found: list[ast.AST] = []
            for index, element in enumerate(target.elts):
                if isinstance(value, ast.Tuple) and len(value.elts) == len(target.elts):
                    found.extend(self.bound_to(name, element, value.elts[index]))
                elif isinstance(element, ast.Name) and element.id == name:
                    found.append(ast.Subscript(value=value, slice=ast.Constant(value=index)))
            return found
        return []

    def returns_safe(self, relative: str, function: ast.FunctionDef) -> bool:
        key = (id(function), self.document_mode)
        if key in self.returns_cache:
            return self.returns_cache[key]
        self.returns_cache[key] = True  # a recursive call is assumed safe while its own body decides
        saved = self.file
        self.file = relative
        try:
            returned = [n.value for n in ast.walk(function) if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom)) and n.value is not None]
            result = all(self.safe(value) for value in returned)
        finally:
            self.file = saved
        self.returns_cache[key] = result
        return result

    def safe(self, node: ast.AST) -> bool:
        if self.trusted(node):
            return True
        if isinstance(node, ast.Constant):
            return True
        if isinstance(node, ast.JoinedStr):
            return all(self.safe(part.value) for part in node.values if isinstance(part, ast.FormattedValue))
        if isinstance(node, ast.Dict) and self.document_mode:
            return all(self.safe(key) if key is not None else self.safe(value) for key, value in zip(node.keys, node.values))
        if isinstance(node, ast.Name):
            return self.safe_name(node)
        if isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Name) and self.is_constant(node.value.id):
                return True
            return self.safe_projection(node)
        if isinstance(node, ast.IfExp):
            return self.safe(node.body) and self.safe(node.orelse)
        if isinstance(node, ast.BoolOp):
            return all(self.safe(value) for value in node.values)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return self.safe(node.left) and self.safe(node.right)
        if isinstance(node, (ast.List, ast.Tuple)):
            return all(self.safe(element) for element in node.elts)
        if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
            return self.safe(node.elt)
        if isinstance(node, ast.Call):
            return self.safe_call(node)
        return False

    def safe_projection(self, node: ast.Subscript) -> bool:
        """`call(...)[i]` or `name[i]` from a tuple-unpacking target: the i-th item of what the function returns."""
        index = node.slice.value if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, int) else None
        source = node.value
        if index is None:
            return False
        if isinstance(source, ast.Call) and isinstance(source.func, ast.Name) and source.func.id in self.functions:
            for relative, function in self.definitions(source.func.id, source):
                saved, self.file = self.file, relative
                try:
                    returns = [n.value for n in ast.walk(function) if isinstance(n, ast.Return) and n.value is not None]
                    if not returns or not all(isinstance(r, ast.Tuple) and index < len(r.elts) and self.safe(r.elts[index]) for r in returns):
                        return False
                finally:
                    self.file = saved
            return True
        return False

    def safe_name(self, node: ast.Name) -> bool:
        if self.is_constant(node.id):
            return True
        function = self.enclosing_function(node)
        if function is None:
            return False
        while node.id not in self.parameters(function) and not self.assigned_values(node.id, function):
            outer = self.enclosing_function(function)  # a closure reads the name from the function around it
            if outer is None:
                break
            function = outer
        if node.id in self.parameters(function):
            return False
        guard = (id(function), node.id)
        if guard in self.visiting:
            return True  # `x = x + y`: the other assignments decide
        self.visiting.add(guard)
        try:
            values = self.assigned_values(node.id, function)
            if not values:
                return False
            for value in values:
                if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "__loop__":
                    if isinstance(value.args[0], (ast.Tuple, ast.List)) and self.safe(value.args[0]):
                        continue  # a loop over constants
                    return False
                if not self.safe(value):
                    return False
            return True
        finally:
            self.visiting.discard(guard)

    def definitions(self, name: str, call: ast.AST) -> list[tuple[str, ast.FunctionDef]]:
        """The functions a call can reach by name: the ones in the caller's own file when it defines the name, else every scanned file's."""
        entries = self.functions.get(name, [])
        local = [entry for entry in entries if entry[0] == self.file]
        return local or entries

    def external_gate(self, name: str) -> bool:
        """A gate on a function in a file that is skipped (so not parsed): the entry names it, and the reason says why its result is safe."""
        hit = False
        for key in self.gates:
            if key.endswith(f"::{name}"):
                self.gates[key] = True
                hit = True
        return hit

    def gated(self, relative: str, function: ast.FunctionDef) -> bool:
        key = f"{relative}::{function.name}"
        if key in self.gates:
            self.gates[key] = True
            return True
        return False

    def safe_call(self, node: ast.Call) -> bool:
        func = node.func
        if isinstance(func, ast.Name):
            if func.id in UNQUOTED_NAMES or func.id.startswith(TAINTED_PREFIXES):
                return False
            if func.id not in self.functions:
                return self.external_gate(func.id)
            return all(self.gated(relative, f) or (self.returns_safe(relative, f) and self.arguments_safe(node, f)) for relative, f in self.definitions(func.id, node))
        if not isinstance(func, ast.Attribute):
            return False
        method = func.attr
        if method in UNQUOTED_NAMES or method.startswith(TAINTED_PREFIXES):
            return False
        receiver = func.value
        if isinstance(receiver, ast.Name) and CONSTANT.match(receiver.id) and method == "get":
            return all(self.safe(argument) for argument in node.args[1:])
        if method == "join" and isinstance(receiver, ast.Constant) and isinstance(receiver.value, str) and len(node.args) == 1:
            return self.safe_items(node.args[0])
        on_dialect = (isinstance(receiver, ast.Name) and receiver.id in DIALECT_RECEIVERS) or (
            isinstance(receiver, ast.Attribute) and receiver.attr in DIALECT_RECEIVERS
        )
        if on_dialect and method in self.functions:
            return all(self.gated(relative, f) or (self.returns_safe(relative, f) and self.arguments_safe(node, f)) for relative, f in self.definitions(method, node))
        return on_dialect and method in DIALECT_API

    def arguments_safe(self, call: ast.Call, function: ast.FunctionDef) -> bool:
        """A parameter the callee's text relies on (it was vouched for by the allowlist) must receive a safe argument from this call."""
        needed = self.consumed.get(id(function), set())
        if not needed:
            return True
        names = [a.arg for a in [*function.args.posonlyargs, *function.args.args]]
        if names and names[0] == "self":
            names = names[1:]
        passed: dict[str, ast.AST] = dict(zip(names, call.args))
        passed.update({keyword.arg: keyword.value for keyword in call.keywords if keyword.arg is not None})
        return all(name not in passed or self.safe(passed[name]) for name in needed)

    def safe_items(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            function = self.enclosing_function(node)
            if function is None or node.id in self.parameters(function):
                return False
            values = self.assigned_values(node.id, function)
            return bool(values) and all(self.safe_items(value) if isinstance(value, (ast.List, ast.ListComp, ast.GeneratorExp)) else self.safe(value) for value in values)
        return self.safe(node)

    # -- query text sites ---------------------------------------------------------------------------------------------------
    def exempt(self, node: ast.AST) -> bool:
        current = self.parents.get(id(node))
        while current is not None:
            if isinstance(current, ast.Raise):
                return True
            if isinstance(current, ast.Call):
                name = current.func.id if isinstance(current.func, ast.Name) else current.func.attr if isinstance(current.func, ast.Attribute) else ""
                if name in MESSAGE_CALLS:
                    return True
            current = self.parents.get(id(current))
        return False

    def report(self, node: ast.AST, expression: ast.AST, why: str) -> None:
        self.findings.append((self.file, getattr(node, "lineno", 0), f"{collapse(ast.unparse(expression))} - {why}"))

    def prepare(self) -> None:
        """Judge every function first, so the parameters the allowlist vouched for are known before any call is checked."""
        for entries in list(self.functions.values()):
            for relative, function in entries:
                self.returns_safe(relative, function)
        # A document builder's keys are judged where they are written, so judge them once now to learn which parameters the allowlist vouched for.
        kept, self.findings = self.findings, []
        for relative in self.trees:
            if self.is_document(relative):
                self.file = relative
                self.scan_document(relative)
        self.findings = kept

    @staticmethod
    def is_document(relative: str) -> bool:
        return "/mongo/" in relative or "/search/" in relative

    def unsafe_call_arguments(self, node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in self.functions
            and not self.exempt(node)
            and not all(self.arguments_safe(node, function) for _, function in self.definitions(node.func.id, node))
        )

    def fold(self, node: ast.AST) -> str | None:
        """The text of a constant string expression (`'$' + 'where'`, an f-string of constants), or None."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.fold(node.left), self.fold(node.right)
            return None if left is None or right is None else left + right
        if isinstance(node, ast.JoinedStr):
            parts = [self.fold(part) if not isinstance(part, ast.FormattedValue) else self.fold(part.value) for part in node.values]
            return None if any(part is None for part in parts) else "".join(part for part in parts if part is not None)
        return None

    def key_sinks(self, node: ast.AST) -> list[ast.AST]:
        """Every expression in a node that becomes a document key or a document member set: a dict key or spread, a dict comprehension key,
        `dict(...)`, `dict.fromkeys(...)`, `.update(...)`, `.setdefault(...)`, `.__setitem__(...)`, `d[k] = v`, `|` and `|=` on a document."""
        found: list[ast.AST] = []
        if isinstance(node, ast.Dict):
            found.extend(value if key is None else key for key, value in zip(node.keys, node.values) if key is None or not isinstance(key, ast.Constant))
        elif isinstance(node, ast.DictComp):
            found.append(node.key)
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            builtin_dict = isinstance(func, ast.Name) and name == "dict"
            from_keys = isinstance(func, ast.Attribute) and name == "fromkeys"
            if builtin_dict or from_keys or name in ("update", "setdefault", "__setitem__"):
                found.extend(node.args[:1] if name in ("setdefault", "__setitem__", "fromkeys") else node.args)
                found.extend(keyword.value for keyword in node.keywords)
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found.extend(t.slice for t in targets if isinstance(t, ast.Subscript) and not isinstance(t.slice, ast.Constant))
            if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.BitOr):
                found.append(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr) and not self.in_annotation(node):
            found.extend([node.left, node.right])
        return found

    def in_annotation(self, node: ast.AST) -> bool:
        """`A | None` in a type annotation is not a document merge."""
        child = node
        parent = self.parents.get(id(child))
        while parent is not None:
            if (isinstance(parent, ast.arg) and parent.annotation is child) or (isinstance(parent, ast.AnnAssign) and parent.annotation is child):
                return True
            if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)) and parent.returns is child:
                return True
            child, parent = parent, self.parents.get(id(parent))
        return False

    def scan_document(self, relative: str) -> None:
        """A document builder: a value travels as a member value, and only a name the schema declared (or a constant) may be a key."""
        self.document_mode = True
        try:
            for node in ast.walk(self.trees[relative]):
                if self.unsafe_call_arguments(node):
                    self.report(node, node, "passes a value into a helper whose document key relies on a vouched-for parameter, and the value is not a declared name, a constant or a fixed fragment")
                    continue
                folded = self.fold(node) if isinstance(node, (ast.Constant, ast.BinOp, ast.JoinedStr)) else None
                if folded in FORBIDDEN_OPERATORS:
                    self.report(node, node, "is a server-side script, write or cross-collection operator: a compile-only library has none, and a value reaching one would run as code")
                    continue
                for sink in self.key_sinks(node):
                    if isinstance(sink, ast.Constant) or self.fold(sink) is not None:
                        continue
                    if isinstance(node, ast.Dict) and any(sink is value for key, value in zip(node.keys, node.values) if key is None):
                        message = "a request object is spread into a document: its members would become keys"
                    else:
                        message = "is used as a document key or member set and is not a name the schema declared, a constant or a fixed fragment"
                    if not self.safe(sink):
                        self.report(node, sink, message)
        finally:
            self.document_mode = False

    def scan(self, relative: str) -> None:
        self.file = relative
        if self.is_document(relative):
            self.scan_document(relative)
            return
        for node in ast.walk(self.trees[relative]):
            if isinstance(node, ast.JoinedStr) and not self.exempt(node) and not isinstance(self.parents.get(id(node)), ast.FormattedValue) and not self.trusted(node):
                for part in node.values:
                    if not isinstance(part, ast.FormattedValue):
                        continue
                    holes = [part.value] + ([hole.value for hole in part.format_spec.values if isinstance(hole, ast.FormattedValue)] if isinstance(part.format_spec, ast.JoinedStr) else [])
                    for hole in holes:
                        if not self.safe(hole):
                            self.report(node, hole, "interpolated into query text and not a placeholder, a quoted identifier or a constant")
            elif isinstance(node, (ast.BinOp, ast.AugAssign)) and not self.exempt(node):
                self.scan_concatenation(node)
            elif self.unsafe_call_arguments(node):
                self.report(node, node, "passes a value into a helper whose text relies on a vouched-for parameter, and the value is not a placeholder, a quoted identifier or a constant")
            elif isinstance(node, ast.Call) and self.is_artifact(node):
                for keyword in node.keywords:
                    if keyword.arg == "sql" and not self.safe(keyword.value):
                        self.report(node, keyword.value, "is the SQL text of an artifact and is not built from placeholders, quoted identifiers and constants")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" and not self.exempt(node):
                if isinstance(node.func.value, (ast.Constant, ast.JoinedStr)):
                    self.report(node, node, "str.format builds query text from its arguments; use a placeholder or a quoted identifier")

    @staticmethod
    def is_artifact(node: ast.Call) -> bool:
        return isinstance(node.func, ast.Name) and node.func.id == "Artifact"

    def scan_concatenation(self, node: ast.AST) -> None:
        if isinstance(node, ast.AugAssign):
            numeric = isinstance(node.value, ast.Constant) and not isinstance(node.value.value, str)
            if isinstance(node.op, (ast.Add, ast.Mod)) and not numeric and not self.trusted(node.value) and not self.safe(node.value):
                self.report(node, node.value, "concatenated into query text and not a placeholder, a quoted identifier or a constant")
            return
        assert isinstance(node, ast.BinOp)
        if self.trusted(node):
            return
        if isinstance(node.op, ast.Mod) and isinstance(node.left, (ast.Constant, ast.JoinedStr)) and isinstance(getattr(node.left, "value", ""), str):
            self.report(node, node, "%-formatting builds query text from its operands; use a placeholder or a quoted identifier")
        elif isinstance(node.op, ast.Add) and not isinstance(self.parents.get(id(node)), ast.BinOp):
            operands = self.operands(node)
            if any(isinstance(operand, ast.Constant) and isinstance(operand.value, (int, float)) and not isinstance(operand.value, bool) for operand in operands):
                return  # arithmetic (`ordinal + 1`), not text
            for operand in operands:
                if not self.safe(operand):
                    self.report(node, operand, "concatenated into query text and not a placeholder, a quoted identifier or a constant")

    def operands(self, node: ast.AST) -> list[ast.AST]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return [*self.operands(node.left), *self.operands(node.right)]
        return [node]


def read_allowlist(path: Path | None) -> list[tuple[str, ...]]:
    if path is None:
        return []
    entries: list[tuple[str, ...]] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if line == "" or line.startswith("#"):
            continue
        kind, _, rest = line.partition(" ")
        parts = [part.strip() for part in rest.split(" | ")]
        if kind == "trust" and len(parts) == 3 and all(parts):
            entries.append((kind, parts[0], collapse(parts[1]), parts[2]))
        elif kind in ("skip-file", "gate") and len(parts) == 2 and all(parts):
            entries.append((kind, parts[0], parts[1]))
        else:
            raise ScanError(f"{path.name}:{number}: not a valid entry (`trust <file> | <expression> | <reason>` or `skip-file <file> | <reason>`)")
    return entries


def collect(root: Path, scope: list[str]) -> list[str]:
    files: list[str] = []
    for item in scope:
        target = root / item
        if target.is_file():
            found = [target]
        elif target.is_dir():
            found = sorted([*target.rglob("*.py"), *target.rglob("*.py.fixture")])
        else:
            raise ScanError(f"{item}: no such file or folder")
        if not found:
            raise ScanError(f"{item}: holds no Python file")
        files.extend(path.relative_to(root).as_posix() for path in found)
    return files


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--allowlist", type=Path, default=Path(__file__).resolve().parent / "sec2-py-allowlist.txt")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args(argv)
    try:
        allowlist = read_allowlist(args.allowlist if args.allowlist.is_file() else None)
        linter = Linter(args.root, allowlist)
        files = collect(args.root, args.paths or DEFAULT_SCOPE)
        scanned = [name for name in files if name not in linter.skipped]
        for name in files:
            if name in linter.skipped:
                linter.skipped[name] = True
            else:
                linter.add_file(name, (args.root / name).read_text(encoding="utf-8"))
        linter.prepare()
        for name in scanned:
            linter.scan(name)
    except (ScanError, OSError, UnicodeDecodeError) as error:
        print(f"lint-sec2-py: {error}", file=sys.stderr)
        return 2
    for name, line, message in sorted(set(linter.findings)):
        print(f"{name}:{line}: SEC-2: {message}")
    stale = [f"trust {file} | {expression}" for (file, expression), used in linter.trust.items() if not used]
    stale += [f"skip-file {file}" for file, used in linter.skipped.items() if not used]
    stale += [f"gate {file}" for file, used in linter.gates.items() if not used]
    for entry in stale:
        print(f"stale allowlist entry (matches nothing): {entry}")
    if linter.findings or stale:
        return 1
    print(f"PASS: SEC-2 lint (Python), {len(scanned)} files, {len(linter.skipped) and sum(1 for used in linter.skipped.values() if used)} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
