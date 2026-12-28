import { expect, it } from 'vitest'

import type { PriceContext } from '../types'

import { calcPrice } from '../api'
import { PRICES_AS_OF } from './pricesAsOf'

const ttsCases: { context: PriceContext; model: string; totals: [number, number] }[] = [
  { context: {}, model: 'gemini-3.8-flash-tts', totals: [9.5, 19] },
  { context: { processing: 'batch' }, model: 'gemini-3.8-flash-tts', totals: [4.75, 9.5] },
  { context: { service_tier: 'flex' }, model: 'gemini-3.8-flash-tts', totals: [4.75, 9.5] },
  { context: { service_tier: 'priority' }, model: 'gemini-3.8-flash-tts', totals: [17.1, 34.2] },
  { context: {}, model: 'gemini-3.8-flash-lite-tts', totals: [6.5, 13] },
  { context: { processing: 'batch' }, model: 'gemini-3.8-flash-lite-tts', totals: [3.25, 6.5] },
  { context: { service_tier: 'flex' }, model: 'gemini-3.8-flash-lite-tts', totals: [3.25, 6.5] },
  { context: { service_tier: 'priority' }, model: 'gemini-3.8-flash-lite-tts', totals: [11.7, 23.4] },
]

it.each(ttsCases)('prices $model in $context across the January 2027 boundary', ({ context, model, totals }) => {
  for (const { timestamp, total } of [
    { timestamp: '2026-12-31T23:59:00Z', total: totals[0] },
    { timestamp: '2027-01-01T00:00:00Z', total: totals[1] },
  ]) {
    const price = calcPrice({ input_tokens: 1_000_000, output_audio_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      priceContext: context,
      providerId: 'google',
      timestamp: new Date(timestamp),
    })
    expect(price?.model.id).toBe(model)
    expect(price?.total_price).toBeCloseTo(total, 12)
  }
})

const flashLiteTierCases: { audio: number; context: PriceContext; text: number }[] = [
  { audio: 0.03, context: {}, text: 0.41 },
  { audio: 0.03, context: { processing: 'batch' }, text: 0.21 },
  { audio: 0.03, context: { service_tier: 'flex' }, text: 0.21 },
  { audio: 0.054, context: { service_tier: 'priority' }, text: 0.738 },
]

it.each(flashLiteTierCases)('prices gemini-2.5-flash-lite text and audio in $context', ({ audio, context, text }) => {
  // Standard $0.10 input / $0.01 cache read / $0.40 output, audio input $0.30 and audio cache reads $0.03.
  // Batch and Flex halve text and audio input and output, Priority is 1.8x on input, audio input, cache reads and
  // output. The Flex/Batch options publish no cache-read rate, so those variants bill caching at the standard rates.
  const cases = [
    { total: text, usage: { cache_read_tokens: 1_000_000, input_tokens: 1_000_000, output_tokens: 1_000_000 } },
    {
      total: audio,
      usage: {
        cache_audio_read_tokens: 1_000_000,
        cache_read_tokens: 1_000_000,
        input_audio_tokens: 1_000_000,
        input_tokens: 1_000_000,
      },
    },
  ]
  for (const { total, usage } of cases) {
    const price = calcPrice(usage, 'gemini-2.5-flash-lite', {
      priceContext: context,
      providerId: 'google',
      timestamp: PRICES_AS_OF,
    })
    expect(price?.model.id).toBe('gemini-2.5-flash-lite')
    expect(price?.total_price).toBeCloseTo(total, 12)
  }
})

it('prices Nano Banana search grounding', () => {
  expect(calcPrice({ web_searches: 1_000 }, 'gemini-nano-banana-2.1', { providerId: 'google', timestamp: PRICES_AS_OF })?.total_price).toBe(
    14
  )
})

