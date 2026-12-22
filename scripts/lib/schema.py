"""A JSON Schema checker for the keywords a published service schema uses.

It is not a full implementation of JSON Schema. It covers the keywords listed
in CHECKED and ANNOTATIONS, and it fails closed: a schema that uses any other
keyword is refused by unsupported(), so a keyword this file does not
understand can never pass silently.
"""

import re

CHECKED = (
    "$ref", "type", "enum", "const", "properties", "required", "additionalProperties",
    "items", "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum",
    "exclusiveMinimum", "pattern", "allOf", "anyOf", "oneOf", "if", "then", "else",
)
# Read, not enforced. "format" is an annotation in JSON Schema 2020-12.
ANNOTATIONS = ("$schema", "$id", "$defs", "title", "description", "default", "examples", "format")


class SchemaError(Exception):
    """The schema itself cannot be used."""


def unsupported(schema, where="#"):
    """Every place the schema uses a keyword this checker does not know."""
    found = []
    if isinstance(schema, bool):
        return found
    if not isinstance(schema, dict):
        return ["%s: not a schema" % where]
    for key, value in schema.items():
        here = "%s/%s" % (where, key)
        if key in ("properties", "$defs"):
            for name, sub in value.items():
                found.extend(unsupported(sub, "%s/%s" % (here, name)))
        elif key in ("items", "additionalProperties", "if", "then", "else"):
            found.extend(unsupported(value, here))
        elif key in ("allOf", "anyOf", "oneOf"):
            for index, sub in enumerate(value):
                found.extend(unsupported(sub, "%s/%d" % (here, index)))
        elif key not in CHECKED and key not in ANNOTATIONS:
            found.append("%s: keyword not supported" % here)
    return found


def _resolve(root, ref):
    if not ref.startswith("#/"):
        raise SchemaError("only references inside the schema are supported: %s" % ref)
    node = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SchemaError("reference does not resolve: %s" % ref)
        node = node[part]
    return node


def _is_type(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == "number":
        return number
    if name == "integer":
        return number and float(value).is_integer()
    raise SchemaError("unknown type: %s" % name)


def _same(a, b):
    """Equality as JSON sees it: true is not 1."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def errors(value, schema, root=None, path="$"):
    """Where `value` breaks `schema`, as "path: reason". Empty when it conforms.

    Reasons name the rule that was broken, never the value that broke it.
    """
    root = schema if root is None else root
    if schema is True:
        return []
    if schema is False:
        return ["%s: not allowed here" % path]
    found = []
    if "$ref" in schema:
        found.extend(errors(value, _resolve(root, schema["$ref"]), root, path))
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, name) for name in names):
            found.append("%s: must be of type %s" % (path, " or ".join(names)))
    if "enum" in schema and not any(_same(value, option) for option in schema["enum"]):
        found.append("%s: is not one of the allowed values" % path)
    if "const" in schema and not _same(value, schema["const"]):
        found.append("%s: is not the one allowed value" % path)

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                found.append("%s: is missing the required field %s" % (path, name))
        for name, sub in properties.items():
            if name in value:
                found.extend(errors(value[name], sub, root, "%s.%s" % (path, name)))
        extra = schema.get("additionalProperties", True)
        for name in value:
            if name not in properties:
                found.extend(errors(value[name], extra, root, "%s.%s" % (path, name)))
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            found.append("%s: has fewer than %d items" % (path, schema["minItems"]))
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            found.append("%s: has more than %d items" % (path, schema["maxItems"]))
        if "items" in schema:
            for index, item in enumerate(value):
                found.extend(errors(item, schema["items"], root, "%s[%d]" % (path, index)))
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            found.append("%s: is shorter than %d characters" % (path, schema["minLength"]))
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            found.append("%s: is longer than %d characters" % (path, schema["maxLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            found.append("%s: does not match the required pattern" % path)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            found.append("%s: is below the minimum %s" % (path, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            found.append("%s: is above the maximum %s" % (path, schema["maximum"]))
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            found.append("%s: must be above %s" % (path, schema["exclusiveMinimum"]))

    for sub in schema.get("allOf", []):
        found.extend(errors(value, sub, root, path))
    if "anyOf" in schema:
        tries = [errors(value, sub, root, path) for sub in schema["anyOf"]]
        if all(tries):
            # Show the alternative that came closest.
            found.extend(min(tries, key=len))
    if "oneOf" in schema:
        passing = sum(1 for sub in schema["oneOf"] if not errors(value, sub, root, path))
        if passing != 1:
            found.append("%s: must match exactly one alternative, matches %d" % (path, passing))
    if "if" in schema:
        branch = "then" if not errors(value, schema["if"], root, path) else "else"
        if branch in schema:
            found.extend(errors(value, schema[branch], root, path))
    return found
