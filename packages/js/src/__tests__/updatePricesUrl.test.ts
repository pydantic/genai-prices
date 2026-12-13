import { describe, expect, it } from 'vitest'

import { updatePrices } from '../api'

describe('updatePrices', () => {
  it('passes the price-data URL to the storage factory', () => {
    let remoteDataUrl: string | undefined

    updatePrices((options) => {
      remoteDataUrl = options.remoteDataUrl
    })

    expect(remoteDataUrl).toBe('https://genai-prices.pydantic.dev/v1/prices')
  })
})
