'use strict'

const fs = require('node:fs')
const path = require('node:path')
const { execFileSync, spawnSync } = require('node:child_process')

const COMMAND = '/refresh-data'
const PR_NUMBER_RE = /^[1-9][0-9]*$/
const WRITE_PERMISSIONS = new Set(['admin', 'write'])
const README_PATH = 'README.md'
const USAGES_PATH = 'tests/dataset/usages.json'
const README_PROVIDERS_RE = /(\[comment\]: +<> +\(providers-start\)).+?(\[comment\]: +<> +\(providers-end\))/s

const PURE_GENERATED_FILES = Object.freeze([
  'prices/new_data/v2/data.json',
  'prices/new_data/v2/data_slim.json',
  'prices/new_data/v2/data.schema.json',
  'prices/new_data/v2/data_slim.schema.json',
  'prices/new_data/v3/data.json',
  'prices/new_data/v3/data_slim.json',
  'prices/new_data/v3/data.schema.json',
  'prices/new_data/v3/data_slim.schema.json',
  'prices/providers/.schema.json',
  'packages/python/genai_prices/data.py',
  'packages/python/genai_prices/data_units.py',
  'packages/js/src/data.ts',
  'packages/js/src/dataUnits.ts',
  'packages/go/data_units.go',
  'packages/go/internal/data/prices.json',
  'packages/rust/data/prices.json',
  'packages/rust/src/data_units.rs',
])

const PURE_GENERATED_SET = new Set(PURE_GENERATED_FILES)
const ALLOWLISTED_FILES = Object.freeze([...PURE_GENERATED_FILES, README_PATH, USAGES_PATH])
const ALLOWLISTED_SET = new Set(ALLOWLISTED_FILES)

const BOT_NAME = 'genai-prices-automation[bot]'
const BOT_EMAIL = 'genai-prices-automation[bot]@users.noreply.github.com'
const SHA_RE = /^[a-f0-9]{40}$/
const REPO_NAME_RE = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/

function git(repoDir, args, options = {}) {
  const result = spawnSync('git', ['-c', 'core.hooksPath=/dev/null', ...args], {
    cwd: repoDir,
    encoding: 'utf8',
    maxBuffer: 128 * 1024 * 1024,
    ...options,
  })
  if (result.error) throw result.error
  return result
}

function gitChecked(repoDir, args, options = {}) {
  const result = git(repoDir, args, options)
  if (result.status !== 0) {
    const details = (result.stderr || result.stdout || '').trim()
    throw new Error(`git ${args.join(' ')} failed (${result.status}): ${details}`)
  }
  return result.stdout
}

function readGitStage(repoDir, stage, filePath) {
  const result = git(repoDir, ['show', `:${stage}:${filePath}`])
  return result.status === 0 ? result.stdout : null
}

function stripReadmeProvidersSection(content) {
  if (typeof content !== 'string') return null
  const matches = content.match(/\[comment\]: +<> +\(providers-start\)/g)
  const endMatches = content.match(/\[comment\]: +<> +\(providers-end\)/g)
  if (!matches || matches.length !== 1 || !endMatches || endMatches.length !== 1) return null
  if (!README_PROVIDERS_RE.test(content)) return null
  return content.replace(README_PROVIDERS_RE, '$1\n__PROVIDERS__\n$2')
}

const USAGES_ALLOWED_KEYS = new Set(['body', 'extracted', 'model'])

function extractUsagesBodies(content) {
  if (typeof content !== 'string') return null
  let parsed
  try {
    parsed = JSON.parse(content)
  } catch {
    return null
  }
  if (!Array.isArray(parsed)) return null
  for (const entry of parsed) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null
    for (const key of Object.keys(entry)) {
      if (!USAGES_ALLOWED_KEYS.has(key)) return null
    }
    if (!Array.isArray(entry.extracted)) return null
    if ('model' in entry && typeof entry.model !== 'string') return null
  }
  return JSON.stringify(parsed.map((entry) => entry.body))
}

