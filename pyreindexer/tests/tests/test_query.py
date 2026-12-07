import copy
import json
import random
import time
import uuid
from collections.abc import Sized
from datetime import timedelta
from typing import Final

import pytest
from hamcrest import *

from pyreindexer.exceptions import ApiError, QueryError
from pyreindexer.expressions import (
    ArithmeticExpression, Field, FlatArrayLen, Now, SubQuery, TimeUnit, Values, quote_sql_field_name,
)
from pyreindexer.index_search_params import IndexSearchParamBruteForce, IndexSearchParamHnsw, IndexSearchParamIvf
from pyreindexer.point import Point
from pyreindexer.query import CondType, LogLevel, StrictMode
from pyreindexer.query_results import QueryResults
from tests.helpers.base_helper import (await_vectors_quantization, calculate_distance, create_items, get_joined,
                                       get_ns_items,
                                       random_vector)
from tests.helpers.check_helper import (check_join, check_nested_join, check_response_has_close_to_ns_items,
                                        check_response_has_only_close_to_items)
from tests.helpers.join_helper import add_nested
from tests.test_data.constants import (AGGREGATE_FUNCTIONS_MATH, JOINS_2_CASES, JOIN_METHOD, VECTOR_METRICS,
                                       vector_index_bf, vector_index_hnsw, vector_index_ivf)


