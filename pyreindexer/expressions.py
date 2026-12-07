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

    The expression is evaluated by Reindexer for each item. It can contain field
    names, numbers, `+`, `-`, `*`, `/`, parentheses, `now()` and `flat_array_len()`.
    Use `Field` for a literal field name and `Values` for comparison values.

    #### Arguments:
        expression (str): Arithmetic expression, for example `"(price - discount) * quantity"`.

    #### Example:
        ```python
        from pyreindexer.expressions import ArithmeticExpression, Values
        from pyreindexer.query import CondType

        query = db.new_query("items").where_expressions(
            ArithmeticExpression("(price - discount) * quantity"),
            CondType.CondGt, Values(100)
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


class FlatArrayLen(Expression):
    def __init__(self, field: str):
        self.field = field

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Expression, [[self.field], [], FunctionType.FlatArrayLen]


class Now(Expression):
    def __init__(self, time_unit: TimeUnit = TimeUnit.SEC):
        self.time_unit = time_unit.value

    def _serialize(self) -> Tuple[int, list]:
        return ExpressionType.Expression, [[], [self.time_unit], FunctionType.Now]
