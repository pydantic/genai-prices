import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Provider, ProviderDataValue } from '../types'

import { calcPrice, findProvider, updatePrices, waitForUpdate } from '../api'
import { data } from '../data'
import { unitData } from '../dataUnits'
import { extractUsage } from '../extractUsage'
import { getActiveRegistry } from '../units'
import { PRICES_AS_OF } from './pricesAsOf'

afterEach(() => {
  updatePrices(({ setProviderData }) => {
    setProviderData({ providers: data, units: unitData })
  })
  vi.restoreAllMocks()
})

describe('provider activation', () => {
  it.each(['direct', 'promised'])('extracts and prices downloaded units from a %s update', async (mode) => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const feed = remoteFeed()
    updatePrices(({ setProviderData }) => {
      setProviderData(mode === 'direct' ? feed : Promise.resolve(feed))
    })
    await expect(waitForUpdate()).resolves.toEqual(feed.providers)

    function checkPrice() {
      const active = findProvider({ providerId: 'remote' })
      if (!active) throw new Error('Missing active provider')
      const { usage } = extractUsage(active, { model: 'test', usage: { input_tokens: 500 } })
      expect(usage).toEqual({ remote_events: 500 })
      expect(calcPrice(usage, 'test', { providerId: 'remote', timestamp: PRICES_AS_OF })?.total_price).toBe(1)
    }

    checkPrice()
    expect(warn).not.toHaveBeenCalled()
    const invalid = { providers: [{ ...providerFixture('invalid'), models: null }], units: unitData } as unknown as ProviderDataValue
    expect(() => {
      updatePrices(({ setProviderData }) => {
        setProviderData(invalid)
      })
    }).toThrow()
    checkPrice()
    const broken = { providers: [], units: { bad: null } } as unknown as ProviderDataValue
    updatePrices(({ setProviderData }) => {
      setProviderData(Promise.resolve(broken))
    })
    await expect(waitForUpdate()).rejects.toThrow()
    checkPrice()
  })

  it('keeps downloaded units when extending the provider array from waitForUpdate', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    updatePrices(({ setProviderData }) => {
      setProviderData(remoteFeed())
    })
    const providers = await waitForUpdate()
    if (!providers) throw new Error('Missing active providers')

    updatePrices(({ setProviderData }) => {
      setProviderData([...providers, providerFixture('custom')])
    })

    expect(findProvider({ providerId: 'custom' })?.id).toBe('custom')
    expect(calcPrice({ remote_events: 500 }, 'test', { providerId: 'remote', timestamp: PRICES_AS_OF })?.total_price).toBe(1)
    expect(warn).not.toHaveBeenCalled()
  })

  it('warns for unsupported synchronous extractor destinations and preserves the registry', async () => {
    const registry = getActiveRegistry()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const provider = providerFixture('future-provider', 'future_tokens')

    updatePrices(({ setProviderData }) => {
      setProviderData([provider])
    })

    await expect(waitForUpdate()).resolves.toEqual([provider])
    expect(warn).toHaveBeenCalledWith(
      expect.stringMatching(/Unsupported extractor destination for standard extraction: future_tokens\. .*inaccurate.*v3.*upgrade/)
    )
    expect(findProvider({ providerId: 'future-provider' })?.id).toBe('future-provider')
    expect(getActiveRegistry()).toBe(registry)
  })

  it('warns for unsupported asynchronous extractor destinations and preserves the registry', async () => {
    const registry = getActiveRegistry()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const provider = providerFixture('future-async-provider', 'future_tokens')

    updatePrices(({ setProviderData }) => {
      setProviderData(Promise.resolve([provider]))
    })

    await expect(waitForUpdate()).resolves.toEqual([provider])
    expect(warn).toHaveBeenCalledWith(
      expect.stringMatching(/Unsupported extractor destination for standard extraction: future_tokens\. .*inaccurate.*v3.*upgrade/)
    )
    expect(findProvider({ providerId: 'future-async-provider' })?.id).toBe('future-async-provider')
    expect(getActiveRegistry()).toBe(registry)
  })

  it('rejects invalid synchronous provider data without changing active providers', () => {
    const stableProvider = providerFixture('stable-provider')
    updatePrices(({ setProviderData }) => {
      setProviderData([stableProvider])
    })

    expect(() => {
      updatePrices(({ setProviderData }) => {
        setProviderData('garbage' as unknown as ProviderDataValue)
      })
    }).toThrow('Expected a provider array or a v3 object with units and providers')
    expect(findProvider({ providerId: 'stable-provider' })?.id).toBe('stable-provider')
  })

  it('rejects invalid asynchronous provider data without changing active providers', async () => {
    const stableProvider = providerFixture('stable-provider')
    updatePrices(({ setProviderData }) => {
      setProviderData([stableProvider])
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(Promise.resolve('garbage' as unknown as ProviderDataValue))
    })

    await expect(waitForUpdate()).rejects.toThrow('Expected a provider array or a v3 object with units and providers')
    expect(findProvider({ providerId: 'stable-provider' })?.id).toBe('stable-provider')
  })

  it('keeps active providers when an asynchronous update returns null', async () => {
    const stableProvider = providerFixture('stable-provider')
    updatePrices(({ setProviderData }) => {
      setProviderData([stableProvider])
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(Promise.resolve(null))
    })

    await expect(waitForUpdate()).resolves.toEqual([stableProvider])
    expect(findProvider({ providerId: 'stable-provider' })?.id).toBe('stable-provider')
  })

  it('recovers waitForUpdate after the latest asynchronous update rejects', async () => {
    const stableProvider = providerFixture('stable-provider')
    updatePrices(({ setProviderData }) => {
      setProviderData([stableProvider])
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(Promise.reject(new Error('update failed')))
    })
    const failedWait = waitForUpdate()

    await expect(failedWait).rejects.toThrow('update failed')
    await expect(waitForUpdate()).resolves.toEqual([stableProvider])
  })

  it('does not let a stale rejected update hide a newer in-flight update', async () => {
    let rejectStale!: (error: Error) => void
    let resolveNewer!: (data: ProviderDataValue) => void
    const staleUpdate = new Promise<ProviderDataValue>((_resolve, reject) => {
      rejectStale = reject
    })
    const newerUpdate = new Promise<ProviderDataValue>((resolve) => {
      resolveNewer = resolve
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(staleUpdate)
    })
    const staleWait = waitForUpdate()
    updatePrices(({ setProviderData }) => {
      setProviderData(newerUpdate)
    })
    const newerWait = waitForUpdate()

    rejectStale(new Error('stale update failed'))
    await expect(staleWait).rejects.toThrow('stale update failed')
    expect(waitForUpdate()).toBe(newerWait)

    const newerProvider = providerFixture('newer-provider')
    resolveNewer([newerProvider])
    await expect(newerWait).resolves.toEqual([newerProvider])
    expect(findProvider({ providerId: 'newer-provider' })?.id).toBe('newer-provider')
  })

  it('handles a stale rejected update when no caller waited for it', async () => {
    let rejectStale!: (error: Error) => void
    let resolveNewer!: (data: ProviderDataValue) => void
    const staleUpdate = new Promise<ProviderDataValue>((_resolve, reject) => {
      rejectStale = reject
    })
    const newerUpdate = new Promise<ProviderDataValue>((resolve) => {
      resolveNewer = resolve
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(staleUpdate)
    })
    updatePrices(({ setProviderData }) => {
      setProviderData(newerUpdate)
    })
    const newerWait = waitForUpdate()

    rejectStale(new Error('unobserved stale update failed'))
    await new Promise<void>((resolve) => {
      setTimeout(resolve, 0)
    })

    const newerProvider = providerFixture('newer-provider')
    resolveNewer([newerProvider])
    await expect(newerWait).resolves.toEqual([newerProvider])
  })

  it('does not let a stale successful update overwrite newer provider data', async () => {
    let resolveStale!: (data: ProviderDataValue) => void
    let resolveNewer!: (data: ProviderDataValue) => void
    const staleUpdate = new Promise<ProviderDataValue>((resolve) => {
      resolveStale = resolve
    })
    const newerUpdate = new Promise<ProviderDataValue>((resolve) => {
      resolveNewer = resolve
    })

    updatePrices(({ setProviderData }) => {
      setProviderData(staleUpdate)
    })
    const staleWait = waitForUpdate()
    updatePrices(({ setProviderData }) => {
      setProviderData(newerUpdate)
    })
    const newerWait = waitForUpdate()

    const newerProvider = providerFixture('newer-provider')
    resolveNewer([newerProvider])
    await expect(newerWait).resolves.toEqual([newerProvider])

    const registry = getActiveRegistry()
    resolveStale({ providers: [providerFixture('stale-provider')], units: unitData })
    await expect(staleWait).resolves.toEqual([newerProvider])
    expect(waitForUpdate()).toBe(newerWait)
    expect(getActiveRegistry()).toBe(registry)
    expect(findProvider({ providerId: 'newer-provider' })?.id).toBe('newer-provider')
    expect(findProvider({ providerId: 'stale-provider' })).toBeUndefined()
  })
})

function remoteFeed() {
  const provider = providerFixture('remote', 'remote_events')
  provider.models.push({ id: 'test', match: { equals: 'test' }, prices: { remote_events_kcount: 2 } })
  const units = { ...unitData, remote_events: { dimensions: { family: 'events' }, per: 1000, price_key: 'remote_events_kcount' } }
  return { providers: [provider], units }
}

function providerFixture(providerId: string, dest = 'input_tokens'): Provider {
  return {
    api_pattern: 'https://example.com',
    extractors: [
      {
        api_flavor: 'default',
        mappings: [
          {
            dest,
            path: 'input_tokens',
            required: true,
          },
        ],
        model_path: 'model',
        root: 'usage',
      },
    ],
    id: providerId,
    models: [],
    name: providerId,
  }
}
