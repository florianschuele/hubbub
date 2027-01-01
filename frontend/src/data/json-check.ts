/**
 * Checks a value against a JSON Schema, for the part of JSON Schema that
 * hof-file.schema.json uses: types, const and enum, lengths, patterns,
 * ranges, required and unknown properties, array sizes, `$ref` into `$defs`,
 * `anyOf` of required properties and `if`/`else`.
 *
 * So the schema that describes the file to people and assistants is the
 * one the app checks with, and the two cannot drift apart.
 */

export type ProblemCode =
  | "type"
  | "value"
  | "required"
  | "unknown"
  | "too_long"
  | "too_short"
  | "pattern"
  | "too_many"
  | "too_few"
  | "duplicate"
  | "range"
  | "one_of";

export interface Problem<Code extends string = ProblemCode> {
  /** where in the file: `crops[3].steps[1].from` */
  path: string;
  code: Code;
  /** what was expected, or the name that is wrong */
  detail?: string;
}

type Schema = Record<string, unknown>;

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

function hasType(value: unknown, type: string): boolean {
  switch (type) {
    case "object":
      return isObject(value);
    case "array":
      return Array.isArray(value);
    case "string":
      return typeof value === "string";
    case "boolean":
      return typeof value === "boolean";
    case "integer":
      return typeof value === "number" && Number.isInteger(value);
    case "number":
      return typeof value === "number" && Number.isFinite(value);
    default:
      return false;
  }
}

const patterns = new Map<string, RegExp>();
function matches(pattern: string, text: string): boolean {
  let compiled = patterns.get(pattern);
  if (!compiled) patterns.set(pattern, (compiled = new RegExp(pattern)));
  return compiled.test(text);
}

/** The problems of `value`, at most `limit` (a broken file has thousands). */
export function checkJson(value: unknown, schema: Schema, limit = 40): Problem[] {
  const problems: Problem[] = [];
  const add = (path: string, code: ProblemCode, detail?: string) => {
    if (problems.length < limit) problems.push(detail === undefined ? { path, code } : { path, code, detail });
  };
  const resolve = (node: Schema): Schema => {
    const ref = node.$ref;
    if (typeof ref !== "string") return node;
    const target = (schema.$defs as Record<string, Schema> | undefined)?.[ref.replace("#/$defs/", "")];
    if (!target) throw new Error(`unknown $ref ${ref}`);
    return resolve(target);
  };
  const child = (path: string, name: string | number) =>
    typeof name === "number" ? `${path}[${name}]` : path ? `${path}.${name}` : name;

  const visit = (current: unknown, raw: Schema, path: string): void => {
    if (problems.length >= limit) return;
    const node = resolve(raw);
    if ("const" in node && current !== node.const) return add(path, "value", String(node.const));
    if (Array.isArray(node.enum) && !node.enum.includes(current)) {
      return add(path, "value", node.enum.join(", "));
    }
    if (typeof node.type === "string" && !hasType(current, node.type)) {
      return add(path, "type", node.type);
    }
    if (typeof current === "string") {
      if (typeof node.maxLength === "number" && current.length > node.maxLength) {
        add(path, "too_long", String(node.maxLength));
      }
      if (typeof node.minLength === "number" && current.length < node.minLength) add(path, "too_short");
      if (typeof node.pattern === "string" && !matches(node.pattern, current)) add(path, "pattern");
    }
    if (typeof current === "number") {
      const { minimum, maximum, exclusiveMinimum } = node as Record<string, number | undefined>;
      if (
        (minimum !== undefined && current < minimum) ||
        (maximum !== undefined && current > maximum) ||
        (exclusiveMinimum !== undefined && current <= exclusiveMinimum)
      ) {
        add(path, "range");
      }
    }
    if (Array.isArray(current)) {
      if (typeof node.maxItems === "number" && current.length > node.maxItems) {
        return add(path, "too_many", String(node.maxItems));
      }
      if (typeof node.minItems === "number" && current.length < node.minItems) {
        return add(path, "too_few", String(node.minItems));
      }
      if (node.uniqueItems && new Set(current.map((item) => JSON.stringify(item))).size !== current.length) {
        add(path, "duplicate");
      }
      if (isObject(node.items)) current.forEach((item, index) => visit(item, node.items as Schema, child(path, index)));
    }
    if (isObject(current)) {
      const properties = (node.properties ?? {}) as Record<string, Schema>;
      for (const name of (node.required ?? []) as string[]) {
        if (!(name in current)) add(child(path, name), "required");
      }
      for (const [name, item] of Object.entries(current)) {
        if (name in properties) visit(item, properties[name], child(path, name));
        else if (node.additionalProperties === false) add(child(path, name), "unknown");
      }
      if (Array.isArray(node.anyOf)) {
        const needs = (node.anyOf as Schema[]).map((option) => (option.required ?? []) as string[]);
        if (!needs.some((names) => names.every((name) => name in current))) {
          add(path, "one_of", needs.map((names) => names.join(" + ")).join(", "));
        }
      }
      if (isObject(node.if)) {
        const branch = checkJson(current, { ...(node.if as Schema), $defs: schema.$defs }, 1).length
          ? node.else
          : node.then;
        if (isObject(branch)) {
          for (const name of (branch.required ?? []) as string[]) {
            if (!(name in current)) add(child(path, name), "required");
          }
        }
      }
    }
  };
  visit(value, schema, "");
  return problems;
}
