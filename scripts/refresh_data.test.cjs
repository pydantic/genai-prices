'use strict'

const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { test } = require('node:test')

const {
  COMMAND,
  applyBuildArtifact,
  authorize,
  collectBuildArtifact,
  formatPushFailedComment,
  mergeBaseResolvingGenerated,
  publish,
  stripReadmeProvidersSection,
  writeConflictArtifact,
} = require('./refresh_data.cjs')

function git(cwd, args) {
  return execFileSync('git', ['-c', 'core.hooksPath=/dev/null', ...args], {
    cwd,
    encoding: 'utf8',
    env: {
      ...process.env,
      GIT_AUTHOR_NAME: 'Test',
      GIT_AUTHOR_EMAIL: 'test@example.com',
      GIT_COMMITTER_NAME: 'Test',
      GIT_COMMITTER_EMAIL: 'test@example.com',
    },
  }).trim()
}

function writeFiles(dir, files) {
  for (const [relPath, content] of Object.entries(files)) {
    const full = path.join(dir, relPath)
    fs.mkdirSync(path.dirname(full), { recursive: true })
    fs.writeFileSync(full, content)
  }
}

function makeTempDir(t, prefix) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  return dir
}

function initRepo(t, initialFiles) {
  const dir = makeTempDir(t, 'refresh-data-repo-')
  git(dir, ['init', '-q', '-b', 'main'])
  writeFiles(dir, initialFiles)
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'initial'])
  return dir
}

function readme(intro, providersList) {
  return [
    intro,
    '',
    '[comment]: <> (providers-start)',
    '',
    providersList,
    '',
    '[comment]: <> (providers-end)',
    '',
    'Footer.',
    '',
  ].join('\n')
}

function usagesJson(entries) {
  return JSON.stringify(entries, null, 2) + '\n'
}

function createCore() {
  const outputs = {}
  const warnings = []
  const infos = []
  let failedMessage = null
  return {
    outputs,
    warnings,
    infos,
    get failedMessage() {
      return failedMessage
    },
    setOutput(name, value) {
      outputs[name] = value
    },
    info(msg) {
      infos.push(msg)
    },
    warning(msg) {
      warnings.push(msg)
    },
    setFailed(msg) {
      failedMessage = msg
    },
  }
}

function createMockGithub({ permission = 'write', pr, baseSha = 'b'.repeat(40) }) {
  const reactions = []
  const comments = []
  return {
    reactions,
    comments,
    rest: {
      repos: {
        async getCollaboratorPermissionLevel() {
          return { data: { permission } }
        },
      },
      reactions: {
        async createForIssueComment(params) {
          reactions.push(params)
        },
      },
      issues: {
        async createComment(params) {
          comments.push(params)
        },
      },
      pulls: {
        async get() {
          return { data: pr }
        },
      },
      git: {
        async getRef() {
          return { data: { object: { sha: baseSha } } }
        },
      },
    },
  }
}

test('authorize ignores non-PR comments and non-exact commands', async () => {
  for (const payload of [
    { issue: { number: 10 }, comment: { id: 1, body: COMMAND } },
    { issue: { number: 10, pull_request: {} }, comment: { id: 2, body: 'please run /refresh-data' } },
    { issue: { number: 10, pull_request: {} }, comment: { id: 3, body: '/refresh-data-extra' } },
  ]) {
    const core = createCore()
    const github = createMockGithub({ pr: {} })
    await authorize({
      github,
      context: {
        eventName: 'issue_comment',
        repo: { owner: 'pydantic', repo: 'genai-prices' },
        actor: 'alice',
        payload,
      },
      core,
    })
    assert.equal(core.outputs.authorized, 'false')
    assert.equal(github.reactions.length, 0)
    assert.equal(github.comments.length, 0)
  }
})

test('authorize rejects commenters without write access', async () => {
  const core = createCore()
  const github = createMockGithub({ permission: 'triage', pr: {} })
  await authorize({
    github,
    context: {
      eventName: 'issue_comment',
      repo: { owner: 'pydantic', repo: 'genai-prices' },
      actor: 'triager',
      payload: { issue: { number: 12, pull_request: {} }, comment: { id: 4, body: COMMAND } },
    },
    core,
  })
  assert.equal(core.outputs.authorized, 'false')
  assert.equal(github.reactions.length, 0)
  assert.equal(github.comments.length, 1)
  assert.match(github.comments[0].body, /Only collaborators with write access/)
})