it.each([
  { model: 'kimi-k2.6', total: 4.7525 },
  { model: 'kimi-k2.7-code', total: 4.76 },
  { model: 'kimi-k2.7-code-highspeed', total: 9.52 },
])('prices the verified Moonshot $model rates', ({ model, total }) => {
  expect(
    calcPrice({ cache_read_tokens: 250_000, input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'moonshotai',
      timestamp: new Date('2026-10-17T00:00:00Z'),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  { expectedModel: 'jev-1.14.0', expectedTotal: 0.042, model: 'jev-1.14.0' },
  { expectedModel: 'jev-1.16.0', expectedTotal: 0.021, model: 'jev-preview' },
])('preserves the default context limit for $model', ({ expectedModel, expectedTotal, model }) => {
  const price = calcPrice({ input_tokens: 1_000_000 }, model, {
    providerId: 'typesafe',
    timestamp: new Date('2026-12-17T00:00:00Z'),
  })
  expect(price?.model.id).toBe(expectedModel)
  expect(price?.model.context_window).toBe(32_000)
  expect(price?.total_price).toBe(expectedTotal)
})

it.each([
  { expected: 0.021, model: 'jev-1.16.0', providerId: 'typesafe', timestamp: '2026-12-31T23:59:00Z' },
  { expected: 0.021, model: 'jev-preview', providerId: 'typesafe', timestamp: '2026-12-31T23:59:00Z' },
  { expected: 0.042, model: 'jev-1.16.0', providerId: 'typesafe', timestamp: '2027-01-01T00:00:00Z' },
  { expected: 0.042, model: 'typesafe/jev-1.16', providerId: 'openrouter', timestamp: '2027-01-01T00:00:00Z' },
])('prices Jev 1.16 at $timestamp for $providerId', ({ expected, model, providerId, timestamp }) => {
  const price = calcPrice({ input_tokens: 1_000_000, output_tokens: 70 }, model, {
    providerId,
    timestamp: new Date(timestamp),
  })
  expect(price?.model_price.input_mtok).toBe(expected)
  expect(price?.output_price).toBe(0)
})

it('prices the dated Grok multi-agent id at its published long-context rate', () => {
  const options = { providerId: 'x-ai', timestamp: new Date('2026-10-17T00:00:00Z') }
  const usage = { input_tokens: 200_000, output_tokens: 1_000_000 }
  const dated = calcPrice(usage, 'grok-4.20-multi-agent-0309', options)
  expect(dated?.model.id).toBe('grok-4.20-multi-agent-0309')
  expect(dated?.total_price).toBeCloseTo(5.5, 12)
  expect(calcPrice(usage, 'grok-4.20-multi-agent-0309', { ...options, priceContext: { processing: 'batch' } })?.total_price).toBeCloseTo(
    4.4,
    12
  )
  for (const alias of ['grok-4.20-multi-agent-beta-0309', 'grok-4.20-multi-agent-latest']) {
    expect(calcPrice(usage, alias, options)?.model.id).toBe('grok-4.20-multi-agent-0309')
  }
  const bare = calcPrice(usage, 'grok-4.20-multi-agent', options)
  expect(bare?.model.id).toBe('grok-4.20-multi-agent-0309')
  expect(bare?.total_price).toBeCloseTo(5.5, 12)
})

it.each([
  ['grok-4.20', '2026-04-29', 12.8],
  ['grok-4.20', '2026-04-30', 5.5],
  ['grok-4.20-multi-agent', '2026-04-29', 12.8],
  ['grok-4.20-multi-agent', '2026-04-30', 5.5],
])('prices %s on %s across the Grok 4.20 price cut', (model, day, total) => {
  const usage = { input_tokens: 200_000, output_tokens: 1_000_000 }
  expect(calcPrice(usage, model, { providerId: 'x-ai', timestamp: new Date(`${day}T00:00:00Z`) })?.total_price).toBeCloseTo(total, 12)
})

it.each([
  ['gemini-2.5-pro', '2026-11-30', 17.5],
  ['gemini-2.5-pro', '2026-12-01', 4.5],
  ['gemini-2.5-pro', '2027-01-01', 9],
  ['gemini-2.5-flash', '2026-11-30', 2.8],
  ['gemini-2.5-flash', '2026-12-01', 2.8],
])('prices %s on %s across the Gemini API December rerouting', (model, day, total) => {
  const usage = { input_tokens: 1_000_000, output_tokens: 1_000_000 }
  expect(calcPrice(usage, model, { providerId: 'google', timestamp: new Date(`${day}T00:00:00Z`) })?.total_price).toBeCloseTo(total, 12)
})

it.each([
  ['gemini-2.5-pro', '2026-11-30', 9],
  ['gemini-2.5-pro', '2026-12-01', 2.2875],
  ['gemini-2.5-pro', '2027-01-01', 4.575],
  ['gemini-2.5-flash', '2026-11-30', 1.93],
  ['gemini-2.5-flash', '2026-12-01', 1.57],
])('prices %s batch on %s at the rerouted model batch rates', (model, day, total) => {
  const usage =
    model === 'gemini-2.5-pro'
      ? { cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }
      : {
          cache_audio_read_tokens: 0,
          cache_read_tokens: 1_000_000,
          input_audio_tokens: 1_000_000,
          input_tokens: 3_000_000,
          output_tokens: 1_000_000,
        }
  const options = { priceContext: { processing: 'batch' }, providerId: 'google', timestamp: new Date(`${day}T00:00:00Z`) }
  expect(calcPrice(usage, model, options)?.total_price).toBeCloseTo(total, 12)
})
