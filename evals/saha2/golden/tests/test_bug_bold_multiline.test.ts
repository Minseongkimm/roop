import { test } from 'node:test';
import assert from 'node:assert/strict';
import { removeBoldMarkup } from '../src/utils/text/removeBoldMarkup';

test('bold spanning a line break is unwrapped', () => {
  assert.equal(removeBoldMarkup('**첫째 줄\n둘째 줄** 끝'), '첫째 줄\n둘째 줄 끝', "failed: assert.equal(removeBoldMarkup('**첫째 줄\\n둘째 줄** 끝'), '첫째 줄\\n둘째 줄 끝');");
});

test('several bold blocks on one line', () => {
  assert.equal(removeBoldMarkup('a **b** c **d**'), 'a b c d', "failed: assert.equal(removeBoldMarkup('a **b** c **d**'), 'a b c d');");
});

test('several bold blocks across lines', () => {
  assert.equal(removeBoldMarkup('**a**\n**b\nc**'), 'a\nb\nc', "failed: assert.equal(removeBoldMarkup('**a**\\n**b\\nc**'), 'a\\nb\\nc');");
});

test('unmatched trailing ** is kept', () => {
  assert.equal(removeBoldMarkup('**굵게** 그리고 **끝'), '굵게 그리고 **끝', "failed: assert.equal(removeBoldMarkup('**굵게** 그리고 **끝'), '굵게 그리고 **끝');");
});

test('empty input', () => {
  assert.equal(removeBoldMarkup(''), '', "failed: assert.equal(removeBoldMarkup(''), '');");
  assert.equal(removeBoldMarkup('plain'), 'plain', "failed: assert.equal(removeBoldMarkup('plain'), 'plain');");
});
