import { readFileSync } from 'node:fs'
import { afterEach, assert, expect, it, vi } from 'vitest'

import type { ModelPrice, PriceContext, Provider, Usage } from '../types'

import { data } from '../data'
import { calcPrice, extractUsage, findProvider, updatePrices } from '../index'
import { PRICES_AS_OF } from './pricesAsOf'

const fixture = JSON.parse(readFileSync(new URL('../../../../tests/fixtures/price_context.json', import.meta.url), 'utf8')) as {
  cases: {
    context?: PriceContext
    input: number
    name: string
    output: number
    timestamp: string
    total: number
  }[]
  providers: Provider[]
  usage: Usage
}

afterEach(() => {
  vi.restoreAllMocks()
  updatePrices(({ setProviderData }) => {
    setProviderData(data)
  })
})

it.each(fixture.cases)('price context: $name', (test) => {
  updatePrices(({ setProviderData }) => {
    setProviderData(fixture.providers)
  })
  const warning = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
  const result = calcPrice(fixture.usage, 'context-model', {
    priceContext: test.context,
    providerId: 'testing',
    timestamp: new Date(test.timestamp),
  })
  expect(result?.input_price).toBe(test.input)
  expect(result?.output_price).toBe(test.output)
  expect(result?.total_price).toBe(test.total)
  expect(warning).not.toHaveBeenCalled()
})

