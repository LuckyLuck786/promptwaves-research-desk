import assert from "node:assert/strict";
import { test } from "node:test";

import { findQuote } from "../../desk/web/js/quote.js";

const TEXT = "Revenue rose to 12,345 crore — up 8% year-on-year, the bank’s best quarter.";

test("finds an exact quote and returns its offsets", () => {
  const span = findQuote(TEXT, "up 8% year-on-year");
  assert.equal(TEXT.slice(...span), "up 8% year-on-year");
});

test("tolerates typographic dashes and apostrophes in the source", () => {
  assert.ok(findQuote(TEXT, "12,345 crore - up 8%"));
  assert.ok(findQuote(TEXT, "the bank's best quarter"));
});

test("tolerates a missing thousands separator, extra spaces and a trailing full stop", () => {
  assert.ok(findQuote(TEXT, "Revenue rose   to 12345 crore."));
});

test("treats regex characters in the quote as plain text", () => {
  assert.equal(findQuote("Price (adj.) fell", "Price (adj.) fell")[0], 0);
});

test("returns null for an empty quote or one that is not in the text", () => {
  assert.equal(findQuote(TEXT, ""), null);
  assert.equal(findQuote(TEXT, "record profit"), null);
});
