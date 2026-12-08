// tires: light blue cold, blue cool, yellow medium, orange warm, red hot, blended smoothly (40 to 130 °C); off-road (grass, dirt,
// sand, mud) mostly brown, still tinted by the heat; used by dashboard.html and overlay.html (served at /tires.js)
const TIRE = [[0, 134, 187, 216], [0.2, 11, 123, 193], [0.4, 237, 196, 19], [0.58, 237, 196, 19], [0.78, 244, 120, 79], [1, 216, 96, 101]];
const OFFROAD = [1, 2, 10, 11], BROWN = [110, 72, 38];
function rampRGB(f, R) {
  const j = Math.max(1, R.findIndex(r => r[0] >= f)), a = R[j - 1], b = R[j], m = (f - a[0]) / (b[0] - a[0]);
  return [1, 2, 3].map(i => a[i] + (b[i] - a[i]) * m);
}
function tireCol(c, surface) {
  const h = rampRGB(Math.max(0, Math.min(1, (c - 40) / 90)), TIRE), off = OFFROAD.includes(surface);
  return `rgb(${h.map((v, i) => Math.round(off ? v * .35 + BROWN[i] * .65 : v)).join(',')})`;
}
