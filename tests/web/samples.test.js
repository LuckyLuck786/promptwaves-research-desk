import assert from "node:assert/strict";
import { test } from "node:test";

import { SHOCK_SAMPLES } from "../../desk/web/js/samples.js";

// The same limits the API enforces (desk/config.py, FEED_*_MAX), so a sample can never be refused.
const LIMITS = { title: [3, 200], body: [0, 4000], source_name: [1, 120], url: [0, 500] };

test("every sample fits the feed's input limits", () => {
  for (const sample of SHOCK_SAMPLES) {
    for (const [field, [min, max]] of Object.entries(LIMITS)) {
      const length = sample[field].length;
      assert.ok(length >= min && length <= max, `${sample.label}: ${field} has ${length} characters`);
    }
  }
});

test("sample links are full https URLs or empty", () => {
  for (const { url, label } of SHOCK_SAMPLES) {
    assert.ok(url === "" || new URL(url).protocol === "https:", label);
  }
});

test("samples have distinct labels and say what they test", () => {
  const labels = SHOCK_SAMPLES.map((s) => s.label);
  assert.equal(new Set(labels).size, labels.length);
  assert.ok(SHOCK_SAMPLES.every((s) => s.tests.endsWith(".")));
});