class TestQuerySelect:
    def test_query_select_sized(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = query.must_execute()
        # Then ("Check that QueryResults is Sized-compatible")
        assert_that(query_result.count(), greater_than(0), "QueryResults must be greater than 0")
        assert_that(query_result.count(), equal_to(len(query_result)), "count() and len() must match")
        assert_that(query_result, instance_of(Sized), "QueryResults must be an instance of Sized")
        assert_that(issubclass(QueryResults, Sized), equal_to(True), "QueryResults must be a subclass of Sized")

    def test_query_select_where(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = list(query.where("id", CondType.CondEq, 3).execute(timeout=timedelta(seconds=1)))
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[3]]), "Wrong query results")

    def test_query_select_where_array(self, db, namespace, index, array_index_and_items):
        # Given("Create namespace with array index and items")
        items = array_index_and_items
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = list(query.where("arr", CondType.CondEq, [2, 3]).must_execute())
        # Then ("Check that selected item is in result")
        expected_items = [items[i] for i in [1, 2, 3]]
        assert_that(query_result, equal_to(expected_items), "Wrong query results")

    def test_query_select_all(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = list(query.execute())
        # Then ("Check that all items are in result")
        assert_that(query_result, equal_to(items), "Wrong query results")

    def test_query_select_fields(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with select fields")
        select_result = list(query.select_fields("id").must_execute())
        # Then ("Check that selected items are in result")
        ids = [{"id": i["id"]} for i in items]
        assert_that(select_result, equal_to(ids), "Wrong query results")

    def test_query_select_get_true(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with get")
        query_result = list(query.get())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[0], True]), "Wrong query results")

    def test_query_select_get_false(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with get")
        query_result = list(query.where("id", CondType.CondEq, 99).get())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(["", False]), "Wrong query results")

    def test_query_select_where_cond_any(self, db, namespace, index, sparse_index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with cond any")
        query_result = list(query.where("val", CondType.CondAny, None).must_execute())
        # Then ("Check that all items is in result")
        assert_that(query_result, equal_to(items), "Wrong query results")

    def test_query_select_where_cond_empty(self, db, namespace, index, sparse_index, items):
        # Given("Create namespace with index and items")
        # Given ("Create item without sparse field")
        item_empty = {"id": -1}
        db.item.insert(namespace, item_empty)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with cond empty")
        query_result = list(query.where("val", CondType.CondEmpty, None).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([item_empty]), "Wrong query results")

    def test_query_select_where_cond_like(self, db, namespace, indexes, items):
        # Given("Create namespace with indexes and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with cond like")
        query_result = list(query.where("val", CondType.CondLike, "test%").must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items), "Wrong query results")

    def test_query_select_where_query_field(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        sub_query = (db.query.new(namespace)
                     .select_fields("id")
                     .where("id", CondType.CondLt, 5)
                     .where("id", CondType.CondGe, 2))
        # When ("Make select query with where_subquery")
        query_result = list(db.query.new(namespace).where_subquery('id', CondType.CondSet, sub_query).execute())
        # Then ("Check that selected item is in result")
        expected_items = [items[i] for i in [2, 3, 4]]
        assert_that(query_result, equal_to(expected_items), "Wrong query results")

    def test_query_select_where_query_all(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        sub_query = db.query.new(namespace).select_fields("id").where("id", CondType.CondLt, 5)
        # When ("Make select query with where_query and subquery")
        query_result = list(db.query.new(namespace).where_query(sub_query, CondType.CondGe, 2).execute())
        # Then ("Check that all items selected in result")
        assert_that(query_result, equal_to(items), "Wrong query results")

    def test_query_select_where_query_array(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        sub_query = db.query.new(namespace).select_fields("id").where("id", CondType.CondEq, 5)
        # When ("Make select query with where_query and subquery")
        query_result = list(db.query.new(namespace).where_query(sub_query, CondType.CondSet, [2, 3, 5]).execute())
        # Then ("Check result contains all expected items")
        assert_that(query_result, equal_to(items), "Wrong query results")

    def test_query_select_where_query_empty(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        sub_query = db.query.new(namespace).select_fields("id").where("id", CondType.CondEq, 5)
        # When ("Make select query with where_query and subquery")
        query_result = list(db.query.new(namespace).where_query(sub_query, CondType.CondLe, 2).execute())
        # Then ("Check that result is empty")
        assert_that(query_result, empty(), "Wrong query results")

    def test_query_select_where_composite(self, db, namespace, composite_index, items):
        # Given("Create namespace with composite index")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with where_composite")
        query_result = list(query.where_composite("comp_idx", CondType.CondEq, (1, "testval1")).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1]]), "Wrong query results")

    @pytest.mark.parametrize("value", [
        [[1, "testval1"], [2, "testval2"]],
        [(1, "testval1"), (2, "testval2")],
        ([1, "testval1"], [2, "testval2"])
    ])
    def test_query_select_where_composite_multiple_results(self, db, namespace, composite_index, items, value):
        # Given("Create namespace with composite index")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with where_composite")
        query_result = list(query.where_composite("comp_idx", CondType.CondEq, value).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1], items[2]]), "Wrong query results")

    def test_query_select_where_uuid(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given ("Create uuid index")
        db.index.create(namespace, {"name": "uuid", "json_paths": ["uuid"], "field_type": "uuid", "index_type": "hash"})
        # Given ("Create items")
        items = [{"id": 0, "uuid": "f0dbda48-1b92-4aa1-b4dc-39b6867a202e"},
                 {"id": 1, "uuid": "189005c5-106f-4582-9838-f7a5b18649fc"},
                 {"id": 2, "uuid": "50005725-dd9d-4891-a9bc-7c7cb0ed2a3d"}]
        create_items(db, namespace, items)
        # When ("Make select query with where_uuid (single value)")
        query = db.query.new(namespace)
        item = random.choice(items)
        uuid_value = uuid.UUID(item["uuid"])
        query_result = list(query.where_uuid("uuid", CondType.CondEq, uuid_value).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([item]), "Wrong query results")

        # When ("Make select query with where_uuid (multiple values)")
        query = db.query.new(namespace)
        chosen_items = random.sample(items, 2)
        uuid_values = [uuid.UUID(i["uuid"]) for i in chosen_items]
        query_result = list(query.where_uuid("uuid", CondType.CondSet, uuid_values).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, contains_inanyorder(*chosen_items), "Wrong query results")

    def test_query_select_where_uuid_array(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given ("Create array uuid index")
        db.index.create(namespace, {"name": "uuid", "json_paths": ["uuid"], "field_type": "uuid", "index_type": "hash",
                                    "is_array": True})
        # Given ("Create items")
        items = [{"id": 0, "uuid": ["f0dbda48-1b92-4aa1-b4dc-39b6867a202e"]},
                 {"id": 1, "uuid": ["189005c5-106f-4582-9838-f7a5b18649fb", "189005c5-106f-4582-9838-f7a5b18649fc"]},
                 {"id": 2, "uuid": ["50005725-dd9d-4891-a9bc-7c7cb0ed2a3a", ["50005725-dd9d-4891-a9bc-7c7cb0ed2a3b"]]}]
        create_items(db, namespace, items)
        # When ("Make select query with where_uuid")
        query = db.query.new(namespace)
        item = items[-1]
        uuid_value = uuid.UUID(item["uuid"][1][0])
        query_result = list(query.where_uuid("uuid", CondType.CondEq, uuid_value).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([item]), "Wrong query results")

    def test_query_select_where_between_fields(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 0.5}, {"id": 1, "age": 1}, {"id": 2, "age": 20}]
        for item in items:
            db.item.insert(namespace, item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with where_between_fields")
        query_result = list(query.where_between_fields("id", CondType.CondEq, "age").must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1]]), "Wrong query results")

    def test_query_select_with_brackets_and_ops(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with brackets and different op")
        query = (query.where("id", CondType.CondEq, 0)
                 .op_or().open_bracket()
                 .op_and().where("id", CondType.CondGe, 2)
                 .op_or().where("id", CondType.CondLt, 7)
                 .op_not().where("id", CondType.CondSet, [1, 6])

                 .op_and().open_bracket()
                 .op_not().where("id", CondType.CondRange, [5, 9])
                 .close_bracket()

                 .close_bracket())
        query_result = list(query.must_execute())
        # Then ("Check that selected items are in result")
        expected_items = [items[i] for i in [0, 2, 3, 4]]
        assert_that(query_result, equal_to(expected_items), "Wrong query results")

    def test_query_select_match(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create string index")
        db.index.create(namespace, {"name": "val", "json_paths": ["val"], "field_type": "string", "index_type": "hash"})
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with match")
        query_result = list(query.match("val", "testval1", "testval2").must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1], items[2]]), "Wrong query results")

        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with match and empty result")
        query_result = list(query.match("val", "testval").must_execute())
        # Then ("Check that result is empty")
        assert_that(query_result, empty(), "Wrong query results")

    def test_query_select_dwithin(self, db, namespace, index, rtree_index_and_items):
        # Given("Create namespace with rtree index and items")
        items = rtree_index_and_items
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with dwithin")
        query_result = list(query.dwithin("rtree", Point(3, 2.5), 2.2).must_execute())
        # Then ("Check that selected item is in result")
        expected_items = [items[i] for i in [2, 3, 4]]
        assert_that(query_result, equal_to(expected_items), "Wrong query results")

    def test_query_select_equal_position(self, db, namespace, index, array_indexes_and_items):
        # Given("Create namespace with array indexes and items")
        items = array_indexes_and_items
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with equal_position")
        query.where("arr1", CondType.CondEq, 1).where("arr2", CondType.CondEq, 1)
        query_result = list(query.equal_position("arr1", "arr2").must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1]]), "Wrong query results")

    def test_query_select_limit_offset(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with limit and offset")
        query_result = list(query.limit(3).offset(1).must_execute())
        # Then ("Check that selected items are in result")
        expected_items = [items[i] for i in [1, 2, 3]]
        assert_that(query_result, equal_to(expected_items), "Wrong query results")

    @pytest.mark.parametrize("func_total", ["request_total", "cached_total"])
    def test_query_select_request_total(self, db, namespace, index, items, func_total):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with limit and offset")
        query_result = getattr(query, func_total)().limit(1).must_execute()
        # Then ("Check that total is in result")
        assert_that(query_result.total_count(), equal_to(len(items)), "Unexpected total in query results")
        assert_that(query_result.total_count(), not_(equal_to(query_result.count())),
                    "Unexpected total in query results")

    def test_query_select_with_rank(self, db, namespace, index, ft_index_and_items):
        # Given("Create namespace with ft index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = list(query.where("ft", CondType.CondEq, "word~").with_rank().must_execute())
        # Then ("Check that selected item is in result with rank")
        for res_item in query_result:
            assert_that(res_item, has_entries("id", is_(int), "ft", is_(str), "rank()", is_(float)),
                        "Wrong query results")

    def test_query_select_functions(self, db, namespace, index, ft_index_and_items):
        # Given("Create namespace with ft index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query.where("ft", CondType.CondEq, "word~")
        query_result = list(query.functions("ft=highlight(<,>)", "ft=highlight(!!,!)").must_execute())
        # Then ("Check that selected item is in result and highlighted (the first function is applied)")
        query_results_ft = [i["ft"] for i in query_result]
        expected_ft_content = ["one <word>", "<sword> two", "three <work> 333"]
        assert_that(query_results_ft, contains_inanyorder(*expected_ft_content), "Wrong query results")

    def test_query_select_explain(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with explain")
        query_result = query.explain().must_execute()
        # Then ("Check that selected items are in result")
        assert_that(list(query_result), equal_to(items), "Wrong query results")
        # Then ("Check that explain is in result")
        explain_results = json.loads(query_result.get_explain_results())
        assert_that(explain_results, has_entries(selectors=is_(list), sort_index="-", total_us=is_(int)),
                    "Wrong explain results")

    @pytest.mark.parametrize("debug_level", LogLevel)
    def test_query_select_debug(self, db, namespace, index, items, debug_level):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query")
        query_result = list(query.debug(debug_level).where("id", CondType.CondEq, 1).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[1]]), "Wrong query results")

    def test_query_select_strict_mode_empty(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with strict mode")
        query_result = list(query.strict(StrictMode.Empty).where("rand", CondType.CondEq, 1).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, empty(), "Wrong query results")

    @pytest.mark.parametrize("strict_mode", [StrictMode.NotSet, StrictMode.Names])
    def test_query_select_strict_mode_names_default(self, db, namespace, index, items, strict_mode):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with strict mode")
        query.strict(strict_mode).where("rand", CondType.CondEq, 1)
        err_msg = "Current query strict mode allows filtering by existing fields only. " \
                  f"There are no fields with name 'rand' in namespace '{namespace}'"
        assert_that(calling(query.execute).with_args(), raises(ApiError, pattern=err_msg))

    def test_query_select_strict_mode_indexes(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with strict mode")
        query.strict(StrictMode.Indexes).where("rand", CondType.CondEq, 1)
        err_msg = "Current query strict mode allows filtering by indexes only. " \
                  f"There are no indexes with name 'rand' in namespace '{namespace}'"
        assert_that(calling(query.execute).with_args(), raises(ApiError, pattern=err_msg))

    def test_query_select_wal_any(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with lsn any")
        err_msg = "WAL queries are not supported"
        query.where("#lsn", CondType.CondAny, None)
        assert_that(calling(query.execute).with_args(), raises(ApiError, pattern=err_msg))


class TestQuerySelectAggregations:
    @pytest.mark.parametrize("calculate, aggregate_func", AGGREGATE_FUNCTIONS_MATH)
    def test_query_select_aggregations_math(self, db, namespace, index, items, calculate, aggregate_func):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with aggregations")
        query_result = getattr(query, aggregate_func)("id").must_execute()
        # Then ("Check that result is empty")
        assert_that(list(query_result), empty(), "Wrong query results")
        # Then ("Check aggregation results")
        ids_list = list(range(len(items)))
        expected_agg_result = [{"value": calculate(ids_list), "type": aggregate_func.split("_")[-1], "fields": ["id"]}]
        assert_that(query_result.get_agg_results(), equal_to(expected_agg_result), "Wrong aggregation results")

    @pytest.mark.parametrize("calculate, aggregate_func", AGGREGATE_FUNCTIONS_MATH)
    def test_query_select_aggregations_math_negative(self, db, namespace, index, calculate, aggregate_func):
        # Given("Create namespace with index")
        # Given("Create new items")
        items = [{"id": -i} for i in range(5)]
        for item in items:
            db.item.insert(namespace, item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with aggregations")
        query_result = getattr(query, aggregate_func)("id").must_execute()
        # Then ("Check that result is empty")
        assert_that(list(query_result), empty(), "Wrong query results")
        # Then ("Check aggregation results")
        ids_list = [i["id"] for i in items]
        expected_agg_result = [{"value": calculate(ids_list), "type": aggregate_func.split("_")[-1], "fields": ["id"]}]
        assert_that(query_result.get_agg_results(), equal_to(expected_agg_result), "Wrong aggregation results")

    def test_query_select_distinct(self, db, namespace, index, index_and_duplicate_items):
        # Given("Create namespace with index and duplicate items")
        items = index_and_duplicate_items
        # When ("Make select query with distinct")
        query = db.query.new(namespace)
        query.distinct("idx")
        query_result = query.must_execute()
        # Then ("Check that only distinct items is in result")
        expected_ids = [0, 1, 3]
        expected_items = [items[i] for i in expected_ids]
        assert_that(list(query_result), equal_to(expected_items))
        # Then ("Check aggregation results")
        expected_ids_str = [str(i) for i in expected_ids]
        assert_that(query_result.get_agg_results(),
                    has_item(has_entries(type="distinct", fields=["idx"],
                                         distincts=contains_inanyorder(*expected_ids_str))))

    def test_query_select_distinct_sort_offset_limit(self, db, namespace, index, index_and_duplicate_items):
        # Given("Create namespace with index and duplicate items")
        items = index_and_duplicate_items
        # When ("Make select query with distinct")
        query = db.query.new(namespace)
        query.distinct("idx").sort("id", True).limit(2).offset(1)
        query_result = query.must_execute()
        # Then ("Check that only distinct items is in result")
        expected_ids = [1, 0]
        expected_items = [items[i] for i in expected_ids]
        assert_that(list(query_result), equal_to(expected_items))
        # Then ("Check aggregation results")
        expected_ids_str = [str(i) for i in expected_ids]
        assert_that(query_result.get_agg_results(),
                    has_item(has_entries(type="distinct", fields=["idx"],
                                         distincts=contains_inanyorder(*expected_ids_str))))

    def test_query_select_multi_distinct(self, db, namespace, index):
        # Given("Create namespace with index and duplicate items")
        db.index.create(namespace, {"name": "idx1", "json_paths": ["idx1"], "field_type": "int", "index_type": "hash"})
        db.index.create(namespace, {"name": "id2x", "json_paths": ["idx2"], "field_type": "int", "index_type": "tree"})
        items = [{"id": 0, "idx1": 0, "idx2": 0},
                 {"id": 1, "idx1": 0, "idx2": 1},
                 {"id": 2, "idx1": 2, "idx2": 0},
                 {"id": 3, "idx1": 0, "idx2": 0}]
        create_items(db, namespace, items)
        # When ("Make select query with multiple fields distinct")
        query = db.query.new(namespace)
        query.distinct("idx1", "idx2")
        query_result = query.must_execute()
        # Then ("Check that only distinct items is in result")
        expected_items = items[:-1]
        assert_that(list(query_result), equal_to(expected_items))
        # Then ("Check aggregation results")
        expected_ids_str = [[str(i["idx1"]), str(i["idx2"])] for i in expected_items]
        assert_that(
            query_result.get_agg_results(),
            has_item(has_entries(type="distinct", fields=["idx1", "idx2"],
                                 distincts=contains_inanyorder(*expected_ids_str)))
        )

    def test_query_select_facet(self, db, namespace, index, index_and_duplicate_items):
        # Given("Create namespace with index and duplicate items")
        # When ("Make select query with facet")
        query = db.query.new(namespace)
        query.aggregate_facet("idx")
        query_result = query.must_execute()
        # Then ("Check that result is empty")
        assert_that(list(query_result), empty())
        # Then ("Check aggregation results")
        expected_facets = [{"count": 1, "values": ["0"]}, {"count": 2, "values": ["1"]}, {"count": 1, "values": ["3"]}]
        assert_that(query_result.get_agg_results(),
                    has_item(has_entries(type="facet", fields=["idx"],
                                         facets=contains_inanyorder(*expected_facets))))

    def test_query_select_facet_sort_offset_limit(self, db, namespace, index, index_and_duplicate_items):
        # Given("Create namespace with index and duplicate items")
        # When ("Make select query with facet")
        query = db.query.new(namespace)
        query.aggregate_facet("id", "idx").sort("id", True).limit(2).offset(1)
        query_result = query.must_execute()
        # Then ("Check that result is empty")
        assert_that(list(query_result), empty(), "Wrong query results")
        # Then ("Check aggregation results")
        expected_facets = [{"count": 1, "values": ["2", "1"]}, {"count": 1, "values": ["1", "1"]}]
        assert_that(query_result.get_agg_results(),
                    has_item(has_entries(type="facet", fields=["id", "idx"],
                                         facets=contains_inanyorder(*expected_facets))))


class TestQuerySelectWhereExpressions:
    def test_query_select_where_expressions_field_field(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 0}, {"id": 1, "age": 11}, {"id": 2, "age": 2}]
        create_items(db, namespace, items)
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("id"), CondType.CondEq, Field("age")).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[0], items[2]]))

    def test_query_select_where_expressions_field_values(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 10}, {"id": 1, "age": 11}, {"id": 2, "age": 12}]
        create_items(db, namespace, items)
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("id"), CondType.CondEq, Values(2)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to([items[2]]))
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("id"), CondType.CondSet, Values([0, 1])).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[:2]))

    def test_query_select_where_expressions_with_op(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 0}, {"id": 1, "age": 1}, {"id": 2, "age": 2}, {"id": 33, "age": 333}]
        create_items(db, namespace, items)
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("id"), CondType.CondEq, Field("age")).op_and().
                            where("id", CondType.CondGt, 0).op_or().
                            where_expressions(Field("id"), CondType.CondEq, Values(33)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[1:3]))

    @pytest.mark.parametrize("unit, items_cnt", [
        (TimeUnit.SEC, 2), (TimeUnit.MSEC, 3), (TimeUnit.USEC, 4), (TimeUnit.NSEC, 5)
    ])
    def test_query_select_where_expressions_field_function_now(self, db, namespace, index, unit, items_cnt):
        # Given("Create namespace with index")
        # Given("Create items")
        time_now = int(time.time())
        items = [{"id": 0, "age": 0},
                 {"id": 1, "age": time_now},
                 {"id": 2, "age": time_now * 1e3},
                 {"id": 3, "age": time_now * 1e6},
                 {"id": 4, "age": time_now * 1e9}]
        create_items(db, namespace, items)
        query = db.query.new(namespace)
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("age"), CondType.CondLe, Now(unit)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[:items_cnt]))

    def test_query_select_where_expressions_function_flat_array_len_values(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "arr": []}, {"id": 1, "arr": [1]}, {"id": 2, "arr": [1, 2]}, {"id": 3, "arr": [1, 2, 3]}]
        create_items(db, namespace, items)
        query = db.query.new(namespace)
        # When ("Make select query with where_expressions")
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(FlatArrayLen("arr"), CondType.CondGe, Values(2)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[2:]))

    def test_query_select_where_expressions_field_subquery(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 10}, {"id": 1, "age": 11}, {"id": 2, "age": 1}, {"id": 3, "age": 0}]
        create_items(db, namespace, items)
        query = db.query.new(namespace)
        # When ("Make select query with where_expressions")
        sub_query = db.query.new(namespace).select_fields("age").where("id", CondType.CondGt, 1)
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(Field("id"), CondType.CondEq, SubQuery(sub_query)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[:2]))

    def test_query_select_where_expressions_subquery_values(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "age": 2}, {"id": 1, "age": 3}, {"id": 2, "age": 1}, {"id": 3, "age": 0}]
        create_items(db, namespace, items)
        query = db.query.new(namespace)
        # When ("Make select query with where_expressions")
        sub_query = db.query.new(namespace).select_fields("age").where("id", CondType.CondEq, 3)
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(SubQuery(sub_query), CondType.CondEq, Values(0)).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items))

        # When ("Make select query with where_expressions (empty result)")
        sub_query = db.query.new(namespace).select_fields("id").where("age", CondType.CondLt, 5)
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(SubQuery(sub_query), CondType.CondGe, Values(5)).must_execute())
        # Then ("Check that result is empty")
        assert_that(query_result, empty())

    def test_query_select_where_expressions_subquery_function_now(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        time_now = int(time.time())
        items = [{"id": time_now + 2, "age": time_now - 2}, {"id": time_now - 2, "age": time_now + 2}]
        create_items(db, namespace, items)
        # When ("Make select query with where_expressions")
        sub_query = db.query.new(namespace).select_fields("age").where_expressions(Field("id"), CondType.CondGe, Now())
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(SubQuery(sub_query), CondType.CondLe, Now()).must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items))

        # When ("Make select query with where_expressions (empty result)")
        sub_query = db.query.new(namespace).select_fields("age").where_expressions(Field("id"), CondType.CondGe, Now())
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(SubQuery(sub_query), CondType.CondGt, Now()).must_execute())
        # Then ("Check that result is empty")
        assert_that(query_result, empty())

    def test_query_select_where_expressions_function_flat_array_subquery(self, db, namespace, index):
        # Given("Create namespace with index")
        # Given("Create items")
        items = [{"id": 0, "arr": []}, {"id": 1, "arr": [10]}, {"id": 2, "arr": [10, 20]}, {"id": 5, "arr": [1, 2, 3]}]
        create_items(db, namespace, items)
        query = db.query.new(namespace)
        # When ("Make select query with where_expressions")
        sub_query = (db.query.new(namespace).select_fields("id").
                     where_expressions(FlatArrayLen("arr"), CondType.CondLe, Values(2)))
        query = db.query.new(namespace)
        query_result = list(query.where_expressions(FlatArrayLen("arr"), CondType.CondSet, SubQuery(sub_query)).
                            must_execute())
        # Then ("Check that selected item is in result")
        assert_that(query_result, equal_to(items[:-1]))