test('authorize rejects fork PRs with maintainer edits disabled', async () => {
  const core = createCore()
  const github = createMockGithub({
    permission: 'write',
    pr: {
      state: 'open',
      maintainer_can_modify: false,
      base: { ref: 'main' },
      head: { ref: 'patch-1', sha: 'a'.repeat(40), repo: { full_name: 'contrib/genai-prices' } },
    },
  })
  await authorize({
    github,
    context: {
      eventName: 'issue_comment',
      repo: { owner: 'pydantic', repo: 'genai-prices' },
      actor: 'maintainer',
      payload: { issue: { number: 15, pull_request: {} }, comment: { id: 5, body: COMMAND } },
    },
    core,
  })
  assert.equal(core.outputs.authorized, 'false')
  assert.equal(github.comments.length, 1)
  assert.match(github.comments[0].body, /Allow edits by maintainers/)
})

test('authorize reacts with eyes and outputs live base ref SHA for /refresh-data comments', async () => {
  const core = createCore()
  const headSha = 'a'.repeat(40)
  const baseSha = 'b'.repeat(40)
  const github = createMockGithub({
    permission: 'admin',
    baseSha,
    pr: {
      state: 'open',
      maintainer_can_modify: true,
      base: { ref: 'main' },
      head: { ref: 'add-model', sha: headSha, repo: { full_name: 'contrib/genai-prices' } },
    },
  })
  await authorize({
    github,
    context: {
      eventName: 'issue_comment',
      repo: { owner: 'pydantic', repo: 'genai-prices' },
      actor: 'david',
      payload: { issue: { number: 99, pull_request: {} }, comment: { id: 42, body: `${COMMAND}\n` } },
    },
    core,
  })
  assert.deepEqual(core.outputs, {
    authorized: 'true',
    pr_number: '99',
    base_ref: 'main',
    base_sha: baseSha,
    head_repo: 'contrib/genai-prices',
    head_ref: 'add-model',
    head_sha: headSha,
    is_fork: 'true',
  })
  assert.deepEqual(github.reactions, [{ owner: 'pydantic', repo: 'genai-prices', comment_id: 42, content: 'eyes' }])
  assert.equal(github.comments.length, 0)
})

test('authorize supports workflow_dispatch and rejects invalid pr_number', async () => {
  for (const raw of ['abc', '9999999999999999999999']) {
    const badCore = createCore()
    await authorize({
      github: createMockGithub({ pr: {} }),
      context: {
        eventName: 'workflow_dispatch',
        repo: { owner: 'pydantic', repo: 'genai-prices' },
        actor: 'david',
        payload: { inputs: { pr_number: raw } },
      },
      core: badCore,
    })
    assert.equal(badCore.outputs.authorized, 'false')
    assert.match(badCore.failedMessage, /Invalid pr_number/)
  }

  const okCore = createCore()
  const headSha = 'c'.repeat(40)
  const baseSha = 'd'.repeat(40)
  const github = createMockGithub({
    permission: 'write',
    baseSha,
    pr: {
      state: 'open',
      maintainer_can_modify: false,
      base: { ref: 'main' },
      head: { ref: 'my-pr', sha: headSha, repo: { full_name: 'pydantic/genai-prices' } },
    },
  })
  await authorize({
    github,
    context: {
      eventName: 'workflow_dispatch',
      repo: { owner: 'pydantic', repo: 'genai-prices' },
      actor: 'david',
      payload: { inputs: { pr_number: ' 1032 ' } },
    },
    core: okCore,
  })
  assert.equal(okCore.failedMessage, null)
  assert.equal(okCore.outputs.authorized, 'true')
  assert.equal(okCore.outputs.pr_number, '1032')
  assert.equal(okCore.outputs.is_fork, 'false')
  assert.equal(github.reactions.length, 0)
})