function resolveReadmeConflict(repoDir) {
  const base = stripReadmeProvidersSection(readGitStage(repoDir, 1, README_PATH))
  const ours = stripReadmeProvidersSection(readGitStage(repoDir, 2, README_PATH))
  const theirs = stripReadmeProvidersSection(readGitStage(repoDir, 3, README_PATH))
  if (base === null || ours === null || theirs === null) return false
  if (ours === base || ours === theirs) {
    gitChecked(repoDir, ['checkout', '--theirs', '--', README_PATH])
    gitChecked(repoDir, ['add', '--', README_PATH])
    return true
  }
  if (theirs === base) {
    gitChecked(repoDir, ['checkout', '--ours', '--', README_PATH])
    gitChecked(repoDir, ['add', '--', README_PATH])
    return true
  }
  return false
}

function resolveUsagesConflict(repoDir) {
  const base = extractUsagesBodies(readGitStage(repoDir, 1, USAGES_PATH))
  const ours = extractUsagesBodies(readGitStage(repoDir, 2, USAGES_PATH))
  const theirs = extractUsagesBodies(readGitStage(repoDir, 3, USAGES_PATH))
  if (ours === null || theirs === null) return false
  if (ours === theirs || (base !== null && ours === base)) {
    gitChecked(repoDir, ['checkout', '--theirs', '--', USAGES_PATH])
    gitChecked(repoDir, ['add', '--', USAGES_PATH])
    return true
  }
  if (base !== null && theirs === base) {
    gitChecked(repoDir, ['checkout', '--ours', '--', USAGES_PATH])
    gitChecked(repoDir, ['add', '--', USAGES_PATH])
    return true
  }
  return false
}

function resolvePureGeneratedConflict(repoDir, filePath) {
  if (readGitStage(repoDir, 2, filePath) !== null) {
    gitChecked(repoDir, ['checkout', '--ours', '--', filePath])
  } else if (readGitStage(repoDir, 3, filePath) !== null) {
    gitChecked(repoDir, ['checkout', '--theirs', '--', filePath])
  } else {
    gitChecked(repoDir, ['rm', '-f', '--', filePath])
    return
  }
  gitChecked(repoDir, ['add', '--', filePath])
}

function mergeBaseResolvingGenerated(repoDir, baseSha) {
  const isAncestor = git(repoDir, ['merge-base', '--is-ancestor', baseSha, 'HEAD'])
  if (isAncestor.status === 0) {
    return { merged: false, conflictingFiles: [] }
  }
  if (isAncestor.status !== 1) {
    throw new Error(`git merge-base failed (${isAncestor.status}): ${(isAncestor.stderr || '').trim()}`)
  }

  const mergeResult = git(repoDir, [
    '-c',
    `user.name=${BOT_NAME}`,
    '-c',
    `user.email=${BOT_EMAIL}`,
    'merge',
    '--no-commit',
    '--no-ff',
    baseSha,
  ])
  if (mergeResult.status === 0) {
    return { merged: true, conflictingFiles: [] }
  }

  const unmergedRaw = gitChecked(repoDir, ['diff', '--name-only', '--diff-filter=U'])
  const unmerged = unmergedRaw
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)

  if (unmerged.length === 0) {
    git(repoDir, ['merge', '--abort'])
    throw new Error(
      `git merge failed without unmerged paths: ${(mergeResult.stderr || mergeResult.stdout || '').trim()}`,
    )
  }

  const blockingConflicts = []
  for (const filePath of unmerged) {
    if (PURE_GENERATED_SET.has(filePath)) {
      resolvePureGeneratedConflict(repoDir, filePath)
    } else if (filePath === README_PATH) {
      if (!resolveReadmeConflict(repoDir)) blockingConflicts.push(filePath)
    } else if (filePath === USAGES_PATH) {
      if (!resolveUsagesConflict(repoDir)) blockingConflicts.push(filePath)
    } else {
      blockingConflicts.push(filePath)
    }
  }

  if (blockingConflicts.length > 0) {
    gitChecked(repoDir, ['merge', '--abort'])
    return { merged: false, conflictingFiles: blockingConflicts.sort() }
  }

  return { merged: true, conflictingFiles: [] }
}

function listWorkingTreeChanges(repoDir) {
  const modified = gitChecked(repoDir, ['diff', '--name-only'])
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  const untracked = gitChecked(repoDir, ['ls-files', '--others', '--exclude-standard'])
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  return [...new Set([...modified, ...untracked])].sort()
}

