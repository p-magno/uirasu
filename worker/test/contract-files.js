// Reads the published push contract (ADR 0110) for the tests. The folder is found by walking up,
// because StrykerJS runs the tests from a copy of worker/ two levels deeper.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";

function contractFolder() {
  let folder = import.meta.dirname;
  while (!existsSync(join(folder, "schemas", "storefront-push"))) {
    if (dirname(folder) === folder) {
      throw new Error("schemas/storefront-push was not found above worker/");
    }
    folder = dirname(folder);
  }
  return join(folder, "schemas", "storefront-push");
}

function texts(folder) {
  return Object.fromEntries(
    readdirSync(folder)
      .filter((name) => name.endsWith(".json"))
      .sort()
      .map((name) => [name, readFileSync(join(folder, name), "utf8")]),
  );
}

/** The schema and the examples as text, so that tests see exactly the published bytes. */
export function readContract() {
  const folder = contractFolder();
  const examples = join(folder, "examples");
  return {
    schema: readFileSync(join(folder, "v1.schema.json"), "utf8"),
    valid: texts(join(examples, "valid")),
    invalid: texts(join(examples, "invalid")),
    signatureVectors: readFileSync(join(examples, "signature-vectors.json"), "utf8"),
  };
}