test('authorize warns instead of aborting when adding eyes reaction fails', async () => {
  const core = createCore()
  const headSha = 'a'.repeat(40)
  const baseSha = 'b'.repeat(40)
  const github = createMockGithub({
    permission: 'write',
    baseSha,
    pr: {
      state: 'open',
      maintainer_can_modify: false,
      base: { ref: 'main' },
      head: { ref: 'my-pr', sha: headSha, repo: { full_name: 'pydantic/genai-prices' } },
    },
  })
  github.rest.reactions.createForIssueComment = async () => {
    throw new Error('rate limited')
  }
  await authorize({
    github,
    context: {
      eventName: 'issue_comment',
      repo: { owner: 'pydantic', repo: 'genai-prices' },
      actor: 'david',
      payload: { issue: { number: 77, pull_request: {} }, comment: { id: 88, body: COMMAND } },
    },
    core,
  })
  assert.equal(core.outputs.authorized, 'true')
  assert.equal(core.warnings.length, 1)
  assert.match(core.warnings[0], /Could not add eyes reaction: rate limited/)
})

test('mergeBaseResolvingGenerated skips merge when base is already an ancestor', (t) => {
  const dir = initRepo(t, { 'prices/new_data/v2/data.json': '{"v":1}\n' })
  const baseSha = git(dir, ['rev-parse', 'HEAD'])
  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, { 'prices/new_data/v2/data.json': '{"v":2}\n' })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'pr change'])

  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: false, conflictingFiles: [] })
})

test('mergeBaseResolvingGenerated auto-resolves conflicts in pure generated files', (t) => {
  const dir = initRepo(t, {
    'prices/providers/a.yml': 'a: 1\n',
    'prices/providers/b.yml': 'b: 1\n',
    'prices/new_data/v2/data.json': '{"a":1,"b":1}\n',
    'prices/new_data/v3/data.json': '{"units":{},"providers":[1,1]}\n',
    'prices/new_data/v3/data_slim.json': '{"units":{},"providers":[1,1]}\n',
    'prices/new_data/v3/data.schema.json': '{"version":1}\n',
    'prices/new_data/v3/data_slim.schema.json': '{"version":1}\n',
    'packages/go/internal/data/prices.json': '{"a":1,"b":1}\n',
  })

  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, {
    'prices/providers/b.yml': 'b: 2\n',
    'prices/new_data/v2/data.json': '{"a":1,"b":2}\n',
    'prices/new_data/v3/data.json': '{"units":{},"providers":[1,2]}\n',
    'prices/new_data/v3/data_slim.json': '{"units":{},"providers":[1,2]}\n',
    'prices/new_data/v3/data.schema.json': '{"version":2}\n',
    'prices/new_data/v3/data_slim.schema.json': '{"version":2}\n',
    'packages/go/internal/data/prices.json': '{"a":1,"b":2}\n',
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'update b'])

  git(dir, ['checkout', '-q', 'main'])
  writeFiles(dir, {
    'prices/providers/a.yml': 'a: 2\n',
    'prices/new_data/v2/data.json': '{"a":2,"b":1}\n',
    'prices/new_data/v3/data.json': '{"units":{},"providers":[2,1]}\n',
    'prices/new_data/v3/data_slim.json': '{"units":{},"providers":[2,1]}\n',
    'prices/new_data/v3/data.schema.json': '{"version":3}\n',
    'prices/new_data/v3/data_slim.schema.json': '{"version":3}\n',
    'packages/go/internal/data/prices.json': '{"a":2,"b":1}\n',
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'update a'])
  const baseSha = git(dir, ['rev-parse', 'main'])

  git(dir, ['checkout', '-q', 'pr'])
  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: true, conflictingFiles: [] })
  assert.equal(fs.readFileSync(path.join(dir, 'prices/providers/a.yml'), 'utf8'), 'a: 2\n')
  assert.equal(fs.readFileSync(path.join(dir, 'prices/providers/b.yml'), 'utf8'), 'b: 2\n')
})

test('mergeBaseResolvingGenerated preserves main README prose when PR only changed providers list', (t) => {
  const dir = initRepo(t, {
    'README.md': readme('Original intro', '- A - 1 models'),
  })

  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, { 'README.md': readme('Original intro', '- A - 2 models') })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'pr provider count'])

  git(dir, ['checkout', '-q', 'main'])
  writeFiles(dir, { 'README.md': readme('Updated intro on main', '- A - 3 models') })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'main prose and provider count'])
  const baseSha = git(dir, ['rev-parse', 'main'])

  git(dir, ['checkout', '-q', 'pr'])
  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: true, conflictingFiles: [] })
  assert.match(fs.readFileSync(path.join(dir, 'README.md'), 'utf8'), /Updated intro on main/)
})

