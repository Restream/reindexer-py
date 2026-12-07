from enum import Enum, IntEnum
from typing import List, Tuple, Union

from pyreindexer.constants import ScalarType


class ExpressionType(IntEnum):
    Field = 0
    Values = 1
    Expression = 2
    SubQuery = 3
    Arithmetic = 4


class FunctionType(IntEnum):
    FlatArrayLen = 0
    Now = 1


class TimeUnit(str, Enum):
    SEC = "sec"
    MSEC = "msec"
    USEC = "usec"
    NSEC = "nsec"

    def __str__(self):
        return self.value


class Expression:
    def _serialize(self) -> Tuple[int, list]:
        raise NotImplementedError


class ArithmeticExpression(Expression):
    """An arithmetic operand for either side of `Query.where_expressions()`.

    The expression text is the same as in a SQL `WHERE` clause. It can contain field
    names, numbers, `+`, `-`, `*`, `/`, parentheses, `now()` and `flat_array_len()`.
    The server parses it when the query is executed by `execute()`, `update()` or `delete()`.
    Use `Field` for a field name and `Values` for comparison values.
    A single function, such as `flat_array_len(tags)`, can be compared with a field
    or with values on the left. `Field("id"), CondEq, FlatArrayLen("arr")` is also
    valid. `FlatArrayLen` on the left of a field is not.

    #### Arguments:
        expression (str): Arithmetic expression, for example `"price * 2"`.

    #### Example:
        ```python
        from pyreindexer.expressions import ArithmeticExpression, Values
        from pyreindexer.query import CondType

        query = db.new_query("items").where_expressions(
            ArithmeticExpression("price * 2"), CondType.CondGt, Values(100)
        )
        ```

    #### Raises:
        TypeError: If expression is not a string.
    """

    def __init__(self, expression: str):
        if not isinstance(expression, str):
            raise TypeError(f"Arithmetic expression must be a string, got {type(expression)}")
        self.expression = expression

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Arithmetic, [self.expression]


class Field(Expression):
    def __init__(self, name: str):
        self.name = name

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Field, [self.name]


class Values(Expression):
    def __init__(self, values: Union[ScalarType, List[ScalarType]]):
        self.values = values if isinstance(values, list) else [values]

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Values, self.values


class SubQuery(Expression):
    def __init__(self, query):
        self.query = query

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.SubQuery, [self.query.query_wrapper_ptr]


def quote_sql_field_name(name: str) -> str:
    """Quote a field name the way the server prints it inside an arithmetic expression."""
    if not _sql_field_needs_quotes(name):
        return name
    return '"' + "".join(_sql_escape_field_char(char) for char in name) + '"'


def _sql_field_needs_quotes(name: str) -> bool:
    return name.lower() in {"true", "false", "null", "not", "select", "equal_position"} or not _is_unquoted_sql_name(name)


def _is_unquoted_sql_name(name: str) -> bool:
    if not name:
        return False
    open_brackets = 0
    previous = ""
    for index, char in enumerate(name):
        allowed = _is_sql_name_start(char) if index == 0 else _is_sql_name_char(char, previous, open_brackets)
        if not allowed:
            return False
        if char == "[":
            open_brackets += 1
        elif char == "]":
            open_brackets -= 1
        previous = char
    return True


def _is_sql_name_start(char: str) -> bool:
    return char.isascii() and (char.isalpha() or char in "_#@")


def _is_sql_name_char(char: str, previous: str, open_brackets: int):
    if char == "[":
        return True
    if char == "]":
        return True if open_brackets > 0 else None
    if char == "*":
        return previous == "["
    return char.isascii() and (char.isalnum() or char in "_#@.")


def _sql_escape_field_char(char: str) -> str:
    return {
        "\0": "\\0",
        "\a": "\\a",
        "\b": "\\b",
        "\t": "\\t",
        "\n": "\\n",
        "\v": "\\v",
        "\f": "\\f",
        "\r": "\\r",
        "\x1b": "\\e",
        "\\": "\\\\",
        '"': '\\"',
    }.get(char, char)


class FlatArrayLen(Expression):
    def __init__(self, field: str):
        self.field = field

    def arithmetic_text(self) -> str:
        """flat_array_len(field) text for an arithmetic WHERE operand."""
        return f"flat_array_len({quote_sql_field_name(self.field)})"

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Expression, [[self.field], [], FunctionType.FlatArrayLen]


class Now(Expression):
    def __init__(self, time_unit: TimeUnit = TimeUnit.SEC):
        self.time_unit = time_unit.value

    def arithmetic_text(self) -> str:
        """now(unit) text for an arithmetic WHERE operand."""
        return f"now({self.time_unit})"

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Expression, [[], [self.time_unit], FunctionType.Now]
