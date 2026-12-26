import { describe, expect, it } from 'vitest'

import { calcPrice } from '../api'
import * as providerDataModule from '../data'
import { unitData } from '../dataUnits'
import { extractUsage } from '../extractUsage'
import { UnitRegistry } from '../units'
import { PRICES_AS_OF } from './pricesAsOf'

describe('GPT-Live session pricing', () => {
  const provider = providerDataModule.data.find((provider) => provider.id === 'openai')
  if (!provider) throw new Error('OpenAI provider not found')

  it.each([
    [60, 0, 0, 0.05],
    [60, 60, 0, 0.07],
    [0, 0, 60, 0.02],
    [120, 60, 30, 0.13],
    [90, 30, 15, 0.09],
    [0.6, 0.3, 0.3, 0.0007],
    [0, 0, 0, 0],
  ])('prices active %s, video %s, standby %s seconds', (active, video, paused, expected) => {
    const extracted = extractUsage(
      provider,
      {
        usage: { active_seconds: active, paused_seconds: paused, seconds: active + paused, video_seconds: video },
      },
      'live-webrtc'
    )
    expect(extracted.usage).toEqual({ audio_seconds: active, standby_seconds: paused, video_seconds: video })
    const result = calcPrice(extracted.usage, 'gpt-live-1.2', { providerId: 'openai', timestamp: PRICES_AS_OF })
    expect(result?.model.id).toBe('gpt-live-1.2')
    expect(result?.total_price).toBeCloseTo(expected, 12)
    expect(result?.input_price).toBe(0)
    expect(result?.output_price).toBe(0)
  })

  it.each(['gpt-live-1', 'gpt-live-1.1', 'gpt-live-1.2'])('preserves legacy audio and prices standby for %s', (model) => {
    const legacy = extractUsage(provider, { usage: { seconds: 90 } }, 'live')
    expect(legacy.usage).toEqual({ audio_seconds: 90 })
    const options = { providerId: 'openai', timestamp: PRICES_AS_OF }
    expect(calcPrice(legacy.usage, model, options)?.total_price).toBeCloseTo(0.075, 12)

    const detailed = extractUsage(
      provider,
      {
        usage: { active_seconds: 60, paused_seconds: 30, seconds: 90 },
      },
      'live-webrtc'
    )
    expect(detailed.usage).toEqual({ audio_seconds: 60, standby_seconds: 30 })
    expect(calcPrice(detailed.usage, model, options)?.total_price).toBeCloseTo(0.06, 12)
  })

  it.each(['video_seconds', 'standby_seconds'])('rejects negative %s', (key) => {
    expect(() =>
      calcPrice({ [key]: -1 }, 'gpt-live-1.2', {
        providerId: 'openai',
        timestamp: PRICES_AS_OF,
      })
    ).toThrow(key)
  })

  it('requires active seconds for the WebRTC extractor', () => {
    expect(() => extractUsage(provider, { usage: { seconds: 90 } }, 'live-webrtc')).toThrow('active_seconds')
  })
})

describe('QuickSilver long-context catalog tiers', () => {
  it.each([
    ['claude-haiku-5-5', 0.025, 0.125, 0.0025, 5, 5],
    ['gpt-6-astra', 10, 50, 1, 2, 1.5],
    ['gpt-6-luna', 0.1, 0.5, 0.01, 2, 1.5],
    ['gpt-6.1-sol', 2, 10, 0.1, 2, 1.5],
    ['gpt-6-sol', 2, 10, 0.2, 2, 1.5],
    ['grok-4.6', 2, 6, 0.5, 2, 2],
    ['grok-4.7', 2, 6, 0.5, 2, 2],
  ])('prices %s below and above the threshold', (model, input, output, cache, inputMultiplier, outputMultiplier) => {
    for (const tokens of [200_000, 200_001]) {
      const long = tokens > 200_000
      const price = calcPrice({ cache_read_tokens: 50_000, input_tokens: tokens, output_tokens: 1_000_000 }, model, {
        providerId: 'quicksilverpro',
        timestamp: PRICES_AS_OF,
      })
      expect(price?.input_price).toBeCloseTo((((tokens - 50_000) * input + 50_000 * cache) / 1_000_000) * (long ? inputMultiplier : 1), 12)
      expect(price?.output_price).toBeCloseTo(output * (long ? outputMultiplier : 1), 12)
    }
  })
})

const tokenUsageKeys = [
  'input_tokens',
  'output_tokens',
  'cache_read_tokens',
  'cache_write_tokens',
  'cache_write_5m_tokens',
  'cache_write_1h_tokens',
  'input_text_tokens',
  'output_text_tokens',
  'cache_text_read_tokens',
  'cache_text_write_tokens',
  'cache_text_write_5m_tokens',
  'cache_text_write_1h_tokens',
  'input_audio_tokens',
  'output_audio_tokens',
  'cache_audio_read_tokens',
  'cache_audio_write_tokens',
  'cache_audio_write_5m_tokens',
  'cache_audio_write_1h_tokens',
  'input_image_tokens',
  'output_image_tokens',
  'cache_image_read_tokens',
  'cache_image_write_tokens',
  'cache_image_write_5m_tokens',
  'cache_image_write_1h_tokens',
  'input_video_tokens',
  'output_video_tokens',
  'cache_video_read_tokens',
  'cache_video_write_tokens',
  'cache_video_write_5m_tokens',
  'cache_video_write_1h_tokens',
  'input_tool_tokens',
  'input_text_tool_tokens',
  'input_audio_tool_tokens',
  'input_image_tool_tokens',
  'input_video_tool_tokens',
  'output_reasoning_tokens',
  'output_text_reasoning_tokens',
  'output_audio_reasoning_tokens',
  'output_image_reasoning_tokens',
  'output_video_reasoning_tokens',
  'output_citation_tokens',
  'output_text_citation_tokens',
  'output_audio_citation_tokens',
  'output_image_citation_tokens',
  'output_video_citation_tokens',
]

