import { describe, expect, it } from 'vitest'

import type { Provider } from '../types'

import { data } from '../data'
import { matchProvider } from '../engine'
import { calcPrice, extractUsage } from '../index'

const pinnedTimestamp = new Date('2026-12-05T00:00:00Z')

function getInferenceNetProvider(): Provider {
  const provider = data.find((item) => item.id === 'inference-net')
  if (!provider) {
    throw new Error('inference-net provider missing from generated data')
  }
  return provider
}

describe('Inference.net provider', () => {
  it.each(['inference-net', 'inference_net', 'inference.net', 'inference'])(
    'matches provider ID %s and calculates cached token price',
    (providerId) => {
      const result = calcPrice({ cache_read_tokens: 250_000, input_tokens: 1_000_000, output_tokens: 500_000 }, 'deepseek-v4.1-flash', {
        providerId,
        timestamp: pinnedTimestamp,
      })
      expect(result?.provider.id).toBe('inference-net')
      expect(result?.model.id).toBe('deepseek-v4.1-flash')
      expect(result?.input_price).toBeCloseTo(0.079, 12)
      expect(result?.output_price).toBeCloseTo(0.3, 12)
      expect(result?.total_price).toBeCloseTo(0.379, 12)
    }
  )

  it.each([
    'https://api.inference.net/v1/chat/completions',
    'https://us.api.inference.net/v1/responses',
    'https://api.inference.net/v1/messages',
  ])('matches API URL %s', (providerApiUrl) => {
    expect(matchProvider(data, { providerApiUrl })?.id).toBe('inference-net')
  })

  it('rejects spoofed API URLs and avoids shared model collisions', () => {
    expect(matchProvider(data, { providerApiUrl: 'https://api.inference.net.evil.example/v1/chat/completions' })).toBeUndefined()
    expect(matchProvider(data, { modelId: 'inference-net/schematron-v2-small' })?.id).toBe('inference-net')
    expect(matchProvider(data, { modelId: 'gpt-4o' })?.id).not.toBe('inference-net')
  })

  it('extracts chat, responses, and anthropic usage flavors', () => {
    const inferenceNetProvider = getInferenceNetProvider()
    const chat = extractUsage(
      inferenceNetProvider,
      {
        model: 'deepseek-v4.1-flash',
        usage: {
          completion_tokens: 40,
          completion_tokens_details: { audio_tokens: 3, reasoning_tokens: 10 },
          prompt_tokens: 100,
          prompt_tokens_details: { audio_tokens: 5, cached_tokens: 30 },
        },
      },
      'chat'
    )
    expect(chat.model).toBe('deepseek-v4.1-flash')
    expect(chat.usage).toEqual({
      cache_read_tokens: 30,
      input_audio_tokens: 5,
      input_tokens: 100,
      output_audio_tokens: 3,
      output_reasoning_tokens: 10,
      output_tokens: 40,
    })

    const responses = extractUsage(
      inferenceNetProvider,
      {
        model: 'moonshotai/kimi-k3',
        usage: {
          input_tokens: 120,
          input_tokens_details: { cached_tokens: 40 },
          output_tokens: 60,
          output_tokens_details: { reasoning_tokens: 15 },
        },
      },
      'responses'
    )
    expect(responses.model).toBe('moonshotai/kimi-k3')
    expect(responses.usage).toEqual({
      cache_read_tokens: 40,
      input_tokens: 120,
      output_reasoning_tokens: 15,
      output_tokens: 60,
    })

    const anthropic = extractUsage(
      inferenceNetProvider,
      {
        model: 'glm-5.3',
        usage: { cache_read_input_tokens: 30, input_tokens: 70, output_tokens: 40 },
      },
      'anthropic'
    )
    expect(anthropic.model).toBe('glm-5.3')
    expect(anthropic.usage).toEqual({ cache_read_tokens: 30, input_tokens: 100, output_tokens: 40 })
  })
})
