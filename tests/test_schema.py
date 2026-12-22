"""The JSON Schema checker, and its fit to the published dashboard schema."""

import json
import unittest

import helpers  # noqa: F401  (puts scripts/lib on the path)

import backend_axiom
import schema


class PublishedSchema(unittest.TestCase):
    def setUp(self):
        with open(backend_axiom.SCHEMA_FILE, encoding="utf-8") as handle:
            self.published = json.load(handle)

    def test_it_uses_only_keywords_the_checker_understands(self):
        self.assertEqual(schema.unsupported(self.published), [])

    def test_a_keyword_the_checker_does_not_know_is_refused(self):
        self.published["$defs"]["LayoutItem"]["dependentRequired"] = {"x": ["y"]}
        self.assertEqual(schema.unsupported(self.published),
                         ["#/$defs/LayoutItem/dependentRequired: keyword not supported"])

    def test_the_example_dashboard_conforms(self):
        with open(helpers.EXAMPLE + "/axiom/dashboard.json", encoding="utf-8") as handle:
            self.assertEqual(schema.errors(json.load(handle), self.published), [])


class Checker(unittest.TestCase):
    def check(self, value, rule):
        return schema.errors(value, rule)

    def test_types(self):
        self.assertEqual(self.check(1, {"type": "integer"}), [])
        self.assertEqual(self.check(1.0, {"type": "integer"}), [])
        self.assertTrue(self.check(1.5, {"type": "integer"}))
        self.assertTrue(self.check(True, {"type": "integer"}))
        self.assertTrue(self.check(True, {"type": "number"}))
        self.assertEqual(self.check(None, {"type": ["number", "null"]}), [])
        self.assertTrue(self.check("1", {"type": ["number", "null"]}))

    def test_enum_and_const_do_not_confuse_true_with_one(self):
        self.assertEqual(self.check(2, {"enum": [1, 2]}), [])
        self.assertTrue(self.check(True, {"enum": [1, 2]}))
        self.assertTrue(self.check(1, {"const": True}))

    def test_objects(self):
        rule = {"type": "object", "required": ["a"], "additionalProperties": False,
                "properties": {"a": {"type": "string", "minLength": 1, "maxLength": 3}}}
        self.assertEqual(self.check({"a": "ok"}, rule), [])
        self.assertEqual(self.check({}, rule), ["$: is missing the required field a"])
        self.assertEqual(self.check({"a": "ok", "b": 1}, rule), ["$.b: not allowed here"])
        self.assertTrue(self.check({"a": ""}, rule))
        self.assertTrue(self.check({"a": "long"}, rule))

    def test_arrays_numbers_and_patterns(self):
        rule = {"type": "array", "minItems": 1, "maxItems": 2,
                "items": {"type": "number", "minimum": 0, "maximum": 10}}
        self.assertEqual(self.check([0, 10], rule), [])
        self.assertTrue(self.check([], rule))
        self.assertTrue(self.check([1, 2, 3], rule))
        self.assertEqual(self.check([11], rule), ["$[0]: is above the maximum 10"])
        self.assertTrue(self.check(0, {"exclusiveMinimum": 0}))
        self.assertTrue(self.check("ab", {"pattern": "^[0-9]+$"}))

    def test_references_and_combinations(self):
        rule = {"$defs": {"word": {"type": "string"}},
                "anyOf": [{"$ref": "#/$defs/word"}, {"type": "integer"}]}
        self.assertEqual(self.check("x", rule), [])
        self.assertEqual(self.check(3, rule), [])
        self.assertTrue(self.check([], rule))
        self.assertTrue(self.check(3, {"allOf": [{"type": "integer"}, {"maximum": 2}]}))
        self.assertTrue(self.check(3, {"oneOf": [{"type": "integer"}, {"minimum": 1}]}))
        with self.assertRaises(schema.SchemaError):
            self.check(1, {"$ref": "https://elsewhere.invalid/schema"})

    def test_if_then(self):
        rule = {"if": {"properties": {"kind": {"const": "a"}}},
                "then": {"required": ["extra"]}}
        self.assertEqual(self.check({"kind": "b"}, rule), [])
        self.assertTrue(self.check({"kind": "a"}, rule))

    def test_reasons_never_repeat_the_value(self):
        problems = self.check({"a": "private-value"}, {"properties": {"a": {"enum": ["x"]}}})
        self.assertEqual(problems, ["$.a: is not one of the allowed values"])


if __name__ == "__main__":
    unittest.main()
