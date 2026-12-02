import { describe, expect, it } from 'vitest'

import { calcPrice, extractUsage, findProvider } from '../index'

describe('Maritaca pricing', () => {
  it.each([
    ['S5', 's5', 0.5, 0.05, 2.5],
    ['S5-nano', 's5-nano', 0.1, 0.01, 0.6],
    ['S5-br-sp', 's5-br-sp', 0.65, 0.065, 3.25],
    ['sabia-4-thinking', 'sabia-4-thinking', 5, 1.25, 40],
    ['sabia-4-thinking-br-sp', 'sabia-4-thinking-br-sp', 6.5, 1.63, 52],
    ['sabia-4-2026-01-06', 'sabia-4', 5, 1.25, 20],
    ['sabia-4-br-sp', 'sabia-4-br-sp', 6.5, 1.63, 26],
    ['sabia-4-small', 'sabiazinho-4', 1, 0.25, 4],
    ['sabiazinho-4-br-sp', 'sabiazinho-4-br-sp', 1.3, 0.33, 5.2],
  ] as const)('converts published BRL rates for %s', (modelId, canonicalId, input, cache, output) => {
    const price = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, modelId, {
      providerApiUrl: 'https://chat.maritaca.ai/api',
    })
    const usd = (brl: number) => Number((brl / 5.5501).toFixed(8))
    expect(price?.provider.id).toBe('maritaca')
    expect(price?.model.id).toBe(canonicalId)
    expect(price?.input_price).toBeCloseTo(usd(input) + usd(cache), 12)
    expect(price?.output_price).toBeCloseTo(usd(output), 12)
  })

  it.each(['default', 'chat'])('extracts cache and reasoning with the %s flavor', (flavor) => {
    const provider = findProvider({ providerApiUrl: 'https://chat.maritaca.ai/api/chat/completions' })
    if (!provider) throw new Error('Maritaca provider not found')
    const extracted = extractUsage(
      provider,
      {
        model: 'S5',
        usage: {
          completion_tokens: 100,
          completion_tokens_details: { reasoning_tokens: 60 },
          prompt_tokens: 1000,
          prompt_tokens_details: { cached_tokens: 400 },
        },
      },
      flavor
    )
    expect(extracted.model).toBe('S5')
    expect(extracted.usage).toEqual({
      cache_read_tokens: 400,
      input_tokens: 1000,
      output_reasoning_tokens: 60,
      output_tokens: 100,
    })
    const price = calcPrice(extracted.usage, 'S5', { providerId: 'maritaca' })
    expect(price?.input_price).toBeCloseTo(0.000057656622, 15)
    expect(price?.output_price).toBeCloseTo(0.000045044233, 15)
  })

  it.each(['https://chat.maritaca.ai.evil.test/api', 'https://evil.test/https://chat.maritaca.ai/api', 'https://chat.maritaca.ai/apix'])(
    'does not match unrelated URL %s',
    (providerApiUrl) => {
      expect(calcPrice({ input_tokens: 1 }, 'S5', { providerApiUrl })).toBeNull()
    }
  )

  it.each(['S5-free', 's5-nano-br-sp', 'sabia-4-unknown', 'sabia-3'])('does not price unsupported %s', (model) => {
    expect(calcPrice({ input_tokens: 1 }, model, { providerId: 'maritaca' })).toBeNull()
  })
})