const nonTokenUsageKeys = [
  'audio_seconds',
  'input_characters',
  'input_text_messages',
  'input_audio_seconds',
  'input_pixels',
  'input_document_pages',
  'input_annotated_document_pages',
  'output_audio_seconds',
  'video_seconds',
  'standby_seconds',
  'rerank_searches',
  'web_searches',
  'social_searches',
  'storage_searches',
  'code_executions',
]

const reportableUsageKeys = [...tokenUsageKeys, ...nonTokenUsageKeys]

describe('generated data split', () => {
  it('keeps generated provider data separate from generated unit data', () => {
    expect(providerDataModule).toHaveProperty('data')
    expect(providerDataModule.data.length).toBeGreaterThan(0)
    expect(providerDataModule).not.toHaveProperty('unitData')
  })

  it('exposes current JavaScript units without the provider list', () => {
    expect(new Set(Object.keys(unitData))).toEqual(new Set(['requests', ...reportableUsageKeys]))
    expect(new Set(tokenUsageKeys.map((usageKey) => unitData[usageKey]?.dimensions.family))).toEqual(new Set(['tokens']))
    expect(unitData.web_searches?.dimensions.family).toBe('tool_calls')
    expect(unitData.web_searches?.dimensions.tool_type).toBe('web_search')
    expect(unitData.web_searches?.price_key).toBe('web_searches_kcount')
    expect(unitData.audio_seconds?.price_key).toBe('audio_hours')
    expect(unitData.input_audio_seconds?.price_key).toBe('input_audio_hours')
    expect(unitData.input_text_messages?.price_key).toBe('input_text_messages_kcount')
    expect(unitData.output_audio_seconds?.price_key).toBe('output_audio_hours')
    expect(unitData.input_annotated_document_pages?.dimensions.page_type).toBe('annotated')
    expect(unitData.requests?.dimensions.family).toBe('requests')
    expect(unitData.requests?.price_key).toBe('requests_kcount')
  })

  it('constructs a runtime UnitRegistry from generated raw unit data', () => {
    const registry = new UnitRegistry(unitData)

    expect(registry.getUnit('input_tokens')?.priceKey).toBe('input_mtok')
    expect(registry.getAllUsageKeys().size).toBe(reportableUsageKeys.length + 1)
    expect(registry.getUnitForPriceKey('cache_image_write_mtok')?.usageKey).toBe('cache_image_write_tokens')
    expect(registry.getUnitForPriceKey('web_searches_kcount')?.usageKey).toBe('web_searches')
    expect(registry.getUnitForPriceKey('requests_kcount')?.usageKey).toBe('requests')
  })

  it.each([
    { expectedTotalPrice: 3.2, model: 'composer-2.5' },
    { expectedTotalPrice: 18.5, model: 'composer-2.5-fast' },
    { expectedTotalPrice: 8.5, model: 'grok-4.5' },
    { expectedTotalPrice: 23, model: 'grok-4.5-fast' },
    { expectedTotalPrice: 8.5, model: 'grok-4.6' },
    { expectedTotalPrice: 17, model: 'grok-4.6-fast' },
  ])('prices Cursor $model', ({ expectedTotalPrice, model }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'cursor',
      timestamp: PRICES_AS_OF,
    })

    expect(result?.total_price).toBe(expectedTotalPrice)
  })

  it.each([
    { expectedTotalPrice: 6.362, inputTokens: 256_000, model: 'grok-4.7' },
    { expectedTotalPrice: 12.724004, inputTokens: 256_001, model: 'grok-4.7' },
    { expectedTotalPrice: 12.724, inputTokens: 256_000, model: 'grok-4.7-fast' },
    { expectedTotalPrice: 19.086006, inputTokens: 256_001, model: 'grok-4.7-fast' },
  ])('prices Cursor $model at the 256K boundary', ({ expectedTotalPrice, inputTokens, model }) => {
    const result = calcPrice({ cache_read_tokens: 100_000, input_tokens: inputTokens, output_tokens: 1_000_000 }, model, {
      providerId: 'cursor',
      timestamp: PRICES_AS_OF,
    })

    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
    expect(result?.model.context_window).toBe(500_000)
  })

  it.each([
    { expectedTotalPrice: 18.3, model: 'databricks-kimi-k3' },
    { expectedTotalPrice: 0.448, model: 'databricks-deepseek-v4-flash-0731' },
    { expectedTotalPrice: 5.412, model: 'databricks-deepseek-v4-pro-0813' },
    { expectedTotalPrice: 6.06, model: 'system.ai.glm-5-3' },
    { expectedTotalPrice: 2.64, model: 'databricks-qwen35-122b-a10b' },
    { expectedTotalPrice: 0.9, model: 'databricks-gpt-oss-120b' },
  ])('prices Databricks $model', ({ expectedTotalPrice, model }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'databricks',
      timestamp: PRICES_AS_OF,
    })

    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
  })

  it.each([
    { expectedTotalPrice: 61, model: 'claude-fable-5' },
    { expectedTotalPrice: 60.25, model: 'claude-fable-5.1' },
    { expectedTotalPrice: 6.1, model: 'claude-haiku-4.5' },
    { expectedTotalPrice: 61, model: 'claude-opus-4.8-fast' },
    { expectedTotalPrice: 24.2, model: 'claude-opus-5.5' },
    { expectedTotalPrice: 18.3, model: 'claude-sonnet-4.6' },
    { expectedTotalPrice: 12.2, model: 'claude-sonnet-5' },
    { expectedTotalPrice: 12.1, model: 'claude-sonnet-5.5' },
    { expectedTotalPrice: 4.575, model: 'gemini-3.6-flash' },
    { expectedTotalPrice: 9.075, model: 'gemini-4-hydrogen' },
    { expectedTotalPrice: 18.15, model: 'gemini-4-neon' },
    { expectedTotalPrice: 2.275, model: 'gpt-5-mini' },
    { expectedTotalPrice: 1.47, model: 'gpt-5.4-nano' },
    { expectedTotalPrice: 97, model: 'gpt-6-astra' },
    { expectedTotalPrice: 17, model: 'grok-4.7' },
    { expectedTotalPrice: 18.3, model: 'kimi-k3' },
    { expectedTotalPrice: 1.42, model: 'mai-code-1.1-flash' },
  ])('prices GitHub Copilot $model', ({ expectedTotalPrice, model }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'github-copilot',
      timestamp: new Date('2026-10-17T00:00:00Z'),
    })

    expect(result?.model.id).toBe(model)
    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
  })

  it.each([
    { expectedTotalPrice: 0.04125, inputTokens: 200_000 },
    { expectedTotalPrice: 0.0819004, inputTokens: 200_001 },
  ])('prices GitHub Copilot GPT-5.6 Luna at the 200K long-context boundary', ({ expectedTotalPrice, inputTokens }) => {
    const result = calcPrice({ cache_write_tokens: 1_000, input_tokens: inputTokens, output_tokens: 1_000 }, 'gpt-5.6-luna', {
      providerId: 'github-copilot',
      timestamp: new Date('2026-10-17T00:00:00Z'),
    })

    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
  })

  it.each([
    { expectedTotalPrice: 0.68, model: 'zai-org/GLM-5.3-Flash', providerId: 'baseten' },
    { expectedTotalPrice: 0.448, model: 'deepseek/deepseek-v4-flash-latest' },
    { expectedTotalPrice: 5.42, model: 'deepseek/deepseek-v4-pro' },
    { expectedTotalPrice: 18.3, model: 'moonshotai/kimi-k3' },
    { expectedTotalPrice: 1.8, model: 'thinkingmachines/inkling-small' },
    { expectedTotalPrice: 1.11, model: 'trinity-large-thinking' },
    { expectedTotalPrice: 6.06, model: 'zai-org/glm-5.2' },
  ])('prices provider model $model', ({ expectedTotalPrice, model, providerId = 'arcee' }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, model, {
      providerId,
      timestamp: PRICES_AS_OF,
    })

    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
  })

  it.each([
    { expectedInputPrice: (200_000 * 3) / 1_000_000, inputTokens: 200_000 },
    { expectedInputPrice: (200_001 * 6) / 1_000_000, inputTokens: 200_001 },
  ])('prices Google Claude Sonnet 4.5 at the 200K boundary', ({ expectedInputPrice, inputTokens }) => {
    const result = calcPrice({ input_tokens: inputTokens }, 'claude-sonnet-4-5@20250929', { providerId: 'google', timestamp: PRICES_AS_OF })

    expect(result?.model.id).toBe('claude-sonnet-4-5')
    expect(result?.input_price).toBe(expectedInputPrice)
  })

  it('prices Google Claude Sonnet 4.5 long-context cache usage', () => {
    const result = calcPrice(
      { cache_read_tokens: 100_000, cache_write_tokens: 50_000, input_tokens: 300_001 },
      'claude-sonnet-4-5@20250929',
      { providerId: 'google', timestamp: PRICES_AS_OF }
    )

    const expectedInputPrice = (150_001 * 6 + 100_000 * 0.6 + 50_000 * 7.5) / 1_000_000
    expect(result?.input_price).toBe(expectedInputPrice)
  })

  it.each([
    { contextWindow: 200_000, model: 'anthropic/claude-sonnet-4.5', modelId: 'claude-sonnet-4-5' },
    { contextWindow: 1_000_000, model: 'anthropic/claude-sonnet-4.6', modelId: 'claude-sonnet-4-6' },
  ])('matches the direct Google offering for $model', ({ contextWindow, model, modelId }) => {
    const result = calcPrice({ input_tokens: 1 }, model, { providerId: 'google', timestamp: PRICES_AS_OF })

    expect(result?.model.id).toBe(modelId)
    expect(result?.model.context_window).toBe(contextWindow)
  })

  it.each(['claude-sonnet-4-0', 'anthropic/claude-sonnet-4'])('keeps the Google Claude Sonnet 4 alias $model on Google', (model) => {
    const result = calcPrice({ input_tokens: 1 }, model, { providerId: 'google', timestamp: PRICES_AS_OF })

    expect(result?.provider.id).toBe('google')
    expect(result?.model.id).toBe('claude-4-sonnet')
  })

  it.each([
    { expectedModelId: 'pixtral-12b', expectedTotalPrice: 0.000165, model: 'pixtral-12b-latest' },
    { expectedModelId: 'pixtral-large', expectedTotalPrice: 0.0026, model: 'pixtral-large-2411' },
    { expectedModelId: 'mixtral-8x7b', expectedTotalPrice: 0.00077, model: 'mixtral-8x7b-instruct-v0.1' },
  ])('prices $model without a provider ID', ({ expectedModelId, expectedTotalPrice, model }) => {
    const result = calcPrice({ input_tokens: 1000, output_tokens: 100 }, model, { timestamp: PRICES_AS_OF })

    expect(result?.provider.id).toBe('mistral')
    expect(result?.model.id).toBe(expectedModelId)
    expect(result?.total_price).toBeCloseTo(expectedTotalPrice, 12)
  })

  it.each([
    { expectedInput: 0.5, expectedOutput: 10, model: 'gemini-2.5-flash-lite-preview-tts' },
    { expectedInput: 0.5, expectedOutput: 10, model: 'gemini-2.5-flash-tts' },
    { expectedInput: 0.5, expectedOutput: 10, model: 'gemini-2.5-flash-preview-tts' },
    { expectedInput: 1, expectedOutput: 20, model: 'gemini-2.5-pro-tts' },
    { expectedInput: 1, expectedOutput: 20, model: 'gemini-2.5-pro-preview-tts' },
  ])('prices Gemini TTS model $model', ({ expectedInput, expectedOutput, model }) => {
    const result = calcPrice({ input_tokens: 1_000_000, output_audio_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'google',
      timestamp: PRICES_AS_OF,
    })

    expect(result?.input_price).toBe(expectedInput)
    expect(result?.output_price).toBe(expectedOutput)
  })

  it.each([
    { expectedModel: 'gemini-2.5-flash-lite', model: 'GEMINI-2.5-FLASH-LITE-PREVIEW-06-17' },
    { expectedModel: 'gemini-2.5-pro', model: 'GEMINI-2.5-PRO' },
  ])('preserves case-insensitive matching for $model', ({ expectedModel, model }) => {
    const result = calcPrice({ input_tokens: 1 }, model, { providerId: 'google', timestamp: PRICES_AS_OF })

    expect(result?.model.id).toBe(expectedModel)
  })

  it('prices a bare GLM-5.3 model with Zhipu AI', () => {
    const result = calcPrice({ input_tokens: 1_000, output_tokens: 100 }, 'glm-5.3', { timestamp: PRICES_AS_OF })

    expect(result?.provider.id).toBe('zhipuai')
    expect(result?.model.id).toBe('GLM-5.3')
    expect(result?.input_price).toBe(0.001103)
    expect(result?.output_price).toBe(0.0003862)
    expect(result?.total_price).toBe(0.0014892)
  })

  it.each([
    {
      expectedInput: 0.0000316,
      expectedModel: 'GLM-5.3-Flash',
      expectedOutput: 0.0000193,
      expectedProvider: 'zhipuai',
      model: 'GLM-5.3-Flash',
      options: { providerId: 'zhipuai' },
    },
    {
      expectedInput: 0.000039,
      expectedModel: 'GLM-5.3-Flash',
      expectedOutput: 0.000025,
      expectedProvider: 'zai',
      model: 'glm-5.3-flash',
      options: { providerApiUrl: 'https://api.z.ai/api/paas/v4' },
    },
    {
      expectedInput: 0.000039,
      expectedModel: 'z-ai/glm-5.3-flash',
      expectedOutput: 0.000025,
      expectedProvider: 'openrouter',
      model: 'z-ai/glm-5.3-flash',
      options: { providerApiUrl: 'https://openrouter.ai/api/v1' },
    },
  ])(
    'prices GLM-5.3 Flash with $expectedProvider',
    ({ expectedInput, expectedModel, expectedOutput, expectedProvider, model, options }) => {
      const result = calcPrice({ cache_read_tokens: 600, input_tokens: 1_000, output_tokens: 100 }, model, {
        ...options,
        timestamp: new Date(Date.UTC(2026, 8, 9)),
      })

      expect(result?.provider.id).toBe(expectedProvider)
      expect(result?.model.id).toBe(expectedModel)
      expect(result?.input_price).toBeCloseTo(expectedInput, 12)
      expect(result?.output_price).toBeCloseTo(expectedOutput, 12)
      expect(result?.total_price).toBeCloseTo(expectedInput + expectedOutput, 12)
    }
  )

  it.each([
    {
      cacheReadRate: 0.0028,
      contextWindow: 1_000_000,
      inputRate: 0.14,
      model: 'deepseek/deepseek-v4-flash',
      outputRate: 0.28,
    },
    { cacheReadRate: 0.10875, contextWindow: 1_000_000, inputRate: 1.305, model: 'deepseek/deepseek-v4-pro', outputRate: 2.61 },
    {
      cacheReadRate: 0.0187,
      contextWindow: 1_000_000,
      inputRate: 0.561,
      model: 'deepseek/deepseek-v4-pro-0813',
      outputRate: 1.683,
    },
    { cacheReadRate: 0.012, contextWindow: 163_000, inputRate: 0.23, model: 'deepseek/deepseek-v3.2', outputRate: 0.33 },
    { cacheReadRate: 0.15, contextWindow: 196_000, inputRate: 0.27, model: 'minimax/minimax-m2.5', outputRate: 1.08 },
    { cacheReadRate: 0.097, contextWindow: 202_000, inputRate: 0.388, model: 'z-ai/glm-4.7', outputRate: 1.806 },
    { cacheReadRate: 0.129, contextWindow: 205_000, inputRate: 0.516, model: 'z-ai/glm-5', outputRate: 2.322 },
    { cacheReadRate: 0.186, contextWindow: 202_000, inputRate: 0.743, model: 'z-ai/glm-5.1', outputRate: 2.971 },
    { cacheReadRate: 0.124, contextWindow: 1_000_000, inputRate: 0.495, model: 'z-ai/glm-5.2', outputRate: 1.733 },
    { cacheReadRate: 0.225, contextWindow: 262_000, inputRate: 0.45, model: 'moonshotai/kimi-k2.5', outputRate: 2.2 },
    { cacheReadRate: 0.16, contextWindow: 262_000, inputRate: 0.95, model: 'moonshotai/kimi-k2.6', outputRate: 4 },
    { cacheReadRate: 0.05, contextWindow: 1_000_000, inputRate: 0.2, model: 'xiaomi/mimo-v2.5', outputRate: 0.4 },
    {
      cacheReadRate: 0.00306,
      contextWindow: 1_000_000,
      inputRate: 0.36975,
      model: 'xiaomi/mimo-v2.5-pro',
      outputRate: 0.7395,
    },
  ])('prices Avian $model', ({ cacheReadRate, contextWindow, inputRate, model, outputRate }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 2_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'avian',
      timestamp: new Date('2026-10-18T00:00:00Z'),
    })

    expect(result?.provider.id).toBe('avian')
    expect(result?.model.id).toBe(model)
    expect(result?.model.context_window).toBe(contextWindow)
    expect(result?.input_price).toBeCloseTo(inputRate + cacheReadRate, 12)
    expect(result?.output_price).toBeCloseTo(outputRate, 12)
    expect(result?.total_price).toBeCloseTo(inputRate + cacheReadRate + outputRate, 12)
  })

  it.each([
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.5, tiers: [{ price: 1, start: 272_000 }] },
        cache_write_mtok: { base: 6.25, tiers: [{ price: 12.5, start: 272_000 }] },
        input_mtok: { base: 5, tiers: [{ price: 10, start: 272_000 }] },
        output_mtok: { base: 30, tiers: [{ price: 45, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-sol',
      timestamp: new Date('2026-08-20T23:59:59Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.4, tiers: [{ price: 0.8, start: 272_000 }] },
        cache_write_mtok: { base: 5, tiers: [{ price: 10, start: 272_000 }] },
        input_mtok: { base: 4, tiers: [{ price: 8, start: 272_000 }] },
        output_mtok: { base: 20, tiers: [{ price: 30, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-sol',
      timestamp: new Date('2026-08-21T00:00:00Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.4, tiers: [{ price: 0.8, start: 272_000 }] },
        cache_write_mtok: { base: 5, tiers: [{ price: 10, start: 272_000 }] },
        input_mtok: { base: 4, tiers: [{ price: 8, start: 272_000 }] },
        output_mtok: { base: 20, tiers: [{ price: 30, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-sol',
      timestamp: new Date('2026-11-30T23:59:59Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.5, tiers: [{ price: 1, start: 272_000 }] },
        cache_write_mtok: { base: 6.25, tiers: [{ price: 12.5, start: 272_000 }] },
        input_mtok: { base: 5, tiers: [{ price: 10, start: 272_000 }] },
        output_mtok: { base: 30, tiers: [{ price: 45, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-sol',
      timestamp: new Date('2026-12-01T00:00:00Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.1, tiers: [{ price: 0.2, start: 272_000 }] },
        cache_write_mtok: { base: 1.25, tiers: [{ price: 2.5, start: 272_000 }] },
        input_mtok: { base: 1, tiers: [{ price: 2, start: 272_000 }] },
        output_mtok: { base: 6, tiers: [{ price: 9, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-luna',
      timestamp: new Date('2026-07-29T23:59:59Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.02, tiers: [{ price: 0.04, start: 272_000 }] },
        cache_write_mtok: { base: 0.25, tiers: [{ price: 0.5, start: 272_000 }] },
        input_mtok: { base: 0.2, tiers: [{ price: 0.4, start: 272_000 }] },
        output_mtok: { base: 1.2, tiers: [{ price: 1.8, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-luna',
      timestamp: new Date('2026-07-30T00:00:00Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.25, tiers: [{ price: 0.5, start: 272_000 }] },
        cache_write_mtok: { base: 3.125, tiers: [{ price: 6.25, start: 272_000 }] },
        input_mtok: { base: 2.5, tiers: [{ price: 5, start: 272_000 }] },
        output_mtok: { base: 15, tiers: [{ price: 22.5, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-terra',
      timestamp: new Date('2026-07-29T23:59:59Z'),
    },
    {
      expectedPrices: {
        cache_read_mtok: { base: 0.2, tiers: [{ price: 0.4, start: 272_000 }] },
        cache_write_mtok: { base: 2.5, tiers: [{ price: 5, start: 272_000 }] },
        input_mtok: { base: 2, tiers: [{ price: 4, start: 272_000 }] },
        output_mtok: { base: 12, tiers: [{ price: 18, start: 272_000 }] },
        storage_searches_kcount: 2.5,
        web_searches_kcount: 10,
      },
      model: 'gpt-5.6-terra',
      timestamp: new Date('2026-07-30T00:00:00Z'),
    },
  ])('preserves $model prices at $timestamp', ({ expectedPrices, model, timestamp }) => {
    const result = calcPrice({ input_tokens: 0 }, model, { providerId: 'openai', timestamp })

    expect(result?.model_price).toEqual(expectedPrices)
  })

  it.each([
    ['openai/gpt-oss-safeguard-20b', 0.375],
    ['openai/gpt-oss-120b', 0.75],
  ])('prices Groq %s on its own record', (model, expected) => {
    const result = calcPrice({ input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'groq',
      timestamp: new Date('2026-10-17T00:00:00Z'),
    })

    expect(result?.model.id).toBe(model)
    expect(result?.total_price).toBeCloseTo(expected, 12)
  })

  it.each([
    { billedSeconds: 0, hourlyRate: 0.111, model: 'whisper-large-v3', usage: {} },
    { billedSeconds: 10, hourlyRate: 0.111, model: 'whisper-large-v3', usage: { audio_seconds: 1 } },
    { billedSeconds: 10, hourlyRate: 0.111, model: 'whisper-large-v3', usage: { audio_seconds: 0, input_audio_seconds: 5 } },
    { billedSeconds: 10, hourlyRate: 0.04, model: 'whisper-large-v3-turbo', usage: { input_audio_seconds: 1 } },
    { billedSeconds: 10, hourlyRate: 0.111, model: 'whisper-large-v3', usage: { audio_seconds: 10, input_audio_seconds: 10 } },
    { billedSeconds: 11, hourlyRate: 0.04, model: 'whisper-large-v3-turbo', usage: { audio_seconds: 11, input_audio_seconds: 11 } },
  ])('prices $model transcription duration', ({ billedSeconds, hourlyRate, model, usage }) => {
    const originalUsage = { ...usage }
    const result = calcPrice(usage, model, { providerId: 'groq', timestamp: new Date('2026-10-17T00:00:00Z') })
    const expectedPrice = (hourlyRate * billedSeconds) / 3_600

    expect(result?.input_price).toBeCloseTo(expectedPrice, 15)
    expect(result?.output_price).toBe(0)
    expect(result?.total_price).toBeCloseTo(expectedPrice, 15)
    expect(usage).toEqual(originalUsage)
  })

  it.each([
    { expectedPrice: 0.0000375, model: 'gpt-transcribe', providerId: 'openai', seconds: 0.5 },
    { expectedPrice: 0.003, model: 'whisper-1', providerId: 'openai', seconds: 30 },
    { expectedPrice: 0.003, model: 'voxtral-mini-2602', providerId: 'mistral', seconds: 60 },
  ])('prices $model transcription duration', ({ expectedPrice, model, providerId, seconds }) => {
    const result = calcPrice({ audio_seconds: seconds, input_audio_seconds: seconds }, model, { providerId, timestamp: PRICES_AS_OF })

    expect(result?.input_price).toBeCloseTo(expectedPrice, 15)
    expect(result?.output_price).toBe(0)
    expect(result?.total_price).toBeCloseTo(expectedPrice, 15)
  })

  it('matches only verified OpenAI diarization model IDs', () => {
    expect(
      calcPrice({ input_audio_tokens: 1, input_tokens: 1 }, 'gpt-4o-transcribe-diarize', { providerId: 'openai', timestamp: PRICES_AS_OF })
        ?.model.id
    ).toBe('gpt-4o-transcribe')
    expect(calcPrice({}, 'gpt-transcribe-diarize', { providerId: 'openai', timestamp: PRICES_AS_OF })).toBeNull()
  })

  it.each([
    { expectedInput: 2, model: 'claude-sonnet-5', providerId: 'anthropic' },
    { expectedInput: 2, model: 'global.anthropic.claude-sonnet-5-v1:0', providerId: 'aws' },
    { expectedInput: 2.2, model: 'us.anthropic.claude-sonnet-5-v1:0', providerId: 'aws' },
    { expectedInput: 2, model: 'anthropic/claude-sonnet-5', providerId: 'openrouter' },
  ])('keeps $providerId $model at its launch price', ({ expectedInput, model, providerId }) => {
    const result = calcPrice({ input_tokens: 1_000_000 }, model, {
      providerId,
      timestamp: new Date('2026-09-01T00:00:00Z'),
    })

    expect(result?.input_price).toBe(expectedInput)
    expect(result?.total_price).toBe(expectedInput)
  })

  it.each([
    { expectedOutput: 0.3, model: 'voxtral-small-2507', timestamp: new Date('2026-08-10T00:00:00Z') },
    { expectedOutput: 0.4, model: 'voxtral-small-latest', timestamp: new Date('2026-08-11T00:00:00Z') },
  ])('preserves Voxtral Small output pricing at $timestamp', ({ expectedOutput, model, timestamp }) => {
    const result = calcPrice({ output_tokens: 1_000_000 }, model, { providerId: 'mistral', timestamp })

    expect(result?.model.id).toBe('voxtral-small-24b-2507')
    expect(result?.output_price).toBe(expectedOutput)
    expect(result?.total_price).toBe(expectedOutput)
  })

  it.each([
    {
      expectedInput: 0.1,
      expectedModelId: 'ministral-8b',
      expectedOutput: 0.1,
      model: 'ministral-8b-2410',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 0.15,
      expectedModelId: 'ministral-8b-2512',
      expectedOutput: 0.15,
      model: 'ministral-8b-2512',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 0.1,
      expectedModelId: 'ministral-8b-latest',
      expectedOutput: 0.1,
      model: 'ministral-8b-latest',
      timestamp: new Date('2025-12-01T00:00:00Z'),
    },
    {
      expectedInput: 0.15,
      expectedModelId: 'ministral-8b-latest',
      expectedOutput: 0.15,
      model: 'ministral-8b-latest',
      timestamp: new Date('2025-12-02T00:00:00Z'),
    },
    {
      expectedInput: 2.7,
      expectedModelId: 'mistral-medium-2312',
      expectedOutput: 8.1,
      model: 'mistral-medium-2312',
      timestamp: new Date('2025-06-15T00:00:00Z'),
    },
    {
      expectedInput: 0.4,
      expectedModelId: 'mistral-medium-3-1',
      expectedOutput: 2,
      model: 'mistral-medium-2505',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 0.4,
      expectedModelId: 'mistral-medium-3-1',
      expectedOutput: 2,
      model: 'mistral-medium-2508',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 1.5,
      expectedModelId: 'mistral-medium-3-5',
      expectedOutput: 7.5,
      model: 'mistral-medium-3.5',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 1.5,
      expectedModelId: 'mistral-medium-3-5',
      expectedOutput: 7.5,
      model: 'mistral-medium-3-5',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 1.5,
      expectedModelId: 'mistral-medium-3-5',
      expectedOutput: 7.5,
      model: 'mistral-medium-3',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 1.5,
      expectedModelId: 'mistral-medium-3-5',
      expectedOutput: 7.5,
      model: 'mistral-medium-2604',
      timestamp: new Date('2026-08-24T00:00:00Z'),
    },
    {
      expectedInput: 0.4,
      expectedModelId: 'mistral-medium-latest',
      expectedOutput: 2,
      model: 'mistral-medium-latest',
      timestamp: new Date('2026-06-15T00:00:00Z'),
    },
    {
      expectedInput: 1.5,
      expectedModelId: 'mistral-medium-latest',
      expectedOutput: 7.5,
      model: 'mistral-medium-latest',
      timestamp: new Date('2026-06-16T00:00:00Z'),
    },
    {
      expectedInput: 0.1,
      expectedModelId: 'mistral-small-latest',
      expectedOutput: 0.3,
      model: 'mistral-small-latest',
      timestamp: new Date('2026-03-15T00:00:00Z'),
    },
    {
      expectedInput: 0.15,
      expectedModelId: 'mistral-small-latest',
      expectedOutput: 0.6,
      model: 'mistral-small-latest',
      timestamp: new Date('2026-03-16T00:00:00Z'),
    },
  ])('prices $model at $timestamp', ({ expectedInput, expectedModelId, expectedOutput, model, timestamp }) => {
    const result = calcPrice({ input_tokens: 1_000_000, output_tokens: 1_000_000 }, model, {
      providerId: 'mistral',
      timestamp,
    })

    expect(result?.model.id).toBe(expectedModelId)
    expect(result?.input_price).toBe(expectedInput)
    expect(result?.output_price).toBe(expectedOutput)
    expect(result?.total_price).toBe(expectedInput + expectedOutput)
  })

  it.each([
    { model: 'mistral-medium-2508', timestamp: new Date('2026-08-24T00:00:00Z') },
    { model: 'mistral-medium-latest', timestamp: new Date('2026-06-15T00:00:00Z') },
  ])('prices cached input for $model at $timestamp', ({ model, timestamp }) => {
    const result = calcPrice({ cache_read_tokens: 1_000_000, input_tokens: 1_000_000 }, model, {
      providerId: 'mistral',
      timestamp,
    })

    expect(result?.input_price).toBe(0.04)
    expect(result?.total_price).toBe(0.04)
  })

  it.each([
    {
      expectedAnnotatedPagePrice: 1,
      expectedModelId: 'mistral-ocr-2503',
      expectedPagePrice: 1,
      model: 'mistral-ocr-2503-completion',
      timestamp: new Date('2025-03-06T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 3,
      expectedModelId: 'mistral-ocr-2505',
      expectedPagePrice: 1,
      model: 'mistral-ocr-2505',
      timestamp: new Date('2025-05-22T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 1,
      expectedModelId: 'mistral-ocr-latest',
      expectedPagePrice: 1,
      model: 'mistral-ocr-latest',
      timestamp: new Date('2025-03-06T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 3,
      expectedModelId: 'mistral-ocr-2512',
      expectedPagePrice: 2,
      model: 'mistral-ocr-2512-completion',
      timestamp: new Date('2025-12-18T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 5,
      expectedModelId: 'mistral-ocr-4-0',
      expectedPagePrice: 4,
      model: 'mistral-ocr-4-0',
      timestamp: new Date('2026-06-23T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 5,
      expectedModelId: 'mistral-ocr-4-1',
      expectedPagePrice: 4,
      model: 'mistral-ocr-4',
      timestamp: new Date('2026-07-16T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 3,
      expectedModelId: 'mistral-ocr-latest',
      expectedPagePrice: 1,
      model: 'mistral-ocr-latest',
      timestamp: new Date('2025-05-22T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 3,
      expectedModelId: 'mistral-ocr-latest',
      expectedPagePrice: 1,
      model: 'mistral-ocr-latest',
      timestamp: new Date('2025-12-17T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 3,
      expectedModelId: 'mistral-ocr-latest',
      expectedPagePrice: 2,
      model: 'mistral-ocr-latest',
      timestamp: new Date('2025-12-18T00:00:00Z'),
    },
    {
      expectedAnnotatedPagePrice: 5,
      expectedModelId: 'mistral-ocr-latest',
      expectedPagePrice: 4,
      model: 'mistral-ocr-latest',
      timestamp: new Date('2026-06-23T00:00:00Z'),
    },
  ])(
    'prices OCR pages for $model at $timestamp',
    ({ expectedAnnotatedPagePrice, expectedModelId, expectedPagePrice, model, timestamp }) => {
      const pagePrice = calcPrice({ input_document_pages: 1_000 }, model, { providerId: 'mistral', timestamp })
      const annotatedPagePrice = calcPrice({ input_annotated_document_pages: 1_000, input_document_pages: 1_000 }, model, {
        providerId: 'mistral',
        timestamp,
      })

      expect(pagePrice?.model.id).toBe(expectedModelId)
      expect(pagePrice?.input_price).toBe(expectedPagePrice)
      expect(pagePrice?.total_price).toBe(expectedPagePrice)
      expect(annotatedPagePrice?.input_price).toBe(expectedAnnotatedPagePrice)
      expect(annotatedPagePrice?.total_price).toBe(expectedAnnotatedPagePrice)
    }
  )

  it.each([
    { expectedModel: 'amazon.titan-embed-text-v1', expectedPrice: 0.1, model: 'amazon.titan-embed-text-v1' },
    { expectedModel: 'amazon.titan-embed-text-v1', expectedPrice: 0.1, model: 'us.amazon.titan-embed-text-v1' },
    { expectedModel: 'amazon.titan-embed-text-v1', expectedPrice: 0.1, model: 'amazon.titan-embed-text' },
    { expectedModel: 'amazon.titan-embed-text-v1', expectedPrice: 0.1, model: 'us.amazon.titan-embed-text' },
    { expectedModel: 'amazon.titan-embed-text-v2:0', expectedPrice: 0.02, model: 'amazon.titan-embed-text-v2:0' },
    { expectedModel: 'amazon.titan-embed-text-v2:0', expectedPrice: 0.02, model: 'us.amazon.titan-embed-text-v2:0' },
  ])('does not price Titan Text Embeddings V2 as V1 for $model', ({ expectedModel, expectedPrice, model }) => {
    const result = calcPrice({ input_tokens: 1_000_000 }, model, {
      providerId: 'aws',
      timestamp: new Date('2026-10-17T00:00:00Z'),
    })

    expect(result?.model.id).toBe(expectedModel)
    expect(result?.total_price).toBe(expectedPrice)
  })

  it('infers Mistral for the native Voxtral alias', () => {
    const result = calcPrice({ output_tokens: 1 }, 'voxtral-small-latest', { timestamp: PRICES_AS_OF })

    expect(result?.provider.id).toBe('mistral')
    expect(result?.model.id).toBe('voxtral-small-24b-2507')
  })

  it('does not infer Mistral for a qualified OpenRouter Voxtral model', () => {
    const model = 'mistralai/voxtral-small-24b-2507'

    expect(calcPrice({ output_tokens: 1 }, model, { timestamp: PRICES_AS_OF })).toBeNull()

    const result = calcPrice({ output_tokens: 1 }, model, { providerApiUrl: 'https://openrouter.ai/api/v1', timestamp: PRICES_AS_OF })
    expect(result?.provider.id).toBe('openrouter')
    expect(result?.model.id).toBe(model)
  })
})