test('mergeBaseResolvingGenerated aborts when both sides edit README prose outside providers block', (t) => {
  const dir = initRepo(t, {
    'README.md': readme('Original intro', '- A - 1 models'),
  })

  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, { 'README.md': readme('PR intro', '- A - 2 models') })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'pr prose'])

  git(dir, ['checkout', '-q', 'main'])
  writeFiles(dir, { 'README.md': readme('Main intro', '- A - 3 models') })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'main prose'])
  const baseSha = git(dir, ['rev-parse', 'main'])

  git(dir, ['checkout', '-q', 'pr'])
  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: false, conflictingFiles: ['README.md'] })
  assert.equal(fs.existsSync(path.join(dir, '.git/MERGE_HEAD')), false)
})

test('mergeBaseResolvingGenerated resolves usages.json when only extracted prices conflict', (t) => {
  const dir = initRepo(t, {
    'tests/dataset/usages.json': usagesJson([{ body: { model: 'm1' }, extracted: [{ price: '1' }] }]),
  })

  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, {
    'tests/dataset/usages.json': usagesJson([{ body: { model: 'm1' }, extracted: [{ price: '2' }] }]),
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'pr price'])

  git(dir, ['checkout', '-q', 'main'])
  writeFiles(dir, {
    'tests/dataset/usages.json': usagesJson([
      { body: { model: 'm1' }, extracted: [{ price: '3' }] },
      { body: { model: 'm2' }, extracted: [{ price: '4' }] },
    ]),
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'main adds body'])
  const baseSha = git(dir, ['rev-parse', 'main'])

  git(dir, ['checkout', '-q', 'pr'])
  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: true, conflictingFiles: [] })
  const parsed = JSON.parse(fs.readFileSync(path.join(dir, 'tests/dataset/usages.json'), 'utf8'))
  assert.equal(parsed.length, 2)
})

test('mergeBaseResolvingGenerated aborts and reports only non-generated conflicts', (t) => {
  const dir = initRepo(t, {
    'prices/providers/openai.yml': 'price: 1\n',
    'prices/new_data/v2/data.json': '{"price":1}\n',
  })

  git(dir, ['checkout', '-q', '-b', 'pr'])
  writeFiles(dir, {
    'prices/providers/openai.yml': 'price: 2\n',
    'prices/new_data/v2/data.json': '{"price":2}\n',
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'pr price'])

  git(dir, ['checkout', '-q', 'main'])
  writeFiles(dir, {
    'prices/providers/openai.yml': 'price: 3\n',
    'prices/new_data/v2/data.json': '{"price":3}\n',
  })
  git(dir, ['add', '.'])
  git(dir, ['commit', '-q', '-m', 'main price'])
  const baseSha = git(dir, ['rev-parse', 'main'])

  git(dir, ['checkout', '-q', 'pr'])
  const result = mergeBaseResolvingGenerated(dir, baseSha)
  assert.deepEqual(result, { merged: false, conflictingFiles: ['prices/providers/openai.yml'] })
  assert.equal(fs.existsSync(path.join(dir, '.git/MERGE_HEAD')), false)
})

