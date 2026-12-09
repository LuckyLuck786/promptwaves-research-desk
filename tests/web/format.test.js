import assert from "node:assert/strict";
import { test } from "node:test";

import { inr, pct, rupees, signed, tone } from "../../desk/web/js/format.js";

test("pct turns a probability into a whole percentage by default", () => {
  assert.equal(pct(0.514), "51%");
  assert.equal(pct(0.1234, 1), "12.3%");
});

test("signed marks gains with a plus and leaves losses and zero alone", () => {
  assert.equal(signed(1.234), "+1.23");
  assert.equal(signed(-0.5, 1), "-0.5");
  assert.equal(signed(0), "0.00");
});

test("inr groups digits the Indian way and drops paise", () => {
  assert.equal(inr(1000000), "Rs 10,00,000");
  assert.equal(inr(1234.6), "Rs 1,235");
});

test("rupees keeps paise for small amounts such as model cost", () => {
  assert.equal(rupees(0.4213), "Rs 0.42");
});

test("tone names the colour class for a move", () => {
  assert.equal(tone(2), "up");
  assert.equal(tone(-2), "down");
  assert.equal(tone(0), "");
});
