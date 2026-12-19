"""Static check for Alembic migration files: flag index builds that lock writes.

A plain ``op.create_index`` (or ``CREATE INDEX`` without ``CONCURRENTLY``) takes a
ShareLock on the table for the whole build. ``CREATE INDEX CONCURRENTLY`` must run
outside a transaction, so in Alembic it has to sit inside ``autocommit_block()``.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass

_CIC = re.compile(r"\bCREATE\s+(UNIQUE\s+)?INDEX\s+CONCURRENTLY\b", re.IGNORECASE)
_PLAIN = re.compile(r"\bCREATE\s+(UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY)", re.IGNORECASE)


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


def lint_source(source: str) -> list[Finding]:
    findings: list[Finding] = []

    def visit(node: ast.AST, stack: list[ast.AST]) -> None:
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name == "create_index":
                concurrent = _kw_true(node, "postgresql_concurrently")
                if not concurrent:
                    findings.append(Finding(node.lineno, "LD001", "create_index without postgresql_concurrently=True locks writes"))
                elif not _in_autocommit(stack):
                    findings.append(Finding(node.lineno, "LD002", "concurrent index outside autocommit_block() fails in a transaction"))
            elif name == "execute":
                sql = _sql_arg(node)
                if sql and _CIC.search(sql):
                    if not _in_autocommit(stack):
                        findings.append(Finding(node.lineno, "LD002", "CREATE INDEX CONCURRENTLY outside autocommit_block()"))
                elif sql and _PLAIN.search(sql):
                    findings.append(Finding(node.lineno, "LD001", "CREATE INDEX without CONCURRENTLY locks writes"))
        for child in ast.iter_child_nodes(node):
            visit(child, [*stack, node])

    visit(ast.parse(source), [])
    return sorted(findings, key=lambda f: f.line)