function collectBuildArtifact(repoDir, artifactDir, { merged, headSha, baseSha }) {
  fs.mkdirSync(artifactDir, { recursive: true })
  const changedByBuild = listWorkingTreeChanges(repoDir)
  const unexpected = changedByBuild.filter((filePath) => !ALLOWLISTED_SET.has(filePath))
  if (unexpected.length > 0) {
    throw new Error(`Build modified non-generated files: ${unexpected.join(', ')}`)
  }

  const updatedFiles = []
  const filesDir = path.join(artifactDir, 'files')
  for (const filePath of changedByBuild) {
    const src = path.join(repoDir, filePath)
    const stat = fs.lstatSync(src)
    if (!stat.isFile() || stat.isSymbolicLink()) {
      throw new Error(`Generated path is not a regular file: ${filePath}`)
    }
    const dst = path.join(filesDir, filePath)
    fs.mkdirSync(path.dirname(dst), { recursive: true })
    fs.copyFileSync(src, dst)
    updatedFiles.push(filePath)
  }

  const status = !merged && updatedFiles.length === 0 ? 'up_to_date' : 'updated'
  const manifest = {
    status,
    merged,
    headSha,
    baseSha,
    updatedFiles,
    conflictingFiles: [],
  }
  fs.writeFileSync(path.join(artifactDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n')
  return manifest
}

function writeConflictArtifact(artifactDir, { headSha, baseSha, conflictingFiles }) {
  fs.mkdirSync(artifactDir, { recursive: true })
  const manifest = {
    status: 'conflict',
    merged: false,
    headSha,
    baseSha,
    updatedFiles: [],
    conflictingFiles,
  }
  fs.writeFileSync(path.join(artifactDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n')
  return manifest
}

function walkFiles(dir, rootDir = dir) {
  if (!fs.existsSync(dir)) return []
  const results = []
  for (const entry of fs.readdirSync(dir)) {
    const full = path.join(dir, entry)
    const stat = fs.lstatSync(full)
    if (stat.isSymbolicLink()) {
      throw new Error(`Refusing symlink in artifact: ${path.relative(rootDir, full)}`)
    }
    if (stat.isDirectory()) {
      results.push(...walkFiles(full, rootDir))
    } else if (stat.isFile()) {
      results.push(path.relative(rootDir, full).split(path.sep).join('/'))
    } else {
      throw new Error(`Refusing non-regular file in artifact: ${path.relative(rootDir, full)}`)
    }
  }
  return results.sort()
}

function assertNoSymlinkPath(rootDir, relPath) {
  const parts = relPath.split('/')
  let current = rootDir
  for (let i = 0; i < parts.length; i += 1) {
    current = path.join(current, parts[i])
    let stat
    try {
      stat = fs.lstatSync(current)
    } catch (error) {
      if (error.code === 'ENOENT') continue
      throw error
    }
    if (stat.isSymbolicLink()) {
      throw new Error(`Refusing symlink in destination path: ${parts.slice(0, i + 1).join('/')}`)
    }
    const isLast = i === parts.length - 1
    if (isLast && !stat.isFile()) {
      throw new Error(`Refusing non-regular destination file: ${relPath}`)
    }
    if (!isLast && !stat.isDirectory()) {
      throw new Error(`Refusing non-directory destination parent: ${parts.slice(0, i + 1).join('/')}`)
    }
  }
}

function writeFileNoFollow(filePath, bytes) {
  const flags = fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_TRUNC | (fs.constants.O_NOFOLLOW || 0)
  const fd = fs.openSync(filePath, flags, 0o644)
  try {
    fs.writeFileSync(fd, bytes)
  } finally {
    fs.closeSync(fd)
  }
}

function applyBuildArtifact(repoDir, artifactDir) {
  const manifestPath = path.join(artifactDir, 'manifest.json')
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'))
  if (manifest.status !== 'updated') {
    throw new Error(`Cannot apply artifact with status ${manifest.status}`)
  }
  if (!Array.isArray(manifest.updatedFiles)) {
    throw new Error('Artifact manifest missing updatedFiles array')
  }

  const expectedFiles = [...new Set(manifest.updatedFiles)].sort()
  if (expectedFiles.length !== manifest.updatedFiles.length) {
    throw new Error('Artifact manifest contains duplicate updatedFiles entries')
  }
  for (const filePath of expectedFiles) {
    if (!ALLOWLISTED_SET.has(filePath)) {
      throw new Error(`Refusing non-allowlisted file in artifact: ${filePath}`)
    }
  }

  const filesDir = path.join(artifactDir, 'files')
  const actualFiles = walkFiles(filesDir)
  if (JSON.stringify(actualFiles) !== JSON.stringify(expectedFiles)) {
    throw new Error(
      `Artifact files mismatch manifest: expected [${expectedFiles.join(', ')}], got [${actualFiles.join(', ')}]`,
    )
  }

  for (const filePath of expectedFiles) {
    const src = path.join(filesDir, filePath)
    const dst = path.join(repoDir, filePath)
    assertNoSymlinkPath(repoDir, filePath)
    const nextBytes = fs.readFileSync(src)

    if (filePath === README_PATH) {
      const currentReadme = fs.readFileSync(dst, 'utf8')
      const nextReadme = nextBytes.toString('utf8')
      const currentStripped = stripReadmeProvidersSection(currentReadme)
      const nextStripped = stripReadmeProvidersSection(nextReadme)
      if (currentStripped === null || nextStripped === null || currentStripped !== nextStripped) {
        throw new Error('Refusing README.md update that changes text outside the generated providers section')
      }
    } else if (filePath === USAGES_PATH) {
      const currentUsages = fs.readFileSync(dst, 'utf8')
      const nextUsages = nextBytes.toString('utf8')
      const currentBodies = extractUsagesBodies(currentUsages)
      const nextBodies = extractUsagesBodies(nextUsages)
      if (currentBodies === null || nextBodies === null || currentBodies !== nextBodies) {
        throw new Error('Refusing tests/dataset/usages.json update that alters recorded bodies or entry schema')
      }
    }

    fs.mkdirSync(path.dirname(dst), { recursive: true })
    assertNoSymlinkPath(repoDir, filePath)
    writeFileNoFollow(dst, nextBytes)
    gitChecked(repoDir, ['add', '--', filePath])
  }

  return expectedFiles
}

function localFixCommands(baseRef) {
  return [
    '```bash',
    `git fetch origin ${baseRef}`,
    `git merge origin/${baseRef}`,
    'make build',
    'uv run python tests/dataset/extract_usages.py || uv run python tests/dataset/extract_usages.py',
    '```',
  ].join('\n')
}

function formatCommitMessage(baseRef, merged, updatedFiles) {
  if (merged && updatedFiles.length > 0) {
    return `Merge ${baseRef} and refresh generated data files`
  }
  if (merged) {
    return `Merge ${baseRef}`
  }
  return 'Refresh generated data files'
}

function formatUpdatedComment({ baseRef, merged, updatedFiles, commitSha }) {
  const shortSha = commitSha.slice(0, 8)
  if (merged && updatedFiles.length > 0) {
    return `Merged \`${baseRef}\` and refreshed generated data files in \`${shortSha}\`.`
  }
  if (merged) {
    return `Merged \`${baseRef}\` in \`${shortSha}\` (generated data files were already up to date).`
  }
  return `Refreshed generated data files in \`${shortSha}\`.`
}

function formatConflictComment({ baseRef, conflictingFiles }) {
  const list = conflictingFiles.map((filePath) => `- \`${filePath}\``).join('\n')
  return [
    `Could not refresh generated data files automatically because merging \`${baseRef}\` has conflicts in non-generated files:`,
    '',
    list,
    '',
    'Resolve those conflicts locally and rebuild:',
    '',
    localFixCommands(baseRef),
  ].join('\n')
}

function formatPushFailedComment({ baseRef, isFork, errorText }) {
  let reason = 'Could not push the refreshed commit to the PR branch.'
  if (/workflows permission|without `workflows` permission|creating or updating a workflow/i.test(errorText)) {
    reason =
      'Could not push the merged commit because it includes workflow file changes from the base branch, which the automation app cannot push.'
  } else if (isFork) {
    reason =
      'Could not push to this fork PR branch (for example, if it is a fork of a fork or maintainer edits are restricted).'
  }
  return [reason, '', 'Update locally instead:', '', localFixCommands(baseRef)].join('\n')
}

async function reactToCommentSafely(github, repo, commentId, content, core) {
  if (!commentId || !github.rest.reactions?.createForIssueComment) return
  try {
    await github.rest.reactions.createForIssueComment({ ...repo, comment_id: commentId, content })
  } catch (error) {
    core?.warning?.(`Could not add ${content} reaction: ${error.message}`)
  }
}

async function commentOnPr(github, repo, prNumber, body) {
  await github.rest.issues.createComment({ ...repo, issue_number: prNumber, body })
}

function parseTrigger(context, core) {
  if (context.eventName === 'workflow_dispatch') {
    const raw = String(context.payload.inputs?.pr_number ?? '').trim()
    const prNumber = PR_NUMBER_RE.test(raw) ? Number(raw) : NaN
    if (!Number.isSafeInteger(prNumber)) {
      core.setFailed(`Invalid pr_number input "${raw}"; expected a positive safe integer.`)
      return null
    }
    return { prNumber, commentId: null }
  }

  if (context.eventName === 'issue_comment') {
    if (!context.payload.issue?.pull_request) return null
    const body = context.payload.comment?.body
    if (typeof body !== 'string' || body.trim() !== COMMAND) return null
    const prNumber = context.payload.issue.number
    if (!Number.isSafeInteger(prNumber) || prNumber <= 0) return null
    return { prNumber, commentId: context.payload.comment?.id ?? null }
  }

  return null
}

async function authorize({ github, context, core }) {
  const trigger = parseTrigger(context, core)
  if (!trigger) {
    core.setOutput('authorized', 'false')
    return
  }

  const { prNumber, commentId } = trigger
  const repo = context.repo
  const actor = context.actor
  const { data: perm } = await github.rest.repos.getCollaboratorPermissionLevel({
    ...repo,
    username: actor,
  })

  if (!WRITE_PERMISSIONS.has(perm.permission)) {
    await commentOnPr(
      github,
      repo,
      prNumber,
      `Only collaborators with write access can trigger \`${COMMAND}\` (\`@${actor}\` has \`${perm.permission}\`).`,
    )
    core.setOutput('authorized', 'false')
    return
  }

  const { data: pr } = await github.rest.pulls.get({ ...repo, pull_number: prNumber })
  if (pr.state !== 'open') {
    core.info(`PR #${prNumber} is ${pr.state}; skipping.`)
    core.setOutput('authorized', 'false')
    return
  }

  const baseRepo = `${repo.owner}/${repo.repo}`
  if (!pr.head.repo) {
    await commentOnPr(
      github,
      repo,
      prNumber,
      'Cannot refresh generated data files because the PR head repository no longer exists.',
    )
    core.setOutput('authorized', 'false')
    return
  }

  const isFork = pr.head.repo.full_name !== baseRepo
  if (isFork && !pr.maintainer_can_modify) {
    await commentOnPr(
      github,
      repo,
      prNumber,
      [
        'Cannot push refreshed generated data files because **Allow edits by maintainers** is disabled on this fork PR.',
        '',
        `Either enable maintainer edits on the PR and comment \`${COMMAND}\` again, or run locally:`,
        '',
        localFixCommands(pr.base.ref),
      ].join('\n'),
    )
    core.setOutput('authorized', 'false')
    return
  }

  const { data: baseRefData } = await github.rest.git.getRef({
    ...repo,
    ref: `heads/${pr.base.ref}`,
  })

  await reactToCommentSafely(github, repo, commentId, 'eyes', core)

  core.setOutput('authorized', 'true')
  core.setOutput('pr_number', String(prNumber))
  core.setOutput('base_ref', pr.base.ref)
  core.setOutput('base_sha', baseRefData.object.sha)
  core.setOutput('head_repo', pr.head.repo.full_name)
  core.setOutput('head_ref', pr.head.ref)
  core.setOutput('head_sha', pr.head.sha)
  core.setOutput('is_fork', String(isFork))
}

function runBuildCli() {
  const repoDir = process.env.REPO_DIR
  const artifactDir = process.env.ARTIFACT_DIR
  const baseSha = process.env.BASE_SHA
  const headSha = process.env.HEAD_SHA
  if (!repoDir || !artifactDir || !baseSha || !headSha) {
    throw new Error('Missing required env vars: REPO_DIR, ARTIFACT_DIR, BASE_SHA, HEAD_SHA')
  }

  const actualHead = gitChecked(repoDir, ['rev-parse', 'HEAD']).trim()
  if (actualHead !== headSha) {
    throw new Error(`Checked out HEAD (${actualHead}) does not match authorized head SHA (${headSha})`)
  }

  const mergeOutcome = mergeBaseResolvingGenerated(repoDir, baseSha)
  if (mergeOutcome.conflictingFiles.length > 0) {
    writeConflictArtifact(artifactDir, {
      headSha,
      baseSha,
      conflictingFiles: mergeOutcome.conflictingFiles,
    })
    return
  }

  execFileSync('uv', ['sync', '--all-packages'], { cwd: repoDir, stdio: 'inherit' })
  execFileSync('npm', ['ci'], { cwd: repoDir, stdio: 'inherit' })
  execFileSync('make', ['build'], { cwd: repoDir, stdio: 'inherit' })

  const firstExtract = spawnSync('uv', ['run', 'python', 'tests/dataset/extract_usages.py'], {
    cwd: repoDir,
    stdio: 'inherit',
  })
  if (firstExtract.error) throw firstExtract.error
  if (firstExtract.status !== 0) {
    // extract_usages.py exits non-zero after rewriting a stale file; a second run fails only on a real error.
    execFileSync('uv', ['run', 'python', 'tests/dataset/extract_usages.py'], { cwd: repoDir, stdio: 'inherit' })
  }

  collectBuildArtifact(repoDir, artifactDir, {
    merged: mergeOutcome.merged,
    headSha,
    baseSha,
  })
}

function preparePrRepo(repoDir, { originUrl, prNumber, baseRef, headSha }) {
  fs.rmSync(repoDir, { recursive: true, force: true })
  fs.mkdirSync(repoDir, { recursive: true })
  gitChecked(repoDir, ['init', '-q'])
  gitChecked(repoDir, ['remote', 'add', 'origin', originUrl])
  gitChecked(repoDir, ['fetch', '--quiet', 'origin', `refs/pull/${prNumber}/head`, `refs/heads/${baseRef}`])
  gitChecked(repoDir, ['checkout', '--quiet', '--detach', headSha])
}

async function publish({ github, context, core, originUrl, pushRemoteUrl }) {
  const repo = context.repo
  const prNumber = Number(process.env.PR_NUMBER)
  const baseRef = process.env.BASE_REF
  const baseSha = process.env.BASE_SHA
  const headRepo = process.env.HEAD_REPO
  const headRef = process.env.HEAD_REF
  const headSha = process.env.HEAD_SHA
  const isFork = process.env.IS_FORK === 'true'
  const buildResult = process.env.BUILD_RESULT
  const runUrl = process.env.RUN_URL
  const repoDir = process.env.REPO_DIR
  const artifactDir = process.env.ARTIFACT_DIR
  const appToken = process.env.APP_TOKEN

  if (!SHA_RE.test(headSha || '') || !SHA_RE.test(baseSha || '') || !REPO_NAME_RE.test(headRepo || '')) {
    throw new Error('Invalid authorized PR metadata')
  }

  const { data: pr } = await github.rest.pulls.get({ ...repo, pull_number: prNumber })
  if (pr.state !== 'open') {
    core.info(`PR #${prNumber} is now ${pr.state}; skipping.`)
    return
  }
  if (pr.head.sha !== headSha) {
    await commentOnPr(
      github,
      repo,
      prNumber,
      `Skipped refreshing generated data files because new commits were pushed to this branch while the job was running. Comment \`${COMMAND}\` again to retry.`,
    )
    return
  }

  if (buildResult !== 'success') {
    await commentOnPr(
      github,
      repo,
      prNumber,
      `Failed to rebuild generated data files. See the [workflow run](${runUrl}) for details.`,
    )
    core.setFailed(`Build job finished with status: ${buildResult}`)
    return
  }

  const manifest = JSON.parse(fs.readFileSync(path.join(artifactDir, 'manifest.json'), 'utf8'))
  if (manifest.headSha !== headSha || manifest.baseSha !== baseSha) {
    throw new Error('Artifact SHAs do not match authorized SHAs')
  }

  if (manifest.status === 'up_to_date') {
    await commentOnPr(github, repo, prNumber, 'Generated data files are already up to date.')
    return
  }

  if (manifest.status === 'conflict') {
    await commentOnPr(
      github,
      repo,
      prNumber,
      formatConflictComment({ baseRef, conflictingFiles: manifest.conflictingFiles }),
    )
    return
  }

  if (manifest.status !== 'updated') {
    throw new Error(`Unexpected manifest status: ${manifest.status}`)
  }

  const effectiveOrigin = originUrl || `https://github.com/${repo.owner}/${repo.repo}.git`
  preparePrRepo(repoDir, { originUrl: effectiveOrigin, prNumber, baseRef, headSha })

  const actualHead = gitChecked(repoDir, ['rev-parse', 'HEAD']).trim()
  if (actualHead !== headSha) {
    throw new Error(`Publish checkout HEAD (${actualHead}) does not match expected head SHA (${headSha})`)
  }

  const mergeOutcome = mergeBaseResolvingGenerated(repoDir, baseSha)
  if (mergeOutcome.conflictingFiles.length > 0) {
    await commentOnPr(
      github,
      repo,
      prNumber,
      formatConflictComment({ baseRef, conflictingFiles: mergeOutcome.conflictingFiles }),
    )
    return
  }
  if (mergeOutcome.merged !== manifest.merged) {
    throw new Error(`Merge state mismatch between build (${manifest.merged}) and publish (${mergeOutcome.merged})`)
  }

  const updatedFiles = applyBuildArtifact(repoDir, artifactDir)

  if (!mergeOutcome.merged) {
    const staged = gitChecked(repoDir, ['diff', '--cached', '--name-only']).trim()
    if (!staged) {
      await commentOnPr(github, repo, prNumber, 'Generated data files are already up to date.')
      return
    }
  }

  const commitMessage = formatCommitMessage(baseRef, mergeOutcome.merged, updatedFiles)
  gitChecked(repoDir, [
    '-c',
    `user.name=${BOT_NAME}`,
    '-c',
    `user.email=${BOT_EMAIL}`,
    'commit',
    '--quiet',
    '-m',
    commitMessage,
  ])
  const commitSha = gitChecked(repoDir, ['rev-parse', 'HEAD']).trim()

  const remoteUrl = pushRemoteUrl || `https://x-access-token:${appToken}@github.com/${headRepo}.git`
  const pushResult = git(repoDir, ['push', remoteUrl, `HEAD:refs/heads/${headRef}`])
  if (pushResult.status !== 0) {
    const rawError = (pushResult.stderr || pushResult.stdout || '').trim()
    const safeError = appToken ? rawError.replaceAll(appToken, '***') : rawError
    core.warning(`git push failed: ${safeError}`)
    await commentOnPr(github, repo, prNumber, formatPushFailedComment({ baseRef, isFork, errorText: safeError }))
    return
  }

  await commentOnPr(
    github,
    repo,
    prNumber,
    formatUpdatedComment({ baseRef, merged: mergeOutcome.merged, updatedFiles, commitSha }),
  )
}

if (require.main === module) {
  const command = process.argv[2]
  if (command === 'build') {
    runBuildCli()
  } else {
    console.error('usage: refresh_data.cjs build')
    process.exit(2)
  }
}

module.exports = {
  ALLOWLISTED_FILES,
  COMMAND,
  PURE_GENERATED_FILES,
  applyBuildArtifact,
  authorize,
  collectBuildArtifact,
  extractUsagesBodies,
  formatCommitMessage,
  formatConflictComment,
  formatPushFailedComment,
  formatUpdatedComment,
  mergeBaseResolvingGenerated,
  publish,
  stripReadmeProvidersSection,
  writeConflictArtifact,
}