class TestQuerySelectArithmeticExpressions:
    @pytest.fixture
    def arithmetic_items(self, db, namespace, index):
        items = [
            {"id": 0, "price": 10, "discount": 2, "quantity": 1, "arr": [], "not": 0},
            {"id": 1, "price": 20, "discount": 5, "quantity": 2, "arr": [1], "not": 1},
            {"id": 2, "price": 30, "discount": 6, "quantity": 3, "arr": [1, 2], "not": 2},
            {"id": 3, "price": 40, "discount": 10, "quantity": 4, "arr": [1, 2, 3], "not": 3},
        ]
        create_items(db, namespace, items)
        return items

    @pytest.mark.parametrize("left, condition, right, expected_ids", [
        (ArithmeticExpression("price * 2"), CondType.CondGt, Values(50), [2, 3]),
        (ArithmeticExpression("(price - discount) / 2"), CondType.CondGe, Values(10), [2, 3]),
        (ArithmeticExpression("price / quantity"), CondType.CondEq, Values(10), [0, 1, 2, 3]),
        (ArithmeticExpression("-(price - discount)"), CondType.CondLt, Values(-10), [1, 2, 3]),
        (ArithmeticExpression("price * quantity + 0.5"), CondType.CondEq, Values(40.5), [1]),
        (ArithmeticExpression("2 + 3 * 4"), CondType.CondEq, Values(14), [0, 1, 2, 3]),
        (ArithmeticExpression("(2 + 3) * 4"), CondType.CondEq, Values(20), [0, 1, 2, 3]),
        (ArithmeticExpression("price - discount"), CondType.CondLt, Field("price"), [0, 1, 2, 3]),
        (Field("price"), CondType.CondEq, ArithmeticExpression("discount * 4"), [1, 3]),
        (ArithmeticExpression("price - discount"), CondType.CondEq,
         ArithmeticExpression("quantity * 8"), [0, 2]),
        (Values(25), CondType.CondLt, ArithmeticExpression("price + 1"), [2, 3]),
        (ArithmeticExpression("price / 10"), CondType.CondSet, Values([1, 3]), [0, 2]),
        (ArithmeticExpression("price / 10"), CondType.CondRange, Values([2, 3]), [1, 2]),
        (ArithmeticExpression("price / 10"), CondType.CondAllSet, Values(2), [1]),
        (ArithmeticExpression("flat_array_len(arr) + 1"), CondType.CondEq, Field("quantity"), [0, 1, 2, 3]),
        (ArithmeticExpression('"not" + 1'), CondType.CondEq, Values(3), [2]),
    ])
    def test_arithmetic_operands(self, db, namespace, arithmetic_items, left, condition, right, expected_ids):
        query = db.query.new(namespace).where_expressions(left, condition, right).sort("id")
        assert_that(list(query.must_execute()), equal_to([arithmetic_items[i] for i in expected_ids]))

    @pytest.mark.parametrize("subquery_on_left", [False, True])
    def test_arithmetic_subquery(self, db, namespace, arithmetic_items, subquery_on_left):
        sub_query = db.query.new(namespace).select_fields("price").where("id", CondType.CondEq, 2)
        left, right = ArithmeticExpression("price + 10"), SubQuery(sub_query)
        if subquery_on_left:
            left, right = right, left
        query = db.query.new(namespace).where_expressions(left, CondType.CondEq, right).sort("id")
        assert_that(list(query.must_execute()), equal_to([arithmetic_items[1]]))

    def test_arithmetic_in_subquery(self, db, namespace, arithmetic_items):
        sub_query = (db.query.new(namespace).select_fields("id")
                     .where_expressions(ArithmeticExpression("price - discount"), CondType.CondGt, Values(20)))
        query = db.query.new(namespace).where_expressions(Field("id"), CondType.CondSet, SubQuery(sub_query)).sort("id")
        assert_that(list(query.must_execute()), equal_to(arithmetic_items[2:]))

    def test_arithmetic_logical_operations(self, db, namespace, arithmetic_items):
        query = (db.query.new(namespace)
                 .open_bracket()
                 .where_expressions(ArithmeticExpression("price * 2"), CondType.CondGt, Values(50))
                 .op_not().where_expressions(ArithmeticExpression("discount + 1"), CondType.CondEq, Values(11))
                 .close_bracket()
                 .op_or().where_expressions(ArithmeticExpression("price + 1"), CondType.CondEq, Values(11))
                 .where("quantity", CondType.CondGt, 0).sort("id"))
        assert_that(list(query.must_execute()), equal_to([arithmetic_items[0], arithmetic_items[2]]))

    @pytest.mark.parametrize("unit, scale", [
        (TimeUnit.SEC, 1), (TimeUnit.MSEC, 1000), (TimeUnit.USEC, 1000000), (TimeUnit.NSEC, 1000000000),
    ])
    def test_arithmetic_now(self, db, namespace, index, unit, scale):
        timestamp = int(time.time()) * scale
        items = [{"id": 0, "timestamp": timestamp - 3600 * scale},
                 {"id": 1, "timestamp": timestamp + 3600 * scale}]
        create_items(db, namespace, items)
        query = db.query.new(namespace).where_expressions(
            ArithmeticExpression(f"now({unit}) - timestamp"), CondType.CondGt, Values(0)
        )
        assert_that(list(query.must_execute()), equal_to([items[0]]))

    @pytest.mark.parametrize("expression", ["", "price +", "(price * 2", "serial() + 1"])
    def test_invalid_arithmetic(self, db, namespace, arithmetic_items, expression):
        query = db.query.new(namespace).where_expressions(
            ArithmeticExpression(expression), CondType.CondEq, Values(1)
        )
        with pytest.raises(ApiError):
            query.must_execute()

    @pytest.mark.parametrize("condition, values", [
        (CondType.CondLike, Values("1%")), (CondType.CondAny, Values([])), (CondType.CondEmpty, Values([])),
    ])
    def test_unsupported_arithmetic_condition(self, db, namespace, arithmetic_items, condition, values):
        query = db.query.new(namespace).where_expressions(ArithmeticExpression("price + 1"), condition, values)
        with pytest.raises(ApiError, match="not supported"):
            query.must_execute()

    @pytest.mark.parametrize("expression", [None, 1, 1.5, [], {}, Field("price")])
    def test_arithmetic_requires_string(self, expression):
        with pytest.raises(TypeError, match="Arithmetic expression must be a string"):
            ArithmeticExpression(expression)

    def test_arithmetic_update_and_delete(self, db, namespace, arithmetic_items):
        db.query.new(namespace).where_expressions(
            ArithmeticExpression("price * 2"), CondType.CondEq, Values(60)
        ).expression("price", "price + 1").update()
        updated = {**arithmetic_items[2], "price": 31}
        assert_that(list(db.query.new(namespace).where("price", CondType.CondEq, 31).must_execute()),
                    equal_to([updated]))
        assert_that(db.query.new(namespace).where_expressions(
            ArithmeticExpression("id + 1"), CondType.CondGe, Values(4)
        ).delete(), equal_to(1))
        assert_that(list(db.query.new(namespace).sort("id").must_execute()),
                    equal_to([arithmetic_items[0], arithmetic_items[1], updated]))

    def test_now_and_flat_array_len_beside_arithmetic(self, db, namespace, arithmetic_items):
        assert_that(list(db.query.new(namespace).where_expressions(
            Now(), CondType.CondGt, Field("price")).sort("id").must_execute()),
            equal_to(arithmetic_items))
        assert_that(list(db.query.new(namespace).where_expressions(
            ArithmeticExpression("price * 2"), CondType.CondLt, Now()).sort("id").must_execute()),
            equal_to(arithmetic_items))
        assert_that(list(db.query.new(namespace).where_expressions(
            Now(TimeUnit.MSEC), CondType.CondGt, ArithmeticExpression("price * 2")).sort("id").must_execute()),
            equal_to(arithmetic_items))
        assert_that(list(db.query.new(namespace).where_expressions(
            FlatArrayLen("arr"), CondType.CondEq, ArithmeticExpression("id")).sort("id").must_execute()),
            equal_to(arithmetic_items))
        assert_that(list(db.query.new(namespace).where_expressions(
            ArithmeticExpression("id"), CondType.CondEq, FlatArrayLen("not")).sort("id").must_execute()),
            equal_to([arithmetic_items[1]]))

    @pytest.mark.parametrize("field, expected", [
        ("id", "flat_array_len(id)"),
        ("nested.field", "flat_array_len(nested.field)"),
        ("arr[*]", "flat_array_len(arr[*])"),
        ("arr[0]", "flat_array_len(arr[0])"),
        ("#pk", "flat_array_len(#pk)"),
        ("@x", "flat_array_len(@x)"),
        ("now", "flat_array_len(now)"),
        ("true", 'flat_array_len("true")'),
        ("False", 'flat_array_len("False")'),
        ("NULL", 'flat_array_len("NULL")'),
        ("not", 'flat_array_len("not")'),
        ("Select", 'flat_array_len("Select")'),
        ("equal_position", 'flat_array_len("equal_position")'),
        ("123", 'flat_array_len("123")'),
        ("a+b", 'flat_array_len("a+b")'),
        ("a.*", 'flat_array_len("a.*")'),
        ('a"b', 'flat_array_len("a\\"b")'),
        ("цена", 'flat_array_len("цена")'),
    ])
    def test_flat_array_len_arithmetic_quoting(self, field, expected):
        assert_that(FlatArrayLen(field).arithmetic_text(), equal_to(expected))
        assert_that(quote_sql_field_name(field), equal_to(expected[len("flat_array_len("):-1]))

    def test_now_arithmetic_text(self):
        assert_that(Now().arithmetic_text(), equal_to("now(sec)"))
        assert_that(Now(TimeUnit.MSEC).arithmetic_text(), equal_to("now(msec)"))


