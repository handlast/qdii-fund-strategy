"""GP 表达式解析器：将 gplearn 表达式字符串转为可调用函数。

gplearn 表达式格式：add(mom_1m, mul(sharpe, sqrt(volatility)))
运算符：add, sub, mul, div, sqrt, log, abs, neg
"""

from __future__ import annotations

import math
import re
from typing import Callable


# ── 表达式解析 ─────────────────────────────────────────────────────────────


def _tokenize(expr: str) -> list[str]:
    """将表达式拆分为 token 列表。"""
    tokens: list[str] = []
    i = 0
    while i < len(expr):
        c = expr[i]
        if c in '(),':
            tokens.append(c)
            i += 1
        elif c.isspace():
            i += 1
        else:
            j = i
            while j < len(expr) and expr[j] not in '(), \t\n\r':
                j += 1
            tokens.append(expr[i:j])
            i = j
    return tokens


def _parse_tokens(tokens: list[str], pos: int) -> tuple:
    """递归解析 token 列表，返回 (node, next_pos)。

    node = ('op', op_name, [children...])  或  ('factor', name)  或  ('num', value)
    """
    if pos >= len(tokens):
        raise ValueError("unexpected end of expression")

    token = tokens[pos]

    # 数值常量
    try:
        val = float(token)
        return ('num', val), pos + 1
    except ValueError:
        pass

    # 函数调用: op(...)
    if pos + 1 < len(tokens) and tokens[pos + 1] == '(':
        op = token
        children: list = []
        p = pos + 2  # skip op and '('
        while p < len(tokens) and tokens[p] != ')':
            child, p = _parse_tokens(tokens, p)
            children.append(child)
            if p < len(tokens) and tokens[p] == ',':
                p += 1  # skip comma
        if p >= len(tokens):
            raise ValueError(f"unmatched '(' in expression at pos {pos}")
        p += 1  # skip ')'
        return ('op', op, children), p

    # 因子名
    return ('factor', token), pos + 1


def parse_expression(expr: str) -> tuple:
    """解析表达式字符串为 AST。

    Returns:
        AST node: ('op', op_name, [children]) | ('factor', name) | ('num', value)
    """
    tokens = _tokenize(expr)
    if not tokens:
        raise ValueError("empty expression")
    node, pos = _parse_tokens(tokens, 0)
    if pos != len(tokens):
        raise ValueError("trailing tokens in expression")
    _validate_ast(node)
    return node


def extract_factor_names(expr: str) -> list[str]:
    """从表达式中提取所有原始因子名（去重）。"""

    def _walk(node) -> set[str]:
        if node[0] == 'factor':
            return {node[1]}
        if node[0] == 'op':
            names: set[str] = set()
            for child in node[2]:
                names |= _walk(child)
            return names
        return set()

    ast = parse_expression(expr)
    return sorted(_walk(ast))


# ── 表达式 → Python 函数 ──────────────────────────────────────────────────


def _safe_div(a: float, b: float) -> float:
    if abs(b) < 1e-10:
        return 0.0
    return a / b


def _safe_log(a: float) -> float:
    return math.log(abs(a) + 1e-10)


def _safe_sqrt(a: float) -> float:
    return math.sqrt(abs(a))


_OPS: dict[str, Callable] = {
    'add': lambda args: args[0] + args[1],
    'sub': lambda args: args[0] - args[1],
    'mul': lambda args: args[0] * args[1],
    'div': lambda args: _safe_div(args[0], args[1]),
    'sqrt': lambda args: _safe_sqrt(args[0]),
    'log': lambda args: _safe_log(args[0]),
    'abs': lambda args: abs(args[0]),
    'neg': lambda args: -args[0],
}


def _validate_ast(node: tuple) -> None:
    """Reject unknown operators and invalid arity before evaluation."""
    if node[0] == "op":
        op = node[1]
        if op not in _OPS:
            raise ValueError(f"unknown operator: {op}")
        expected = 1 if op in ("sqrt", "log", "abs", "neg") else 2
        if len(node[2]) != expected:
            raise ValueError(f"{op} expects {expected} args, got {len(node[2])}")
        for child in node[2]:
            _validate_ast(child)
    elif node[0] not in {"num", "factor"}:
        raise ValueError(f"unknown node type: {node[0]}")


