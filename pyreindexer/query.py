from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta
from enum import Enum
from typing import List, Optional, Union
from uuid import UUID

from pyreindexer.constants import ScalarType
from pyreindexer.exceptions import QueryError
from pyreindexer.expressions import ArithmeticExpression, Expression, Field, FlatArrayLen, Now
from pyreindexer.index_search_params import IndexSearchParamBruteForce, IndexSearchParamHnsw, IndexSearchParamIvf
from pyreindexer.point import Point
from pyreindexer.query_results import QueryResults
from pyreindexer.raiser_mixin import RaiserQuery


def _adapt_where_operand(operand: Expression, other: Expression, left_side: bool) -> Expression:
    """Send now() and flat_array_len() as arithmetic text where the function operand is rejected.

    Matches the Java connector: now() on the left of a field, and now() or flat_array_len()
    beside an arithmetic expression, are serialized as ExpressionTypeArithmetic.
    """
    if left_side and isinstance(operand, Now) and isinstance(other, Field):
        return ArithmeticExpression(operand.arithmetic_text())
    if isinstance(other, ArithmeticExpression) and isinstance(operand, (Now, FlatArrayLen)):
        return ArithmeticExpression(operand.arithmetic_text())
    return operand


class ExtendedEnum(Enum):

    def __eq__(self, other):
        return self.value == other


class CondType(ExtendedEnum):
    CondAny = 0
    CondEq = 1
    CondLt = 2
    CondLe = 3
    CondGt = 4
    CondGe = 5
    CondRange = 6
    CondSet = 7
    CondAllSet = 8
    CondEmpty = 9
    CondLike = 10
    CondDWithin = 11


class StrictMode(ExtendedEnum):
    NotSet = 0
    Empty = 1
    Names = 2
    Indexes = 3


class JoinType(ExtendedEnum):
    LeftJoin = 0
    InnerJoin = 1
    OrInnerJoin = 2
    Merge = 3


class LogLevel(ExtendedEnum):
    Off = 0
    Error = 1
    Warning = 2
    Info = 3
    Trace = 4


