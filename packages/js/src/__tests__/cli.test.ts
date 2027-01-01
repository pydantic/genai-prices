import { readFileSync } from 'node:fs'
import { format } from 'node:util'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { version } from '../../package.json'
import { REMOTE_DATA_JSON_URL } from '../api'
import { calcPrice } from '../index'
import { PRICES_AS_OF } from './pricesAsOf'

class CliExit extends Error {
  readonly code: null | number | string | undefined

  constructor(code: null | number | string | undefined) {
    super(`process.exit(${String(code)})`)
    this.code = code
  }
}

// Runs the CLI in-process, as `genai-prices <args>` would, so coverage sees it.
async function runCli(...args: string[]) {
  const stdout: string[] = []
  const stderr: string[] = []
  vi.spyOn(console, 'log').mockImplementation((...line: unknown[]) => {
    stdout.push(format(...line))
  })
  vi.spyOn(console, 'error').mockImplementation((...line: unknown[]) => {
    stderr.push(format(...line))
  })
  vi.spyOn(process, 'exit').mockImplementation((code) => {
    throw new CliExit(code)
  })
  const argv = process.argv
  process.argv = ['node', 'genai-prices', ...args]
  vi.resetModules()
  try {
    const outcome: unknown = await import('../cli').then(
      () => undefined,
      (error: unknown) => error
    )
    if (!(outcome instanceof CliExit)) throw new Error('CLI finished without calling process.exit')
    return { code: outcome.code, stderr: stderr.join('\n'), stdout: stdout.join('\n') }
  } finally {
    process.argv = argv
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('genai-prices CLI', () => {
  it('prices several models with every usage flag', async () => {
    const timestamp = '2025-06-01T00:00:00Z'
    const usage = {
      cache_audio_read_tokens: 20,
      cache_read_tokens: 200,
      cache_write_tokens: 100,
      input_audio_tokens: 50,
      input_tokens: 1000,
      output_audio_tokens: 30,
      output_tokens: 100,
    }
    const { code, stderr, stdout } = await runCli(
      'calc',
      'openai:gpt-4o',
      'anthropic:claude-v1',
      '--input-tokens=1000',
      '--cache-write-tokens=100',
      '--cache-read-tokens=200',
      '--output-tokens=100',
      '--input-audio-tokens=50',
      '--cache-audio-read-tokens=20',
      '--output-audio-tokens=30',
      `--timestamp=${timestamp}`
    )

    expect({ code, stderr }).toEqual({ code: 0, stderr: '' })
    const [gpt4o, claudeV1] = stdout.split('\n\n')
    const gpt4oPrice = calcPrice(usage, 'gpt-4o', { providerId: 'openai', timestamp: new Date(timestamp) })
    expect(gpt4o).toContain('      Provider: OpenAI\n')
    expect(gpt4o).toMatch(/^Context Window: \d/m)
    expect(gpt4o).toContain(`   Total Price: $${String(gpt4oPrice?.total_price)}\n`)
    // claude-v1 has no display name and no context window in the data.
    expect(claudeV1).toContain('         Model: claude-v1\n')
    expect(claudeV1).not.toContain('Context Window')
  })

  it('keeps the model suffix after the provider separator', async () => {
    const { code, stderr, stdout } = await runCli(
      'calc',
      'openai:gpt-4o:extended',
      '--input-tokens=1000000',
      `--timestamp=${PRICES_AS_OF.toISOString()}`
    )

    expect({ code, stderr }).toEqual({ code: 0, stderr: '' })
    const extended = calcPrice({ input_tokens: 1_000_000 }, 'gpt-4o:extended', { providerId: 'openai', timestamp: PRICES_AS_OF })
    expect(stdout).toContain('Model: GPT-4o (extended)\n')
    expect(stdout).toContain(`Total Price: $${String(extended?.total_price)}\n`)
  })

  it('prices a bare model name without the calc command', async () => {
    const { code, stdout } = await runCli('gpt-4o', '--input-tokens', '1000', `--timestamp=${PRICES_AS_OF.toISOString()}`)

    expect(code).toBe(0)
    expect(stdout).toContain('      Provider: OpenAI\n')
    expect(stdout).toContain(
      `   Total Price: $${String(calcPrice({ input_tokens: 1000 }, 'gpt-4o', { timestamp: PRICES_AS_OF })?.total_price)}\n`
    )
  })

  it('calc --auto-update fetches remote data before calculating', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            api_pattern: 'testing',
            id: 'testing',
            models: [
              {
                id: 'cli-auto-update-only',
                match: { equals: 'cli-auto-update-only' },
                prices: { input_mtok: 42 },
              },
            ],
            name: 'Testing',
          },
        ]),
        { status: 200 }
      )
    )

    const result = await runCli(
      'calc',
      'testing:cli-auto-update-only',
      '--input-tokens=1000000',
      '--auto-update',
      `--timestamp=${PRICES_AS_OF.toISOString()}`
    )

    expect(result.code).toBe(0)
    expect(result.stderr).toBe('')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [calcUrl, calcInit] = fetchMock.mock.calls[0] ?? []
    expect(calcUrl).toBe(REMOTE_DATA_JSON_URL)
    expect(calcInit?.cache).toBe('no-store')
    expect(calcInit?.headers).toEqual({ 'User-Agent': `genai-prices-js/${version}` })
    expect(calcInit?.signal).toBeInstanceOf(AbortSignal)
    expect(result.stdout).toContain('   Total Price: $42')
  })

  it('list --auto-update fetches remote data before listing', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            api_pattern: 'testing',
            id: 'testing',
            models: [
              {
                id: 'remote-list-model',
                match: { equals: 'remote-list-model' },
                name: 'Remote List Model',
                prices: { input_mtok: 1 },
              },
            ],
            name: 'Testing',
          },
        ]),
        { status: 200 }
      )
    )

    const result = await runCli('list', 'testing', '--auto-update')

    expect(result.code).toBe(0)
    expect(result.stderr).toBe('')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [listUrl, listInit] = fetchMock.mock.calls[0] ?? []
    expect(listUrl).toBe(REMOTE_DATA_JSON_URL)
    expect(listInit?.cache).toBe('no-store')
    expect(listInit?.headers).toEqual({ 'User-Agent': `genai-prices-js/${version}` })
    expect(listInit?.signal).toBeInstanceOf(AbortSignal)
    expect(result.stdout).toBe('Testing: (1 models)\n  testing:remote-list-model: Remote List Model')
  })

  it.each(['data.json', 'data_slim.json'])('lists and prices models from v3 %s', async (file) => {
    const feed = readFileSync(new URL(`../../../../prices/new_data/v3/${file}`, import.meta.url), 'utf8')
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(() => Promise.resolve(new Response(feed)))
    const listed = await runCli('list', 'openai', '--auto-update')
    expect(listed.code).toBe(0)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(fetchMock.mock.calls[0]?.[0]).toBe(REMOTE_DATA_JSON_URL)
    expect(listed.stdout).toContain('openai:gpt-4o:')
    const priced = await runCli(
      'calc',
      'openai:gpt-4o',
      '--input-tokens=1000',
      '--auto-update',
      `--timestamp=${PRICES_AS_OF.toISOString()}`
    )
    expect(priced.code).toBe(0)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls[1]?.[0]).toBe(REMOTE_DATA_JSON_URL)
    const bundled = calcPrice({ input_tokens: 1000 }, 'gpt-4o', { providerId: 'openai', timestamp: PRICES_AS_OF })
    expect(priced.stdout).toContain(`Total Price: $${String(bundled?.total_price)}`)
  })

  it('exits non-zero when --auto-update download fails or returns invalid data', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
    const httpError = await runCli('calc', 'gpt-4o', '--input-tokens=1000', '--auto-update', `--timestamp=${PRICES_AS_OF.toISOString()}`)
    expect(httpError.code).toBe(1)
    expect(httpError.stdout).toBe('')
    expect(httpError.stderr).toBe('Failed to update genai-prices data: genai-prices data download failed: 503')

    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new Error('network timeout'))
    const networkError = await runCli('list', '--auto-update')
    expect(networkError.code).toBe(1)
    expect(networkError.stdout).toBe('')
    expect(networkError.stderr).toBe('Failed to update genai-prices data: network timeout')

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(JSON.stringify({ not: 'an array' }), { status: 200 }))
    const invalidPayload = await runCli(
      'calc',
      'gpt-4o',
      '--input-tokens=1000',
      '--auto-update',
      `--timestamp=${PRICES_AS_OF.toISOString()}`
    )
    expect(invalidPayload.code).toBe(1)
    expect(invalidPayload.stdout).toBe('')
    expect(invalidPayload.stderr).toBe(
      'Failed to update genai-prices data: Expected a provider array or a v3 object in downloaded genai-prices data'
    )
  })

  it('calc without --auto-update makes no network requests and matches embedded output', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch')
    const usage = { input_tokens: 1000 }
    const result = await runCli('calc', 'gpt-4o', '--input-tokens=1000', `--timestamp=${PRICES_AS_OF.toISOString()}`)

    expect(result.code).toBe(0)
    expect(fetchMock).not.toHaveBeenCalled()
    expect(result.stdout).toContain(`   Total Price: $${String(calcPrice(usage, 'gpt-4o', { timestamp: PRICES_AS_OF })?.total_price)}`)
  })

  it('reports every model it cannot price and exits non-zero', async () => {
    const { code, stderr, stdout } = await runCli(
      'calc',
      'not-a-model-anyone-sells',
      'openai:gpt-4o',
      '--input-tokens=abc',
      `--timestamp=${PRICES_AS_OF.toISOString()}`
    )

    expect(code).toBe(1)
    expect(stdout).toBe('')
    expect(stderr).toBe(
      [
        'No price found for model not-a-model-anyone-sells',
        'Error for model openai:gpt-4o: Invalid usage value for input_tokens: expected a finite non-negative number',
      ].join('\n')
    )
  })

  it('lists one provider, or all of them', async () => {
    const positional = await runCli('list', 'anthropic')
    const option = await runCli('list', '--provider', 'anthropic')
    const all = await runCli('list')

    expect(option).toEqual(positional)
    expect(positional.code).toBe(0)
    expect(positional.stdout).toMatch(/^Anthropic: \(\d+ models\)\n/)
    expect(positional.stdout).toMatch(/^ {2}anthropic:claude-v1$/m)
    expect(positional.stdout).toMatch(/^ {2}anthropic:claude-[\w.-]+: Claude .+$/m)
    expect(positional.stdout).not.toContain('OpenAI')
    expect(all.code).toBe(0)
    expect(all.stdout).toContain(positional.stdout)
    expect(all.stdout).toMatch(/^OpenAI: \(\d+ models\)$/m)
    expect(await runCli('list', 'nope')).toEqual({ code: 1, stderr: 'Provider nope not found.', stdout: '' })
  })

  it('answers --version and --help, and prints help on misuse', async () => {
    const help = await runCli('--help')

    expect(await runCli('-v')).toEqual({ code: 0, stderr: '', stdout: version })
    expect(help.code).toBe(0)
    expect(help.stdout).toMatch(/^genai-prices <command>\n/)
    expect(await runCli()).toEqual({ ...help, code: 1 })
    const misuse = await runCli('--bogus')
    expect(misuse).toMatchObject({ code: 1, stdout: help.stdout })
    expect(misuse.stderr).toContain("'--bogus'")
  })
})
