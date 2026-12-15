import { test, afterEach, mock } from 'node:test';
import assert from 'node:assert/strict';
import { formatPaymentDate } from '../src/utils/text/dateFormat';

// Run with TZ=Asia/Seoul. "now" is mocked.
const at = (now: string) => {
  mock.timers.reset();
  mock.timers.enable({ apis: ['Date'], now: new Date(now).getTime() });
};
afterEach(() => mock.timers.reset());

test('late last night is 어제, not 오늘', () => {
  at('2026-10-30T09:00:00+09:00');
  assert.equal(formatPaymentDate('2026-10-29T23:00:00+09:00'), '어제 - 10월 29일', "failed: assert.equal(formatPaymentDate(\'2026-10-29T23:00:00+09:00\'), \'어제 - 10월 29일\');");
});

test('earlier today is 오늘', () => {
  at('2026-10-30T09:00:00+09:00');
  assert.equal(formatPaymentDate('2026-10-30T00:05:00+09:00'), '오늘 - 10월 30일', "failed: assert.equal(formatPaymentDate(\'2026-10-30T00:05:00+09:00\'), \'오늘 - 10월 30일\');");
  assert.equal(formatPaymentDate('2026-10-30T08:59:59+09:00'), '오늘 - 10월 30일', "failed: assert.equal(formatPaymentDate(\'2026-10-30T08:59:59+09:00\'), \'오늘 - 10월 30일\');");
});

test('yesterday morning is still 어제 late tonight', () => {
  at('2026-10-30T23:50:00+09:00');
  assert.equal(formatPaymentDate('2026-10-29T00:10:00+09:00'), '어제 - 10월 29일', "failed: assert.equal(formatPaymentDate(\'2026-10-29T00:10:00+09:00\'), \'어제 - 10월 29일\');");
});

test('2-6 calendar days ago', () => {
  at('2026-10-30T01:00:00+09:00');
  assert.equal(formatPaymentDate('2026-10-28T23:30:00+09:00'), '2일 전 - 10월 28일', "failed: assert.equal(formatPaymentDate(\'2026-10-28T23:30:00+09:00\'), \'2일 전 - 10월 28일\');");
  assert.equal(formatPaymentDate('2026-10-27T12:00:00+09:00'), '3일 전 - 10월 27일', "failed: assert.equal(formatPaymentDate(\'2026-10-27T12:00:00+09:00\'), \'3일 전 - 10월 27일\');");
  assert.equal(formatPaymentDate('2026-10-24T23:59:00+09:00'), '6일 전 - 10월 24일', "failed: assert.equal(formatPaymentDate(\'2026-10-24T23:59:00+09:00\'), \'6일 전 - 10월 24일\');");
});

test('7+ calendar days ago shows the date only', () => {
  at('2026-10-30T01:00:00+09:00');
  assert.equal(formatPaymentDate('2026-10-23T23:59:00+09:00'), '10월 23일', "failed: assert.equal(formatPaymentDate(\'2026-10-23T23:59:00+09:00\'), \'10월 23일\');");
  assert.equal(formatPaymentDate('2026-09-01T10:00:00+09:00'), '9월 1일', "failed: assert.equal(formatPaymentDate(\'2026-09-01T10:00:00+09:00\'), \'9월 1일\');");
});

test('month and year boundaries', () => {
  at('2026-03-01T08:00:00+09:00');
  assert.equal(formatPaymentDate('2026-02-28T22:00:00+09:00'), '어제 - 2월 28일', "failed: assert.equal(formatPaymentDate(\'2026-02-28T22:00:00+09:00\'), \'어제 - 2월 28일\');");
  at('2027-01-01T00:30:00+09:00');
  assert.equal(formatPaymentDate('2026-12-31T23:59:00+09:00'), '어제 - 12월 31일', "failed: assert.equal(formatPaymentDate(\'2026-12-31T23:59:00+09:00\'), \'어제 - 12월 31일\');");
  assert.equal(formatPaymentDate('2026-12-26T12:00:00+09:00'), '6일 전 - 12월 26일', "failed: assert.equal(formatPaymentDate(\'2026-12-26T12:00:00+09:00\'), \'6일 전 - 12월 26일\');");
});

test('UTC timestamps are shown in local calendar days', () => {
  at('2026-10-30T09:00:00+09:00');
  // 2026-10-29T15:30Z is 10-30 00:30 in Seoul
  assert.equal(formatPaymentDate('2026-10-29T15:30:00Z'), '오늘 - 10월 30일', "failed: assert.equal(formatPaymentDate(\'2026-10-29T15:30:00Z\'), \'오늘 - 10월 30일\');");
  // 2026-10-29T14:30Z is 10-29 23:30 in Seoul
  assert.equal(formatPaymentDate('2026-10-29T14:30:00Z'), '어제 - 10월 29일', "failed: assert.equal(formatPaymentDate(\'2026-10-29T14:30:00Z\'), \'어제 - 10월 29일\');");
});