test('collectBuildArtifact and applyBuildArtifact enforce allowlist and invariants', (t) => {
  const dir = initRepo(t, {
    'README.md': readme('Intro', '- A - 1 models'),
    'prices/new_data/v2/data.json': '{"v":1}\n',
    'tests/dataset/usages.json': usagesJson([{ body: { id: 1 }, extracted: [] }]),
  })
  const headSha = git(dir, ['rev-parse', 'HEAD'])
  const artifactDir = makeTempDir(t, 'refresh-data-artifact-')

  // No changes -> up_to_date
  const noChanges = collectBuildArtifact(dir, artifactDir, { merged: false, headSha, baseSha: headSha })
  assert.equal(noChanges.status, 'up_to_date')
  assert.deepEqual(noChanges.updatedFiles, [])

  // Tampered README outside providers block is rejected by applyBuildArtifact
  const tamperedArtifact = makeTempDir(t, 'refresh-data-tampered-')
  fs.mkdirSync(path.join(tamperedArtifact, 'files'), { recursive: true })
  fs.writeFileSync(path.join(tamperedArtifact, 'files', 'README.md'), readme('HACKED INTRO', '- A - 2 models'))
  fs.writeFileSync(
    path.join(tamperedArtifact, 'manifest.json'),
    JSON.stringify({ status: 'updated', merged: false, headSha, baseSha: headSha, updatedFiles: ['README.md'] }),
  )
  assert.throws(() => applyBuildArtifact(dir, tamperedArtifact), /outside the generated providers section/)

  // Non-allowlisted path is rejected by applyBuildArtifact
  const badPathArtifact = makeTempDir(t, 'refresh-data-badpath-')
  fs.mkdirSync(path.join(badPathArtifact, 'files/.github/workflows'), { recursive: true })
  fs.writeFileSync(path.join(badPathArtifact, 'files/.github/workflows/evil.yml'), 'bad\n')
  fs.writeFileSync(
    path.join(badPathArtifact, 'manifest.json'),
    JSON.stringify({
      status: 'updated',
      merged: false,
      headSha,
      baseSha: headSha,
      updatedFiles: ['.github/workflows/evil.yml'],
    }),
  )
  assert.throws(() => applyBuildArtifact(dir, badPathArtifact), /non-allowlisted/)

  // Symlink in artifact is rejected
  const symlinkArtifact = makeTempDir(t, 'refresh-data-symlink-')
  fs.mkdirSync(path.join(symlinkArtifact, 'files/prices/new_data/v2'), { recursive: true })
  fs.symlinkSync('/etc/hosts', path.join(symlinkArtifact, 'files/prices/new_data/v2/data.json'))
  fs.writeFileSync(
    path.join(symlinkArtifact, 'manifest.json'),
    JSON.stringify({
      status: 'updated',
      merged: false,
      headSha,
      baseSha: headSha,
      updatedFiles: ['prices/new_data/v2/data.json'],
    }),
  )
  assert.throws(() => applyBuildArtifact(dir, symlinkArtifact), /Refusing symlink/)

  // Extra unexpected keys in usages.json entry are rejected
  const badUsagesArtifact = makeTempDir(t, 'refresh-data-badusages-')
  fs.mkdirSync(path.join(badUsagesArtifact, 'files/tests/dataset'), { recursive: true })
  fs.writeFileSync(
    path.join(badUsagesArtifact, 'files/tests/dataset/usages.json'),
    usagesJson([{ body: { id: 1 }, extracted: [], unexpected: true }]),
  )
  fs.writeFileSync(
    path.join(badUsagesArtifact, 'manifest.json'),
    JSON.stringify({
      status: 'updated',
      merged: false,
      headSha,
      baseSha: headSha,
      updatedFiles: ['tests/dataset/usages.json'],
    }),
  )
  assert.throws(() => applyBuildArtifact(dir, badUsagesArtifact), /recorded bodies or entry schema/)

  // Symlinked destination file in repoDir is rejected without modifying its target
  const validArtifact = makeTempDir(t, 'refresh-data-valid-')
  fs.mkdirSync(path.join(validArtifact, 'files/prices/new_data/v2'), { recursive: true })
  fs.writeFileSync(path.join(validArtifact, 'files/prices/new_data/v2/data.json'), '{"v":2}\n')
  fs.writeFileSync(
    path.join(validArtifact, 'manifest.json'),
    JSON.stringify({
      status: 'updated',
      merged: false,
      headSha,
      baseSha: headSha,
      updatedFiles: ['prices/new_data/v2/data.json'],
    }),
  )

  const targetFile = path.join(dir, 'secret-target.txt')
  fs.writeFileSync(targetFile, 'untouched\n')
  fs.rmSync(path.join(dir, 'prices/new_data/v2/data.json'))
  fs.symlinkSync(targetFile, path.join(dir, 'prices/new_data/v2/data.json'))
  assert.throws(() => applyBuildArtifact(dir, validArtifact), /Refusing symlink in destination path/)
  assert.equal(fs.readFileSync(targetFile, 'utf8'), 'untouched\n')

  // Symlinked parent directory in repoDir is rejected without modifying its target
  const targetDir = makeTempDir(t, 'refresh-data-targetdir-')
  fs.rmSync(path.join(dir, 'prices/new_data/v2'), { recursive: true, force: true })
  fs.symlinkSync(targetDir, path.join(dir, 'prices/new_data/v2'))
  assert.throws(() => applyBuildArtifact(dir, validArtifact), /Refusing symlink in destination path/)
  assert.equal(fs.existsSync(path.join(targetDir, 'data.json')), false)
})

