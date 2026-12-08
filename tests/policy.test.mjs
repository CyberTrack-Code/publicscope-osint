import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { packet, roundPlan, scoreOf } from "../scripts/council-policy.mjs";

test("the two passes have exactly six ordered model slots", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6].map(round => roundPlan(round).alias),
    ["sonnet", "neon", "deepseek", "sonnet", "neon", "deepseek"]);
  for (const value of [0, 7, 1.1, NaN, Infinity]) assert.throws(() => roundPlan(value), RangeError);
});

test("packet includes rubric, persona and body within byte and character bounds", () => {
  const base = packet("sonnet", "x").map(message => message.content).join("").length - 1;
  assert.ok(packet("sonnet", "x".repeat(10_998 - base)));
  assert.throws(() => packet("sonnet", "x".repeat(10_999 - base)));
  assert.throws(() => packet("sonnet", "界".repeat(4000)));
  assert.throws(() => packet("sonnet", " "));
});

test("verdict parsing preserves the reported score", () => {
  assert.equal(scoreOf("The code is incomplete.\nScore: 6.4 / 10"), "6.4");
  assert.equal(scoreOf("Score: 10.0 / 10"), "10.0");
  assert.equal(scoreOf("Score: 9.99 / 10"), null);
  assert.equal(scoreOf("Score: 10.0 / 10\nMissing evidence follows"), null);
});

function rgb(hex) {
  return hex.match(/[a-f\d]{2}/gi).map(value => parseInt(value, 16));
}
function luminance(channels) {
  return channels.map(value => value / 255).map(channel =>
    channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)
    .reduce((value, channel, index) => value + channel * [0.2126, 0.7152, 0.0722][index], 0);
}
function contrast(left, right) {
  const [low, high] = [luminance(left), luminance(right)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
}

test("text palettes clear 7:1 against glass, accents and solid surfaces", () => {
  const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  const token = name => css.match(new RegExp(`--${name}:\\s*(#[a-f\\d]{6})`, "i"))?.[1];
  assert.match(css, /--glass:\s*rgba\(255,255,255,0\.82\)/);
  assert.match(css, /prefers-reduced-transparency: reduce/);
  const glass = rgb("#c4e6ff").map(channel => 255 * 0.82 + channel * 0.18);
  for (const ink of [token("ink"), token("muted"), "#1e405b", "#304a61", "#073e65", "#174567"]) {
    for (const backdrop of [glass, rgb("#fffFFF"), rgb("#d4efff"), rgb("#f4faff"), rgb("#c4e6ff")]) {
      assert.ok(contrast(rgb(ink), backdrop) >= 7, ink);
    }
  }
  for (const background of [token("night"), "#143d61"]) {
    assert.ok(contrast(rgb("#ffffff"), rgb(background)) >= 7);
  }
});