def build_compute_fn(expr: str) -> Callable[[dict[str, float]], float]:
    """将 gplearn 表达式字符串转为可调用的 Python 函数。

    Args:
        expr: gplearn 表达式，如 "add(mom_1m, mul(sharpe, sqrt(volatility)))"

    Returns:
        接受 {因子名: 值} 字典的函数
    """
    ast = parse_expression(expr)

    def _eval(node, factors: dict[str, float]) -> float:
        if node[0] == 'num':
            return node[1]
        if node[0] == 'factor':
            if node[1] not in factors:
                raise ValueError(f"unknown factor: {node[1]}")
            try:
                val = float(factors[node[1]])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"invalid factor value: {node[1]}") from exc
            if not math.isfinite(val):
                raise ValueError(f"non-finite factor value: {node[1]}")
            return val
        if node[0] == 'op':
            op = node[1]
            children = [_eval(c, factors) for c in node[2]]
            fn = _OPS.get(op)
            if fn is None:
                raise ValueError(f"unknown operator: {op}")
            expected = 1 if op in ('sqrt', 'log', 'abs', 'neg') else 2
            if len(children) != expected:
                raise ValueError(f"{op} expects {expected} args, got {len(children)}")
            result = fn(children)
            if not math.isfinite(result):
                raise ValueError(f"non-finite result for operator: {op}")
            return result
        raise ValueError(f"unknown node type: {node[0]}")

    def compute(factors: dict[str, float]) -> float:
        return _eval(ast, factors)

    return compute


# ── 表达式美化 ─────────────────────────────────────────────────────────────


_OP_SYMBOLS = {
    'add': '+', 'sub': '-', 'mul': '×', 'div': '÷',
}


def expression_to_infix(expr: str) -> str:
    """将前缀表达式转为中缀可读形式。

    add(mom_1m, mul(sharpe, sqrt(volatility))) → mom_1m + sharpe × √volatility
    """
    ast = parse_expression(expr)

    def _to_infix(node) -> str:
        if node[0] == 'num':
            return str(node[1])
        if node[0] == 'factor':
            return node[1]
        if node[0] == 'op':
            op = node[1]
            children = node[2]
            if op in _OP_SYMBOLS and len(children) == 2:
                left = _to_infix(children[0])
                right = _to_infix(children[1])
                return f"({left} {_OP_SYMBOLS[op]} {right})"
            if op == 'sqrt' and len(children) == 1:
                return f"√({_to_infix(children[0])})"
            if op == 'log' and len(children) == 1:
                return f"log({_to_infix(children[0])})"
            if op == 'abs' and len(children) == 1:
                return f"|{_to_infix(children[0])}|"
            if op == 'neg' and len(children) == 1:
                return f"-({_to_infix(children[0])})"
            args = ', '.join(_to_infix(c) for c in children)
            return f"{op}({args})"
        return str(node)

    return _to_infix(ast)


# ── CLI ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    tests = [
        "add(mom_1m, sharpe)",
        "add(mom_1m, mul(sharpe, sqrt(volatility)))",
        "div(log(tsf_value__agg_linear_trend__attr_\"slope\"__chunk_len_50__f_agg_\"mean\"), mom_1m)",
        "abs(sub(sqrt(sqrt(tsf_value__agg_linear_trend__attr_\"slope\"__chunk_len_50__f_agg_\"mean\")), sqrt(mom_1m)))",
    ]
    for expr in tests:
        names = extract_factor_names(expr)
        infix = expression_to_infix(expr)
        fn = build_compute_fn(expr)
        test_factors = {n: 1.0 for n in names}
        val = fn(test_factors)
        print(f"Expr: {expr}")
        print(f"  Factors: {names}")
        print(f"  Infix:   {infix}")
        print(f"  f(all=1) = {val:.4f}")
        print()