test('stripReadmeProvidersSection returns null when markers are missing', () => {
  assert.equal(stripReadmeProvidersSection('# Plain README\n'), null)
})

test('publish merges main, applies refreshed generated files, pushes commit, and comments', async (t) => {
  const remoteDir = makeTempDir(t, 'refresh-data-remote-')
  git(remoteDir, ['init', '-q', '--bare', '-b', 'main'])

  const workDir = initRepo(t, {
    'prices/providers/a.yml': 'a: 1\n',
    'prices/providers/b.yml': 'b: 1\n',
    'prices/new_data/v2/data.json': '{"a":1,"b":1}\n',
    'README.md': readme('Intro', '- A - 1 models'),
  })
  git(workDir, ['remote', 'add', 'origin', remoteDir])

  git(workDir, ['checkout', '-q', '-b', 'feature'])
  writeFiles(workDir, {
    'prices/providers/b.yml': 'b: 2\n',
    'prices/new_data/v2/data.json': '{"a":1,"b":2}\n',
    'README.md': readme('Intro', '- A - 1 models\n- B - 2 models'),
  })
  git(workDir, ['add', '.'])
  git(workDir, ['commit', '-q', '-m', 'feature change'])
  const headSha = git(workDir, ['rev-parse', 'HEAD'])

  git(workDir, ['checkout', '-q', 'main'])
  writeFiles(workDir, {
    'prices/providers/a.yml': 'a: 2\n',
    'prices/new_data/v2/data.json': '{"a":2,"b":1}\n',
    'README.md': readme('Updated intro', '- A - 2 models'),
  })
  git(workDir, ['add', '.'])
  git(workDir, ['commit', '-q', '-m', 'main change'])
  const baseSha = git(workDir, ['rev-parse', 'HEAD'])

  git(workDir, ['push', '-q', 'origin', 'main', 'feature'])
  git(remoteDir, ['update-ref', 'refs/pull/42/head', headSha])

  // Simulate build job producing refreshed artifact
  git(workDir, ['checkout', '-q', '--detach', headSha])
  const buildMerge = mergeBaseResolvingGenerated(workDir, baseSha)
  assert.deepEqual(buildMerge, { merged: true, conflictingFiles: [] })
  writeFiles(workDir, {
    'prices/new_data/v2/data.json': '{"a":2,"b":2}\n',
    'README.md': readme('Updated intro', '- A - 2 models\n- B - 2 models'),
  })
  const artifactDir = makeTempDir(t, 'refresh-data-pub-artifact-')
  const manifest = collectBuildArtifact(workDir, artifactDir, { merged: true, headSha, baseSha })
  assert.equal(manifest.status, 'updated')

  // Run publish against the bare remote
  const publishRepoDir = makeTempDir(t, 'refresh-data-pub-repo-')
  const core = createCore()
  const github = createMockGithub({
    pr: { state: 'open', head: { sha: headSha } },
  })
  const savedEnv = { ...process.env }
  t.after(() => {
    for (const key of Object.keys(process.env)) {
      if (!(key in savedEnv)) delete process.env[key]
    }
    Object.assign(process.env, savedEnv)
  })
  Object.assign(process.env, {
    PR_NUMBER: '42',
    BASE_REF: 'main',
    BASE_SHA: baseSha,
    HEAD_REPO: 'pydantic/genai-prices',
    HEAD_REF: 'feature',
    HEAD_SHA: headSha,
    IS_FORK: 'false',
    BUILD_RESULT: 'success',
    RUN_URL: 'https://github.com/pydantic/genai-prices/actions/runs/1',
    REPO_DIR: publishRepoDir,
    ARTIFACT_DIR: artifactDir,
    APP_TOKEN: 'secret-token',
  })

  await publish({
    github,
    context: { repo: { owner: 'pydantic', repo: 'genai-prices' } },
    core,
    originUrl: remoteDir,
    pushRemoteUrl: remoteDir,
  })

  assert.equal(core.failedMessage, null)
  assert.equal(github.comments.length, 1)
  assert.match(github.comments[0].body, /Merged `main` and refreshed generated data files/)

  const pushedSha = git(remoteDir, ['rev-parse', 'refs/heads/feature'])
  assert.notEqual(pushedSha, headSha)
  const parents = git(remoteDir, ['rev-list', '--parents', '-n', '1', pushedSha]).split(' ').slice(1)
  assert.deepEqual(parents, [headSha, baseSha])
  assert.equal(git(remoteDir, ['show', `${pushedSha}:prices/new_data/v2/data.json`]), '{"a":2,"b":2}')
  assert.match(git(remoteDir, ['show', `${pushedSha}:README.md`]), /Updated intro/)
  assert.match(git(remoteDir, ['show', `${pushedSha}:README.md`]), /- B - 2 models/)
})