class TestQuerySelectSort:
    @pytest.mark.parametrize("is_reversed", [False, True])
    def test_query_select_sort(self, db, namespace, index, items_shuffled, is_reversed):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with sort")
        query_result = list(query.sort("id", is_reversed).must_execute())
        # Then ("Check that selected items are sorted")
        expected_items = sorted(items_shuffled, key=lambda x: x["id"], reverse=is_reversed)
        assert_that(query_result, equal_to(expected_items))

    def test_query_select_sort_expression(self, db, namespace, index, items_shuffled):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with expression sort")
        query_result = list(query.sort("abs(-2 * id) + 1.5").must_execute())
        # Then ("Check that items are sorted")
        expected_items = sorted(items_shuffled, key=lambda x: x["id"])
        assert_that(query_result, equal_to(expected_items))

    @pytest.mark.parametrize("forced_values, expected_ids", [
        (4, [4, 0, 1, 2, 3]),
        ([1, 3], [1, 3, 0, 2, 4])
    ])
    @pytest.mark.parametrize("is_reversed", [False, True])
    def test_query_select_forced_sort(self, db, namespace, index, items_shuffled, forced_values, expected_ids,
                                      is_reversed):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with forced sort")
        query_result = list(query.sort("id", is_reversed, forced_values).must_execute())
        # Then ("Check that selected items are sorted")
        expected_items = [item for i in expected_ids for item in items_shuffled if item["id"] == i]
        if is_reversed:
            expected_items.reverse()
        assert_that(query_result, equal_to(expected_items))

    @pytest.mark.parametrize("is_reversed", [False, True])
    def test_query_select_sort_stpoint(self, db, namespace, index, rtree_index_and_items, is_reversed):
        # Given("Create namespace with rtree index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with sort point distance")
        point = Point(1.1, 1.5)
        query_result = list(query.sort_stpoint_distance("rtree", point, is_reversed).must_execute())
        # Then ("Check that selected items are sorted")
        expected_items = sorted(rtree_index_and_items, key=lambda i: calculate_distance(i["rtree"], [point.x, point.y]),
                                reverse=is_reversed)
        assert_that(query_result, equal_to(expected_items))

    @pytest.mark.parametrize("is_reversed", [False, True])
    def test_query_select_sort_stfield(self, db, namespace, index, is_reversed):
        # Given("Create namespace with index")
        # Given("Create 2 rtree indexes and items")
        db.index.create(namespace, {"name": "rtree1", "json_paths": ["rtree1"], "field_type": "point",
                                    "index_type": "rtree", "rtree_type": "rstar"})
        db.index.create(namespace, {"name": "rtree2", "json_paths": ["rtree2"], "field_type": "point",
                                    "index_type": "rtree", "rtree_type": "rstar"})
        items = [{"id": i, "rtree1": [i, i ** 2], "rtree2": [i, i ** 3 - 4.5]} for i in range(1, 6)]
        for item in items:
            db.item.insert(namespace, item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make select query with sort fields distance")
        query_result = list(query.sort_stfield_distance("rtree1", "rtree2", is_reversed).must_execute())
        # Then ("Check that selected items are sorted")
        expected_items = sorted(items, key=lambda i: calculate_distance(i["rtree1"], i["rtree2"]), reverse=is_reversed)
        assert_that(query_result, equal_to(expected_items))

    def test_query_select_sort_strict_mode_indexes(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Try to select query with strict and sort non-existent index")
        query.strict(StrictMode.Indexes).sort("rand")
        err_msg = "Current query strict mode allows sort by index fields only. " \
                  f"There are no indexes with name 'rand' in namespace '{namespace}'"
        assert_that(calling(query.execute).with_args(), raises(ApiError, pattern=err_msg))


class TestQuerySelectMerge:
    def test_query_select_merge(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # When ("Make select query with merge")
        query1 = db.query.new(namespace).where("id", CondType.CondEq, 2)
        query2 = db.query.new(second_namespace).where("id", CondType.CondSet, [1, 2])
        query_result = list(query1.merge(query2).must_execute())
        # Then ("Check merge results")
        assert_that(query_result, equal_to([items[2]] + second_items[:2]))

    def test_query_select_merge_same_nss(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # When ("Make select query with merge")
        query1 = db.query.new(namespace).where("id", CondType.CondSet, [1, 2, 3])
        query2 = db.query.new(namespace).where("id", CondType.CondRange, [0, 4])
        query_result = list(query1.merge(query2).must_execute())
        # Then ("Check there is deduplication in merge results")
        assert_that(query_result, equal_to([items[i] for i in (1, 2, 3, 0, 4)]))

        # When ("Make select query with merge and select filters")
        query1 = db.query.new(namespace).where("id", CondType.CondSet, [1, 2]).select_fields("id")
        query2 = db.query.new(namespace).where("id", CondType.CondRange, [0, 3])
        query_result = list(query1.merge(query2).must_execute())
        # Then ("Check there is no deduplication in merge results")
        expected_items = [{"id": i["id"]} for i in items][1:3] + items[:4]
        assert_that(query_result, equal_to(expected_items))

    def test_query_select_merge_sort(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # When ("Make select query with merge and sort")
        query1 = db.query.new(namespace).where("id", CondType.CondLe, 3)
        query2 = db.query.new(second_namespace).where("id", CondType.CondLe, 4)
        query_result = list(query1.merge(query2).sort("id").must_execute())
        # Then ("Check merge results sorted")
        expected_items = items[:4] + second_items[:4]
        expected_items.sort(key=lambda x: x["id"])
        assert_that(query_result, equal_to(expected_items))

        # When ("Make select query with merge and sort desc")
        query1 = db.query.new(namespace).where("id", CondType.CondLe, 3).sort("id", True)
        query2 = db.query.new(second_namespace).where("id", CondType.CondLe, 4)
        query_result = list(query1.merge(query2).must_execute())
        # Then ("Check merge results sorted")
        expected_items = items[:4] + second_items[:4]
        expected_items.sort(key=lambda x: x["id"])
        expected_items.reverse()
        assert_that(query_result, equal_to(expected_items))

    def test_query_select_sort_merged_query_id(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # When ("Make select query with merge and sort by merged_query_id")
        query1 = db.query.new(namespace).where("id", CondType.CondEq, 2).sort("merged_query_id()", True)
        query2 = db.query.new(second_namespace).where("id", CondType.CondSet, [1, 2])
        query_result = list(query1.merge(query2).must_execute())
        # Then ("Check merge results sorted")
        assert_that(query_result, equal_to(second_items[:2] + [items[2]]))


class TestQuerySelectJoin:
    def test_query_select_left_join(self, db, namespace, index, items, second_namespace, second_item):
        # Given("Create two namespaces with index and items")
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace).where("id", CondType.CondLt, 3)
        query2 = db.query.new(second_namespace)
        # When ("Make select query with join")
        query_result = list(query1.join(query2, "joined").on("id", CondType.CondEq, "id").must_execute())
        # Then ("Check that joined item is in result")
        item_with_joined = {"id": 1, "val": "testval1", f"joined_{second_namespace}": [second_item]}
        items[1] = item_with_joined
        assert_that(query_result, equal_to(items[:3]), "Wrong selected items with JOIN")

    def test_query_select_join_with_filter(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace).where("id", CondType.CondGt, 6)
        query2 = db.query.new(second_namespace).where("id", CondType.CondLe, 8)
        # When ("Make select query with join")
        result = list(query1.join(query2, "joined").on("id", CondType.CondEq, "id").must_execute())
        # Then ("Check that joined item is in result")
        items1 = [i for i in items if i["id"] > 6]
        items2 = [i for i in second_items if i["id"] <= 8]
        check_join(result, items1, "left", items2, "id", second_namespace)

    def test_query_select_inner_join(self, db, namespace, index, items, second_namespace, second_item):
        # Given("Create two namespaces with index and items")
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace)
        query2 = db.query.new(second_namespace)
        # When ("Make select query with join")
        query_result = list(query1.inner_join(query2, "joined").on("id", CondType.CondEq, "id").must_execute())
        # Then ("Check that joined item is in result")
        item_with_joined = {"id": 1, "val": "testval1", f"joined_{second_namespace}": [second_item]}
        assert_that(query_result, equal_to([item_with_joined]), "Wrong selected items with JOIN")

    def test_query_select_left_and_inner_join(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # Given ("Create join query 1")
        query1 = db.query.new(namespace).where("id", CondType.CondRange, [0, 5])
        query2 = db.query.new(second_namespace).where("id", CondType.CondGe, 2)
        join_query1 = query1.left_join(query2, "joined").on("id", CondType.CondEq, "id")
        query3 = db.query.new(second_namespace).where("id", CondType.CondRange, [0, 2])
        join_query2 = query1.inner_join(query3, "joined").on("id", CondType.CondEq, "id")
        # When ("Make select query with join")
        query_result = list(join_query2.must_execute())
        # Then ("Check that joined items are in result")
        expected_items = [
            {"id": 1, "val": "testval1", f"joined_2_{second_namespace}": [second_items[0]]},
            {"id": 2, "val": "testval2", f"joined_1_{second_namespace}": [second_items[1]],
             f"joined_2_{second_namespace}": [second_items[1]]}
        ]
        assert_that(query_result, equal_to(expected_items), "Wrong selected items with JOIN")

    def test_query_select_chained_joins_are_siblings(self, db, namespace, index, items,
                                                     second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        query1 = db.query.new(namespace).where("id", CondType.CondRange, [0, 5])
        query2 = db.query.new(second_namespace).where("id", CondType.CondGe, 2)
        query3 = db.query.new(second_namespace).where("id", CondType.CondRange, [0, 2])

        # When ("Make select query with chained sibling joins")
        query_result = list(query1
                            .left_join(query2, "joined").on("id", CondType.CondEq, "id")
                            .inner_join(query3, "joined").on("id", CondType.CondEq, "id")
                            .must_execute())

        # Then ("Check that chained joins are attached to the root query")
        expected_items = [
            {"id": 1, "val": "testval1", f"joined_2_{second_namespace}": [second_items[0]]},
            {"id": 2, "val": "testval2", f"joined_1_{second_namespace}": [second_items[1]],
             f"joined_2_{second_namespace}": [second_items[1]]}
        ]
        assert_that(query_result, equal_to(expected_items), "Wrong selected items with chained JOIN")

    def test_cannot_query_select_join_with_merge(self, db, namespace, index, items,
                                                 second_namespace, second_items):
        # Given("Create join query with merge query inside")
        query1 = db.query.new(namespace)
        query2 = db.query.new(second_namespace)
        query3 = db.query.new(namespace)
        query2.merge(query3)

        # When ("Try to execute query with merge nested into join")
        assert_that(calling(query1.inner_join(query2, "joined").on("id", CondType.CondEq, "id").execute).with_args(),
                    raises(ApiError, pattern="MERGEs nested into the JOINs are not supported"))

    def test_cannot_query_select_subquery_with_join(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create subquery with join query inside")
        sub_query = db.query.new(namespace).select_fields("id")
        query2 = db.query.new(second_namespace)
        sub_query.inner_join(query2, "joined").on("id", CondType.CondEq, "id")

        # When ("Try to execute query with join nested into subquery")
        query = db.query.new(namespace).where_subquery("id", CondType.CondSet, sub_query)
        assert_that(calling(query.execute).with_args(),
                    raises(ApiError, pattern="Join cannot be in subquery"))

    def test_cannot_query_select_join_without_on(self, db, namespace, index, items, second_namespace, second_item):
        # Given("Create two namespaces with index and items")
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace)
        query2 = db.query.new(second_namespace)
        # When ("Try to ake select query join without on")
        assert_that(calling(query1.inner_join(query2, "joined").execute).with_args(),
                    raises(ApiError, pattern="Join without ON conditions"))

    def test_cannot_join_on_root_query(self, db, namespace, index):
        # Given("Create two namespaces with index and items")
        # Given ("Create query")
        query1 = db.query.new(namespace)
        # When ("Try to join on the created root query")
        assert_that(calling(query1.on).with_args("id", CondType.CondEq, "id"),
                    raises(ApiError, pattern="Can't join on root query"))

    def test_cannot_join_already_joined_query(self, db, nested_join_nss):
        # Given("Create two namespaces with index and items")
        nss = nested_join_nss
        # Given ("Create 3 queries for join")
        query1 = db.query.new(nss["books"])
        query2 = db.query.new(nss["authors"])
        query3 = db.query.new(nss["locations"])
        # When ("Try to join on already oined query")
        query1.inner_join(query3, "joined")
        assert_that(calling(query2.inner_join).with_args(query3, "joined"),
                    raises(QueryError, pattern="Query.join call on already joined query. You should create new Query"))

    def test_query_select_merge_with_joins(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # Given ("Create join query 1")
        query11 = db.query.new(namespace)
        query12 = db.query.new(second_namespace)
        join_query1 = query11.inner_join(query12, "joined").on("id", CondType.CondEq, "id")
        # Given ("Create join query 2")
        query21 = db.query.new(second_namespace)
        query22 = db.query.new(namespace).where("id", CondType.CondSet, [1, 2, 3])
        join_query2 = query21.join(query22, "joined").on("id", CondType.CondEq, "id")
        # When ("Make select query with merge")
        query_result = list(join_query1.merge(join_query2).must_execute())
        # Then ("Check that selected items are in result with join and merge applied")
        expected1 = get_joined(items, "inner", second_items, "id", second_namespace)
        expected2 = get_joined(second_items, "left", items[1:4], "id", namespace)
        assert_that(query_result, equal_to(expected1 + expected2))

    def test_query_select_merge_with_deduplication(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # Given ("Create join query 1")
        query11 = db.query.new(namespace)
        query12 = db.query.new(second_namespace)
        join_query1 = query11.inner_join(query12, "joined").on("id", CondType.CondEq, "id")
        # Given ("Create join query 2")
        query21 = db.query.new(namespace).where("id", CondType.CondSet, [1, 2, 3])
        query22 = db.query.new(second_namespace).where("id", CondType.CondGe, 2)
        join_query2 = query21.inner_join(query22, "joined").on("id", CondType.CondEq, "id")
        # When ("Make select query with merge")
        query_result = list(join_query1.merge(join_query2).must_execute())
        # Then ("Check that selected items are in result with join and merge applied and deduplicated")
        expected = get_joined(items, "inner", second_items, "id", second_namespace)
        assert_that(query_result, equal_to(expected))

    def test_query_select_sort_and_inner_join(self, db, namespace, index, items, second_namespace, second_items):
        # Given("Create two namespaces with index and items")
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace).sort("id", True)
        query2 = db.query.new(second_namespace)
        # When ("Make select query with sort and join")
        query_result = list(query1.inner_join(query2, "joined").on("id", CondType.CondEq, "id").must_execute())
        # Then ("Check that joined items are in sorted result")
        expected_items = [{"id": i, "val": f"testval{i}", f"joined_{second_namespace}": [second_items[i - 1]]}
                          for i in range(5, 0, -1)]
        assert_that(query_result, equal_to(expected_items), "Wrong selected items with JOIN")

    def test_query_select_inner_join_sort_joined(self, db, namespace, index, items, second_namespace):
        # Given("Create two namespaces with index and items")
        items_2 = [{"id": 1, "age": 1}, {"id": 3, "age": 1}, {"id": 2, "age": 1}]
        [db.item.insert(second_namespace, item) for item in items_2]
        # Given ("Create two queries for join")
        query1 = db.query.new(namespace)
        query2 = db.query.new(second_namespace)
        # When ("Make select query with join and sort")
        query_result = list(query1.inner_join(query2, "joined").on("id", CondType.CondEq, "age")
                            .sort("id").must_execute())
        # Then ("Check that sorted joined items are in result")
        sorted_items2 = sorted(items_2, key=lambda x: x["id"])
        item_with_joined = {"id": 1, "val": "testval1", f"joined_{second_namespace}": sorted_items2}
        assert_that(query_result, equal_to([item_with_joined]), "Wrong selected items with JOIN")


class TestQuerySelectNestedJoin:

    @pytest.mark.parametrize("type1, type2", [
        ("inner", "inner"), ("left", "left"), ("inner", "left"), ("left", "inner")
    ])
    def test_query_select_nested_join(self, db, nested_join_nss, nested_join_items, type1, type2):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create new queries")
        query1 = db.query.new(nss["books"])
        query2 = db.query.new(nss["authors"])
        query3 = db.query.new(nss["locations"])
        join1 = getattr(query1, JOIN_METHOD[type1])
        join2 = getattr(query2, JOIN_METHOD[type2])
        # When ("Execute query with nested JOIN")
        join2(query3, "joined").on("location_id", CondType.CondEq, "j_id")
        result = list(join1(query2, "joined").on("author_id", CondType.CondEq, "j_id").must_execute())
        # Then ("Check nested join")
        spec = {
            "join_type": type1, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": items["authors"],
            "children": [{"join_type": type2, "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                          "items": items["locations"]}]
        }
        check_nested_join(result, items["books"], spec)

    def test_query_select_inner_join_with_subquery_in_join_query(self, db, nested_join_nss, nested_join_items):
        # Given ("Create namespaces and items")
        nss = nested_join_nss
        # When ("Create new queries")
        sub_query = (db.query.new(nss["locations"])
                     .select_fields("j_id")
                     .where("id", CondType.CondEq, 100))
        query_books = db.query.new(nss["books"])
        query_authors = db.query.new(nss["authors"]).where_subquery("location_id", CondType.CondSet, sub_query)
        # When ("Execute query with subquery in JOIN query")
        result = list(query_books.inner_join(query_authors, "joined")
                      .on("author_id", CondType.CondEq, "j_id").must_execute())
        # Then ("Check join with subquery")
        expected_items = [
            {"id": 1, "author_id": 10, "price": 20,
             f"joined_{nss['authors']}": [{"id": 10, "j_id": 10, "location_id": 100, "age": 55}]},
            {"id": 6, "author_id": 10, "price": 40,
             f"joined_{nss['authors']}": [{"id": 10, "j_id": 10, "location_id": 100, "age": 55}]},
            {"id": 7, "author_id": 10, "price": 50,
             f"joined_{nss['authors']}": [{"id": 10, "j_id": 10, "location_id": 100, "age": 55}]},
        ]
        assert_that(result, contains_inanyorder(*expected_items), "Wrong selected items with subquery in JOIN query")

    def test_query_select_nested_inner_join_with_subquery_in_nested_join_query(self, db, nested_join_nss,
                                                                               nested_join_items):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create new queries")
        sub_query = (db.query.new(nss["countries"])
                     .select_fields("j_id")
                     .where("id", CondType.CondEq, 1))
        query_books = db.query.new(nss["books"])
        query_authors = db.query.new(nss["authors"])
        query_locations = db.query.new(nss["locations"]).where_subquery("country_id", CondType.CondSet, sub_query)
        # When ("Execute query with subquery in nested JOIN query")
        query_authors.inner_join(query_locations, "joined").on("location_id", CondType.CondEq, "j_id")
        result = list(query_books.inner_join(query_authors, "joined")
                      .on("author_id", CondType.CondEq, "j_id").must_execute())
        # Then ("Check nested join with subquery")
        spec = {
            "join_type": "inner", "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": items["authors"],
            "children": [{"join_type": "inner", "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                          "items": [i for i in items["locations"] if i["country_id"] == 1]}]
        }
        check_nested_join(result, items["books"], spec)

    @pytest.mark.parametrize("type1, type2", [
        ("inner", "inner"), ("left", "left"), ("inner", "left"), ("left", "inner")
    ])
    def test_query_select_nested_join_and_select_filters(self, db, nested_join_nss, nested_join_items,
                                                         type1, type2):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create new queries")
        query1 = db.query.new(nss["books"]).where("id", CondType.CondGe, 3)
        query2 = db.query.new(nss["authors"]).where("id", CondType.CondGt, 6).select_fields("id")
        query3 = db.query.new(nss["locations"]).where("id", CondType.CondSet, [8, 10]).select_fields("id")
        join1 = getattr(query1, JOIN_METHOD[type1])
        join2 = getattr(query2, JOIN_METHOD[type2])
        # When ("Execute query with nested JOIN")
        join2(query3, "joined").on("location_id", CondType.CondEq, "j_id")
        result = list(join1(query2, "joined").on("author_id", CondType.CondEq, "j_id").must_execute())
        # Then ("Check nested join")
        spec = {
            "join_type": type1, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": [i for i in items["authors"] if i["id"] > 6], "select_filter": ["id"],
            "children": [{"join_type": type2, "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                          "items": [i for i in items["locations"] if i["id"] in (8, 10)], "select_filter": ["id"]}]
        }
        check_nested_join(result, [i for i in items["books"] if i["id"] >= 3], spec)

    @pytest.mark.parametrize("join_type", ["inner", "left"])
    @pytest.mark.parametrize("limits", [(1, 2), (2, 0), (0, 2), (0, 0)])
    def test_query_select_nested_join_and_limit(self, db, namespace, nested_join_nss, nested_join_items,
                                                join_type, limits):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create new queries")
        query1 = db.query.new(nss["books"])
        query2 = db.query.new(nss["authors"]).limit(limits[0])
        query3 = db.query.new(nss["locations"]).limit(limits[1])
        join1 = getattr(query1, JOIN_METHOD[join_type])
        join2 = getattr(query2, JOIN_METHOD[join_type])
        # When ("Execute query with nested JOIN")
        join2(query3, "joined").on("location_id", CondType.CondEq, "j_id")
        result = list(join1(query2, "joined").on("author_id", CondType.CondEq, "j_id").must_execute())
        # Then ("Check nested join")
        spec = {
            "join_type": join_type, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": items["authors"], "limit": limits[0],
            "children": [{"join_type": join_type, "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                          "items": items["locations"], "limit": limits[1]}]
        }
        check_nested_join(result, items["books"], spec)

    @pytest.mark.parametrize("join_type", ["left", "inner"])
    def test_query_select_nested_join_logical_operators_on(self, db, nested_join_nss, nested_join_items, join_type):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        join_method = JOIN_METHOD[join_type]

        def run(build_on):
            # When ("Create new queries")
            query_books = db.query.new(nss['books'])
            query_authors = db.query.new(nss['authors'])
            query_locations = db.query.new(nss['locations'])
            query_countries = db.query.new(nss['countries'])
            getattr(query_locations, join_method)(query_countries, "joined").on("country_id", CondType.CondEq, "j_id")
            build_on(getattr(query_authors, join_method)(query_locations, "joined"))
            return list(getattr(query_books, join_method)(query_authors, "joined").on("author_id", CondType.CondEq,
                                                                                      "j_id").must_execute())

        # When ("Execute queries with nested JOIN")
        # Then ("Check nested join")
        spec = {"join_type": join_type, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
                "items": items["authors"], "children": [
                {"join_type": join_type, "joined_ns": nss["locations"], "items": items["locations"],
                 "on_conditions": [], "children": [
                    {"join_type": join_type, "joined_ns": nss["countries"],
                     "on_field": ["country_id", "j_id"], "items": items["countries"]}]}]}
        child = spec["children"][0]

        r = run(lambda join_locations: join_locations.on("location_id", CondType.CondEq, "j_id").
                op_and().on("id", CondType.CondGe, "code"))
        child["on_conditions"] = [
            {"op": "and", "on_left": "location_id", "on_right": "j_id", "cond": "eq"},
            {"op": "and", "on_left": "id", "on_right": "code", "cond": "ge"}]
        check_nested_join(r, items["books"], spec)

        r = run(lambda join_locations: join_locations.on("location_id", CondType.CondGt, "id").
                op_or().on("location_id", CondType.CondEq, "j_id"))
        child["on_conditions"] = [
            {"op": "and", "on_left": "location_id", "on_right": "id", "cond": "gt"},
            {"op": "or", "on_left": "location_id", "on_right": "j_id", "cond": "eq"}]
        check_nested_join(r, items["books"], spec)

        r = run(lambda join_locations: join_locations.op_not().on("location_id", CondType.CondEq, "j_id"))
        child["on_conditions"] = [
            {"op": "not", "on_left": "location_id", "on_right": "j_id", "cond": "eq"}]
        check_nested_join(r, items["books"], spec)

        r = run(lambda join_locations: join_locations.on("location_id", CondType.CondEq, "j_id").
                op_not().on("j_id", CondType.CondLt, "code"))
        child["on_conditions"] = [
            {"op": "and", "on_left": "location_id", "on_right": "j_id", "cond": "eq"},
            {"op": "not", "on_left": "j_id", "on_right": "code", "cond": "lt"}]
        check_nested_join(r, items["books"], spec)

        r = run(lambda join_locations: join_locations.op_not().on("location_id", CondType.CondEq, "j_id").
                op_not().on("j_id", CondType.CondLt, "code"))
        child["on_conditions"] = [
            {"op": "not", "on_left": "location_id", "on_right": "j_id", "cond": "eq"},
            {"op": "not", "on_left": "j_id", "on_right": "code", "cond": "lt"}]
        check_nested_join(r, items["books"], spec)

        r = run(lambda join_locations: join_locations.op_not().on("location_id", CondType.CondEq, "j_id")
                .on("j_id", CondType.CondGt, "code").op_not().on("age", CondType.CondGt, "code"))
        child["on_conditions"] = [
            {"op": "not", "on_left": "location_id", "on_right": "j_id", "cond": "eq"},
            {"op": "and", "on_left": "j_id", "on_right": "code", "cond": "gt"},
            {"op": "not", "on_left": "age", "on_right": "code", "cond": "gt"}]
        check_nested_join(r, items["books"], spec)

        # TODO: uncomment after support for brackets inside JOIN ON
        # r = run(lambda join_locations: join_locations.open_bracket().on("location_id", CondType.CondEq, "j_id")
        #         .op_not().on("j_id", CondType.CondLt, "code")
        #         .close_bracket().op_or().on("age", CondType.CondLe, "code"))
        # child["on_conditions"] = [
        #     {"op": "and", "on_left": "location_id", "on_right": "j_id", "cond": "eq"},
        #     {"op": "not", "on_left": "j_id", "on_right": "code", "cond": "lt"},
        #     {"op": "or", "on_left": "age", "on_right": "code", "cond": "le"}]
        # check_nested_join(r, items["books"], spec)

    @pytest.mark.parametrize("join_type_main", ["left", "inner"])
    @pytest.mark.parametrize("join_op_1, join_type_1, join_op_2, join_type_2", JOINS_2_CASES)
    def test_query_select_nested_joins_logical_operators(self, db, nested_join_nss, nested_join_items, join_type_main,
                                                         join_op_1, join_type_1, join_op_2, join_type_2):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create new queries")
        query_books = db.query.new(nss['books'])
        query_authors = db.query.new(nss['authors'])
        query_locations = db.query.new(nss['locations'])
        query_archive = db.query.new(nss['archive'])
        # When ("Execute query with nested JOIN")
        query_authors = add_nested(query_authors, join_type_1, join_op_1, query_locations, "j_id")
        query_authors = add_nested(query_authors, join_type_2, join_op_2, query_archive, "id")
        # Then ("Check nested join")
        result = list(getattr(query_books, JOIN_METHOD[join_type_main])(query_authors, "joined").
                      on("author_id", CondType.CondEq, "j_id").must_execute())
        spec = {"join_type": join_type_main, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
                "items": items["authors"], "children": [
                {"op": join_op_1, "join_type": join_type_1, "joined_ns": nss["locations"],
                 "on_field": ["location_id", "j_id"], "items": items["locations"]},
                {"op": join_op_2, "join_type": join_type_2, "joined_ns": nss["archive"],
                 "on_field": ["location_id", "id"], "items": items["archive"]}]}
        check_nested_join(result, items["books"], spec)

    @pytest.mark.parametrize("join_type", ["left", "inner"])
    def test_query_select_nested_joins_with_merge(self, db, nested_join_nss, nested_join_items, join_type):
        # Given ("Create namespaces and items")
        nss, items = nested_join_nss, nested_join_items
        # When ("Create query: books JOIN authors JOIN locations")
        query_books = db.query.new(nss['books'])
        query_authors = db.query.new(nss['authors'])
        query_locations = db.query.new(nss['locations'])
        join_authors = getattr(query_authors, JOIN_METHOD[join_type])
        join_authors(query_locations, "joined").on("location_id", CondType.CondEq, "j_id")
        join_books = getattr(query_books, JOIN_METHOD[join_type])
        query1 = join_books(query_authors, "joined").on("author_id", CondType.CondEq, "j_id")
        # When ("Create query: archive JOIN authors JOIN locations")
        query_archive = db.query.new(nss['archive'])
        query_authors2 = db.query.new(nss['authors'])
        query_locations2 = db.query.new(nss['locations'])
        join_authors2 = getattr(query_authors2, JOIN_METHOD[join_type])
        join_authors2(query_locations2, "joined").on("location_id", CondType.CondEq, "j_id")
        join_archive = getattr(query_archive, JOIN_METHOD[join_type])
        query2 = join_archive(query_authors2, "joined").on("author_id", CondType.CondEq, "j_id")
        # When ("Execute query with nested JOIN and MERGE")
        r = list(query1.merge(query2).must_execute())
        # Then ("Check nested join")
        spec_books = {
            "join_type": join_type, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": items["authors"],
            "children": [
                {"join_type": join_type, "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                 "items": items["locations"]}
            ]
        }
        spec_archive = {
            "join_type": join_type, "joined_ns": nss["authors"], "on_field": ["author_id", "j_id"],
            "items": items["authors"],
            "children": [
                {"join_type": join_type, "joined_ns": nss["locations"], "on_field": ["location_id", "j_id"],
                 "items": items["locations"]}
            ]
        }
        books_results = [item for item in r if "price" in item]
        archive_results = [item for item in r if "year" in item]
        assert_that(r, has_length(len(books_results + archive_results)))
        check_nested_join(books_results, items["books"], spec_books)
        check_nested_join(archive_results, items["archive"], spec_archive)


class TestQueryUpdate:
    def test_query_update_set(self, db, namespace, indexes, items):
        # Given("Create namespace with indexes and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make update set query")
        item = random.choice(items)
        modified_item = copy.deepcopy(item)
        modified_item["val"] = "modified"
        query_result = (query.where("id", CondType.CondEq, item["id"])
                        .set("val", ["modified"])
                        .update(timeout=timedelta(milliseconds=1000)))
        # Then ("Check that item is updated")
        assert_that(list(query_result), equal_to([modified_item]), "Wrong update query results after set")
        # Then ("Check that items contain modified and do not contain original item")
        items_after_update = get_ns_items(db, namespace)
        assert_that(items_after_update, has_length(len(items)), "Wrong items count")
        assert_that(items_after_update, has_item(modified_item), "New updated item not is in namespace")
        assert_that(items_after_update, not_(has_item(item)), "Old updated item is in namespace")

    def test_query_update_set_object(self, db, namespace, indexes):
        # Given("Create namespace with index and items")
        # Given ("Create nested index")
        db.index.create(namespace, {"name": "idx", "json_paths": ["nested.field"],
                                    "field_type": "int", "index_type": "hash"})
        # Given ("Create items")
        items = [{"id": i, "nested": {"field": i}} for i in range(3)]
        for item in items:
            db.item.insert(namespace, item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make update set_object query")
        item = random.choice(items)
        modified_item = copy.deepcopy(item)
        modified_item["nested"]["field"] = 10
        query_result = query.where("id", CondType.CondEq, item["id"]).set_object("nested", [{"field": 10}]).update()
        # Then ("Check that item is updated")
        assert_that(list(query_result), equal_to([modified_item]), "Wrong update query results after set object")
        # Then ("Check that items contain modified and do not contain original item")
        items_after_update = get_ns_items(db, namespace)
        assert_that(items_after_update, has_length(len(items)), "Wrong items count")
        assert_that(items_after_update, has_item(modified_item), "New updated item not is in namespace")
        assert_that(items_after_update, not_(has_item(item)), "Old updated item is in namespace")

    def test_query_update_expression(self, db, namespace, index, items):
        # Given("Create namespace with indexes and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make update expression query")
        item = random.choice(items)
        modified_item = copy.deepcopy(item)
        modified_item["field"] = item["id"] + 0.5
        query_result = query.where("id", CondType.CondEq, item["id"]).expression("field", "id + 0.5*serial()").update()
        # Then ("Check that item is updated")
        assert_that(list(query_result), equal_to([modified_item]), "Wrong update query results after set")
        # Then ("Check that items contain modified and do not contain original item")
        items_after_update = get_ns_items(db, namespace)
        assert_that(items_after_update, has_length(len(items)), "Wrong items count")
        assert_that(items_after_update, has_item(modified_item), "New updated item not is in namespace")
        assert_that(items_after_update, not_(has_item(item)), "Old updated item is in namespace")

    def test_query_drop(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make update drop query")
        item = random.choice(items)
        query_result = list(query.where("id", CondType.CondEq, item["id"]).drop("val").update())
        # Then ("Check that result contains item with dropped field")
        del item["val"]
        assert_that(query_result, equal_to([item]), "Wrong update query results after drop")
        # Then ("Check that field was dropped for a chosen item")
        items_after_drop = get_ns_items(db, namespace)
        assert_that(items_after_drop, equal_to(items), "Wrong items after drop")

    def test_query_drop_all(self, db, namespace, index, sparse_index, items):
        # Given("Create namespace with index")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make update drop query")
        query_result = list(query.drop("val").update())
        # Then ("Check that result contains items with dropped field")
        for item in items:
            del item["val"]
        assert_that(query_result, equal_to(items), "Wrong update query results after drop")
        # Then ("Check that field was dropped")
        items_after_drop = get_ns_items(db, namespace)
        assert_that(items_after_drop, equal_to(items), "Wrong items after drop")

    def test_cannot_query_drop_not_sparse(self, db, namespace, indexes, items):
        # Given("Create namespace with indexs and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Try to make update drop query with not sparse index")
        assert_that(calling(query.drop("val").update).with_args(),
                    raises(Exception,
                           pattern="It's only possible to drop sparse or non-index fields via UPDATE statement!"))


class TestQueryDelete:
    def test_query_delete(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make delete query")
        item = random.choice(items)
        query_result = query.where("id", CondType.CondEq, item["id"]).delete(timeout=timedelta(milliseconds=1000))
        # Then ("Check that chosen item was deleted")
        assert_that(query_result, equal_to(1), "Wrong delete items count")
        items_after_delete = get_ns_items(db, namespace)
        assert_that(items_after_delete, has_length(len(items) - 1), "Wrong items count after delete")
        assert_that(items_after_delete, not_(has_item(item)), "Deleted item is in namespace")

    def test_query_delete_all(self, db, namespace, index, items):
        # Given("Create namespace with index and items")
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Make delete query")
        item = random.choice(items)
        query_result = query.delete()
        # Then ("Check that chosen item was deleted")
        assert_that(query_result, equal_to(10), "Wrong delete items count")
        items_after_delete = get_ns_items(db, namespace)
        assert_that(items_after_delete, empty(), "Wrong items count after delete")


class TestQueryTimeouts:
    def test_query_select_timeout_small(self, db, namespace, index):
        # Given("Create namespace with items")
        items = [{"id": i, "val": f"testval{i}", "non_idx": i + 1} for i in range(10000)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        q1 = (db.query.new(namespace).where("id", CondType.CondGt, -1)
              .where("non_idx", CondType.CondGt, 0))
        q2 = (db.query.new(namespace).where("val", CondType.CondLt, "testval1000")
              .where("non_idx", CondType.CondGt, 0))
        q3 = (db.query.new(namespace).where("val", CondType.CondGt, "testval1000")
              .where("id", CondType.CondRange, [1, 9000])
              .where("non_idx", CondType.CondGt, 100))
        q4 = (db.query.new(namespace).where("non_idx", CondType.CondGt, "id")
              .where("id", CondType.CondEq, [1, 9000]).op_not().where("id", CondType.CondLt, 100))
        query = q1.merge(q2).merge(q3).merge(q4)
        # When ("Try to make select query with small timeout")
        assert_that(calling(query.execute).with_args(timeout=timedelta(milliseconds=1)),
                    raises(ApiError, pattern="Context timeout|Read lock (.*) was canceled or timed out (mutex)"))

    def test_query_select_join_timeout_small(self, db, namespace, index):
        # Given("Create namespace with items")
        items = [{"id": i, "val": f"testval{i}"} for i in range(2500)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query with join")
        query1 = db.query.new(namespace).where("id", CondType.CondGt, 0)
        query2 = db.query.new(namespace).where("id", CondType.CondGe, 1)
        query = query1.join(query2, "joined").on("val", CondType.CondGt, "val")
        # When ("Try to make select query with small timeout")
        assert_that(calling(query.execute).with_args(timeout=timedelta(milliseconds=1)),
                    raises(ApiError, pattern="Context timeout|Read lock (.*) was canceled or timed out (mutex)"))

    @pytest.mark.skip(reason="1951")
    def test_query_update_timeout_small(self, db, namespace, index):
        # Given("Create namespace with items")
        items = [{"id": i, "val": f"testval{i}"} for i in range(15000)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace).set("val", ["modified"])
        # When ("Try to make update set query with small timeout")
        assert_that(calling(query.update).with_args(timeout=timedelta(milliseconds=1)),
                    raises(ApiError, pattern="Context timeout|Read lock (.*) was canceled or timed out (mutex)"))
        # Then ("Check that items were not updated")
        items_after_update = get_ns_items(db, namespace)
        assert_that(items_after_update, equal_to(items), "Items were updated")


class TestQueryKNN:

    def test_query_knn_param_negative(self, db, namespace):
        # Given ("Create test random float vector")
        vec = random_vector(2)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Check indexes search param")
        assert_that(calling(IndexSearchParamBruteForce),
                    raises(ValueError, pattern="Either 'k' or 'radius' needs to be specified"))
        assert_that(calling(IndexSearchParamBruteForce).with_args(k=0, radius=0.0),
                    raises(ValueError, pattern="KNN limit 'k' should not be less than 1"))
        assert_that(calling(IndexSearchParamHnsw).with_args(k=0, ef=1),
                    raises(ValueError, pattern="KNN limit 'k' should not be less than 1"))
        assert_that(calling(IndexSearchParamHnsw).with_args(k=2, ef=1),
                    raises(ValueError, pattern="'ef' should not be less than 'k'"))
        assert_that(calling(IndexSearchParamIvf).with_args(nprobe=0),
                    raises(ValueError, pattern="Either 'k' or 'radius' needs to be specified"))
        assert_that(calling(IndexSearchParamIvf).with_args(k=0, nprobe=1),
                    raises(ValueError, pattern="KNN limit 'k' should not be less than 1"))
        assert_that(calling(IndexSearchParamIvf).with_args(k=1, nprobe=0),
                    raises(ValueError, pattern="'nprobe' should not be less than 1"))
        assert_that(calling(IndexSearchParamIvf).with_args(radius=1, nprobe=0),
                    raises(ValueError, pattern="'nprobe' should not be less than 1"))
        assert_that(calling(IndexSearchParamIvf).with_args(k=1, radius=2, nprobe=0),
                    raises(ValueError, pattern="'nprobe' should not be less than 1"))

        # When ("Make query with knn")
        assert_that(calling(query.where_knn).with_args("vec", None, None),
                    raises(QueryError, pattern="A required parameter is not specified. `vec` can't be None or empty"))
        assert_that(calling(query.where_knn).with_args("vec", [], None),
                    raises(QueryError, pattern="A required parameter is not specified. `vec` can't be None or empty"))
        assert_that(calling(query.where_knn).with_args("vec", vec, None),
                    raises(QueryError, pattern="A required parameter is not specified. `param` can't be None"))

    def test_query_brute_force(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 8
        index = copy.deepcopy(vector_index_bf)
        index["config"] = {"dimension": dimension, "metric": "inner_product", "start_size": 1000}
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(100)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        k: Final[int] = 39
        param = IndexSearchParamBruteForce(k=k)
        query_result = list(
            query.where_knn("vec", random_vector(dimension), param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)
        assert_that(query_result, has_length(k))

    def test_query_hnsw(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 8
        index = copy.deepcopy(vector_index_hnsw)
        index["config"] = {"dimension": dimension, "metric": "inner_product", "start_size": 1000, "m": 16,
                           "ef_construction": 200}
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(100)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamHnsw(k=30, ef=30)
        query_result = list(
            query.where_knn("vec", random_vector(dimension), param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)

    def test_query_hnsw_multithread(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 8
        index = copy.deepcopy(vector_index_hnsw)
        index["config"] = {"dimension": dimension, "metric": "inner_product", "start_size": 1000, "m": 16,
                           "ef_construction": 200, "multithreading": 1}
        db.index.create(namespace, index)
        # Given("Insert items via transaction")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(100)]
        transaction = db.tx.begin(namespace)
        for item in items:
            transaction.insert_item(item)
        transaction.commit()
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamHnsw(k=25, ef=40)
        query_result = list(
            query.where_knn("vec", random_vector(dimension), param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)

    def test_query_hnsw_quantized(self, db, namespace, index):
        # Given ("Create float vector index")
        vec_index = copy.deepcopy(vector_index_hnsw)
        vec_index["config"]["quantization_config"] = {"quantization_type": "scalar_quantization_8_bit",
                                                      "sample_size": 20, "quantization_threshold": 1}
        db.index.create(namespace, vec_index)
        # Given("Insert items")
        # When ("Insert item")
        dimension = vec_index["config"]["dimension"]
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(20)]
        for item in items:
            db.item.insert("new_ns", item)
        await_vectors_quantization(db, namespace, vec_index)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamHnsw(k=10, ef=10)
        query_result = list(
            query.where_knn("vec", random_vector(dimension), param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=2)))
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)

    def test_query_hnsw_streaming(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 4
        index = copy.deepcopy(vector_index_hnsw)
        index["config"]["metric"] = random.choice(VECTOR_METRICS)
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(20)]
        create_items(db, namespace, items)
        # When ("Execute knn query (only ef)")
        value = random_vector(dimension)
        param = IndexSearchParamHnsw(ef=40)
        query_result = list(
            db.query.new(namespace).where_knn("vec", value, param)
            .select_fields("vectors()")
            .execute())
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)
        # When ("Execute knn query (empty params)")
        param = IndexSearchParamHnsw()
        query_result = list(
            db.query.new(namespace).where_knn("vec", value, param)
            .select_fields("vectors()")
            .execute())
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)

    def test_query_hnsw_streaming_with_limit_and_offset(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 4
        index = copy.deepcopy(vector_index_hnsw)
        index["config"]["metric"] = random.choice(VECTOR_METRICS)
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(20)]
        create_items(db, namespace, items)
        # When ("Execute knn query (only ef)")
        value = random_vector(dimension)
        param = IndexSearchParamHnsw(ef=40)
        query_result = list(
            db.query.new(namespace).where_knn("vec", value, param)
            .select_fields("vectors()")
            .execute())
        expected_items = query_result[2:7]
        # When ("Execute knn query (only ef) with limit and offset")
        param = IndexSearchParamHnsw(ef=40)
        query_result = list(
            db.query.new(namespace).where_knn("vec", value, param).limit(5).offset(2)
            .select_fields("vectors()")
            .execute())
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, expected_items)
        # When ("Execute knn query (empty params) with limit and offset")
        param = IndexSearchParamHnsw()
        query_result = list(
            db.query.new(namespace).where_knn("vec", value, param).limit(5).offset(2)
            .select_fields("vectors()")
            .execute())
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, expected_items)

    def test_query_ivf(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 2
        index = copy.deepcopy(vector_index_ivf)
        index["config"] = {"dimension": dimension, "metric": "l2", "centroids_count": 3}
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": random_vector(dimension)} for i in range(100)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamIvf(k=30, nprobe=2)
        query_result = list(
            query.where_knn("vec", random_vector(dimension), param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_close_to_ns_items(query_result, items)

    def test_query_bf_with_radius_in_index_config(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 2
        index = copy.deepcopy(vector_index_bf)
        index["config"] = {"dimension": dimension, "metric": "l2", "radius": 20.0}
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": [1, i]} for i in range(20)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamBruteForce(k=30)
        query_result = list(
            query.where_knn("vec", [3, 4], param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, items[1:8])

    def test_query_hnsw_with_radius_in_config_and_query(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 2
        index = copy.deepcopy(vector_index_hnsw)
        index["config"]["dimension"] = dimension
        index["config"]["metric"] = "inner_product"
        index["config"]["radius"] = 21.0  # will not be applied
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": [1, i]} for i in range(20)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query")
        param = IndexSearchParamHnsw(ef=30, radius=50)
        query_result = list(
            query.where_knn("vec", [5, 5], param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, items[10:])

    def test_query_ivf_with_k_and_radius_in_query(self, db, namespace, index):
        # Given ("Create float vector index")
        dimension: Final[int] = 2
        index = copy.deepcopy(vector_index_ivf)
        index["config"]["dimension"] = dimension
        index["config"]["metric"] = "cosine"
        db.index.create(namespace, index)
        # Given("Insert items")
        items = [{"id": i, "vec": [1, i]} for i in range(20)]
        for item in items:
            db.item.insert("new_ns", item)
        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query with limit by radius")
        param = IndexSearchParamIvf(k=100, nprobe=2, radius=0.87)
        query_result = list(
            query.where_knn("vec", [3, 4], param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, items[1:8])

        # Given ("Create new query")
        query = db.query.new(namespace)
        # When ("Execute query with limit by K")
        param = IndexSearchParamIvf(k=3, nprobe=2, radius=0.87)
        query_result = list(
            query.where_knn("vec", [3, 4], param)
            .select_fields("vectors()")
            .execute(timeout=timedelta(seconds=1)))
        # Then ("Check knn select result")
        check_response_has_only_close_to_items(query_result, items[1:4])
