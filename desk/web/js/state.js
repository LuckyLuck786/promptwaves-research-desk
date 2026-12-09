// Page state shared by the panels: the selected stock, reports fetched so far, the watchlist rows
// and the explanation languages the server offers (English until /api/about answers).
export const state = { selected: null, reports: {}, watch: [], languages: { en: "English" } };
