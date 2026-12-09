// Number formatting shared by every panel. Pure functions, tested in tests/web.

export const pct = (x, digits = 0) => `${(x * 100).toFixed(digits)}%`;
export const signed = (x, digits = 2) => `${x > 0 ? "+" : ""}${x.toFixed(digits)}`;
export const inr = (x) => `Rs ${Number(x).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
// Small rupee amounts, such as what one analysis costs, need the paise.
export const rupees = (x) => `Rs ${Number(x).toFixed(2)}`;
export const tone = (x) => (x > 0 ? "up" : x < 0 ? "down" : "");