test('publish comments when up to date, conflicted, or head moved', async (t) => {
  const headSha = 'a'.repeat(40)
  const baseSha = 'b'.repeat(40)
  const savedEnv = { ...process.env }
  t.after(() => {
    for (const key of Object.keys(process.env)) {
      if (!(key in savedEnv)) delete process.env[key]
    }
    Object.assign(process.env, savedEnv)
  })

  const baseEnv = {
    PR_NUMBER: '7',
    BASE_REF: 'main',
    BASE_SHA: baseSha,
    HEAD_REPO: 'pydantic/genai-prices',
    HEAD_REF: 'branch',
    HEAD_SHA: headSha,
    IS_FORK: 'false',
    BUILD_RESULT: 'success',
    RUN_URL: 'https://github.com/pydantic/genai-prices/actions/runs/2',
    REPO_DIR: makeTempDir(t, 'refresh-data-unused-'),
    APP_TOKEN: 'secret-token',
  }

  // Up to date
  const upDir = makeTempDir(t, 'refresh-data-up-')
  fs.writeFileSync(
    path.join(upDir, 'manifest.json'),
    JSON.stringify({ status: 'up_to_date', merged: false, headSha, baseSha, updatedFiles: [], conflictingFiles: [] }),
  )
  Object.assign(process.env, baseEnv, { ARTIFACT_DIR: upDir })
  const ghUp = createMockGithub({ pr: { state: 'open', head: { sha: headSha } } })
  await publish({ github: ghUp, context: { repo: { owner: 'pydantic', repo: 'genai-prices' } }, core: createCore() })
  assert.equal(ghUp.comments[0].body, 'Generated data files are already up to date.')

  // Conflict
  const conflictDir = makeTempDir(t, 'refresh-data-conflict-')
  writeConflictArtifact(conflictDir, { headSha, baseSha, conflictingFiles: ['prices/providers/openai.yml'] })
  Object.assign(process.env, baseEnv, { ARTIFACT_DIR: conflictDir })
  const ghConflict = createMockGithub({ pr: { state: 'open', head: { sha: headSha } } })
  await publish({
    github: ghConflict,
    context: { repo: { owner: 'pydantic', repo: 'genai-prices' } },
    core: createCore(),
  })
  assert.match(ghConflict.comments[0].body, /prices\/providers\/openai\.yml/)

  // Head moved while building
  const ghMoved = createMockGithub({ pr: { state: 'open', head: { sha: 'c'.repeat(40) } } })
  await publish({
    github: ghMoved,
    context: { repo: { owner: 'pydantic', repo: 'genai-prices' } },
    core: createCore(),
  })
  assert.match(ghMoved.comments[0].body, /new commits were pushed/)

  // Build failed
  Object.assign(process.env, baseEnv, { BUILD_RESULT: 'failure', ARTIFACT_DIR: upDir })
  const coreFailed = createCore()
  const ghFailed = createMockGithub({ pr: { state: 'open', head: { sha: headSha } } })
  await publish({ github: ghFailed, context: { repo: { owner: 'pydantic', repo: 'genai-prices' } }, core: coreFailed })
  assert.match(ghFailed.comments[0].body, /Failed to rebuild generated data files/)
  assert.ok(coreFailed.failedMessage)
})

test('formatPushFailedComment explains workflow permission and fork failures', () => {
  const wfMsg = formatPushFailedComment({
    baseRef: 'main',
    isFork: false,
    errorText: 'refusing to allow a GitHub App to create or update workflow without `workflows` permission',
  })
  assert.match(wfMsg, /workflow file changes/)

  const forkMsg = formatPushFailedComment({
    baseRef: 'main',
    isFork: true,
    errorText: 'remote: Permission to contrib/genai-prices.git denied',
  })
  assert.match(forkMsg, /fork PR branch/)
})