class Query(RaiserQuery):
    """An object representing the context of a Reindexer query

    Native query resources are freed on the next `RxConnector.new_query()` call
        or on `RxConnector.close()`, not necessarily when the Python object is
        garbage-collected.

    #### Attributes:
        api (module): An API module for Reindexer calls
        query_wrapper_ptr (int): A memory pointer to Reindexer query object
        err_code (int): The API error code
        err_msg (string): The API error message
        root (:object: Optional[`Query`]): The root query of the Reindexer query
        join_queries (list[:object:`Query`]): The list of join Reindexer query objects
        merged_queries (list[:object:`Query`]): The list of merged Reindexer query objects

    """

    def __init__(self, rx, query_wrapper_ptr: int):
        """Constructs a new Reindexer query object

        #### Arguments:
            api (module): An API module for Reindexer calls
            query_wrapper_ptr (int): A memory pointer to Reindexer query object

        """

        self.rx = rx
        self.api = rx.api
        self._owned_ptr = [query_wrapper_ptr]
        self.err_code: int = 0
        self.err_msg: str = ''
        self.root: Optional[Query] = None
        self.join_queries: list[Query] = []
        self.merged_queries: list[Query] = []

    @property
    def query_wrapper_ptr(self) -> int:
        try:
            return self._owned_ptr[0]
        except (AttributeError, IndexError):
            return 0

    def _steal_owned_ptr(self) -> int:
        try:
            return self._owned_ptr.pop()
        except (AttributeError, IndexError):
            return 0

    def __del__(self):
        """Enqueues the native query for later destruction.

        Actual destruction runs on the next new_query() or close() call.

        """

        try:
            ptr = self._steal_owned_ptr()
            if ptr <= 0:
                return
            rx = getattr(self, 'rx', None)
            if rx is None:
                return
            rx._query_gc_queue.put(ptr)
        except Exception:
            pass

    @staticmethod
    def __where_knn_param(param: Union[IndexSearchParamBruteForce | IndexSearchParamHnsw | IndexSearchParamIvf]):
        """Validate and convert KNN search parameters

        #### Arguments:
            param (:obj:`Union[IndexSearchParamBruteForce|IndexSearchParamHnsw|IndexSearchParamIvf]`):
                KNN search parameters

        #### Returns:
            (:obj:`tuple[ScalarType]`): actual parameters

        #### Raises:
            QueryError: Raises with an error message if no param are specified or have an invalid value

        """

        if param is None:
            raise QueryError("A required parameter is not specified. `param` can't be None")

        k: int = 0
        is_k: bool = False
        radius: float = 0.0
        is_radius: bool = False
        ef: int = 0
        nprobe: int = 0
        if isinstance(param, IndexSearchParamBruteForce):
            if param.k is not None:
                k = param.k
                is_k = True
            if param.radius is not None:
                radius = param.radius
                is_radius = True
        elif isinstance(param, IndexSearchParamHnsw):
            if param.k is not None:
                if param.ef < param.k:
                    raise QueryError("Ef should not be less than K")
                k = param.k
                is_k = True
            if param.radius is not None:
                radius = param.radius
                is_radius = True
            ef = param.ef if param.ef else 1
        elif isinstance(param, IndexSearchParamIvf):
            if param.nprobe < 1:
                raise QueryError("Nprobe should not be less than 1")
            if param.k is not None:
                k = param.k
                is_k = True
            if param.radius is not None:
                radius = param.radius
                is_radius = True
            nprobe = param.nprobe
        else:
            raise QueryError("Unexpected parameter type. `param` must be IndexSearchParamBruteForce, "
                             "IndexSearchParamHnsw or IndexSearchParamIvf")

        return k, is_k, radius, is_radius, ef, nprobe

    @staticmethod
    def __convert_to_list(param: Union[ScalarType, tuple[list[ScalarType], ...]]) -> list:
        """Converts an input parameter to a list of lists

        #### Arguments:
            param (Union[ScalarType, (list[ScalarType], ...)]): The input parameter

        #### Returns:
            list[Union[Union[int, bool, float, str], list[Union[int, bool, float, str]]]:
                Always converted to a list of lists

        """

        if param is None:
            return []

        if isinstance(param, str) or not isinstance(param, Iterable):
            return [param]

        if isinstance(param, list):
            return param

        result = list(param)
        if len(result) == 0 or not isinstance(result[0], list):
            result: list = [result]
        return result

    @staticmethod
    def __convert_strs_to_list(param: tuple[str, ...]) -> list[str]:
        """Converts an input parameter to a list

        #### Arguments:
            param (tuple[string, ...]): The input parameter

        #### Returns:
            list[string]: Always converted to a list

        """

        return [] if param is None else list(param)

    @RaiserQuery.raise_if_error
    def __where(self, index: str, condition: CondType,
                keys: Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]]) -> Query:
        """Adds where condition to DB query with args

        #### Arguments:
            index (string): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            keys (Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]]:
                Value of index to be compared with. For composite indexes keys must be list,
                with value of each sub-index

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            QueryError: Raises with an error message if inappropriate condition is used
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if condition == CondType.CondDWithin:
            raise QueryError("In this case, use a special method 'dwithin'")

        params = self.__convert_to_list(keys)

        self.err_code, self.err_msg = self.api.where(self.query_wrapper_ptr, index, condition.value, params)
        return self

    def where(self, index: str, condition: CondType,
              keys: Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]] = None) -> Query:
        """Adds a where condition to the DB query

        #### Arguments:
            index (string): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            keys (Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]]):
                Value of index to be compared with. For composite indexes keys must be list,
                with value of each sub-index

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        return self.__where(index, condition, keys)

    @RaiserQuery.raise_if_error
    def where_query(self, sub_query: Query, condition: CondType,
                    keys: Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]] = None) -> Query:
        """Adds a sub-query where condition to the DB query

        #### Arguments:
            sub_query (:obj:`Query`): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            keys (Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]]):
                Value of index to be compared with. For composite indexes keys must be list,
                with value of each sub-index

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        params = self.__convert_to_list(keys)

        self.err_code, self.err_msg = self.api.where_subquery(self.query_wrapper_ptr,
                                                              sub_query.query_wrapper_ptr,
                                                              condition.value, params)
        return self

    @RaiserQuery.raise_if_error
    def where_subquery(self, index: str, condition: CondType, sub_query: Query) -> Query:
        """Adds a sub-query where condition to the DB query

        #### Arguments:
            index (string): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            sub_query (:obj:`Query`): Field name used in condition clause

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.where_field_subquery(self.query_wrapper_ptr, index, condition.value,
                                      sub_query.query_wrapper_ptr)
        return self

    def where_composite(self, index: str, condition: CondType,
                        keys: Union[
                            tuple[ScalarType, ...], tuple[list[ScalarType], ...],
                            list[list[ScalarType]], list[tuple[ScalarType, ...]]
                        ]) -> Query:
        """Adds a where condition to the DB query for composite indexes

        #### Arguments:
            index (string): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            keys (Union[
                    tuple[ScalarType, ...], tuple[list[ScalarType], ...],
                     list[list[ScalarType]], list[tuple[ScalarType, ...]]
                ]): Values of composite index to be compared with (value of each sub-index).
                Supported variants:
                    (1, "testval1")
                    ([1, "test1"], [2, "test2"])
                    [[1, "test1"], [2, "test2"]]
                    [(1, "test1"), (2, "test2")]

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        return self.__where(index, condition, keys)

    @RaiserQuery.raise_if_error
    def where_uuid(self, index: str, condition: CondType, keys: Union[UUID, list[UUID]]) -> Query:
        """Adds a where condition to the DB query with UUID.
            `index` must be declared as uuid-string index in this case

        #### Arguments:
            index (string): Field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            keys (Union[UUID, list[UUID]]): Value of index to be compared with

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        params = [str(param) for param in self.__convert_to_list(keys)]

        self.err_code, self.err_msg = self.api.where_uuid(self.query_wrapper_ptr, index, condition.value, params)
        return self

    @RaiserQuery.raise_if_error
    def where_between_fields(self, first_field: str, condition: CondType, second_field: str) -> Query:
        """Adds a where condition comparing two fields to the DB query

        #### Arguments:
            first_field (string): First field name used in condition clause
            condition (:enum:`CondType`): Type of condition
            second_field (string): Second field name used in condition clause

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.where_between_fields(self.query_wrapper_ptr, first_field, condition.value, second_field)
        return self

    @RaiserQuery.raise_if_error
    def where_expressions(self, left: Expression, condition: CondType, right: Expression) -> Query:
        """Adds a where condition with expressions to the DB query

        #### Arguments:
            left (Expression): Left operand (Field, Values, ArithmeticExpression, FlatArrayLen, Now, SubQuery)
            condition (:enum:`CondType`): Type of condition
            right (Expression): Right operand (Field, Values, ArithmeticExpression, FlatArrayLen, Now, SubQuery)

        `ArithmeticExpression` holds the same text as an arithmetic expression in a SQL
        `WHERE` clause. The server parses it, so a syntax error is returned by
        `execute()`, `update()` or `delete()`, not while the query is built.

        An arithmetic expression can stand on the left, on the right, or on both sides.
        It can be compared with a field, values, another arithmetic expression or a subquery.
        `Now` can stand on either side of a field or an arithmetic expression. On the
        left of a field, and beside an arithmetic expression, it is sent as arithmetic
        text such as `now(sec)`. `FlatArrayLen` can stand on either side of an arithmetic
        expression and is then sent as arithmetic text; a field name that is not a plain
        identifier is double-quoted. `Field("id"), CondEq, FlatArrayLen("arr")` is valid.
        The reverse is not: `FlatArrayLen` on the left of a field. Use
        `ArithmeticExpression("flat_array_len(tags)")` on that side, and also when the
        length stands to the right of values.
        Combine functions inside the arithmetic string, for example
        `now(sec) - flat_array_len(arr) * 10`.

        Supported conditions are `CondEq`, `CondLt`, `CondLe`, `CondGt`, `CondGe`,
        `CondSet`, `CondAllSet` and `CondRange`. `CondRange` needs exactly two values
        on the right. `CondLike`, `CondAny`, `CondEmpty` and `CondDWithin` are not
        supported. Fields in the expression must be numeric and not arrays.

        #### Examples:
            ```python
            from pyreindexer.expressions import ArithmeticExpression, Field, Values
            from pyreindexer.query import CondType

            query = db.new_query("items").where_expressions(
                ArithmeticExpression("price * 2"), CondType.CondGt, Values(100)
            )
            query = db.new_query("items").where_expressions(
                Field("year"), CondType.CondGt, ArithmeticExpression("price + 1990")
            )
            query = db.new_query("items").where_expressions(
                ArithmeticExpression("(price - discount) / 2"), CondType.CondGe,
                ArithmeticExpression("year - 1990")
            )
            ```

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """
        if not isinstance(left, Expression):
            raise TypeError(f"Left expression must have 'Expression' type, got {type(left)}")
        if not isinstance(right, Expression):
            raise TypeError(f"Right expression must have 'Expression' type, got {type(right)}")

        original_left, original_right = left, right
        left = _adapt_where_operand(original_left, original_right, True)
        right = _adapt_where_operand(original_right, original_left, False)
        left_data = left._serialize()
        right_data = right._serialize()
        self.api.where_expressions(self.query_wrapper_ptr, left_data, condition.value, right_data)
        return self

    @RaiserQuery.raise_if_error
    def where_knn(self, index: str, vec: List[float],
                  param: Union[IndexSearchParamBruteForce | IndexSearchParamHnsw | IndexSearchParamIvf]) -> Query:
        """Adds a where condition to the DB query with a float_vector as args.
            `index` must be declared as float_vector index in this case

        #### Arguments:
            index (string): Field name used in condition clause (only float_vector)
            vec (list[float]): KNN value of index to be compared with
            param (:obj:`Union[IndexSearchParamBruteForce|IndexSearchParamHnsw|IndexSearchParamIvf]`):
                KNN search parameters

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            QueryError: Raises with an error message if no vec are specified
            QueryError: Raises with an error message if no param are specified or have an invalid value
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if vec is None or len(vec) == 0:
            raise QueryError("A required parameter is not specified. `vec` can't be None or empty")

        k, is_k, radius, is_radius, ef, nprobe = self.__where_knn_param(param)

        self.err_code, self.err_msg = self.api.where_knn(self.query_wrapper_ptr, index, is_k, k,
                                                         is_radius, radius, ef, nprobe, vec)
        return self

    @RaiserQuery.raise_if_error
    def where_knn_string(self, index: str, value: str,
                         param: Union[
                             IndexSearchParamBruteForce | IndexSearchParamHnsw | IndexSearchParamIvf]) -> Query:
        """Adds a where condition to the DB query with a string as args.
            `index` must be declared as float_vector index in this case.
            WARNING: Only relevant if automatic embedding is configured for this float_vector index

        #### Arguments:
            index (string): Field name used in condition clause (only float_vector)
            value (string): value to be generated using automatic embedding of KNN index value to be compared to
            param (:obj:`Union[IndexSearchParamBruteForce|IndexSearchParamHnsw|IndexSearchParamIvf]`):
                KNN search parameters

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            QueryError: Raises with an error message if no value are specified
            QueryError: Raises with an error message if no param are specified or have an invalid value
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if len(value) == 0:
            raise QueryError("A required parameter is not specified. `value` can't be None or empty")

        k, is_k, radius, is_radius, ef, nprobe = self.__where_knn_param(param)

        self.err_code, self.err_msg = self.api.where_knn_string(self.query_wrapper_ptr, index, is_k, k,
                                                                is_radius, radius, ef, nprobe, value)
        return self

    @RaiserQuery.raise_if_error
    def open_bracket(self) -> Query:
        """Opens a bracket for the where condition in the DB query

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        self.err_code, self.err_msg = self.api.open_bracket(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def close_bracket(self) -> Query:
        """Closes a bracket for the where condition in the DB query

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        self.err_code, self.err_msg = self.api.close_bracket(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def match(self, index: str, *keys: str) -> Query:
        """Adds a string EQ-condition to the DB query

        #### Arguments:
            index (string): Field name used in condition clause
            keys (*string): Value of index to be compared with. For composite indexes keys must be list,
                with value of each sub-index

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        params: list = self.__convert_strs_to_list(keys)

        self.err_code, self.err_msg = self.api.where(self.query_wrapper_ptr, index, CondType.CondEq.value,
                                                     params)
        return self

    @RaiserQuery.raise_if_error
    def dwithin(self, index: str, point: Point, distance: float) -> Query:
        """Adds a DWithin condition to the DB query

        #### Arguments:
            index (string): Field name used in condition clause
            point (:obj:`Point`): Point object used in condition clause
            distance (float): Distance in meters between point

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.dwithin(self.query_wrapper_ptr, index, point.x, point.y, distance)
        return self

    @RaiserQuery.raise_if_error
    def aggregate_sum(self, index: str) -> Query:
        """Performs a summation of values for a specified index

        #### Arguments:
            index (string): Field name for sum operation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.aggregate_sum(self.query_wrapper_ptr, index)
        return self

    @RaiserQuery.raise_if_error
    def aggregate_avg(self, index: str) -> Query:
        """Finds the average at the specified index

        #### Arguments:
            index (string): Field name for sum operation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.aggregate_avg(self.query_wrapper_ptr, index)
        return self

    @RaiserQuery.raise_if_error
    def aggregate_min(self, index: str) -> Query:
        """Finds the minimum at the specified index

        #### Arguments:
            index (string): Field name for sum operation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.aggregate_min(self.query_wrapper_ptr, index)
        return self

    @RaiserQuery.raise_if_error
    def aggregate_max(self, index: str) -> Query:
        """Finds the maximum at the specified index

        #### Arguments:
            index (string): Field name for sum operation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.aggregate_max(self.query_wrapper_ptr, index)
        return self

    @RaiserQuery.raise_if_error
    def distinct(self, *fields: str) -> Query:
        """Gets distinct values for the specified fields. Applicable to multiple data fields

        #### Arguments:
            fields (*string): Field names for distinct, fields should not be empty

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        params: list = self.__convert_strs_to_list(fields)

        self.err_code, self.err_msg = self.api.aggregate_distinct(self.query_wrapper_ptr, params)
        return self

    class _AggregateFacet(RaiserQuery):
        """An object representing the context of a Reindexer aggregate facet

        #### Attributes:
            api (module): An API module for Reindexer calls
            query_wrapper_ptr (int): A memory pointer to Reindexer query object

        """

        def __init__(self, query: Query):
            """Constructs a new Reindexer AggregateFacetRequest object

            #### Arguments:
                (:obj:`Query`): Query object for further customizations

            """

            self.rx = query.rx
            self.api = query.api
            self.query_wrapper_ptr = query.query_wrapper_ptr

        def limit(self, limit: int) -> Query._AggregateFacet:
            """Limits facet aggregation results

            #### Arguments:
                limit (int): Limit of aggregation of facet

            #### Returns:
                (:obj:`_AggregateFacet`): Facet object for further customizations

            """

            self.api.aggregation_limit(self.query_wrapper_ptr, limit)
            return self

        def offset(self, offset: int) -> Query._AggregateFacet:
            """Sets offset of the facet aggregation results

            #### Arguments:
                limit (int): Offset in facet aggregation results

            #### Returns:
                (:obj:`_AggregateFacet`): Facet object for further customizations

            """

            self.api.aggregation_offset(self.query_wrapper_ptr, offset)
            return self

        def sort(self, field: str, desc: bool = False) -> Query._AggregateFacet:
            """Sorts facets by field value

            #### Arguments:
                field (str): Item field. Use field `count` to sort by facet's count value
                desc (bool): Sort in descending order flag

            #### Returns:
                (:obj:`_AggregateFacet`): Facet object for further customizations

            """

            self.api.aggregation_sort(self.query_wrapper_ptr, field, desc)
            return self

    @RaiserQuery.raise_if_error
    def aggregate_facet(self, *fields: str) -> Query._AggregateFacet:
        """Gets facet values for the specified fields. Applicable to multiple data fields and the result of that could be sorted
            by any data column or `count` and cut off by offset and limit. In order to support this functionality,
            this method returns _AggregateFacet which has methods sort, limit and offset

        #### Arguments:
            fields (*string): Field names for facet, fields should not be empty

        #### Returns:
            (:obj:`_AggregateFacet`): Request object for further customizations

        """

        params: list = self.__convert_strs_to_list(fields)

        self.err_code, self.err_msg = self.api.aggregate_facet(self.query_wrapper_ptr, params)
        return self._AggregateFacet(self)

    @RaiserQuery.raise_if_error
    def sort(self, index: str, desc: bool = False,
             forced_sort_values: Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]] = None) -> Query:
        """Applies a sort order to the returned items. If forced_sort_values argument specified, then items equal to
            values, if found will be placed in the top positions. Forced sort is support for the first sorting field
            only

        #### Arguments:
            index (string): The index name
            desc (bool): Sort in descending order
            forced_sort_values (Union[ScalarType, list[ScalarType], tuple[list[ScalarType], ...]]):
                Value of index to match. For composite indexes keys must be list, with value of each sub-index

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        values = self.__convert_to_list(forced_sort_values)

        self.err_code, self.err_msg = self.api.sort(self.query_wrapper_ptr, index, desc, values)
        return self

    def sort_stpoint_distance(self, index: str, point: Point, desc: bool) -> Query:
        """Applies a geometry sort order to the returned items based on the shortest distance
            between geometry field and point (ST_Distance)

        #### Arguments:
            index (string): The index name
            point (:obj:`Point`): Point object used in sorting operation
            desc (bool): Sort in descending order

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        request: str = f"ST_Distance({index},ST_GeomFromText('point({point.x:.12f} {point.y:.12f})'))"
        return self.sort(request, desc)

    def sort_stfield_distance(self, first_field: str, second_field: str, desc: bool) -> Query:
        """Applies a geometry sort order to the returned items based on the shortest distance
            between 2 geometry fields (ST_Distance)

        #### Arguments:
            first_field (string): First field name used in condition
            second_field (string): Second field name used in condition
            desc (bool): Sort in descending order

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        request: str = f"ST_Distance({first_field},{second_field})"
        return self.sort(request, desc)

    @RaiserQuery.raise_if_error
    def op_and(self) -> Query:
        """The next condition will be added with AND.
            This is the default operation for WHERE statements and does not need to be called explicitly.
            Used in DSL conversion

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.op_and(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def op_or(self) -> Query:
        """The next condition will be added with OR.
            Implements short-circuiting:
            if the previous condition evaluates to true, the next will not be evaluated (except for Join conditions)

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.op_or(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def op_not(self) -> Query:
        """The next condition will be added with NOT AND.
            Implements short-circuiting: if the previous condition evaluates to false, the next will not be evaluated

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.op_not(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def request_total(self) -> Query:
        """Requests the calculation of the total number of items

        #### Arguments:
            total_name (string, optional): Name to be requested

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.request_total(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def cached_total(self) -> Query:
        """Requests the cached calculation of the total number of items

        #### Arguments:
            total_name (string, optional): Name to be requested

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.cached_total(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def limit(self, limit_items: int) -> Query:
        """Sets a limit on the number of returned items. Analogous to SQL LIMIT

        #### Arguments:
            limit_items (int): Number of rows to get from result set

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.limit(self.query_wrapper_ptr, limit_items)
        return self

    @RaiserQuery.raise_if_error
    def offset(self, start_offset: int) -> Query:
        """Sets the offset for the first selected row in the query result

        #### Arguments:
            limit_items (int): Index of the first row to get from result set

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.offset(self.query_wrapper_ptr, start_offset)
        return self

    @RaiserQuery.raise_if_error
    def debug(self, level: LogLevel) -> Query:
        """Changes the debug log level on the server

        #### Arguments:
            level (:enum:`LogLevel`): Debug log level on server

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.debug(self.query_wrapper_ptr, level.value)
        return self

    @RaiserQuery.raise_if_error
    def strict(self, mode: StrictMode) -> Query:
        """Changes the strict mode

        #### Arguments:
            mode (:enum:`StrictMode`): Strict mode

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.strict(self.query_wrapper_ptr, mode.value)
        return self

    @RaiserQuery.raise_if_error
    def explain(self) -> Query:
        """Enables query explanation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.explain(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def with_rank(self) -> Query:
        """Outputs the fulltext/float_vector rank. Allowed only with fulltext and KNN queries

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.with_rank(self.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def execute(self, timeout: timedelta = timedelta(milliseconds=0)) -> QueryResults:
        """Executes a select query

        #### Arguments:
            timeout (`datetime.timedelta`): Optional timeout for performing a server-side operation.
                Minimum is 1 millisecond; if set to a lower value, it corresponds to disabling the timeout.
                A value of 0 disables the timeout (default value)

        #### Returns:
            (:obj:`QueryResults`): A QueryResults iterator

        #### Raises:
            ApiError: Raises with an error message when query is in an invalid state
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if self.root is not None:
            return self.root.execute(timeout)

        milliseconds: int = int(timeout / timedelta(milliseconds=1))
        self.err_code, self.err_msg, wrapper_ptr, iter_count, total_count = self.api.select_query(
            self.query_wrapper_ptr, milliseconds)
        return QueryResults(self.api, wrapper_ptr, iter_count, total_count)

    @RaiserQuery.raise_if_error
    def delete(self, timeout: timedelta = timedelta(milliseconds=0)) -> int:
        """Executes the query and deletes the matching items

        #### Arguments:
            timeout (`datetime.timedelta`): Optional timeout for performing a server-side operation.
                Minimum is 1 millisecond; if set to a lower value, it corresponds to disabling the timeout.
                A value of 0 disables the timeout (default value)

        #### Returns:
            (int): Number of deleted elements

        #### Raises:
            QueryError: Raises with an error message when query is in an invalid state
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if (self.root is not None) or (len(self.join_queries) > 0):
            raise QueryError("Delete does not support joined queries")

        milliseconds: int = int(timeout / timedelta(milliseconds=1))
        self.err_code, self.err_msg, number = self.api.delete_query(self.query_wrapper_ptr, milliseconds)
        return number

    @RaiserQuery.raise_if_error
    def set_object(self, field: str, values: list[ScalarType]) -> Query:
        """Adds an object field update to the query

        #### Arguments:
            field (string): Field name
            values (list[ScalarType]): List of values to add

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            QueryError: Raises with an error message if no values are specified
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if values is None:
            raise QueryError("A required parameter is not specified. `values` can't be None")

        self.err_code, self.err_msg = self.api.set_object(self.query_wrapper_ptr, field, values)
        return self

    @RaiserQuery.raise_if_error
    def set(self, field: str, values: list[ScalarType]) -> Query:
        """Adds a field update to the query

        #### Arguments:
            field (string): Field name
            values (list[ScalarType]): List of values to add

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        values = [] if values is None else values

        self.err_code, self.err_msg = self.api.set(self.query_wrapper_ptr, field, values)
        return self

    @RaiserQuery.raise_if_error
    def drop(self, index: str) -> Query:
        """Drops a field from the items

        #### Arguments:
            index (string): Field name for drop operation

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.drop(self.query_wrapper_ptr, index)
        return self

    @RaiserQuery.raise_if_error
    def expression(self, field: str, value: str) -> Query:
        """Updates an indexed field using an arithmetical expression

        #### Arguments:
            field (string): Field name
            value (string): New value expression for field

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        self.api.expression(self.query_wrapper_ptr, field, value)
        return self

    @RaiserQuery.raise_if_error
    def update(self, timeout: timedelta = timedelta(milliseconds=0)) -> QueryResults:
        """Executes the update query, modifying the fields in the matching items

        #### Arguments:
            timeout (`datetime.timedelta`): Optional timeout for performing a server-side operation.
                Minimum is 1 millisecond; if set to a lower value, it corresponds to disabling the timeout.
                A value of 0 disables the timeout (default value)

        #### Returns:
            (:obj:`QueryResults`): A QueryResults iterator

        #### Raises:
            QueryError: Raises with an error message when query is in an invalid state
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if (self.root is not None) or (len(self.join_queries) > 0):
            raise QueryError("Update does not support joined queries")

        milliseconds: int = int(timeout / timedelta(milliseconds=1))
        self.err_code, self.err_msg, wrapper_ptr, iter_count, total_count = self.api.update_query(
            self.query_wrapper_ptr, milliseconds)
        return QueryResults(self.api, wrapper_ptr, iter_count, total_count)

    @RaiserQuery.raise_if_error
    def must_execute(self, timeout: timedelta = timedelta(milliseconds=0)) -> QueryResults:
        """Executes the query with a status check

        #### Arguments:
            timeout (`datetime.timedelta`): Optional timeout for performing a server-side operation.
                Minimum is 1 millisecond; if set to a lower value, it corresponds to disabling the timeout.
                A value of 0 disables the timeout (default value)

        #### Returns:
            (:obj:`QueryResults`): A QueryResults iterator

        #### Raises:
            ApiError: Raises with an error message when query is in an invalid state
            ApiError: Raises with an error message of API return on non-zero error code

        """

        result = self.execute(timeout)
        result.status()
        return result

    @RaiserQuery.raise_if_error
    def get(self, timeout: timedelta = timedelta(milliseconds=0)) -> (str, bool):
        """Executes the query and returns a single JSON item

        #### Arguments:
            timeout (`datetime.timedelta`): Optional timeout for performing a server-side operation.
                Minimum is 1 millisecond; if set to a lower value, it corresponds to disabling the timeout.
                A value of 0 disables the timeout (default value)

        #### Returns:
            (:tuple:string,bool): 1st string item and found flag

        #### Raises:
            ApiError: Raises with an error message when query is in an invalid state
            ApiError: Raises with an error message of API return on non-zero error code

        """

        if self.root is not None:
            return self.get()

        selected_items = self.limit(1).must_execute(timeout)
        for item in selected_items:
            return item, True

        return '', False

    @RaiserQuery.raise_if_error
    def __join(self, query: Query, field: str, join_type: JoinType) -> Query:
        """Joins queries

        #### Arguments:
            query (:obj:`Query`): Query object to join
            field (string): Joined field name
            type (:enum:`JoinType`): Join type

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            Exception: Raises with an error message when query is in an invalid state

        """

        if self.root is not None:
            return self.root.__join(query, field, join_type)

        if query.root is not None:
            raise QueryError("Query.join call on already joined query. You should create new Query")

        # index of join query
        self.api.join(self.query_wrapper_ptr, join_type.value, query.query_wrapper_ptr)

        query.root = self
        self.join_queries.append(query)
        return query

    def inner_join(self, query: Query, field: str) -> Query:
        """Joins two queries.
            Items from this query are filtered by and expanded with the data from the given query

        #### Arguments:
            query (:obj:`Query`): Query object to left join
            field (string): Joined field name. As unique identifier for the join between this query and `join_query`.
                Parameter in order for InnerJoin to work: namespace of `query` contains `field` as one of its fields
                marked as `joined`

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        return self.__join(query, field, JoinType.InnerJoin)

    def join(self, query: Query, field: str) -> Query:
        """Alias for `left_join`. Joins two queries.
            Items from this query are expanded with the data from the given query

        #### Arguments:
            query (:obj:`Query`): Query object to left join
            field (string): Joined field name. As unique identifier for the join between this query and `join_query`

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        return self.__join(query, field, JoinType.LeftJoin)

    def left_join(self, join_query: Query, field: str) -> Query:
        """Joins two queries.
            Items from this query are expanded with the data from the join_query.
            One of the conditions below must hold for `field` parameter in order for LeftJoin to work:
                namespace of `join_query` contains `field` as one of its fields marked as `joined`

        #### Arguments:
            query (:obj:`Query`): Query object to left join
            field (string): Joined field name. As unique identifier for the join between this query and `join_query`

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        return self.__join(join_query, field, JoinType.LeftJoin)

    @RaiserQuery.raise_if_error
    def merge(self, query: Query) -> Query:
        """Merges queries of the same type

        #### Arguments:
            query (:obj:`Query`): Query object to merge

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        """

        if self.root is not None:
            return self.root.merge(query)

        if query.root is not None:
            query = query.root

        query.root = self
        self.merged_queries.append(query)
        self.api.merge(self.query_wrapper_ptr, query.query_wrapper_ptr)
        return self

    @RaiserQuery.raise_if_error
    def on(self, index: str, condition: CondType, join_index: str) -> Query:
        """On specifies join condition

        #### Arguments:
            index (string): Field name from `Query` namespace should be used during join
            condition (:enum:`CondType`): Type of condition, specifies how `Query` will be joined with the latest join query issued on `Query` (e.g. `EQ`/`GT`/`SET`/...)
            join_index (string): Index-field name from namespace for the latest join query issued on `Query` should be used during join

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            QueryError: Raises with an error message when query is in an invalid state

        """

        if self.root is None:
            raise QueryError("Can't join on root query")

        self.api.on(self.query_wrapper_ptr, index, condition.value, join_index)
        return self

    @RaiserQuery.raise_if_error
    def select_fields(self, *fields: str) -> Query:
        """Sets the list of columns to be selected.
            The columns should be specified in the same case as the jsonpaths corresponding to them.
            Non-existent fields and fields in the wrong case are ignored.
            If there are no fields in this list that meet these conditions, then the filter works as "*"

        #### Arguments:
            fields (*string): List of columns to be selected

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        keys: list = self.__convert_strs_to_list(fields)

        self.err_code, self.err_msg = self.api.select_fields(self.query_wrapper_ptr, keys)
        return self

    @RaiserQuery.raise_if_error
    def functions(self, *functions: str) -> Query:
        """Adds SQL functions to the query

        #### Arguments:
            functions (*string): Functions declaration

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        funcs: list = self.__convert_strs_to_list(functions)

        self.err_code, self.err_msg = self.api.functions(self.query_wrapper_ptr, funcs)
        return self

    @RaiserQuery.raise_if_error
    def equal_position(self, *equal_position: str) -> Query:
        """Adds equal position fields to array queries

        #### Arguments:
            equal_poses (*string): Equal position fields to arrays queries

        #### Returns:
            (:obj:`Query`): Query object for further customizations

        #### Raises:
            ApiError: Raises with an error message of API return on non-zero error code

        """

        equal_pos: list = self.__convert_strs_to_list(equal_position)

        self.err_code, self.err_msg = self.api.equal_position(self.query_wrapper_ptr, equal_pos)
        return self
