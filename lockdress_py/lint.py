"""Static check for Alembic migration files: flag DDL that locks traffic and classify the migration.

A plain ``op.create_index`` (or ``CREATE INDEX`` without ``CONCURRENTLY``) takes a
ShareLock on the table for the whole build. ``CREATE INDEX CONCURRENTLY`` must run
outside a transaction, so in Alembic it has to sit inside ``autocommit_block()``.

Rules (rewrite = a mechanical lock-safe rewrite exists; needs-human = no safe automatic rewrite):
  LD001 rewrite      index build without CONCURRENTLY
  LD002 rewrite      CONCURRENTLY inside a transaction (fails)
  LD003 rewrite      FOREIGN KEY / CHECK added without NOT VALID + VALIDATE
  LD004 rewrite      SET NOT NULL without a validated CHECK (col IS NOT NULL) first
  LD005 needs-human  ALTER COLUMN ... TYPE (table rewrite)
  LD006 needs-human  column added with a volatile default (table rewrite)
  LD007 needs-human  backfill UPDATE inside the migration transaction
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass

_CIC = re.compile(r"\bCREATE\s+(UNIQUE\s+)?INDEX\s+CONCURRENTLY\b", re.IGNORECASE)
_PLAIN = re.compile(r"\bCREATE\s+(UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY)", re.IGNORECASE)
_ADD_CON = re.compile(r"\bADD\s+CONSTRAINT\s+\w+\s+(FOREIGN\s+KEY|CHECK)\b", re.IGNORECASE)
_NOT_VALID = re.compile(r"\bNOT\s+VALID\b", re.IGNORECASE)
_SET_NN = re.compile(r"\bALTER\s+COLUMN\s+(\w+)\s+SET\s+NOT\s+NULL\b", re.IGNORECASE)
_TYPE = re.compile(r"\bALTER\s+COLUMN\s+\w+\s+(SET\s+DATA\s+)?TYPE\b", re.IGNORECASE)
_VOLATILE = re.compile(r"\b(gen_random_uuid|uuid_generate_v[14]|random|clock_timestamp|timeofday|nextval)\s*\(", re.IGNORECASE)
_ADD_COL_DEFAULT = re.compile(r"\bADD\s+COLUMN\b[^;]*\bDEFAULT\b", re.IGNORECASE)
_UPDATE = re.compile(r"^\s*UPDATE\s", re.IGNORECASE)
_DDL_START = re.compile(r"^\s*(ALTER|CREATE|DROP|UPDATE)\s", re.IGNORECASE)
_VALIDATE = re.compile(r"\bVALIDATE\s+CONSTRAINT\b", re.IGNORECASE)

REWRITE_RULES = frozenset({"LD001", "LD002", "LD003", "LD004"})
HUMAN_RULES = frozenset({"LD005", "LD006", "LD007"})


@dataclass(frozen=True)
class Finding:
    line: int
    rule: str
    message: str


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw_true(node: ast.Call, name: str) -> bool:
    return any(
        kw.arg == name and isinstance(kw.value, ast.Constant) and kw.value.value is True
        for kw in node.keywords
    )


def _sql_arg(node: ast.Call) -> str | None:
    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        return node.args[0].value
    return None


def _in_autocommit(stack: list[ast.AST]) -> bool:
    for parent in stack:
        if isinstance(parent, ast.With):
            for item in parent.items:
                expr = item.context_expr
                if isinstance(expr, ast.Call) and _call_name(expr) == "autocommit_block":
                    return True
    return False


def _kw(node: ast.Call, name: str) -> ast.expr | None:
    return next((kw.value for kw in node.keywords if kw.arg == name), None)


def _validated_not_null(source: str, col: str) -> bool:
    check = re.search(rf"CHECK\s*\(\s*{re.escape(col)}\s+IS\s+NOT\s+NULL\s*\)", source, re.IGNORECASE)
    return bool(check and _VALIDATE.search(source))


def _check_sql(sql: str, line: int, source: str, in_ac: bool) -> list[Finding]:
    out: list[Finding] = []
    if _CIC.search(sql):
        if not in_ac:
            out.append(Finding(line, "LD002", "CREATE INDEX CONCURRENTLY outside autocommit_block()"))
    elif _PLAIN.search(sql):
        out.append(Finding(line, "LD001", "CREATE INDEX without CONCURRENTLY locks writes"))
    if _ADD_CON.search(sql) and not _NOT_VALID.search(sql):
        out.append(Finding(line, "LD003", "constraint added without NOT VALID: validates every row under a strong lock"))
    m = _SET_NN.search(sql)
    if m and not _validated_not_null(source, m.group(1)):
        out.append(Finding(line, "LD004", "SET NOT NULL scans the table under ACCESS EXCLUSIVE"))
    if _TYPE.search(sql):
        out.append(Finding(line, "LD005", "ALTER COLUMN TYPE rewrites the table: needs a human plan"))
    if _ADD_COL_DEFAULT.search(sql) and _VOLATILE.search(sql):
        out.append(Finding(line, "LD006", "volatile default rewrites the table: needs a human plan"))
    if _UPDATE.search(sql):
        out.append(Finding(line, "LD007", "backfill UPDATE in the migration transaction: needs batching by a human"))
    return out


def _check_call(node: ast.Call, name: str, stack: list[ast.AST], source: str) -> list[Finding]:
    line = node.lineno
    if name == "create_index":
        if not _kw_true(node, "postgresql_concurrently"):
            return [Finding(line, "LD001", "create_index without postgresql_concurrently=True locks writes")]
        if not _in_autocommit(stack):
            return [Finding(line, "LD002", "concurrent index outside autocommit_block() fails in a transaction")]
        return []
    if name in ("create_foreign_key", "create_check_constraint") and not _kw_true(node, "postgresql_not_valid"):
        return [Finding(line, "LD003", f"{name} without NOT VALID validates every row under a strong lock")]
    if name == "alter_column":
        out = []
        if _kw(node, "type_") is not None:
            out.append(Finding(line, "LD005", "alter_column(type_=...) rewrites the table: needs a human plan"))
        nullable = _kw(node, "nullable")
        if isinstance(nullable, ast.Constant) and nullable.value is False:
            out.append(Finding(line, "LD004", "alter_column(nullable=False) scans the table under ACCESS EXCLUSIVE"))
        return out
    if name == "add_column" and _VOLATILE.search(ast.unparse(node)):
        return [Finding(line, "LD006", "add_column with a volatile server_default rewrites the table: needs a human plan")]
    sql = _sql_arg(node)  # op.execute, exec_driver_sql, or any helper handed a DDL string
    if sql and (name in ("execute", "exec_driver_sql") or _DDL_START.match(sql)):
        return _check_sql(sql, line, source, _in_autocommit(stack))
    return []


def classify(findings: list[Finding]) -> str:
    rules = {f.rule for f in findings}
    if rules & HUMAN_RULES:
        return "needs-human"
    return "rewrite" if rules else "safe"


def lint_source(source: str) -> list[Finding]:
    findings: list[Finding] = []

    def visit(node: ast.AST, stack: list[ast.AST]) -> None:
        if isinstance(node, ast.FunctionDef) and node.name == "downgrade":
            return  # only what runs on the way up matters for a rehearsal
        if isinstance(node, ast.Call):
            findings.extend(_check_call(node, _call_name(node), stack, source))
        for child in ast.iter_child_nodes(node):
            visit(child, [*stack, node])

    visit(ast.parse(source), [])
    return sorted(findings, key=lambda f: f.line)