it.each([
  ['o3', 'flex', 4.8125],
  ['o3', 'priority', 16.84375],
  ['o4-mini', 'flex', 2.647],
  ['o4-mini', 'priority', 9.625],
  ['gpt-5-mini', 'flex', 1.096875],
  ['gpt-6.1-sol', 'fast', 36.1],
  ['gpt-6.1-sol', 'priority', 36.1],
  ['gpt-6.1-terra', 'flex', 4.5125],
  ['gpt-6.1-terra', 'fast', 18.05],
  ['gpt-6.1-terra', 'priority', 18.05],
] as const)('prices OpenAI %s %s', (model, tier, total) => {
  expect(
    calcPrice({ cache_read_tokens: 250_000, input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      priceContext: { service_tier: tier },
      providerId: 'openai',
      timestamp: new Date('2026-10-26T00:00:00Z'),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['openai', 'o3', '2026-10-14', 4.875],
  ['anthropic', 'claude-sonnet-5', '2026-10-14', 5.775],
  ['google', 'gemini-3.5-flash', '2026-05-19', 5.08125],
  ['google', 'gemini-3.5-flash-lite', '2026-11-02', 1.3675],
  ['google', 'gemini-3.5-flash-lite', '2026-11-03', 1.36625],
  ['google', 'gemini-3.7-flash', '2026-12-31', 2.165625],
  ['google', 'gemini-3.7-flash', '2027-01-01', 4.33125],
  ['google', 'gemini-4-argon', '2026-10-14', 5.7625],
  ['google', 'gemini-4-argon', '2026-12-01', 11.525],
  ['google', 'gemini-4-carbon', '2026-11-16', 5.7625],
  ['google', 'gemini-4-carbon', '2026-12-01', 11.525],
  ['google', 'gemini-4-hydrogen', '2026-11-15', 8.64375],
  ['google', 'gemini-4-hydrogen', '2026-11-16', 4.321875],
  ['google', 'gemini-4-neon', '2026-11-18', 17.2875],
  ['google', 'gemini-4-neon', '2026-11-19', 8.64375],
  ['google', 'gemini-helium', '2026-12-18', 4.321875],
  ['groq', 'openai/gpt-oss-120b', '2026-10-14', 0.375],
  ['mistral', 'mistral-small-2603', '2026-10-14', 0.358125],
  ['x-ai', 'grok-4.3', '2026-10-14', 5.58],
] as const)('prices %s %s batch processing on %s', (providerId, model, date, total) => {
  expect(
    calcPrice({ cache_read_tokens: 250_000, input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      priceContext: { processing: 'batch' },
      providerId,
      timestamp: new Date(`${date}T00:00:00Z`),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['gpt-6.2-astra', 'service_tier', 'default', 200_000, 5.24],
  ['gpt-6.2-astra', 'service_tier', 'default', 1_000_000, 21.28],
  ['gpt-6.2-astra', 'service_tier', 'fast', 200_000, 10.48],
  ['gpt-6.2-astra', 'service_tier', 'fast', 1_000_000, 42.56],
  ['gpt-6.2-astra', 'service_tier', 'priority', 200_000, 10.48],
  ['gpt-6.2-astra', 'service_tier', 'priority', 1_000_000, 42.56],
  ['gpt-6.2-astra', 'processing', 'batch', 200_000, 2.62],
  ['gpt-6.2-astra', 'processing', 'batch', 1_000_000, 10.64],
  ['gpt-6.2-sol', 'service_tier', 'default', 200_000, 1.31],
  ['gpt-6.2-sol', 'service_tier', 'default', 1_000_000, 5.32],
  ['gpt-6.2-sol', 'service_tier', 'fast', 200_000, 2.62],
  ['gpt-6.2-sol', 'service_tier', 'fast', 1_000_000, 10.64],
  ['gpt-6.2-sol', 'service_tier', 'priority', 200_000, 2.62],
  ['gpt-6.2-sol', 'service_tier', 'priority', 1_000_000, 10.64],
  ['gpt-6.2-sol', 'processing', 'batch', 200_000, 0.655],
  ['gpt-6.2-sol', 'processing', 'batch', 1_000_000, 2.66],
] as const)('prices OpenAI %s with %s %s at %i input tokens', (model, key, value, inputTokens, total) => {
  expect(
    calcPrice({ cache_read_tokens: 50_000, cache_write_tokens: 10_000, input_tokens: inputTokens, output_tokens: 100_000 }, model, {
      priceContext: { [key]: value },
      providerId: 'openai',
      timestamp: new Date('2026-11-17T00:00:00Z'),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['service_tier', 'default', '2026-11-30', 200_000, 2.63],
  ['service_tier', 'default', '2026-12-01', 200_000, 3.7875],
  ['service_tier', 'default', '2026-11-30', 1_000_000, 10.66],
  ['service_tier', 'default', '2026-12-01', 1_000_000, 14.075],
  ['service_tier', 'flex', '2026-11-30', 200_000, 1.315],
  ['service_tier', 'flex', '2026-12-01', 200_000, 1.89375],
  ['service_tier', 'flex', '2026-11-30', 1_000_000, 5.33],
  ['service_tier', 'flex', '2026-12-01', 1_000_000, 7.0375],
  ['service_tier', 'priority', '2026-11-30', 200_000, 5.26],
  ['service_tier', 'priority', '2026-12-01', 200_000, 7.575],
  ['service_tier', 'priority', '2026-11-30', 1_000_000, 21.32],
  ['service_tier', 'priority', '2026-12-01', 1_000_000, 28.15],
  ['service_tier', 'fast', '2026-11-30', 200_000, 5.26],
  ['service_tier', 'fast', '2026-12-01', 200_000, 7.575],
  ['service_tier', 'fast', '2026-11-30', 1_000_000, 21.32],
  ['service_tier', 'fast', '2026-12-01', 1_000_000, 28.15],
  ['processing', 'batch', '2026-11-30', 200_000, 1.315],
  ['processing', 'batch', '2026-12-01', 200_000, 1.89375],
  ['processing', 'batch', '2026-11-30', 1_000_000, 5.33],
  ['processing', 'batch', '2026-12-01', 1_000_000, 7.0375],
] as const)('prices OpenAI gpt-5.6-sol with %s %s on %s at %i input tokens', (key, value, date, inputTokens, total) => {
  expect(
    calcPrice({ cache_read_tokens: 50_000, cache_write_tokens: 10_000, input_tokens: inputTokens, output_tokens: 100_000 }, 'gpt-5.6-sol', {
      priceContext: { [key]: value },
      providerId: 'openai',
      timestamp: new Date(`${date}T00:00:00Z`),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['gpt-6.2-astra', '2026-11-17', 200_000, 15.72],
  ['gpt-6.2-astra', '2026-11-17', 1_000_000, 63.84],
  ['gpt-6.2-astra', '2027-02-28', 200_000, 15.72],
  ['gpt-6.2-astra', '2027-03-01', 200_000, 31.44],
  ['gpt-6.2-astra', '2027-03-01', 1_000_000, 127.68],
  ['gpt-6.2-sol', '2026-11-17', 200_000, 3.93],
  ['gpt-6.2-sol', '2026-11-17', 1_000_000, 15.96],
  ['gpt-6.2-sol', '2027-02-28', 200_000, 3.93],
  ['gpt-6.2-sol', '2027-03-01', 200_000, 7.86],
  ['gpt-6.2-sol', '2027-03-01', 1_000_000, 31.92],
] as const)('prices OpenAI %s ultrafast on %s at %i input tokens', (model, date, inputTokens, total) => {
  expect(
    calcPrice({ cache_read_tokens: 50_000, cache_write_tokens: 10_000, input_tokens: inputTokens, output_tokens: 100_000 }, model, {
      priceContext: { service_tier: 'ultrafast' },
      providerId: 'openai',
      timestamp: new Date(`${date}T00:00:00Z`),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['gemini-4-hydrogen', 'flex', '2026-11-15', 8.64375],
  ['gemini-4-hydrogen', 'flex', '2026-11-16', 4.321875],
  ['gemini-4-hydrogen', 'priority', '2026-11-15', 8.64375],
  ['gemini-4-hydrogen', 'priority', '2026-11-16', 15.55875],
  ['gemini-4-neon', 'flex', '2026-11-18', 17.2875],
  ['gemini-4-neon', 'flex', '2026-11-19', 8.64375],
  ['gemini-4-neon', 'priority', '2026-11-18', 17.2875],
  ['gemini-4-neon', 'priority', '2026-11-19', 31.1175],
  ['gemini-helium', 'flex', '2026-12-18', 4.321875],
  ['gemini-helium', 'priority', '2026-12-18', 15.55875],
  ['gemini-4-carbon', 'flex', '2026-11-16', 5.7625],
  ['gemini-4-carbon', 'flex', '2026-12-01', 11.525],
  ['gemini-4-carbon', 'priority', '2026-11-16', 20.745],
  ['gemini-4-carbon', 'priority', '2026-12-01', 41.49],
  ['gemini-4-argon', 'flex', '2026-10-13', 11.525],
  ['gemini-4-argon', 'flex', '2026-10-14', 5.7625],
  ['gemini-4-argon', 'flex', '2026-12-01', 11.525],
  ['gemini-4-argon', 'priority', '2026-10-13', 11.525],
  ['gemini-4-argon', 'priority', '2026-10-14', 20.745],
  ['gemini-4-argon', 'priority', '2026-12-01', 41.49],
] as const)('prices Google %s %s on %s', (model, tier, date, total) => {
  expect(
    calcPrice({ cache_read_tokens: 250_000, input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      priceContext: { service_tier: tier },
      providerId: 'google',
      timestamp: new Date(`${date}T00:00:00Z`),
    })?.total_price
  ).toBeCloseTo(total, 12)
})

it.each([
  ['gemini-2.5-flash', '2026-03-31', 2.9495, 2.9495],
  ['gemini-2.5-flash', '2026-04-01', 1.482, 5.3091],
  ['gemini-2.5-flash', '2026-11-30', 1.482, 5.3091],
  ['gemini-2.5-flash', '2026-12-01', 1.3675, 4.9175],
  ['gemini-2.5-flash-lite', '2026-03-31', 0.5395, 0.5395],
  ['gemini-2.5-flash-lite', '2026-04-01', 0.272, 0.9711],
  ['gemini-2.5-pro', '2026-03-31', 16.9375, 16.9375],
  ['gemini-2.5-pro', '2026-04-01', 8.5, 30.4875],
  ['gemini-2.5-pro', '2026-11-30', 8.5, 30.4875],
  ['gemini-2.5-pro', '2026-12-01', 2.165625, 7.79625],
  ['gemini-2.5-pro', '2026-12-31', 2.165625, 7.79625],
  ['gemini-2.5-pro', '2027-01-01', 4.33125, 15.5925],
  ['gemini-3-flash-preview', '2026-03-31', 3.5425, 3.5425],
  ['gemini-3-flash-preview', '2026-04-01', 1.78, 6.3765],
  ['gemini-3.1-flash-lite', '2026-03-31', 1.77125, 1.77125],
  ['gemini-3.1-flash-lite', '2026-04-01', 0.885625, 3.18825],
  ['gemini-3.1-pro-preview', '2026-03-31', 21.1, 21.1],
  ['gemini-3.1-pro-preview', '2026-04-01', 10.6, 37.98],
  ['gemini-3.5-flash', '2026-05-19', 5.0825, 18.2925],
  ['gemini-3.5-flash-lite', '2026-07-21', 1.3675, 4.9175],
  ['gemini-3.6-flash', '2026-08-12', 4.33125, 15.5925],
  ['gemini-3.6-flash', '2026-08-13', 2.165625, 7.79625],
  ['gemini-3.6-flash', '2026-12-31', 2.165625, 7.79625],
  ['gemini-3.6-flash', '2027-01-01', 4.33125, 15.5925],
  ['gemini-3.7-flash', '2026-12-31', 2.165625, 7.79625],
  ['gemini-3.7-flash', '2027-01-01', 4.33125, 15.5925],
  ['gemini-3.8-flash', '2026-12-31', 2.165625, 7.79625],
  ['gemini-3.8-flash', '2027-01-01', 4.33125, 15.5925],
] as const)('prices Google %s Flex and Priority on %s', (model, date, flex, priority) => {
  for (const [tier, total] of [
    ['flex', flex],
    ['priority', priority],
  ] as const) {
    expect(
      calcPrice(
        {
          cache_audio_read_tokens: 100_000,
          cache_read_tokens: 250_000,
          input_audio_tokens: 400_000,
          input_tokens: 1_000_000,
          output_tokens: 1_000_000,
        },
        model,
        { priceContext: { service_tier: tier }, providerId: 'google', timestamp: new Date(`${date}T00:00:00Z`) }
      )?.total_price,
      tier
    ).toBeCloseTo(total, 12)
  }
})

it.each([
  ['gemini-2.5-pro', 0.6, 2.14875],
  ['gemini-3.1-pro-preview', 0.76, 2.718],
] as const)('prices Google %s Flex and Priority up to 200K input tokens', (model, flex, priority) => {
  for (const [tier, total] of [
    ['flex', flex],
    ['priority', priority],
  ] as const) {
    expect(
      calcPrice({ cache_read_tokens: 50_000, input_tokens: 200_000, output_tokens: 100_000 }, model, {
        priceContext: { service_tier: tier },
        providerId: 'google',
        timestamp: new Date('2026-11-30T00:00:00Z'),
      })?.total_price,
      tier
    ).toBeCloseTo(total, 12)
  }
})

it.each([
  ['o4-mini', 100_000, 100_000, 0.0138, 2.2],
  ['gpt-5.4', 272_000, 272_000, 0.03536, 7.5],
  ['gpt-5.4', 272_001, 272_001, 0.06800025, 11.25],
  ['gpt-5.5-pro', 272_000, 0, 4.08, 90],
  ['gpt-5.5-pro', 272_001, 0, 4.080015, 90],
] as const)('uses published Flex rates for %s at %i input tokens', (model, inputTokens, cacheReadTokens, inputPrice, outputPrice) => {
  const result = calcPrice({ cache_read_tokens: cacheReadTokens, input_tokens: inputTokens, output_tokens: 1_000_000 }, model, {
    priceContext: { service_tier: 'flex' },
    providerId: 'openai',
    timestamp: new Date('2026-10-12T00:00:00Z'),
  })
  expect(result?.input_price).toBeCloseTo(inputPrice, 12)
  expect(result?.output_price).toBeCloseTo(outputPrice, 12)
})

it('preserves the shared rate card across extracted flex, default and priority calls', () => {
  const provider = findProvider({ providerId: 'openai' })
  assert(provider)
  const extracted = extractUsage(
    provider,
    {
      model: 'o3',
      service_tier: 'flex',
      usage: { completion_tokens: 1_000_000, prompt_tokens: 1_000_000 },
    },
    'chat'
  )
  assert(extracted.model)
  for (const [tier, total] of [
    ['flex', 5],
    ['default', 10],
    ['priority', 17.5],
    ['flex', 5],
  ] as const) {
    expect(
      calcPrice(extracted.usage, extracted.model, {
        priceContext: { service_tier: tier },
        providerId: 'openai',
        timestamp: new Date('2026-10-12T00:00:00Z'),
      })?.total_price
    ).toBe(total)
  }
})

it.each([{}, { service_tier: null }, { service_tier: true }])('rejects invalid variant conditions %j', (when) => {
  const providers = structuredClone(fixture.providers)
  const provider = providers[0]
  assert(provider)
  const variant = provider.models[0]?.price_variants?.[0]
  assert(variant)
  variant.when = when as unknown as PriceContext
  expect(() => calcPrice({}, 'context-model', { provider, timestamp: PRICES_AS_OF })).toThrow('Price variant when')
})

it('prices unresearched history and unsupported models at standard rates', () => {
  for (const [model, timestamp] of [
    ['o3', '2026-10-11'],
    ['text-embedding-3-small', '2026-10-12'],
  ] as const) {
    const options = { providerId: 'openai', timestamp: new Date(timestamp) }
    const standard = calcPrice({ input_tokens: 1_000_000 }, model, options)
    expect(
      calcPrice({ input_tokens: 1_000_000 }, model, {
        ...options,
        priceContext: { service_tier: 'flex' },
      })?.total_price
    ).toBe(standard?.total_price)
  }
})

it('rejects a missing variant price map', () => {
  const provider = structuredClone(fixture.providers[0])
  assert(provider)
  const variant = provider.models[0]?.price_variants?.[0]
  assert(variant)
  variant.prices = null as unknown as ModelPrice
  expect(() => calcPrice({}, 'context-model', { provider, timestamp: PRICES_AS_OF })).toThrow('Price variant prices must be an object')
})

it('does not inherit tier rates from a fallback provider', () => {
  const usage = { input_tokens: 1_000_000, output_tokens: 1_000_000 }
  const options = { providerId: 'azure', timestamp: new Date('2026-10-12T00:00:00Z') }
  const warning = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
  const contexts: (PriceContext | undefined)[] = [undefined, {}, { service_tier: 'priority' }]
  for (const priceContext of contexts) {
    const result = calcPrice(usage, 'gpt-5', { ...options, priceContext })
    expect(result?.provider.id).toBe('azure')
    expect(result?.total_price).toBe(11.25)
  }
  expect(warning).not.toHaveBeenCalled()
})