test('publish commits without merge when base is already merged, and redacts token on push failure', async (t) => {
  const remoteDir = makeTempDir(t, 'refresh-data-nomerge-remote-')
  git(remoteDir, ['init', '-q', '--bare', '-b', 'main'])

  const workDir = initRepo(t, {
    'prices/providers/a.yml': 'a: 1\n',
    'prices/new_data/v2/data.json': '{"a":1}\n',
  })
  git(workDir, ['remote', 'add', 'origin', remoteDir])
  const baseSha = git(workDir, ['rev-parse', 'main'])

  git(workDir, ['checkout', '-q', '-b', 'stale-data'])
  writeFiles(workDir, { 'prices/providers/a.yml': 'a: 2\n' })
  git(workDir, ['add', '.'])
  git(workDir, ['commit', '-q', '-m', 'update yaml without running build'])
  const headSha = git(workDir, ['rev-parse', 'HEAD'])

  git(workDir, ['push', '-q', 'origin', 'main', 'stale-data'])
  git(remoteDir, ['update-ref', 'refs/pull/43/head', headSha])

  // Simulate build updating data.json with no merge needed
  writeFiles(workDir, { 'prices/new_data/v2/data.json': '{"a":2}\n' })
  const artifactDir = makeTempDir(t, 'refresh-data-nomerge-artifact-')
  const manifest = collectBuildArtifact(workDir, artifactDir, { merged: false, headSha, baseSha })
  assert.equal(manifest.status, 'updated')

  const savedEnv = { ...process.env }
  t.after(() => {
    for (const key of Object.keys(process.env)) {
      if (!(key in savedEnv)) delete process.env[key]
    }
    Object.assign(process.env, savedEnv)
  })
  Object.assign(process.env, {
    PR_NUMBER: '43',
    BASE_REF: 'main',
    BASE_SHA: baseSha,
    HEAD_REPO: 'pydantic/genai-prices',
    HEAD_REF: 'stale-data',
    HEAD_SHA: headSha,
    IS_FORK: 'false',
    BUILD_RESULT: 'success',
    RUN_URL: 'https://github.com/pydantic/genai-prices/actions/runs/3',
    REPO_DIR: makeTempDir(t, 'refresh-data-nomerge-pub-'),
    ARTIFACT_DIR: artifactDir,
    APP_TOKEN: 'super-secret-token-value',
  })

  // First test push failure redacts APP_TOKEN
  const failCore = createCore()
  const failGh = createMockGithub({ pr: { state: 'open', head: { sha: headSha } } })
  await publish({
    github: failGh,
    context: { repo: { owner: 'pydantic', repo: 'genai-prices' } },
    core: failCore,
    originUrl: remoteDir,
    pushRemoteUrl: '/nonexistent/super-secret-token-value/repo.git',
  })
  assert.equal(failGh.comments.length, 1)
  assert.match(failGh.comments[0].body, /Could not push the refreshed commit/)
  assert.equal(failGh.comments[0].body.includes('super-secret-token-value'), false)
  assert.equal(
    failCore.warnings.some((w) => w.includes('super-secret-token-value')),
    false,
  )

  // Now push to real bare remote and verify single-parent commit
  const okCore = createCore()
  const okGh = createMockGithub({ pr: { state: 'open', head: { sha: headSha } } })
  await publish({
    github: okGh,
    context: { repo: { owner: 'pydantic', repo: 'genai-prices' } },
    core: okCore,
    originUrl: remoteDir,
    pushRemoteUrl: remoteDir,
  })
  assert.equal(okCore.failedMessage, null)
  assert.match(okGh.comments[0].body, /Refreshed generated data files in/)
  const pushedSha = git(remoteDir, ['rev-parse', 'refs/heads/stale-data'])
  const parents = git(remoteDir, ['rev-list', '--parents', '-n', '1', pushedSha]).split(' ').slice(1)
  assert.deepEqual(parents, [headSha])
  assert.equal(git(remoteDir, ['show', `${pushedSha}:prices/new_data/v2/data.json`]), '{"a":2}')
})
