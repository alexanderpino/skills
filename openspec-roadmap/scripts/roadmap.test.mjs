import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  ADOPTION_SNIPPET,
  archiveCompletesItem,
  executeCli,
  isValidChangeName,
  isValidProposedOn,
  formatFrontMatterString,
  isSkippedItemFile,
  parseArgs,
  parseItemContent,
  parseLinks,
  parseYamlWithLines,
  buildSeed,
  formatYamlValue,
  renderItemFile,
  resolveOpenspecCommand,
  resolveProposalTarget,
  updateItemFrontMatter,
} from './roadmap.mjs';

const SKILL_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function makeFixtureRepo(t, { withGit = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'openspec-roadmap-fixture-'));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
  });

  fs.mkdirSync(path.join(dir, 'roadmap'), { recursive: true });
  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'archive'), { recursive: true });
  writeConfig(dir, {});

  if (withGit) {
    execFileSync('git', ['init', '-q'], { cwd: dir });
    execFileSync('git', ['config', 'user.email', 'test@example.invalid'], { cwd: dir });
    execFileSync('git', ['config', 'user.name', 'Fixture Runner'], { cwd: dir });
    fs.writeFileSync(path.join(dir, '.gitkeep'), '', 'utf8');
    execFileSync('git', ['add', '.gitkeep'], { cwd: dir });
    execFileSync('git', ['commit', '-q', '-m', 'initial'], { cwd: dir });
  }

  return dir;
}

function writeConfig(
  dir,
  {
    items_dir = 'roadmap',
    tracks = [],
    wip_limit = 2,
    wip_count = 'proposed+applying',
    milestones = [],
    pins = [],
    on_done = 'keep',
  }
) {
  const lines = [
    `items_dir: ${items_dir}`,
    `tracks: [${tracks.join(', ')}]`,
    `wip_limit: ${wip_limit}`,
    `wip_count: ${wip_count}`,
    `milestones: [${milestones.join(', ')}]`,
  ];
  if (pins.length === 0) {
    lines.push('pins: []');
  } else {
    lines.push('pins:');
    for (const p of pins) {
      lines.push(`  - id: ${p.id}`);
      if (p.reason !== undefined) {
        lines.push(`    reason: ${JSON.stringify(p.reason)}`);
      }
    }
  }
  lines.push(`on_done: ${on_done}`, '');
  fs.writeFileSync(path.join(dir, 'roadmap', 'config.yaml'), lines.join('\n'), 'utf8');
}

function writeItem(
  dir,
  {
    id,
    title = `Title for ${id}`,
    track,
    needs = [],
    size,
    state = 'ready',
    ref,
    reason,
    why = 'Problem statement.',
    outcome = '- Observable outcome.',
    proof = '- Verification test.',
    openQuestions = '',
    milestoneOnly = false,
    proposedOn,
    extra = [],
  },
  filename = `${id}.md`
) {
  const lines = ['---', `id: ${id}`, `title: ${JSON.stringify(title)}`];
  if (track !== undefined) lines.push(`track: ${track}`);
  lines.push(`needs: [${needs.join(', ')}]`);
  if (size !== undefined) lines.push(`size: ${size}`);
  lines.push(`state: ${state}`);
  if (ref !== undefined) lines.push(`ref: ${ref}`);
  if (reason !== undefined) lines.push(`reason: ${JSON.stringify(reason)}`);
  if (proposedOn !== undefined) lines.push(`proposed_on: ${proposedOn}`);
  lines.push(...extra);
  lines.push('---', '');

  if (milestoneOnly) {
    lines.push('## Outcome', '', outcome, '');
  } else {
    lines.push('## Why', '', why, '', '## Outcome', '', outcome, '', '## Proof', '', proof, '');
    if (openQuestions) {
      lines.push('## Open questions', '', openQuestions, '');
    }
  }
  fs.writeFileSync(path.join(dir, 'roadmap', filename), lines.join('\n'), 'utf8');
}

function runInFixture(dir, args) {
  const prev = process.env.ROADMAP_DISABLE_OPENSPEC_CLI;
  process.env.ROADMAP_DISABLE_OPENSPEC_CLI = '1';
  try {
    return executeCli(args, dir);
  } finally {
    if (prev === undefined) delete process.env.ROADMAP_DISABLE_OPENSPEC_CLI;
    else process.env.ROADMAP_DISABLE_OPENSPEC_CLI = prev;
  }
}

// Set env vars for one test. The value before the test's FIRST change to a key is
// what gets restored, however often the test changes that key (a per-call
// restore leaked the middle value, because after-hooks run in registration order).
const envOriginals = new WeakMap();
function withEnv(t, vars) {
  let saved = envOriginals.get(t);
  if (!saved) {
    saved = new Map();
    envOriginals.set(t, saved);
    t.after(() => {
      for (const [k, v] of saved) {
        if (v === undefined) delete process.env[k];
        else process.env[k] = v;
      }
    });
  }
  for (const [k, v] of Object.entries(vars)) {
    if (!saved.has(k)) saved.set(k, process.env[k]);
    if (v === undefined) delete process.env[k];
    else process.env[k] = v;
  }
}

// Mock `openspec` CLI. Env knobs (inherited by the child process):
//   OPENSPEC_MOCK_HOME       changes directory (default <cwd>/openspec/changes), may be outside the repo
//   OPENSPEC_MOCK_STATUS     'none' -> `status` fails; 'missing-dir' -> reports a changeRoot that does not exist
//   OPENSPEC_MOCK_ROOT       'missing' -> every command reports a no-root diagnostic (JSON on stdout, exit 1);
//                            'create-only' -> only `instructions create` reports it (list still works)
//   OPENSPEC_MOCK_NEW_JSON   'unsupported' -> `new change --json` fails with "unknown option '--json'"
//   OPENSPEC_MOCK_NEW_FAIL   '1' -> `new change` writes an error to stderr and exits 1 without creating anything
//   OPENSPEC_MOCK_NESTED     name of an active entry that `list --json` marks as a nested-change wrapper
//   OPENSPEC_MOCK_LIFECYCLE  'error' | 'before' | 'completed' -> lifecycle fields of `instructions create --json`
//   OPENSPEC_MOCK_BREAK_ITEM path of a file that `new change` replaces with a directory (makes the stamp fail)
// On Windows the mock sits behind an npm openspec.cmd shim, as a global npm install does; an
// extensionless file is invisible to the PATHEXT lookup, which would reach a real openspec instead.
function installMockOpenspec(t, binDir) {
  const mockBin = path.join(binDir, 'openspec');
  fs.writeFileSync(
    mockBin,
    [
      '#!/usr/bin/env node',
      "import fs from 'node:fs';",
      "import path from 'node:path';",
      'const args = process.argv.slice(2);',
      'const base = process.env.OPENSPEC_MOCK_HOME || path.join(process.cwd(), "openspec", "changes");',
      'const rootOut = { path: path.dirname(path.dirname(base)), source: "project" };',
      'const noRoot = { severity: "error", code: "no_openspec_root", message: "No OpenSpec root found from the current directory.", fix: "Run openspec init to create a root here." };',
      'const mockRoot = process.env.OPENSPEC_MOCK_ROOT;',
      'if (mockRoot === "missing" || (mockRoot === "create-only" && args[0] === "instructions")) {',
      '  process.stdout.write(JSON.stringify({ changes: [], root: null, status: [noRoot] }));',
      '  process.exit(1);',
      '}',
      "if (args[0] === 'instructions' && args[1] === 'create') {",
      '  const lc = process.env.OPENSPEC_MOCK_LIFECYCLE;',
      '  const action = (id) => ({ id, mode: "auto", title: `Run ${id}`, description: `Why ${id} matters.`, instructions: `Do the ${id} step.` });',
      '  const extra = lc === "error"',
      '    ? { lifecycleError: { issues: ["lifecycle.triggers[0].mode is required: use suggest or auto."], fix: "Edit openspec/config.yaml." } }',
      '    : lc === "before"',
      '      ? { lifecycle: { before: [action("make-branch")], handling: "Handle `before` actions once." } }',
      '      : lc === "completed"',
      '        ? { lifecycle: { completed: [action("link-ticket")], handling: "Handle `completed` actions once." } }',
      '        : {};',
      '  process.stdout.write(JSON.stringify({ ...extra, root: rootOut }));',
      '  process.exit(0);',
      '}',
      "if (args[0] === 'new' && args[1] === 'change') {",
      '  if (process.env.OPENSPEC_MOCK_NEW_FAIL === "1") {',
      '    process.stderr.write("Error: mock refused to create the change\\n");',
      '    process.exit(1);',
      '  }',
      '  if (args.includes("--json") && process.env.OPENSPEC_MOCK_NEW_JSON === "unsupported") {',
      '    process.stderr.write("error: unknown option \'--json\'\\n");',
      '    process.exit(1);',
      '  }',
      '  const id = args[2];',
      '  const descIdx = args.indexOf("--description");',
      '  const goalIdx = args.indexOf("--goal");',
      '  const changeDir = path.join(base, id);',
      '  fs.mkdirSync(changeDir, { recursive: true });',
      '  const goal = goalIdx !== -1 ? args[goalIdx + 1] : "";',
      '  fs.writeFileSync(path.join(changeDir, ".openspec.yaml"), `schema: spec-driven\\ngoal: ${JSON.stringify(goal)}\\n`);',
      '  if (descIdx !== -1) fs.writeFileSync(path.join(changeDir, "README.md"), args[descIdx + 1]);',
      '  if (process.env.OPENSPEC_MOCK_BREAK_ITEM) {',
      '    const f = process.env.OPENSPEC_MOCK_BREAK_ITEM;',
      '    fs.rmSync(f, { force: true });',
      '    fs.mkdirSync(f);',
      '  }',
      '  if (args.includes("--json")) {',
      '    process.stdout.write(JSON.stringify({ change: { id, path: changeDir, schema: "spec-driven" }, root: rootOut }));',
      '  }',
      '  process.exit(0);',
      '}',
      "if (args[0] === 'status' && args.includes('--json')) {",
      '  if (process.env.OPENSPEC_MOCK_STATUS === "none") process.exit(1);',
      '  const id = args[args.indexOf("--change") + 1];',
      '  const changeRoot = process.env.OPENSPEC_MOCK_STATUS === "missing-dir"',
      '    ? path.join(base, "does-not-exist", id)',
      '    : path.join(base, id);',
      '  process.stdout.write(JSON.stringify({',
      '    changeName: id,',
      '    schemaName: "spec-driven",',
      '    planningHome: { kind: "store", root: path.dirname(base), changesDir: base, defaultSchema: "spec-driven" },',
      '    changeRoot,',
      '    artifactPaths: {',
      '      proposal: { outputPath: "proposal.md", resolvedOutputPath: path.join(changeRoot, "proposal.md"), existingOutputPaths: [] },',
      '      tasks: { outputPath: "tasks.md", resolvedOutputPath: path.join(changeRoot, "tasks.md"), existingOutputPaths: [] },',
      '    },',
      '    isPlanningComplete: false,',
      '    nextSteps: [],',
      '    root: process.cwd(),',
      '  }));',
      '  process.exit(0);',
      '}',
      "if (args[0] === 'list' && args.includes('--json')) {",
      '  const changes = [];',
      '  if (fs.existsSync(base)) {',
      '    for (const d of fs.readdirSync(base, { withFileTypes: true })) {',
      '      if (d.isDirectory() && d.name !== "archive") {',
      '        changes.push({ name: d.name, completedTasks: 0, totalTasks: 0, status: "no-tasks", archived: false });',
      '      }',
      '    }',
      '  }',
      '  const arch = path.join(base, "archive");',
      '  if (args.includes("--all") && fs.existsSync(arch)) {',
      '    for (const d of fs.readdirSync(arch, { withFileTypes: true })) {',
      '      if (d.isDirectory()) {',
      '        changes.push({ name: d.name, completedTasks: 0, totalTasks: 1, status: "in-progress", archived: true });',
      '      }',
      '    }',
      '  }',
      '  const nestedName = process.env.OPENSPEC_MOCK_NESTED;',
      '  const warnings = [];',
      '  for (const c of changes) {',
      '    if (nestedName && !c.archived && c.name === nestedName) {',
      '      c.nested = [`${c.name}/inner`];',
      '      warnings.push({ code: "nested_change_directory", name: c.name, nested: c.nested, message: `${c.name} is not a change: it contains ${c.name}/inner.` });',
      '    }',
      '  }',
      '  process.stdout.write(JSON.stringify({ changes, ...(warnings.length ? { warnings } : {}), root: rootOut }));',
      '  process.exit(0);',
      '}',
      'process.exit(1);',
    ].join('\n'),
    { mode: 0o755 }
  );
  if (process.platform === 'win32') {
    const pkgDir = path.join(binDir, 'node_modules', '@fission-ai', 'openspec');
    fs.mkdirSync(path.join(pkgDir, 'bin'), { recursive: true });
    fs.writeFileSync(path.join(pkgDir, 'package.json'), '{ "type": "module" }\n', 'utf8');
    fs.copyFileSync(mockBin, path.join(pkgDir, 'bin', 'openspec.js'));
    fs.writeFileSync(path.join(binDir, 'openspec.cmd'), NPM_SHIM, 'utf8');
  }
  withEnv(t, {
    PATH: `${binDir}${path.delimiter}${process.env.PATH}`,
    ROADMAP_DISABLE_OPENSPEC_CLI: undefined,
  });
}

function addActiveChange(dir, id, tasks = '- [ ] 1.1 Todo\n') {
  const changeDir = path.join(dir, 'openspec', 'changes', id);
  fs.mkdirSync(changeDir, { recursive: true });
  fs.writeFileSync(path.join(changeDir, 'tasks.md'), tasks, 'utf8');
}

function addArchive(dir, name) {
  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'archive', name), { recursive: true });
}

function statusById(dir) {
  const res = runInFixture(dir, ['status', '--json']);
  assert.equal(res.exitCode, 0, res.stderr);
  return Object.fromEntries(JSON.parse(res.stdout).items.map((x) => [x.id, x]));
}

function checkLines(dir) {
  const res = runInFixture(dir, ['check']);
  return { exitCode: res.exitCode, lines: res.stdout.split('\n'), stdout: res.stdout };
}

function fileLineOf(dir, id, needle) {
  const lines = fs.readFileSync(path.join(dir, 'roadmap', `${id}.md`), 'utf8').split('\n');
  const idx = lines.findIndex((l) => l.startsWith(needle));
  assert.notEqual(idx, -1, `${needle} not found in ${id}.md`);
  return idx + 1;
}

function makeTempDir(t, prefix) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('derives proposed, applying, done (including date-prefixed archive), and milestone done', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['ms-one'] });
  writeItem(dir, { id: 'item-proposed', state: 'ready' });
  writeItem(dir, { id: 'item-applying', state: 'ready' });
  writeItem(dir, { id: 'item-done', state: 'ready', proposedOn: '2026-12-01' });
  writeItem(dir, {
    id: 'ms-one',
    needs: ['item-done'],
    state: 'ready',
    outcome: 'Milestone reached.',
    milestoneOnly: true,
  });

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'item-proposed'), { recursive: true });
  fs.writeFileSync(
    path.join(dir, 'openspec', 'changes', 'item-proposed', 'tasks.md'),
    '- [ ] 1.1 First task\n',
    'utf8'
  );

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'item-applying'), { recursive: true });
  fs.writeFileSync(
    path.join(dir, 'openspec', 'changes', 'item-applying', 'tasks.md'),
    '- [x] 1.1 Done task\n- [ ] 1.2 Pending task\n',
    'utf8'
  );

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'archive', '2026-12-08-item-done'), {
    recursive: true,
  });

  const res = runInFixture(dir, ['status', '--json']);
  assert.equal(res.exitCode, 0);
  const body = JSON.parse(res.stdout);
  const byId = Object.fromEntries(body.items.map((x) => [x.id, x.state]));

  assert.equal(byId['item-proposed'], 'proposed');
  assert.equal(byId['item-applying'], 'applying');
  assert.equal(byId['item-done'], 'done');
  assert.equal(byId['ms-one'], 'done');
});

test('ordering enforces needs frontier, milestone order, chain length, unblock fan-out, size, and id', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['m-early', 'm-late'], wip_limit: 5 });

  writeItem(dir, { id: 'blocked-child', needs: ['chain-head'], size: 'xs' });
  writeItem(dir, { id: 'serves-late', needs: [], size: 'xs' });
  writeItem(dir, { id: 'm-late', needs: ['serves-late'], milestoneOnly: true });

  writeItem(dir, { id: 'chain-head', needs: [], size: 'l' });
  writeItem(dir, { id: 'direct-early', needs: [], size: 'xs' });
  writeItem(dir, {
    id: 'm-early',
    needs: ['blocked-child', 'direct-early'],
    milestoneOnly: true,
  });

  const first = runInFixture(dir, ['next', '--json']);
  assert.equal(first.exitCode, 0);
  assert.equal(JSON.parse(first.stdout).suggested.id, 'chain-head');

  const dir2 = makeFixtureRepo(t);
  writeItem(dir2, { id: 'fan-root', needs: [], size: 'l' });
  writeItem(dir2, { id: 'fan-dep-1', needs: ['fan-root'] });
  writeItem(dir2, { id: 'fan-dep-2', needs: ['fan-root'] });
  writeItem(dir2, { id: 'single-root', needs: [], size: 'xs' });
  writeItem(dir2, { id: 'single-dep', needs: ['single-root'] });

  const fanRes = runInFixture(dir2, ['next', '--json']);
  assert.equal(JSON.parse(fanRes.stdout).suggested.id, 'fan-root');

  const dir3 = makeFixtureRepo(t);
  writeItem(dir3, { id: 'zeta-small', needs: [], size: 's' });
  writeItem(dir3, { id: 'alpha-large', needs: [], size: 'm' });
  assert.equal(JSON.parse(runInFixture(dir3, ['next', '--json']).stdout).suggested.id, 'zeta-small');

  const dir4 = makeFixtureRepo(t);
  writeItem(dir4, { id: 'beta-tie', needs: [], size: 's' });
  writeItem(dir4, { id: 'alpha-tie', needs: [], size: 's' });
  assert.equal(JSON.parse(runInFixture(dir4, ['next', '--json']).stdout).suggested.id, 'alpha-tie');
});

test('pins preserve exact config order with reasons and respect hard needs and WIP limits', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {
    wip_limit: 1,
    wip_count: 'applying',
    pins: [
      { id: 'pin-blocked', reason: 'Urgent follow-up once base lands' },
      { id: 'pin-ready', reason: 'Unblocks release branch' },
    ],
  });
  writeItem(dir, { id: 'base-item', needs: [], size: 'xs' });
  writeItem(dir, { id: 'pin-blocked', needs: ['base-item'], size: 'xs' });
  writeItem(dir, { id: 'pin-ready', needs: [], size: 'xl' });

  const nextRes = runInFixture(dir, ['next', '--json']);
  const parsed = JSON.parse(nextRes.stdout);
  assert.deepEqual(
    parsed.pins.map((p) => p.id),
    ['pin-blocked', 'pin-ready']
  );
  assert.equal(parsed.suggested.id, 'pin-ready');
  assert.equal(parsed.suggested.pinReason, 'Unblocks release branch');

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'base-item'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'openspec', 'changes', 'base-item', 'tasks.md'), '- [ ] 1.1 Todo\n');
  assert.equal(JSON.parse(runInFixture(dir, ['next', '--json']).stdout).wip.reached, false);

  fs.writeFileSync(path.join(dir, 'openspec', 'changes', 'base-item', 'tasks.md'), '- [x] 1.1 Done\n');
  const capped = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(capped.wip.reached, true);
  assert.equal(capped.suggested, null);
});

test('check gate catches all seven failure conditions with <file>:<line>: <rule>: <message>', (t) => {
  const dir = makeFixtureRepo(t, { withGit: true });
  writeConfig(dir, { wip_limit: 1, wip_count: 'proposed+applying' });

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'stray-change'), { recursive: true });
  writeItem(dir, { id: 'cyc-a', needs: ['cyc-b', 'ghost-item'] });
  writeItem(dir, { id: 'cyc-b', needs: ['cyc-a'] });
  writeItem(dir, { id: 'bad-park', state: 'parked', ref: 'refs/heads/does-not-exist' });
  writeItem(dir, { id: 'Invalid_ID', state: 'idea' }, 'invalid-id.md');
  writeItem(dir, { id: 'active-one', state: 'ready' });
  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'active-one'), { recursive: true });

  const checkRes = runInFixture(dir, ['check']);
  assert.equal(checkRes.exitCode, 1);

  const lines = checkRes.stdout.split('\n');
  for (const line of lines) {
    assert.match(line, /^[^:]+:\d+: [a-z-]+: .+$/);
  }
  assert.match(checkRes.stdout, /orphan-change: open change 'stray-change'/);
  assert.match(checkRes.stdout, /unknown-need: needs unknown item id 'ghost-item'/);
  assert.match(checkRes.stdout, /dependency-cycle: needs form a cycle: cyc-a -> cyc-b -> cyc-a/);
  assert.match(checkRes.stdout, /missing-ref: git ref 'refs\/heads\/does-not-exist' does not exist/);
  assert.match(checkRes.stdout, /missing-reason: state 'parked' requires a non-empty 'reason'/);
  assert.match(checkRes.stdout, /invalid-id: 'Invalid_ID' is not a valid OpenSpec change name/);
  assert.match(checkRes.stdout, /wip-limit: work in progress \(2\) exceeds wip_limit \(1\)/);
});

test('init, add, seed, park, drop, propose, archive, and prune with mocked openspec CLI', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'openspec-roadmap-e2e-'));
  const binDir = fs.mkdtempSync(path.join(os.tmpdir(), 'openspec-mock-bin-'));
  t.after(() => {
    fs.rmSync(dir, { recursive: true, force: true });
    fs.rmSync(binDir, { recursive: true, force: true });
  });

  execFileSync('git', ['init', '-q'], { cwd: dir });
  execFileSync('git', ['config', 'user.email', 'test@example.invalid'], { cwd: dir });
  execFileSync('git', ['config', 'user.name', 'Fixture Runner'], { cwd: dir });
  fs.writeFileSync(path.join(dir, 'README.md'), '# Scratch\n', 'utf8');
  execFileSync('git', ['add', 'README.md'], { cwd: dir });
  execFileSync('git', ['commit', '-q', '-m', 'init'], { cwd: dir });
  execFileSync('git', ['branch', 'parked/spike'], { cwd: dir });

  installMockOpenspec(t, binDir);
  // No `openspec status` here: propose must fall back to openspec/changes/<id>.
  withEnv(t, { OPENSPEC_MOCK_STATUS: 'none', ROADMAP_TODAY: '2026-12-08' });

  const initRes = executeCli(['init'], dir);
  assert.equal(initRes.exitCode, 0);
  assert.match(initRes.stdout, /Propose an OpenSpec change only when its roadmap item is next/);

  assert.equal(executeCli(['add', 'Cache token lookups'], dir).exitCode, 0);
  assert.match(fs.readFileSync(path.join(dir, 'roadmap', 'inbox.md'), 'utf8'), /- Cache token lookups/);

  fs.unlinkSync(path.join(dir, 'roadmap', 'example-first-item.md'));
  writeConfig(dir, { milestones: ['m1-core'], on_done: 'delete' });
  writeItem(dir, {
    id: 'step-one',
    title: 'Add token store',
    why: 'Sessions lack local persistence.',
    outcome: '- Persist session tokens cleanly.',
    proof: '- Unit test token persistence.',
    state: 'ready',
  });
  writeItem(dir, {
    id: 'step-two',
    title: 'Refresh expired tokens',
    needs: ['step-one'],
    state: 'ready',
  });
  writeItem(dir, {
    id: 'm1-core',
    title: 'Reliable session lifecycle',
    needs: ['step-two'],
    outcome: 'Sessions persist and refresh automatically.',
    milestoneOnly: true,
  });

  assert.equal(executeCli(['check'], dir).exitCode, 0);

  const refused = executeCli(['propose', 'step-two'], dir);
  assert.equal(refused.exitCode, 1);
  assert.match(refused.stderr, /unfinished needs: step-one/);

  const seeded = JSON.parse(executeCli(['seed', 'step-one', '--json'], dir).stdout);
  assert.equal(seeded.goal, 'Persist session tokens cleanly.');

  const propRes = executeCli(['propose', 'step-one'], dir);
  assert.equal(propRes.exitCode, 0);
  const proposalMd = fs.readFileSync(
    path.join(dir, 'openspec', 'changes', 'step-one', 'proposal.md'),
    'utf8'
  );
  assert.match(proposalMd, /## Why/);
  assert.match(proposalMd, /## What Changes/);
  assert.match(propRes.stdout, /openspec\/changes\/step-one\/proposal\.md/);
  assert.match(
    fs.readFileSync(path.join(dir, 'roadmap', 'step-one.md'), 'utf8'),
    /^proposed_on: 2026-12-08$/m
  );

  assert.equal(
    executeCli(['park', 'step-two', '--ref', 'parked/spike', '--reason', 'Awaiting API freeze'], dir)
      .exitCode,
    0
  );
  assert.equal(executeCli(['check'], dir).exitCode, 0);
  assert.equal(
    executeCli(['drop', 'step-two', '--reason', 'Handled upstream'], dir).exitCode,
    0
  );
  assert.equal(executeCli(['check'], dir).exitCode, 0);

  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'archive'), { recursive: true });
  fs.renameSync(
    path.join(dir, 'openspec', 'changes', 'step-one'),
    path.join(dir, 'openspec', 'changes', 'archive', '2026-12-08-step-one')
  );
  const afterArchive = JSON.parse(executeCli(['status', '--json'], dir).stdout);
  const stepOne = afterArchive.items.find((i) => i.id === 'step-one');
  assert.equal(stepOne.state, 'done');

  // Prune removes finished regular item when on_done: delete while check still recognizes archived need
  assert.equal(executeCli(['prune'], dir).exitCode, 0);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'step-one.md')), false);
  assert.equal(executeCli(['check'], dir).exitCode, 0);
});

// ---------------------------------------------------------------------------
// D1: archived-id reuse and proposed_on
// ---------------------------------------------------------------------------

test('D1: a new item reusing an archived id is not done; check, propose and prune treat it as reuse', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { on_done: 'delete', wip_limit: 5 });
  addArchive(dir, '2024-03-01-fix-login');
  addArchive(dir, '2025-01-01-fix-login');
  addArchive(dir, '2024-06-01-old-pruned');
  writeItem(dir, { id: 'fix-login', state: 'ready' });
  writeItem(dir, { id: 'after-login', needs: ['fix-login'] });
  writeItem(dir, { id: 'uses-old', needs: ['old-pruned'] });

  const byId = statusById(dir);
  assert.equal(byId['fix-login'].state, 'ready');
  assert.equal(byId['fix-login'].proposedOn, null);
  assert.equal(byId['fix-login'].archivedIdReuse, '2025-01-01-fix-login');
  // A need on the unstamped item is not met; a need on a non-item archived id still is.
  assert.equal(byId['uses-old'].state, 'ready');
  // The reused id never enters the frontier: next does not suggest what propose refuses.
  const next = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(next.suggested.id, 'uses-old');
  assert.deepEqual(next.notProposable, [
    { id: 'fix-login', reason: "id already used by archived change '2025-01-01-fix-login'" },
  ]);
  const board = JSON.parse(runInFixture(dir, ['status', '--json']).stdout);
  assert.deepEqual(board.groups.ready, ['uses-old']);
  assert.deepEqual(board.groups.blocked.sort(), ['after-login', 'fix-login']);
  assert.match(runInFixture(dir, ['status']).stdout, /- fix-login: .*blocked:id already used by archived change '2025-01-01-fix-login'/);

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  assert.ok(
    check.lines.includes(
      "roadmap/fix-login.md:2: archived-id-reuse: id 'fix-login' is already used by archived change '2025-01-01-fix-login'; rename this item (or add proposed_on: 2025-01-01 if it is the same work)"
    ),
    check.stdout
  );
  assert.doesNotMatch(check.stdout, /unknown-need/);
  assert.equal(check.lines.length, 1, check.stdout);

  const refused = runInFixture(dir, ['propose', 'fix-login']);
  assert.equal(refused.exitCode, 1);
  assert.match(refused.stderr, /^Refused: id 'fix-login' is already used by archived change '2025-01-01-fix-login'; rename this item/);
  assert.doesNotMatch(fs.readFileSync(path.join(dir, 'roadmap', 'fix-login.md'), 'utf8'), /proposed_on/);

  assert.equal(runInFixture(dir, ['prune']).exitCode, 0);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'fix-login.md')), true);
});

test('D1: a stamped item is done by any matching archive, regardless of the archive date', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { on_done: 'delete', milestones: ['ms-x'] });
  writeItem(dir, { id: 'x', proposedOn: '2025-01-01' });
  addArchive(dir, '2025-02-01-x');
  writeItem(dir, { id: 'ms-x', needs: ['x'], milestoneOnly: true });
  // Archive dated before the stamp (archiver's clock behind the proposer's): still done.
  writeItem(dir, { id: 'late-item', proposedOn: '2025-03-01' });
  addArchive(dir, '2025-02-28-late-item');
  // Stamped but not archived yet: not done.
  writeItem(dir, { id: 'open-item', proposedOn: '2025-03-01' });
  writeItem(dir, { id: 'same-day', proposedOn: '2025-04-04' });
  addArchive(dir, '2025-04-04-same-day');
  writeItem(dir, { id: 'undated', proposedOn: '2025-05-05' });
  addArchive(dir, 'undated');

  const byId = statusById(dir);
  assert.equal(byId.x.state, 'done');
  assert.equal(byId.x.proposedOn, '2025-01-01');
  assert.equal(byId['late-item'].state, 'done');
  assert.equal(byId['late-item'].archivedIdReuse, null);
  assert.equal(byId['open-item'].state, 'ready');
  assert.equal(byId['same-day'].state, 'done');
  assert.equal(byId.undated.state, 'done');
  assert.equal(byId['ms-x'].state, 'done');

  // Stamped items never trigger archived-id-reuse.
  const check = runInFixture(dir, ['check']);
  assert.equal(check.exitCode, 0, check.stdout);

  // prune deletes only derived-done items.
  assert.equal(runInFixture(dir, ['prune']).exitCode, 0);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'x.md')), false);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'same-day.md')), false);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'undated.md')), false);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'late-item.md')), false);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'open-item.md')), true);
  // A done milestone is never pruned (needs on pruned items still count as done).
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'ms-x.md')), true);
  assert.equal(statusById(dir)['ms-x'].state, 'done');

  assert.equal(archiveCompletesItem('2025-02-01-x', 'x', '2025-01-01'), true);
  assert.equal(archiveCompletesItem('2024-12-31-x', 'x', '2025-01-01'), true);
  assert.equal(archiveCompletesItem('2025-01-01-x', 'x', '2025-01-01'), true);
  assert.equal(archiveCompletesItem('x', 'x', '2025-01-01'), true);
  assert.equal(archiveCompletesItem('2025-02-01-x', 'x', null), false);
  assert.equal(archiveCompletesItem('2025-02-01-y', 'x', '2025-01-01'), false);
});

// ---------------------------------------------------------------------------
// D2: park / drop with an open change
// ---------------------------------------------------------------------------

test('D2: park and drop refuse while a change is open; check reports parked-with-open-change', (t) => {
  const dir = makeFixtureRepo(t, { withGit: true });
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'busy-item' });
  addActiveChange(dir, 'busy-item');
  const before = fs.readFileSync(path.join(dir, 'roadmap', 'busy-item.md'), 'utf8');
  const head = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: dir, encoding: 'utf8' }).trim();

  const park = runInFixture(dir, ['park', 'busy-item', '--ref', head, '--reason', 'Waiting']);
  assert.equal(park.exitCode, 1);
  assert.match(park.stderr, /'busy-item' still has an open OpenSpec change/);
  assert.match(park.stderr, /Commit and push the work to the git ref/);
  assert.match(park.stderr, /remove or archive the change folder/);
  assert.match(park.stderr, /re-run park/);

  const drop = runInFixture(dir, ['drop', 'busy-item', '--reason', 'Not needed']);
  assert.equal(drop.exitCode, 1);
  assert.match(drop.stderr, /still has an open OpenSpec change/);
  assert.match(drop.stderr, /re-run drop/);
  assert.equal(fs.readFileSync(path.join(dir, 'roadmap', 'busy-item.md'), 'utf8'), before);

  // Once the change folder is gone, park works.
  fs.rmSync(path.join(dir, 'openspec', 'changes', 'busy-item'), { recursive: true });
  assert.equal(runInFixture(dir, ['park', 'busy-item', '--ref', head, '--reason', 'Waiting']).exitCode, 0);

  // Hand-typed parked/dropped with an open change: active state wins, check flags it.
  writeItem(dir, { id: 'hand-parked', state: 'parked', reason: 'Later' });
  writeItem(dir, { id: 'hand-dropped', state: 'dropped', reason: 'Nope' });
  addActiveChange(dir, 'hand-parked', '- [x] 1.1 Done\n- [ ] 1.2 Todo\n');
  addActiveChange(dir, 'hand-dropped');
  const byId = statusById(dir);
  assert.equal(byId['hand-parked'].state, 'applying');
  assert.equal(byId['hand-dropped'].state, 'proposed');

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  const parkedLine = fileLineOf(dir, 'hand-parked', 'state:');
  const droppedLine = fileLineOf(dir, 'hand-dropped', 'state:');
  assert.ok(
    check.lines.some((l) =>
      l.startsWith(`roadmap/hand-parked.md:${parkedLine}: parked-with-open-change: state 'parked' but OpenSpec change 'hand-parked' is still open`)
    ),
    check.stdout
  );
  assert.ok(
    check.lines.some((l) =>
      l.startsWith(`roadmap/hand-dropped.md:${droppedLine}: parked-with-open-change: state 'dropped'`)
    ),
    check.stdout
  );
  assert.ok(!check.lines.some((l) => l.startsWith('roadmap/busy-item.md')), check.stdout);
});

// ---------------------------------------------------------------------------
// D3: change locations via `openspec status --change <id> --json`
// ---------------------------------------------------------------------------

test('D3: propose writes proposal.md where openspec status reports and stamps proposed_on', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  const storeDir = makeTempDir(t, 'openspec-store-');
  const changesHome = path.join(storeDir, 'changes');
  fs.mkdirSync(changesHome, { recursive: true });
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_HOME: changesHome, OPENSPEC_MOCK_STATUS: undefined, ROADMAP_TODAY: '2031-05-06' });

  writeItem(dir, { id: 'store-item', title: 'Stored change' });
  const res = executeCli(['propose', 'store-item'], dir);
  assert.equal(res.exitCode, 0, res.stderr);

  const external = path.join(changesHome, 'store-item', 'proposal.md');
  assert.equal(fs.existsSync(external), true);
  assert.match(fs.readFileSync(external, 'utf8'), /# Proposal: Stored change/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'store-item')), false);
  assert.ok(res.stdout.includes(external.split(path.sep).join('/')), res.stdout);
  assert.match(res.stdout, /proposed_on: 2031-05-06/);

  const itemText = fs.readFileSync(path.join(dir, 'roadmap', 'store-item.md'), 'utf8');
  assert.match(itemText, /^proposed_on: 2031-05-06$/m);
  const parsed = parseItemContent(itemText, 'roadmap/store-item.md').item;
  assert.equal(parsed.proposedOn, '2031-05-06');
  assert.equal(parsed.state, 'ready');

  // Discovery through the CLI sees the change outside the repo.
  const status = JSON.parse(executeCli(['status', '--json'], dir).stdout);
  assert.equal(status.items.find((i) => i.id === 'store-item').state, 'proposed');

  // Archiving it in the store (date >= proposed_on) makes the item done.
  fs.mkdirSync(path.join(changesHome, 'archive'), { recursive: true });
  fs.renameSync(path.join(changesHome, 'store-item'), path.join(changesHome, 'archive', '2031-05-07-store-item'));
  const after = JSON.parse(executeCli(['status', '--json'], dir).stdout);
  assert.equal(after.items.find((i) => i.id === 'store-item').state, 'done');
});

test('D3: propose reports clearly when proposal.md cannot be written after the change was created', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_HOME: undefined, OPENSPEC_MOCK_STATUS: 'missing-dir', ROADMAP_TODAY: '2031-05-06' });

  writeItem(dir, { id: 'broken-write' });
  const res = executeCli(['propose', 'broken-write'], dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /OpenSpec change 'broken-write' WAS created/);
  assert.match(res.stderr, /openspec\/changes\/does-not-exist\/broken-write\/proposal\.md/);
  assert.match(res.stderr, /roadmap\.mjs seed broken-write/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'broken-write')), true);
});

test('D3: resolveProposalTarget prefers the proposal artifact, then changeRoot, then changesDir, then repo-local', () => {
  const repo = path.resolve('/repo');
  assert.deepEqual(
    resolveProposalTarget(
      {
        changeRoot: '/store/changes/a',
        artifactPaths: { proposal: { outputPath: 'proposal.md', resolvedOutputPath: '/store/changes/a/docs/proposal.md' } },
      },
      repo,
      'a'
    ),
    {
      changeDir: path.resolve('/store/changes/a'),
      proposalPath: path.resolve('/store/changes/a/docs/proposal.md'),
      source: 'openspec-status',
    }
  );
  assert.equal(
    resolveProposalTarget({ changeRoot: '/store/changes/a', artifactPaths: {} }, repo, 'a').proposalPath,
    path.join(path.resolve('/store/changes/a'), 'proposal.md')
  );
  assert.equal(
    resolveProposalTarget({ planningHome: { changesDir: '/home/changes' } }, repo, 'a').proposalPath,
    path.join(path.resolve('/home/changes'), 'a', 'proposal.md')
  );
  const fallback = resolveProposalTarget(null, repo, 'a');
  assert.equal(fallback.source, 'fallback');
  assert.equal(fallback.proposalPath, path.join(repo, 'openspec', 'changes', 'a', 'proposal.md'));
});

// ---------------------------------------------------------------------------
// D4 / D5 / D6: milestones, skipped files, extra check rules
// ---------------------------------------------------------------------------

test('D4: an item is a milestone only when listed in config.milestones; milestone-shape is checked', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['real-ms'] });
  writeItem(dir, { id: 'base', proposedOn: '2025-01-01' });
  addArchive(dir, '2025-01-02-base');
  writeItem(dir, { id: 'looks-like-ms', needs: ['base'], milestoneOnly: true });
  writeItem(dir, { id: 'real-ms', needs: ['base'], milestoneOnly: true });

  const byId = statusById(dir);
  assert.equal(byId['looks-like-ms'].isMilestone, false);
  assert.equal(byId['looks-like-ms'].state, 'ready');
  assert.equal(byId['real-ms'].isMilestone, true);
  assert.equal(byId['real-ms'].state, 'done');
  assert.equal(JSON.parse(runInFixture(dir, ['next', '--json']).stdout).suggested.id, 'looks-like-ms');
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);

  const dir2 = makeFixtureRepo(t);
  writeConfig(dir2, { milestones: ['empty-ms', 'fat-ms', 'good-ms'] });
  writeItem(dir2, { id: 'work' });
  writeItem(dir2, { id: 'empty-ms', needs: [], milestoneOnly: true });
  writeItem(dir2, { id: 'fat-ms', needs: ['work'] });
  writeItem(dir2, { id: 'good-ms', needs: ['work'], milestoneOnly: true });

  const check = checkLines(dir2);
  assert.equal(check.exitCode, 1);
  const needsLine = fileLineOf(dir2, 'empty-ms', 'needs:');
  const whyLine = fileLineOf(dir2, 'fat-ms', '## Why');
  assert.ok(
    check.lines.includes(
      `roadmap/empty-ms.md:${needsLine}: milestone-shape: milestone 'empty-ms' has no needs, so it can never become done`
    ),
    check.stdout
  );
  assert.ok(
    check.lines.some((l) =>
      l.startsWith(`roadmap/fat-ms.md:${whyLine}: milestone-shape: milestone 'fat-ms' may only have a '## Outcome' section`)
    ),
    check.stdout
  );
  assert.ok(!check.lines.some((l) => l.startsWith('roadmap/good-ms.md')), check.stdout);
  assert.equal(check.lines.length, 2, check.stdout);
});

test('D5: README.md, inbox.md and _-prefixed files in the items dir are not items', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'real-item' });
  fs.writeFileSync(path.join(dir, 'roadmap', 'README.md'), '# About this roadmap\n\nNo front matter here.\n', 'utf8');
  fs.writeFileSync(path.join(dir, 'roadmap', 'inbox.md'), '# Roadmap Inbox\n\n- an idea\n', 'utf8');
  writeItem(dir, { id: 'draft-item' }, '_draft.md');

  const byId = statusById(dir);
  assert.deepEqual(Object.keys(byId), ['real-item']);
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);

  for (const name of ['README.md', 'readme.md', 'Readme.MD', 'inbox.md', 'INBOX.md', '_draft.md', '_x.md']) {
    assert.equal(isSkippedItemFile(name), true, name);
  }
  for (const name of ['real-item.md', 'readme-notes.md', 'my_inbox.md']) {
    assert.equal(isSkippedItemFile(name), false, name);
  }
});

test('D6: check reports missing-title, invalid-size and an invalid wip_limit', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'no-title', title: '' });
  writeItem(dir, { id: 'huge', size: 'huge' });
  writeItem(dir, { id: 'seven', size: '7' });
  writeItem(dir, { id: 'upper-ok', size: 'XL' });
  writeItem(dir, { id: 'num-ok', size: '3' });

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  assert.ok(
    check.lines.includes(`roadmap/no-title.md:${fileLineOf(dir, 'no-title', 'title:')}: missing-title: item has an empty 'title'`),
    check.stdout
  );
  assert.ok(
    check.lines.some((l) => l.startsWith(`roadmap/huge.md:${fileLineOf(dir, 'huge', 'size:')}: invalid-size: size 'huge' is not valid`)),
    check.stdout
  );
  assert.ok(
    check.lines.some((l) => l.startsWith(`roadmap/seven.md:${fileLineOf(dir, 'seven', 'size:')}: invalid-size: size '7' is not valid`)),
    check.stdout
  );
  assert.equal(check.lines.length, 3, check.stdout);

  for (const bad of ['0', '-1', '1.5', 'two']) {
    const d = makeFixtureRepo(t);
    writeConfig(d, { wip_limit: bad });
    writeItem(d, { id: 'fine' });
    const res = checkLines(d);
    assert.equal(res.exitCode, 1, `wip_limit ${bad}`);
    assert.ok(
      res.lines.some((l) => l.startsWith('roadmap/config.yaml:3: invalid-config: wip_limit must be an integer >= 1')),
      res.stdout
    );
    // The model falls back to the default cap of 2.
    assert.equal(JSON.parse(runInFixture(d, ['status', '--json']).stdout).wip.limit, 2);
  }
  const ok = makeFixtureRepo(t);
  writeConfig(ok, { wip_limit: 1 });
  assert.equal(runInFixture(ok, ['check']).exitCode, 0);
});

// ---------------------------------------------------------------------------
// D7: CLI arguments
// ---------------------------------------------------------------------------

test('D7: boolean flags never consume the next argument; value flags do', (t) => {
  assert.deepEqual(parseArgs(['--json', 'status']), { positional: ['status'], flags: { json: true }, errors: [] });
  assert.deepEqual(parseArgs(['seed', '--json', 'abc']).positional, ['seed', 'abc']);
  assert.deepEqual(parseArgs(['seed', '--force', 'abc']).positional, ['seed', 'abc']);
  assert.deepEqual(parseArgs(['--help', 'next']).positional, ['next']);
  assert.deepEqual(parseArgs(['drop', 'x', '--reason', 'Because']).flags, { reason: 'Because' });
  assert.deepEqual(parseArgs(['drop', 'x', '--reason=a b']).flags, { reason: 'a b' });
  assert.equal(parseArgs(['park', 'x', '--ref', '--reason', 'y']).flags.ref, true);
  assert.deepEqual(parseArgs(['status', '--format', 'html', '--repo', '/r', '--schema', 's', '--ref', 'r']).flags, {
    format: 'html',
    repo: '/r',
    schema: 's',
    ref: 'r',
  });
  assert.deepEqual(parseArgs(['add', '--', '--json']).positional, ['add', '--json']);
  assert.deepEqual(parseArgs(['status', '--bogus']).errors, ['unknown option --bogus']);

  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'only-item', size: 's' });
  const statusRes = runInFixture(dir, ['--json', 'status']);
  assert.equal(statusRes.exitCode, 0);
  assert.equal(JSON.parse(statusRes.stdout).items[0].id, 'only-item');
  const seedRes = runInFixture(dir, ['seed', '--json', 'only-item']);
  assert.equal(seedRes.exitCode, 0, seedRes.stderr);
  assert.equal(JSON.parse(seedRes.stdout).id, 'only-item');

  const other = makeTempDir(t, 'openspec-roadmap-cwd-');
  const viaRepo = runInFixture(other, ['status', '--json', '--repo', dir]);
  assert.equal(JSON.parse(viaRepo.stdout).items[0].id, 'only-item');

  assert.equal(runInFixture(dir, ['status', '--bogus']).exitCode, 1);
  assert.equal(runInFixture(dir, ['status', '--format', 'pdf']).exitCode, 1);
});

// ---------------------------------------------------------------------------
// D8: front matter writes round-trip as strings; refs starting with '-'
// ---------------------------------------------------------------------------

test('D8: front matter string values round-trip exactly through updateItemFrontMatter', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'rt', state: 'dropped', reason: 'initial' });
  const abs = path.join(dir, 'roadmap', 'rt.md');
  const values = [
    'null',
    '~',
    'true',
    'false',
    '123',
    '-7',
    'a: b # c',
    ' padded',
    'padded ',
    '"quoted"',
    "'single'",
    '- dash',
    '| pipe',
    '> fold',
    '[x, y]',
    '{k: v}',
    'has # hash',
    'url http://x',
    "it's fine",
    'back\\slash',
    'line\nbreak',
    'plain words',
    '',
  ];
  for (const v of values) {
    updateItemFrontMatter(abs, { reason: v });
    const text = fs.readFileSync(abs, 'utf8');
    assert.equal(parseItemContent(text, 'roadmap/rt.md').item.reason, v, `round-trip of ${JSON.stringify(v)}`);
    assert.equal((text.match(/^reason:/gm) || []).length, 1);
  }
  assert.equal(formatFrontMatterString('plain words'), 'plain words');
  assert.equal(formatFrontMatterString('null'), '"null"');
  assert.equal(formatFrontMatterString('123'), '"123"');
  assert.equal(formatFrontMatterString('a: b # c'), '"a: b # c"');
  assert.equal(formatFrontMatterString('"quoted"'), '"\\"quoted\\""');

  // A block-scalar value is replaced whole, keeping the following keys.
  fs.writeFileSync(
    abs,
    ['---', 'id: rt', 'title: RT', 'needs: []', 'reason: |', '  old line', '  more', 'state: dropped', '---', '', '## Outcome', '', '- x', ''].join('\n'),
    'utf8'
  );
  updateItemFrontMatter(abs, { reason: 'new: value' });
  const item = parseItemContent(fs.readFileSync(abs, 'utf8'), 'roadmap/rt.md').item;
  assert.equal(item.reason, 'new: value');
  assert.equal(item.state, 'dropped');
  assert.doesNotMatch(fs.readFileSync(abs, 'utf8'), /old line/);

  // Double-quoted values decode JSON escapes.
  writeItem(dir, { id: 'esc', state: 'dropped', extra: ['reason: "caf\\u00e9 \\"q\\" back\\\\slash\\ttab"'] });
  const escText = fs.readFileSync(path.join(dir, 'roadmap', 'esc.md'), 'utf8');
  assert.match(escText, /^reason: "caf\\u00e9 \\"q\\" back\\\\slash\\ttab"$/m);
  assert.equal(parseItemContent(escText, 'roadmap/esc.md').item.reason, 'caf\u00e9 "q" back\\slash\ttab');
});

test('D8: park/drop write reasons that read back verbatim; refs starting with - are rejected', (t) => {
  const dir = makeFixtureRepo(t, { withGit: true });
  writeItem(dir, { id: 'to-drop' });
  writeItem(dir, { id: 'to-park' });
  execFileSync('git', ['branch', 'parked/x'], { cwd: dir });

  for (const reason of ['null', '123', 'a: b # c', '"quoted"', 'true']) {
    assert.equal(runInFixture(dir, ['drop', 'to-drop', '--reason', reason]).exitCode, 0);
    const item = statusById(dir)['to-drop'];
    assert.equal(item.reason, reason);
    assert.equal(item.state, 'dropped');
  }
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);

  const bad = runInFixture(dir, ['park', 'to-park', '--ref', '-oops', '--reason', 'r']);
  assert.equal(bad.exitCode, 1);
  assert.match(bad.stderr, /starts with '-'/);
  assert.equal(statusById(dir)['to-park'].state, 'ready');

  assert.equal(runInFixture(dir, ['park', 'to-park', '--ref', 'parked/x', '--reason', 'x: y']).exitCode, 0);
  const parked = statusById(dir)['to-park'];
  assert.equal(parked.ref, 'parked/x');
  assert.equal(parked.reason, 'x: y');

  writeItem(dir, { id: 'dash-ref', state: 'parked', ref: '-oops', reason: 'r' });
  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  assert.ok(
    check.lines.includes(
      `roadmap/dash-ref.md:${fileLineOf(dir, 'dash-ref', 'ref:')}: missing-ref: git ref '-oops' is not a valid ref name (it starts with '-')`
    ),
    check.stdout
  );
});

// ---------------------------------------------------------------------------
// D9: memoized chain length
// ---------------------------------------------------------------------------

test('D9: chain length on a wide layered DAG is fast; cycles terminate', { timeout: 20000 }, (t) => {
  const dir = makeFixtureRepo(t);
  const layers = 20;
  const width = 4;
  const name = (l, w) => `l${String(l).padStart(2, '0')}-${'abcd'[w]}`;
  for (let l = 0; l < layers; l += 1) {
    for (let w = 0; w < width; w += 1) {
      const needs = l === 0 ? [] : Array.from({ length: width }, (_, k) => name(l - 1, k));
      writeItem(dir, { id: name(l, w), needs, size: 's' });
    }
  }
  // Without memoization this is width^(layers-1) paths per root. Run it in a
  // subprocess with a hard timeout so a regression fails instead of hanging.
  const started = Date.now();
  const res = spawnSync(process.execPath, [path.join(SKILL_DIR, 'scripts', 'roadmap.mjs'), 'next', '--json', '--repo', dir], {
    env: { ...process.env, ROADMAP_DISABLE_OPENSPEC_CLI: '1' },
    timeout: 5000,
    encoding: 'utf8',
  });
  const elapsed = Date.now() - started;
  assert.equal(res.error, undefined, `next did not finish within 5 s (${res.error && res.error.code})`);
  assert.equal(res.status, 0, res.stderr);
  const next = JSON.parse(res.stdout);
  assert.equal(next.suggested.id, 'l00-a');
  assert.equal(next.suggested.metrics.chainLength, layers);
  assert.equal(next.suggested.metrics.unblocksCount, (layers - 1) * width);
  assert.ok(elapsed < 5000, `next took ${elapsed} ms`);

  const cyc = makeFixtureRepo(t);
  writeItem(cyc, { id: 'root', size: 'l' });
  writeItem(cyc, { id: 'cyc-a', needs: ['root', 'cyc-b'] });
  writeItem(cyc, { id: 'cyc-b', needs: ['cyc-a'] });
  const cycRes = runInFixture(cyc, ['next', '--json']);
  assert.equal(cycRes.exitCode, 0);
  assert.equal(JSON.parse(cycRes.stdout).suggested.id, 'root');
});

// ---------------------------------------------------------------------------
// D10: HTML board groups
// ---------------------------------------------------------------------------

test('D10: the HTML board has the text board groups, milestone progress, and escapes quotes', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['m-one'], wip_limit: 5 });
  writeItem(dir, { id: 'g-applying' });
  addActiveChange(dir, 'g-applying', '- [x] 1.1 Done\n- [ ] 1.2 Todo\n');
  writeItem(dir, { id: 'g-proposed' });
  addActiveChange(dir, 'g-proposed');
  writeItem(dir, { id: 'g-ready', title: "It's <b>bold</b> & \"q\"" });
  writeItem(dir, { id: 'g-blocked', needs: ['g-ready'] });
  writeItem(dir, { id: 'g-idea', state: 'idea' });
  writeItem(dir, { id: 'g-parked', state: 'parked', reason: "Can't yet" });
  writeItem(dir, { id: 'g-done', proposedOn: '2025-01-01' });
  addArchive(dir, '2025-01-02-g-done');
  writeItem(dir, { id: 'g-dropped', state: 'dropped', reason: 'Out of scope' });
  writeItem(dir, { id: 'm-one', needs: ['g-done', 'g-ready'], milestoneOnly: true });

  const html = runInFixture(dir, ['status', '--format', 'html']);
  assert.equal(html.exitCode, 0);
  const groups = ['applying', 'proposed', 'ready', 'blocked', 'idea', 'parked', 'done', 'dropped'];
  const order = groups.map((g) => html.stdout.indexOf(`class="col col-${g}"`));
  assert.ok(order.every((i) => i !== -1), html.stdout);
  assert.deepEqual([...order].sort((a, b) => a - b), order);
  for (const g of groups) {
    const col = html.stdout.match(new RegExp(`<section class="col col-${g}">(.*?)</section>`, 's'));
    assert.ok(col, `column ${g}`);
    assert.match(col[1], new RegExp(`<strong>g-${g}</strong>`), `g-${g} in column ${g}`);
    assert.match(col[1], /\(1\)<\/h2>/, `column ${g} count`);
  }
  assert.match(html.stdout, /<strong>m-one<\/strong>: Title for m-one <progress max="2" value="1"><\/progress> 1\/2 needs done/);
  assert.ok(html.stdout.includes('It&#39;s &lt;b&gt;bold&lt;/b&gt; &amp; &quot;q&quot;'));
  assert.ok(html.stdout.includes('reason: Can&#39;t yet'));
  assert.ok(!html.stdout.includes("It's"));

  const text = runInFixture(dir, ['status']).stdout;
  const labels = [
    'Applying (1):',
    'Proposed (1):',
    'Ready (Frontier) (1):',
    'Blocked (1):',
    'Ideas (1):',
    'Parked (1):',
    'Done (1):',
    'Dropped (1):',
  ];
  const textOrder = labels.map((l) => text.indexOf(l));
  assert.ok(textOrder.every((i) => i !== -1), text);
  assert.deepEqual([...textOrder].sort((a, b) => a - b), textOrder);
  assert.match(text, /- \[ \] m-one: Title for m-one \(1\/2 needs done\)/);
});

// ---------------------------------------------------------------------------
// D11 / D12: adoption snippet and WIP wording
// ---------------------------------------------------------------------------

test('D11: templates.md adoption snippet is identical to ADOPTION_SNIPPET', (t) => {
  const templates = fs.readFileSync(path.join(SKILL_DIR, 'references', 'templates.md'), 'utf8').replace(/\r\n/g, '\n');
  const heading = '## Repository Agent-Instructions Snippet (Printed by `init`, Not Auto-Applied)';
  const at = templates.indexOf(heading);
  assert.notEqual(at, -1, 'snippet heading missing from templates.md');
  const block = templates.slice(at).match(/```markdown\n([\s\S]*?)\n```/);
  assert.ok(block, 'snippet code block missing');
  assert.equal(block[1], ADOPTION_SNIPPET);

  const res = executeCli(['init'], makeTempDir(t, 'openspec-roadmap-init-'));
  assert.equal(res.exitCode, 0);
  assert.ok(res.stdout.endsWith(ADOPTION_SNIPPET));
});

test('D12: next and SKILL.md describe a work-in-progress cap, never one change at a time', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'one' });
  writeItem(dir, { id: 'two' });
  const free = runInFixture(dir, ['next']);
  assert.equal(free.exitCode, 0);
  assert.match(free.stdout, /under a work-in-progress cap \(default 2\)/);
  assert.doesNotMatch(free.stdout, /one (change|item) at a time/i);

  addActiveChange(dir, 'one');
  addActiveChange(dir, 'two');
  const capped = runInFixture(dir, ['next']);
  assert.match(capped.stdout, /WIP limit reached \(2\/2/);
  assert.match(capped.stdout, /under a work-in-progress cap \(default 2\)/);
  assert.doesNotMatch(capped.stdout, /one (change|item) at a time/i);

  const skill = fs.readFileSync(path.join(SKILL_DIR, 'SKILL.md'), 'utf8');
  assert.match(skill, /under a work-in-progress cap \(default 2\)/);
  assert.doesNotMatch(skill, /one (change|item)?\s*at a time/i);
  assert.doesNotMatch(runInFixture(dir, ['help']).stdout, /one (change|item)?\s*at a time/i);
});

// ---------------------------------------------------------------------------
// Review fixes
// ---------------------------------------------------------------------------

test('a typed parked or dropped state wins over a completing archive; prune keeps it', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { on_done: 'delete' });
  writeItem(dir, { id: 'spike', state: 'parked', ref: 'main', reason: 'later', proposedOn: '2025-01-01' });
  writeItem(dir, { id: 'gone', state: 'dropped', reason: 'not needed', proposedOn: '2025-01-01' });
  writeItem(dir, { id: 'shipped', proposedOn: '2025-01-01' });
  writeItem(dir, { id: 'after-spike', needs: ['spike'] });
  addArchive(dir, '2025-02-01-spike');
  addArchive(dir, '2025-02-01-gone');
  addArchive(dir, '2025-02-01-shipped');

  const byId = statusById(dir);
  assert.equal(byId.spike.state, 'parked');
  assert.equal(byId.gone.state, 'dropped');
  assert.equal(byId.shipped.state, 'done');
  const next = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(next.suggested, null, 'a need on a parked item stays unmet');

  const prune = runInFixture(dir, ['prune']);
  assert.equal(prune.stdout, 'Pruned archived item files: roadmap/shipped.md');
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'spike.md')), true);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'gone.md')), true);
});

test('an invalid proposed_on is reported and ignored, so reuse is still caught', (t) => {
  withEnv(t, { ROADMAP_TODAY: '2026-12-08' });
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'typo', proposedOn: 'yesterday' });
  writeItem(dir, { id: 'future', proposedOn: '2062-12-01' });
  addArchive(dir, '2062-12-01-future');
  writeItem(dir, { id: 'bad-day', proposedOn: '2026-02-30' });
  addArchive(dir, '2026-12-01-typo');

  const byId = statusById(dir);
  assert.equal(byId.typo.state, 'ready');
  assert.equal(byId.typo.archivedIdReuse, '2026-12-01-typo');
  // A future date is still a valid date: stamps are never compared with clocks.
  assert.equal(byId.future.state, 'done');

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  for (const id of ['typo', 'bad-day']) {
    const line = fileLineOf(dir, id, 'proposed_on:');
    assert.ok(
      check.lines.some((l) => l.startsWith(`roadmap/${id}.md:${line}: invalid-proposed-on: proposed_on '`)),
      check.stdout
    );
  }
  assert.ok(check.lines.some((l) => l.startsWith('roadmap/typo.md:2: archived-id-reuse:')), check.stdout);
  assert.match(runInFixture(dir, ['propose', 'typo']).stderr, /^Refused: id 'typo' is already used/);
  assert.equal(JSON.parse(runInFixture(dir, ['next', '--json']).stdout).suggested.id, 'bad-day');

  assert.equal(isValidProposedOn('2026-12-08'), true);
  assert.equal(isValidProposedOn('2062-12-01'), true);
  assert.equal(isValidProposedOn('2028-02-29'), true);
  assert.equal(isValidProposedOn('2027-02-29'), false);
  assert.equal(isValidProposedOn('2026-13-01'), false);
  assert.equal(isValidProposedOn('26-12-01'), false);
});

test('ids starting with a YYYY-MM-DD- date are invalid change names', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: '2024-01-15-incident-fix' });
  writeItem(dir, { id: 'incident-fix' });
  addArchive(dir, '2024-01-15-incident-fix');
  assert.equal(isValidChangeName('2024-01-15-incident-fix'), false);
  assert.equal(isValidChangeName('v2-2024-cleanup'), true);

  const check = checkLines(dir);
  assert.ok(
    check.lines.some((l) => /^roadmap\/2024-01-15-incident-fix\.md:2: invalid-id: .*YYYY-MM-DD- date/.test(l)),
    check.stdout
  );
  assert.match(runInFixture(dir, ['propose', '2024-01-15-incident-fix']).stderr, /not a valid OpenSpec change name/);
  const next = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.ok(next.notProposable.some((x) => x.id === '2024-01-15-incident-fix'), JSON.stringify(next));
});

test('orphan changes outside the repo and changes named after milestones are reported', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  const storeDir = makeTempDir(t, 'openspec-store-');
  const changesHome = path.join(storeDir, 'openspec', 'changes');
  fs.mkdirSync(path.join(changesHome, 'stray'), { recursive: true });
  fs.mkdirSync(path.join(changesHome, 'v1'), { recursive: true });
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_HOME: changesHome, OPENSPEC_MOCK_STATUS: undefined, OPENSPEC_MOCK_ROOT: undefined });
  writeConfig(dir, { milestones: ['v1'], wip_limit: 5 });
  writeItem(dir, { id: 'a' });
  writeItem(dir, { id: 'v1', needs: ['a'], milestoneOnly: true });

  const res = executeCli(['check'], dir);
  assert.equal(res.exitCode, 1);
  const lines = res.stdout.split('\n');
  assert.ok(
    lines.includes(
      "roadmap/config.yaml:1: orphan-change: open change 'stray' has no matching roadmap item (listed by the openspec CLI outside openspec/changes; see openspec status --change stray)"
    ),
    res.stdout
  );
  assert.ok(
    lines.some((l) => l.startsWith("roadmap/config.yaml:1: orphan-change: open change 'v1' is named after milestone 'v1'")),
    res.stdout
  );
  const next = JSON.parse(executeCli(['next', '--json'], dir).stdout);
  assert.equal(next.wip.count, 2);
  assert.deepEqual(next.active, [
    { id: 'stray', state: 'orphan' },
    { id: 'v1', state: 'orphan' },
  ]);
});

test('status and next JSON carry the board groups, milestone progress, and active items', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['ms'], wip_limit: 1 });
  writeItem(dir, { id: 'busy' });
  writeItem(dir, { id: 'free' });
  writeItem(dir, { id: 'later', needs: ['free'] });
  writeItem(dir, { id: 'ms', needs: ['busy', 'free'], milestoneOnly: true });
  addActiveChange(dir, 'busy');

  const status = JSON.parse(runInFixture(dir, ['status', '--json']).stdout);
  assert.deepEqual(status.groups, {
    applying: [],
    proposed: ['busy'],
    ready: ['free'],
    blocked: ['later'],
    idea: [],
    parked: [],
    done: [],
    dropped: [],
  });
  assert.deepEqual(status.milestones, [{ id: 'ms', title: 'Title for ms', state: 'ready', doneNeeds: 0, totalNeeds: 2 }]);
  assert.deepEqual(status.active, [{ id: 'busy', state: 'proposed' }]);
  assert.equal(status.openspec.source, 'filesystem');

  const next = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(next.wip.reached, true);
  assert.equal(next.suggested, null);
  assert.deepEqual(next.active, [{ id: 'busy', state: 'proposed' }]);
});

test('an OpenSpec root error is surfaced: read-only commands warn, propose and prune refuse', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_ROOT: 'missing', OPENSPEC_MOCK_HOME: undefined });
  writeConfig(dir, { on_done: 'delete' });
  writeItem(dir, { id: 'solo' });

  for (const args of [['status'], ['status', '--json'], ['next'], ['check']]) {
    const res = executeCli(args, dir);
    assert.match(res.stderr, /^Warning: openspec could not resolve this repository's OpenSpec root \(No OpenSpec root found/, args.join(' '));
    assert.match(res.stderr, /Fix: Run openspec init/);
  }
  const propose = executeCli(['propose', 'solo'], dir);
  assert.equal(propose.exitCode, 1);
  assert.match(propose.stderr, /^Refused: openspec cannot resolve this repository's OpenSpec root/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'solo')), false);
  const prune = executeCli(['prune'], dir);
  assert.equal(prune.exitCode, 1);
  assert.match(prune.stderr, /^Refused: openspec cannot resolve/);

  // Without the openspec CLI at all, the fallback is announced too.
  const emptyBin = makeTempDir(t, 'empty-bin-');
  withEnv(t, { PATH: emptyBin });
  assert.match(executeCli(['status'], dir).stderr, /^Warning: openspec CLI not found on PATH \(set ROADMAP_OPENSPEC_BIN .*\); only repo-local changes/);
  // The explicit test switch stays quiet.
  assert.equal(runInFixture(dir, ['status']).stderr, '');
});

test('propose refuses when OpenSpec reports no root for creating a change', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_ROOT: 'create-only', OPENSPEC_MOCK_HOME: undefined });
  writeItem(dir, { id: 'solo' });
  const res = executeCli(['propose', 'solo'], dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /^Refused: no OpenSpec root was found for this repository/);
  assert.match(res.stderr, /run `openspec init`/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'solo')), false);
  assert.doesNotMatch(fs.readFileSync(path.join(dir, 'roadmap', 'solo.md'), 'utf8'), /proposed_on/);
});

test('propose honors change.create lifecycle: error refuses, before needs --force, completed defers proposal.md', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, { OPENSPEC_MOCK_HOME: undefined, OPENSPEC_MOCK_ROOT: undefined, ROADMAP_TODAY: '2026-12-08' });
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'one' });
  writeItem(dir, { id: 'two' });

  withEnv(t, { OPENSPEC_MOCK_LIFECYCLE: 'error' });
  const err = executeCli(['propose', 'one'], dir);
  assert.equal(err.exitCode, 1);
  assert.match(err.stderr, /^Refused: the OpenSpec lifecycle config is invalid/);
  assert.match(err.stderr, /mode is required/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'one')), false);

  withEnv(t, { OPENSPEC_MOCK_LIFECYCLE: 'before' });
  const before = executeCli(['propose', 'one'], dir);
  assert.equal(before.exitCode, 1);
  assert.match(before.stderr, /change\.create\.before lifecycle actions/);
  assert.match(before.stderr, /make-branch \(auto\): Run make-branch/);
  assert.match(before.stderr, /^    Description: Why make-branch matters\.$/m);
  assert.match(before.stderr, /re-run: propose one --force/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'one')), false);
  const forced = executeCli(['propose', 'one', '--force'], dir);
  assert.equal(forced.exitCode, 0, forced.stderr);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'one', 'proposal.md')), true);

  withEnv(t, { OPENSPEC_MOCK_LIFECYCLE: 'completed' });
  const completed = executeCli(['propose', 'two'], dir);
  assert.equal(completed.exitCode, 0, completed.stderr);
  assert.match(completed.stdout, /proposal\.md was NOT written yet/);
  assert.match(completed.stdout, /link-ticket \(auto\)/);
  assert.match(completed.stdout, /^    Description: Why link-ticket matters\.$/m);
  assert.match(completed.stdout, /write proposal\.md to openspec\/changes\/two\/proposal\.md from 'roadmap\.mjs seed two'/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'two')), true);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'two', 'proposal.md')), false);
  assert.match(fs.readFileSync(path.join(dir, 'roadmap', 'two.md'), 'utf8'), /^proposed_on: 2026-12-08$/m);
});

test('propose uses the path from `openspec new change --json` when status names none', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  const storeDir = makeTempDir(t, 'openspec-store-');
  const changesHome = path.join(storeDir, 'changes');
  fs.mkdirSync(changesHome, { recursive: true });
  installMockOpenspec(t, binDir);
  withEnv(t, {
    OPENSPEC_MOCK_HOME: changesHome,
    OPENSPEC_MOCK_STATUS: 'none',
    OPENSPEC_MOCK_ROOT: undefined,
    OPENSPEC_MOCK_LIFECYCLE: undefined,
    ROADMAP_TODAY: '2026-12-08',
  });
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'stored' });
  writeItem(dir, { id: 'lost' });

  const ok = executeCli(['propose', 'stored'], dir);
  assert.equal(ok.exitCode, 0, ok.stderr);
  assert.equal(fs.existsSync(path.join(changesHome, 'stored', 'proposal.md')), true);

  // A CLI without --json on `new change` is retried without it; with no path
  // anywhere and no repo-local folder, propose says it cannot tell where the change is.
  withEnv(t, { OPENSPEC_MOCK_NEW_JSON: 'unsupported' });
  const lost = executeCli(['propose', 'lost'], dir);
  assert.equal(lost.exitCode, 1);
  assert.equal(fs.existsSync(path.join(changesHome, 'lost')), true, 'the retry created the change');
  assert.match(lost.stderr, /^OpenSpec change 'lost' WAS created, but its location could not be determined/);
  assert.match(lost.stderr, /openspec status --change lost/);
  assert.match(lost.stderr, /proposed_on: 2026-12-08 is already stamped in roadmap\/lost\.md/);
  assert.doesNotMatch(lost.stderr, /change folder: openspec\/changes\/lost/);
});

test('propose reports a failed proposed_on stamp separately from a failed proposal write', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  writeItem(dir, { id: 'stampless' });
  withEnv(t, {
    OPENSPEC_MOCK_HOME: undefined,
    OPENSPEC_MOCK_STATUS: undefined,
    OPENSPEC_MOCK_ROOT: undefined,
    OPENSPEC_MOCK_LIFECYCLE: undefined,
    OPENSPEC_MOCK_BREAK_ITEM: path.join(dir, 'roadmap', 'stampless.md'),
    ROADMAP_TODAY: '2026-12-08',
  });
  const res = executeCli(['propose', 'stampless'], dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /^OpenSpec change 'stampless' WAS created and proposal\.md written to openspec\/changes\/stampless\/proposal\.md,/);
  assert.match(res.stderr, /Add 'proposed_on: 2026-12-08' to the item front matter by hand/);
  assert.match(res.stderr, /Do not rewrite proposal\.md or re-run propose/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'stampless', 'proposal.md')), true);
});

test('every check rule the script emits is documented in references/item-format.md', () => {
  const script = fs.readFileSync(path.join(SKILL_DIR, 'scripts', 'roadmap.mjs'), 'utf8');
  const doc = fs.readFileSync(path.join(SKILL_DIR, 'references', 'item-format.md'), 'utf8');
  const rules = new Set([...script.matchAll(/rule: '([a-z-]+)'/g)].map((m) => m[1]));
  assert.ok(rules.has('invalid-frontmatter') && rules.has('invalid-proposed-on'));
  for (const rule of rules) {
    assert.match(doc, new RegExp(`^\\| \`${rule}\` \\|`, 'm'), `rule ${rule} missing from the gate-rules table`);
  }
});

test('proposed_on is never compared with the local clock or the archive date (no time-zone dependence)', (t) => {
  withEnv(t, { ROADMAP_TODAY: '2026-12-08' });
  const dir = makeFixtureRepo(t);
  // Stamped east of the archiver: archive dated one day before the stamp.
  writeItem(dir, { id: 'foo', proposedOn: '2026-12-09' });
  addArchive(dir, '2026-12-08-foo');
  writeItem(dir, { id: 'bar', proposedOn: '2026-12-10' });

  const byId = statusById(dir);
  assert.equal(byId.foo.state, 'done');
  assert.equal(byId.foo.archivedIdReuse, null);
  assert.equal(byId.bar.state, 'ready');
  const check = runInFixture(dir, ['check']);
  assert.equal(check.exitCode, 0, check.stdout);
});

test('a bare --schema is an error, never a silent default-schema propose', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'x' });
  for (const args of [['propose', 'x', '--schema'], ['propose', 'x', '--schema', '--force'], ['propose', 'x', '--schema=']]) {
    const res = runInFixture(dir, args);
    assert.equal(res.exitCode, 1, args.join(' '));
    assert.equal(res.stderr, 'Error: --schema requires a name.');
  }
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'x')), false);
  assert.doesNotMatch(fs.readFileSync(path.join(dir, 'roadmap', 'x.md'), 'utf8'), /proposed_on/);
});

test('invalid-config reports non-string wip_count and on_done instead of silently using defaults', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_count: '1', on_done: 'true' });
  writeItem(dir, { id: 'fine' });
  const res = checkLines(dir);
  assert.equal(res.exitCode, 1);
  assert.ok(
    res.lines.includes("roadmap/config.yaml:4: invalid-config: wip_count must be 'proposed+applying' or 'applying' (got '1')"),
    res.stdout
  );
  assert.ok(res.lines.some((l) => /^roadmap\/config\.yaml:\d+: invalid-config: on_done must be 'keep' or 'delete' \(got 'true'\)$/.test(l)), res.stdout);
  assert.equal(res.lines.length, 2, res.stdout);
});

test('ids longer than 200 characters are invalid change names', (t) => {
  const long = `a${'-b'.repeat(100)}`;
  assert.equal(long.length, 201);
  assert.equal(isValidChangeName(long), false);
  assert.equal(isValidChangeName(long.slice(0, 199)), true);
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: long }, 'long.md');
  const check = checkLines(dir);
  assert.ok(check.lines.some((l) => /^roadmap\/long\.md:2: invalid-id: .*at most 200 characters/.test(l)), check.stdout);
  assert.match(runInFixture(dir, ['propose', long]).stderr, /not a valid OpenSpec change name/);
});

test('a folder OpenSpec lists as a nested-change wrapper takes no WIP slot and is reported', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, {
    OPENSPEC_MOCK_HOME: undefined,
    OPENSPEC_MOCK_STATUS: undefined,
    OPENSPEC_MOCK_ROOT: undefined,
    OPENSPEC_MOCK_NESTED: 'mobile',
  });
  writeConfig(dir, { wip_limit: 1 });
  writeItem(dir, { id: 'a' });
  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'mobile', 'inner'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'openspec', 'changes', 'mobile', 'inner', 'proposal.md'), '# x\n', 'utf8');

  const next = JSON.parse(executeCli(['next', '--json'], dir).stdout);
  assert.equal(next.wip.count, 0);
  assert.deepEqual(next.active, []);
  assert.equal(next.suggested.id, 'a');

  const res = executeCli(['check'], dir);
  assert.equal(res.exitCode, 1);
  const lines = res.stdout.split('\n');
  assert.equal(lines.length, 1, res.stdout);
  assert.match(lines[0], /^openspec\/changes\/mobile:1: nested-change-directory: 'mobile' is not a change: .*\(openspec: mobile is not a change: it contains mobile\/inner\.\)$/);
});

test('propose does not stamp proposed_on when openspec new change fails', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-mock-bin-');
  installMockOpenspec(t, binDir);
  withEnv(t, {
    OPENSPEC_MOCK_HOME: undefined,
    OPENSPEC_MOCK_STATUS: undefined,
    OPENSPEC_MOCK_ROOT: undefined,
    OPENSPEC_MOCK_LIFECYCLE: undefined,
    OPENSPEC_MOCK_NEW_FAIL: '1',
    ROADMAP_TODAY: '2026-12-08',
  });
  writeItem(dir, { id: 'unborn' });
  const res = executeCli(['propose', 'unborn'], dir);
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /^openspec new change failed: .*mock refused to create the change/);
  assert.doesNotMatch(fs.readFileSync(path.join(dir, 'roadmap', 'unborn.md'), 'utf8'), /proposed_on/);
  assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'unborn')), false);
});

// Tracker links

test('link: a ticket key, a URL, or a list of them is parsed, shown and seeded', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'one', extra: ['link: LIN-123'] });
  writeItem(dir, {
    id: 'many',
    needs: ['one'],
    extra: ['link:', '  - https://github.com/acme/app/issues/12', '  - "#13"', '  - acme/app#14'],
  });
  writeItem(dir, { id: 'none' });

  const byId = statusById(dir);
  assert.deepEqual(byId.one.links, ['LIN-123']);
  assert.deepEqual(byId.many.links, ['https://github.com/acme/app/issues/12', '#13', 'acme/app#14']);
  assert.deepEqual(byId.none.links, []);
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);

  const board = runInFixture(dir, ['status']).stdout;
  assert.match(board, /one: .*link:LIN-123/);

  const next = runInFixture(dir, ['next']);
  assert.match(next.stdout, /^Tracker: LIN-123$/m);
  assert.deepEqual(JSON.parse(runInFixture(dir, ['next', '--json']).stdout).suggested.links, ['LIN-123']);

  const seed = JSON.parse(runInFixture(dir, ['seed', 'one', '--json']).stdout);
  assert.deepEqual(seed.links, ['LIN-123']);
  assert.match(seed.proposal, /## Why\n\nProblem statement\.\n\nTracker: LIN-123\n\n## What Changes/);
  const plain = JSON.parse(runInFixture(dir, ['seed', 'none', '--json']).stdout);
  assert.doesNotMatch(plain.proposal, /Tracker:/);
});

test('link: block-list URLs are strings, not key/value pairs', () => {
  const { data } = parseYamlWithLines('link:\n  - https://linear.app/acme/issue/LIN-1#top\n  - key: value\n');
  assert.deepEqual(data.link, ['https://linear.app/acme/issue/LIN-1#top', { key: 'value' }]);
  const flow = parseYamlWithLines('link: [https://x.example/a, "#2"]\n').data;
  assert.deepEqual(flow.link, ['https://x.example/a', '#2']);
});

test('link: check reports empty, unquoted-#, whitespace and non-string links as invalid-link', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'hash', extra: ['link: #12'] });
  writeItem(dir, { id: 'empty-list', extra: ['link: []'] });
  writeItem(dir, { id: 'spaces', extra: ['link: "LIN 1"'] });
  writeItem(dir, { id: 'obj', extra: ['link:', '  - key: value'] });
  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  const at = (id, needle) => `roadmap/${id}.md:${fileLineOf(dir, id, needle)}: invalid-link: `;
  assert.ok(check.lines.some((l) => l.startsWith(at('hash', 'link:')) && l.includes('"#12"')), check.stdout);
  assert.ok(check.lines.some((l) => l.startsWith(at('empty-list', 'link:'))), check.stdout);
  assert.ok(check.lines.some((l) => l.startsWith(at('spaces', 'link:')) && l.includes('whitespace')), check.stdout);
  assert.ok(check.lines.some((l) => l.startsWith(at('obj', '  - key')) && l.includes('ticket key or URL')), check.stdout);
  // Invalid links never block other work.
  assert.equal(statusById(dir).hash.state, 'ready');
  assert.deepEqual(parseLinks({}), { links: [], linkProblems: [] });
});

test('link: the HTML board links only http(s) URLs and escapes everything', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, {
    id: 'web',
    extra: ['link:', '  - https://example.com/t?a=1&b="x"', '  - javascript:alert(1)', '  - LIN-9'],
  });
  const html = runInFixture(dir, ['status', '--format', 'html']).stdout;
  assert.match(html, /<a href="https:\/\/example\.com\/t\?a=1&amp;b=&quot;x&quot;" rel="noopener noreferrer">/);
  assert.doesNotMatch(html, /href="javascript:/);
  assert.match(html, /javascript:alert\(1\)/);
  assert.match(html, /LIN-9/);
  const item = parseItemContent(fs.readFileSync(path.join(dir, 'roadmap', 'web.md'), 'utf8'), 'roadmap/web.md').item;
  assert.equal(buildSeed(item).links.length, 3);
});

// import, needs, mermaid, spec overlap, unshaped ideas

function writePlan(t, plan) {
  const dir = makeTempDir(t, 'openspec-roadmap-plan-');
  const file = path.join(dir, 'plan.json');
  fs.writeFileSync(file, typeof plan === 'string' ? plan : JSON.stringify(plan), 'utf8');
  return file;
}

const SKELETON = {
  milestones: [{ id: 'mvp', title: 'Bookable MVP', outcome: 'A guest can book a room.', needs: ['book-room'] }],
  items: [
    { id: 'rooms', title: 'Room catalogue', state: 'ready', why: 'Guests pick rooms.', outcome: '- List rooms', proof: '- e2e lists rooms', size: 's', link: 'LIN-1' },
    { id: 'book-room', title: 'Book a room', needs: ['rooms'], why: 'Core flow.', link: ['#4', 'https://x.example/t,1'] },
  ],
  inbox: ['Loyalty points'],
};

test('import --dry-run validates and writes nothing; import writes items, milestones, inbox', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  const plan = writePlan(t, SKELETON);
  const before = fs.readdirSync(path.join(dir, 'roadmap')).sort();

  const dry = runInFixture(dir, ['import', plan, '--dry-run']);
  assert.equal(dry.exitCode, 0, dry.stderr);
  assert.match(dry.stdout, /milestone roadmap\/mvp\.md/);
  assert.match(dry.stdout, /milestones \+= mvp/);
  assert.deepEqual(fs.readdirSync(path.join(dir, 'roadmap')).sort(), before);

  const res = runInFixture(dir, ['import', plan]);
  assert.equal(res.exitCode, 0, res.stderr);
  const byId = statusById(dir);
  assert.equal(byId.rooms.state, 'ready');
  assert.deepEqual(byId.rooms.links, ['LIN-1']);
  assert.equal(byId['book-room'].state, 'idea');
  assert.deepEqual(byId['book-room'].needs, ['rooms']);
  assert.deepEqual(byId['book-room'].links, ['#4', 'https://x.example/t,1']);
  assert.equal(byId.mvp.isMilestone, true);
  assert.match(fs.readFileSync(path.join(dir, 'roadmap', 'inbox.md'), 'utf8'), /^- Loyalty points$/m);
  assert.equal(runInFixture(dir, ['check']).exitCode, 0, runInFixture(dir, ['check']).stdout);
  // Other config keys survive the milestones rewrite.
  const cfg = fs.readFileSync(path.join(dir, 'roadmap', 'config.yaml'), 'utf8');
  assert.match(cfg, /^milestones: \[mvp\]$/m);
  assert.match(cfg, /^on_done: keep$/m);

  // Re-importing never overwrites.
  const again = runInFixture(dir, ['import', plan]);
  assert.equal(again.exitCode, 1);
  assert.match(again.stderr, /id 'rooms' already exists in roadmap\/rooms\.md/);
});

test('import refuses invalid plans and new check findings, writing nothing', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { tracks: ['core'] });
  writeItem(dir, { id: 'existing' });
  addArchive(dir, '2025-01-01-old-login');
  const cases = [
    [{ items: [{ id: 'a', title: 'A', state: 'ready', why: 'w' }] }, /a "ready" item needs a concrete "outcome"/],
    [{ items: [{ id: 'a', title: 'A', state: 'parked' }] }, /"state" must be "idea" or "ready"/],
    [{ items: [{ id: 'a', title: 'A', need: ['x'] }] }, /unknown key "need"/],
    [{ items: [{ id: 'a', title: 'A' }, { id: 'a', title: 'A2' }] }, /'a' appears more than once/],
    [{ milestones: [{ id: 'm', title: 'M', outcome: 'o', needs: [] }] }, /"needs" must be a non-empty list/],
    [{ items: [{ id: 'a', title: 'A', needs: ['ghost'] }] }, /unknown-need: needs unknown item id 'ghost'/],
    [{ items: [{ id: 'a', title: 'A', needs: ['b'] }, { id: 'b', title: 'B', needs: ['a'] }] }, /dependency-cycle/],
    [{ items: [{ id: 'Bad_Id', title: 'A' }] }, /invalid-id/],
    [{ items: [{ id: 'a', title: 'A', track: 'nope' }] }, /invalid-track/],
    [{ items: [{ id: 'old-login', title: 'Login again' }] }, /archived-id-reuse/],
    [{ items: [{ id: 'existing', title: 'Again' }] }, /already exists/],
    [{ tasks: [] }, /unknown top-level key "tasks"/],
  ];
  const before = fs.readdirSync(path.join(dir, 'roadmap')).sort();
  for (const [plan, pattern] of cases) {
    const res = runInFixture(dir, ['import', writePlan(t, plan)]);
    assert.equal(res.exitCode, 1, JSON.stringify(plan));
    assert.match(res.stderr, /^Refused: the plan is not valid; nothing was written\./);
    assert.match(res.stderr, pattern, JSON.stringify(plan));
  }
  assert.deepEqual(fs.readdirSync(path.join(dir, 'roadmap')).sort(), before);
  const bad = runInFixture(dir, ['import', writePlan(t, '{not json')]);
  assert.equal(bad.exitCode, 1);
  assert.match(bad.stderr, /cannot read plan/);
});

test('import: needs on existing and archived ids work; a configured milestone without a file is not listed twice', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['beta'] });
  writeItem(dir, { id: 'base' });
  addArchive(dir, '2025-01-01-pruned-item');
  const plan = writePlan(t, {
    milestones: [{ id: 'beta', title: 'Beta', outcome: 'Usable beta.', needs: ['next-step'] }],
    items: [{ id: 'next-step', title: 'Next step', needs: ['base', 'pruned-item'] }],
  });
  const res = runInFixture(dir, ['import', plan]);
  assert.equal(res.exitCode, 0, res.stderr);
  assert.doesNotMatch(res.stdout, /milestones \+=/);
  assert.match(fs.readFileSync(path.join(dir, 'roadmap', 'config.yaml'), 'utf8'), /^milestones: \[beta\]$/m);
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);
});

test('renderItemFile output parses back to the same item', () => {
  const entry = {
    id: 'tricky',
    title: 'Fix: the "thing" # now',
    track: 'core',
    needs: ['a', 'b'],
    size: 'm',
    state: 'ready',
    link: ['#12', 'https://x.example/a,b'],
    why: 'Because.',
    outcome: '- Done',
    proof: '- Test',
    openQuestions: '- None',
  };
  const { item } = parseItemContent(renderItemFile(entry), 'roadmap/tricky.md');
  assert.equal(item.title, entry.title);
  assert.deepEqual(item.needs, ['a', 'b']);
  assert.deepEqual(item.links, entry.link);
  assert.equal(item.sections.openQuestions, '- None');
  assert.equal(formatYamlValue(['a', 'x,y', 'null']), '[a, "x,y", "null"]');
});

test('needs --add/--remove edits dependencies and refuses cycles, self, unknown ids, and emptying a milestone', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['ms'] });
  writeItem(dir, { id: 'a' });
  writeItem(dir, { id: 'b', needs: ['a'] });
  writeItem(dir, { id: 'c' });
  writeItem(dir, { id: 'ms', needs: ['b'], milestoneOnly: true });
  addArchive(dir, '2025-01-01-gone');

  const ok = runInFixture(dir, ['needs', 'c', '--add', 'a,gone']);
  assert.equal(ok.exitCode, 0, ok.stderr);
  assert.deepEqual(statusById(dir).c.needs, ['a', 'gone']);
  assert.equal(runInFixture(dir, ['needs', 'c', '--remove', 'gone']).exitCode, 0);
  assert.deepEqual(statusById(dir).c.needs, ['a']);
  assert.equal(runInFixture(dir, ['needs', 'ms', '--add', 'c']).exitCode, 0);
  assert.deepEqual(statusById(dir).ms.needs, ['b', 'c']);

  const refusals = [
    [['needs', 'a', '--add', 'b'], /dependency cycle: a -> b -> a/],
    [['needs', 'a', '--add', 'a'], /cannot need itself/],
    [['needs', 'a', '--add', 'ghost'], /unknown item id 'ghost'/],
    [['needs', 'b', '--add', 'a'], /already needs 'a'/],
    [['needs', 'b', '--remove', 'c'], /does not need 'c'/],
    [['needs', 'ms', '--remove', 'b,c'], /must keep at least one need/],
    [['needs', 'ghost', '--add', 'a'], /Unknown roadmap item 'ghost'/],
    [['needs', 'a'], /^Usage: roadmap\.mjs needs/],
    [['needs', 'a', '--add'], /^Usage: roadmap\.mjs needs/],
  ];
  for (const [args, pattern] of refusals) {
    const res = runInFixture(dir, args);
    assert.equal(res.exitCode, 1, args.join(' '));
    assert.match(res.stderr, pattern, args.join(' '));
  }
  assert.equal(runInFixture(dir, ['check']).exitCode, 0);
});

test('status --format mermaid draws needs as edges and leaves dropped items out', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { milestones: ['ms'] });
  writeItem(dir, { id: 'a', title: 'Say "hi" <now>' });
  writeItem(dir, { id: 'b', needs: ['a'], state: 'idea' });
  writeItem(dir, { id: 'x', state: 'dropped', reason: 'no' });
  writeItem(dir, { id: 'ms', needs: ['b'], milestoneOnly: true });
  const res = runInFixture(dir, ['status', '--format', 'mermaid']);
  assert.equal(res.exitCode, 0);
  const out = res.stdout;
  assert.match(out, /^flowchart LR/);
  const node = (id) => out.match(new RegExp(`^  (n\\d+)[\\[(].*"${id}: `, 'm'))[1];
  assert.match(out, /a: Say #quot;hi#quot; #lt;now#gt;/);
  assert.match(out, new RegExp(`^  ${node('a')} --> ${node('b')}$`, 'm'));
  assert.match(out, new RegExp(`^  ${node('b')} --> ${node('ms')}$`, 'm'));
  assert.match(out, /\(\["ms: .*"\]\):::milestone/);
  assert.match(out, /"a: .*"\]:::frontier/);
  assert.match(out, /"b: .*"\]:::idea/);
  assert.doesNotMatch(out, /x: /);
});

test('status reports active changes that modify the same spec capability', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 3 });
  for (const id of ['one', 'two', 'three']) {
    writeItem(dir, { id, proposedOn: '2026-12-01' });
    addActiveChange(dir, id);
  }
  const mk = (id, cap) => fs.mkdirSync(path.join(dir, 'openspec', 'changes', id, 'specs', cap), { recursive: true });
  mk('one', 'auth');
  mk('two', 'auth');
  mk('two', 'billing');
  mk('three', 'billing');
  mk('three', 'search');
  const text = runInFixture(dir, ['status']).stdout;
  assert.match(text, /Spec overlap between active changes/);
  assert.match(text, /- one and two both modify spec 'auth'/);
  assert.match(text, /- three and two both modify spec 'billing'/);
  const json = JSON.parse(runInFixture(dir, ['status', '--json']).stdout);
  assert.deepEqual(json.specOverlaps, [
    { changes: ['one', 'two'], capabilities: ['auth'], touches: [] },
    { changes: ['three', 'two'], capabilities: ['billing'], touches: [] },
  ]);
  fs.rmSync(path.join(dir, 'openspec', 'changes', 'one', 'specs'), { recursive: true });
  fs.rmSync(path.join(dir, 'openspec', 'changes', 'three', 'specs'), { recursive: true });
  assert.doesNotMatch(runInFixture(dir, ['status']).stdout, /Spec overlap/);
});

test('next says when its ranking leans on unshaped ideas', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'base' });
  writeItem(dir, { id: 'idea-1', needs: ['base'], state: 'idea' });
  writeItem(dir, { id: 'ready-1', needs: ['base'] });
  const next = runInFixture(dir, ['next']);
  assert.match(next.stdout, /Remaining work items unblocked: 2 \(1 still unshaped ideas/);
  const json = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(json.suggested.metrics.unblocksIdeas, 1);
});

// Review fixes: import edge cases, quoting, comment-safe rewrites, Mermaid, HTML overlaps

test('import refuses ids that would be skipped as non-item files (readme, inbox)', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  fs.rmSync(path.join(dir, 'roadmap', 'inbox.md'), { force: true });
  for (const id of ['readme', 'inbox']) {
    const res = runInFixture(dir, ['import', writePlan(t, { items: [{ id, title: 'X' }] })]);
    assert.equal(res.exitCode, 1, id);
    assert.match(res.stderr, new RegExp(`id '${id}' would be written as roadmap/${id}\\.md, which the roadmap skips`));
  }
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'readme.md')), false);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'inbox.md')), false);
});

test('import creates a missing items_dir and rolls back item files when a write fails', (t) => {
  const dir = makeFixtureRepo(t);
  fs.writeFileSync(path.join(dir, 'roadmap', 'config.yaml'), 'items_dir: roadmap/items\nmilestones: []\n', 'utf8');
  const ok = runInFixture(dir, ['import', writePlan(t, { items: [{ id: 'a', title: 'A' }] })]);
  assert.equal(ok.exitCode, 0, ok.stderr);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'items', 'a.md')), true);

  // A plan file of the same name appearing between validation and write: simulate
  // by making the second target a directory, so its 'wx' write fails.
  const plan = writePlan(t, { items: [{ id: 'b', title: 'B' }, { id: 'c', title: 'C' }], inbox: ['later'] });
  const realMkdir = fs.mkdirSync;
  t.mock.method(fs, 'mkdirSync', (p, opts) => {
    const r = realMkdir(p, opts);
    if (String(p).endsWith(path.join('roadmap', 'items')) && !fs.existsSync(path.join(dir, 'roadmap', 'items', 'c.md'))) {
      realMkdir(path.join(dir, 'roadmap', 'items', 'c.md'));
    }
    return r;
  });
  const res = runInFixture(dir, ['import', plan]);
  t.mock.restoreAll();
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /writing the plan failed .*the files written so far were removed/);
  assert.equal(fs.existsSync(path.join(dir, 'roadmap', 'items', 'b.md')), false);
  const inboxPath = path.join(dir, 'roadmap', 'inbox.md');
  assert.ok(!fs.existsSync(inboxPath) || !/later/.test(fs.readFileSync(inboxPath, 'utf8')));
});

test('import refuses "## " heading lines inside text fields', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  const res = runInFixture(dir, [
    'import',
    writePlan(t, { items: [{ id: 'a', title: 'A', why: 'Core.\n\n## Outcome\n\nsneaky', outcome: 'real' }] }),
  ]);
  assert.equal(res.exitCode, 1);
  assert.match(res.stderr, /"why" must not contain a '## ' heading line/);
  const ok = runInFixture(dir, ['import', writePlan(t, { items: [{ id: 'b', title: 'B', why: 'Intro\n\n### Detail\n\ntext' }] })]);
  assert.equal(ok.exitCode, 0, ok.stderr);
});

test('values with line separators, quotes and commas round-trip through front matter', () => {
  const entry = { id: 'x', title: 'a b c', link: ["it's", 'z', 'say"hi"', 'O\'Neil-1'] };
  const { item } = parseItemContent(renderItemFile(entry), 'roadmap/x.md');
  assert.equal(item.title, entry.title);
  assert.deepEqual(item.links, entry.link);
  assert.equal(formatYamlValue(["it's", 'z']), '["it\'s", z]');
});

test('needs and milestone rewrites drop the whole old block, including comment lines', (t) => {
  const dir = makeFixtureRepo(t);
  fs.writeFileSync(
    path.join(dir, 'roadmap', 'config.yaml'),
    ['milestones:', '# release order', '  - old', 'on_done: keep', ''].join('\n'),
    'utf8'
  );
  writeItem(dir, { id: 'old', needs: ['a'], milestoneOnly: true });
  writeItem(dir, { id: 'a' });
  writeItem(dir, { id: 'd', extra: [] });
  const file = path.join(dir, 'roadmap', 'd.md');
  fs.writeFileSync(
    file,
    fs.readFileSync(file, 'utf8').replace('needs: []', 'needs:\n  - a # first\n# a comment\n  - old'),
    'utf8'
  );
  assert.deepEqual(statusById(dir).d.needs, ['a', 'old']);
  assert.equal(runInFixture(dir, ['needs', 'd', '--remove', 'old']).exitCode, 0);
  const text = fs.readFileSync(file, 'utf8');
  assert.match(text, /^needs: \[a\]$/m);
  assert.doesNotMatch(text, /^\s+- old$/m);

  const res = runInFixture(dir, ['import', writePlan(t, { milestones: [{ id: 'm2', title: 'M2', outcome: 'o', needs: ['a'] }] })]);
  assert.equal(res.exitCode, 0, res.stderr);
  const cfg = fs.readFileSync(path.join(dir, 'roadmap', 'config.yaml'), 'utf8');
  assert.equal(cfg, 'milestones: [old, m2]\non_done: keep\n');
});

test('Mermaid labels escape # so titles like "#define;" stay literal', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'a', title: 'Use #define; and "q"' });
  const out = runInFixture(dir, ['status', '--format', 'mermaid']).stdout;
  assert.match(out, /a: Use #35;define; and #quot;q#quot;/);
});

test('the HTML board lists spec overlaps between active changes', (t) => {
  const dir = makeFixtureRepo(t);
  for (const id of ['one', 'two']) {
    writeItem(dir, { id, proposedOn: '2026-12-01' });
    addActiveChange(dir, id);
    fs.mkdirSync(path.join(dir, 'openspec', 'changes', id, 'specs', 'auth'), { recursive: true });
  }
  const html = runInFixture(dir, ['status', '--format', 'html']).stdout;
  assert.match(html, /<h2>Spec overlap between active changes<\/h2><ul><li>one and two both modify spec 'auth'<\/li>/);
});

// Windows: npm/pnpm .cmd shims cannot be run by execFileSync without a shell, so
// the resolver runs the shim's JS target with node instead.

function winFixture(t) {
  const root = makeTempDir(t, 'openspec-roadmap-win-');
  const mk = (rel, text = '') => {
    const p = path.join(root, rel);
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, text, 'utf8');
    return p;
  };
  return { root, mk };
}

const NPM_SHIM = [
  '@ECHO off',
  'GOTO start',
  ':find_dp0',
  'SET dp0=%~dp0',
  'EXIT /b',
  ':start',
  'SETLOCAL',
  'CALL :find_dp0',
  'IF EXIST "%dp0%\\node.exe" (',
  '  SET "_prog=%dp0%\\node.exe"',
  ') ELSE (',
  '  SET "_prog=node"',
  '  SET PATHEXT=%PATHEXT:;.JS;=;%',
  ')',
  'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\@fission-ai\\openspec\\bin\\openspec.js" %*',
  '',
].join('\r\n');

test('Windows: an npm .cmd shim on PATH resolves to node + bin/openspec.js (no shell)', (t) => {
  const { root, mk } = winFixture(t);
  const npmDir = path.join(root, 'npm');
  mk('npm/openspec', '#!/bin/sh\n'); // the sh shim npm also writes is ignored on Windows
  mk('npm/openspec.cmd', NPM_SHIM);
  const js = mk('npm/node_modules/@fission-ai/openspec/bin/openspec.js');
  const cmd = resolveOpenspecCommand({
    platform: 'win32',
    env: { Path: `C:\\Windows;${path.join(root, 'empty')};${npmDir}`, PATHEXT: '.COM;.EXE;.BAT;.CMD' },
    execPath: 'C:\\node\\node.exe',
  });
  assert.deepEqual(cmd, { file: 'C:\\node\\node.exe', prefix: [js] });
});

test('Windows: a pnpm-style %~dp0 shim with a relative target resolves too', (t) => {
  const { root, mk } = winFixture(t);
  mk('pnpm/openspec.cmd', '@SETLOCAL\r\n@"%~dp0\\..\\global\\5\\node_modules\\@fission-ai\\openspec\\bin\\openspec.js" %*\r\n');
  const js = mk('global/5/node_modules/@fission-ai/openspec/bin/openspec.js');
  const cmd = resolveOpenspecCommand({
    platform: 'win32',
    env: { PATH: path.join(root, 'pnpm') },
    execPath: 'node.exe',
  });
  assert.deepEqual(cmd, { file: 'node.exe', prefix: [js] });
});

test('Windows: unparseable shim falls back to the npm layout; .exe runs directly; nothing found is null', (t) => {
  const { root, mk } = winFixture(t);
  mk('a/openspec.cmd', '@echo something else\r\n');
  const js = mk('a/node_modules/@fission-ai/openspec/bin/openspec.js');
  assert.deepEqual(resolveOpenspecCommand({ platform: 'win32', env: { PATH: path.join(root, 'a') }, execPath: 'n' }), {
    file: 'n',
    prefix: [js],
  });

  const exe = mk('b/openspec.exe');
  assert.deepEqual(resolveOpenspecCommand({ platform: 'win32', env: { PATH: path.join(root, 'b') } }), {
    file: exe,
    prefix: [],
  });

  mk('c/openspec.cmd', '@echo broken\r\n'); // no target, no npm layout
  assert.equal(resolveOpenspecCommand({ platform: 'win32', env: { PATH: `${path.join(root, 'c')};${path.join(root, 'none')}` } }), null);
  assert.equal(resolveOpenspecCommand({ platform: 'win32', env: {} }), null);
});

test('ROADMAP_OPENSPEC_BIN overrides the lookup; non-Windows keeps plain PATH lookup', (t) => {
  const { root, mk } = winFixture(t);
  const js = mk('x/openspec.js');
  assert.deepEqual(resolveOpenspecCommand({ platform: 'linux', env: { ROADMAP_OPENSPEC_BIN: js }, execPath: 'node' }), {
    file: 'node',
    prefix: [js],
  });
  const shim = mk('y/openspec.cmd', NPM_SHIM);
  const target = mk('y/node_modules/@fission-ai/openspec/bin/openspec.js');
  assert.deepEqual(resolveOpenspecCommand({ platform: 'win32', env: { ROADMAP_OPENSPEC_BIN: shim }, execPath: 'node' }), {
    file: 'node',
    prefix: [target],
  });
  assert.equal(resolveOpenspecCommand({ platform: 'win32', env: { ROADMAP_OPENSPEC_BIN: path.join(root, 'missing.cmd') } }), null);
  assert.deepEqual(resolveOpenspecCommand({ platform: 'linux', env: {} }), { file: 'openspec', prefix: [] });
  assert.deepEqual(resolveOpenspecCommand({ platform: 'darwin', env: { PATH: '/usr/bin' } }), { file: 'openspec', prefix: [] });
});

test('the CLI really runs openspec as "node <bin/openspec.js>" (the Windows code path) end to end', (t) => {
  const dir = makeFixtureRepo(t);
  const binDir = makeTempDir(t, 'openspec-roadmap-jsbin-');
  installMockOpenspec(t, binDir);
  // Same mock, but as a .mjs entry run through node, never through PATH.
  const js = path.join(binDir, 'openspec-entry.mjs');
  fs.copyFileSync(path.join(binDir, 'openspec'), js);
  withEnv(t, { ROADMAP_OPENSPEC_BIN: js, PATH: '/nonexistent', ROADMAP_TODAY: '2026-12-08' });
  writeItem(dir, { id: 'via-node', title: 'Runs via node & friends | 100%' });
  const prev = process.env.ROADMAP_DISABLE_OPENSPEC_CLI;
  delete process.env.ROADMAP_DISABLE_OPENSPEC_CLI;
  try {
    const status = JSON.parse(executeCli(['status', '--json'], dir).stdout);
    assert.equal(status.openspec.source, 'cli-all');
    assert.equal(status.openspec.warning, null);
    const res = executeCli(['propose', 'via-node'], dir);
    assert.equal(res.exitCode, 0, res.stderr);
    assert.equal(fs.existsSync(path.join(dir, 'openspec', 'changes', 'via-node', 'proposal.md')), true);
    assert.equal(statusById(dir)['via-node'].state, 'proposed');
  } finally {
    if (prev === undefined) delete process.env.ROADMAP_DISABLE_OPENSPEC_CLI;
    else process.env.ROADMAP_DISABLE_OPENSPEC_CLI = prev;
  }
});

test('import accepts items for open changes while the WIP limit was already exceeded', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 1 });
  addActiveChange(dir, 'first-open');
  addActiveChange(dir, 'second-open');
  assert.match(checkLines(dir).stdout, /wip-limit: work in progress \(2\) exceeds wip_limit \(1\): first-open \(orphan\), second-open \(orphan\)/);

  // An item for an open change relabels it in the finding but adds no work in progress.
  const res = runInFixture(dir, ['import', writePlan(t, { items: [{ id: 'first-open', title: 'First' }, { id: 'later', title: 'Later', needs: ['first-open'] }] })]);
  assert.equal(res.exitCode, 0, res.stderr);
  const check = checkLines(dir);
  assert.match(check.stdout, /wip-limit: work in progress \(2\) exceeds wip_limit \(1\): first-open \(proposed\), second-open \(orphan\)/);
  assert.doesNotMatch(check.stdout, /orphan-change: open change 'first-open'/);
});

test('check reports an open change whose item still has needs that are not done', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'base-work' });
  writeItem(dir, { id: 'finished-work', proposedOn: '2026-12-01' });
  addArchive(dir, '2026-12-02-finished-work');
  writeItem(dir, { id: 'early-change', needs: ['finished-work', 'base-work'] });
  writeItem(dir, { id: 'free-change', needs: ['finished-work'] });
  addActiveChange(dir, 'early-change');
  addActiveChange(dir, 'free-change');

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  const needsLine = fileLineOf(dir, 'early-change', 'needs:');
  assert.ok(
    check.lines.some((l) =>
      l === `roadmap/early-change.md:${needsLine}: active-unmet-needs: open change 'early-change' needs 'base-work', which is not done; apply it after its needs, or remove the need if it does not hold`
    ),
    check.stdout
  );
  assert.equal(check.lines.filter((l) => l.includes('active-unmet-needs')).length, 1, check.stdout);
});

test('import writes an item for an open change ahead of its needs and reports it, without refusing', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'base-work' });
  addActiveChange(dir, 'early-change');
  const plan = writePlan(t, { items: [{ id: 'early-change', title: 'Early', needs: ['base-work'] }] });

  const dry = runInFixture(dir, ['import', plan, '--dry-run']);
  assert.equal(dry.exitCode, 0, dry.stderr);
  assert.match(dry.stdout, /Check will report \(open changes ahead of their needs\):\n {2}roadmap\/early-change\.md:\d+: active-unmet-needs: open change 'early-change' needs 'base-work'/);

  const res = runInFixture(dir, ['import', plan]);
  assert.equal(res.exitCode, 0, res.stderr);
  assert.ok(fs.existsSync(path.join(dir, 'roadmap', 'early-change.md')));
  assert.match(checkLines(dir).stdout, /active-unmet-needs: open change 'early-change' needs 'base-work'/);
});

test('status --format mermaid draws a need that is only an archived change as a done node', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  addArchive(dir, '2026-11-01-old-base');
  writeItem(dir, { id: 'next-step', needs: ['old-base'] });
  const out = runInFixture(dir, ['status', '--format', 'mermaid']).stdout;
  const done = out.match(/^ {2}(d\d+)\["old-base"\]:::done$/m);
  assert.ok(done, out);
  const item = out.match(/^ {2}(n\d+)\["next-step: /m)[1];
  assert.match(out, new RegExp(`^  ${done[1]} --> ${item}$`, 'm'));
});

const DIAGRAM_BEGIN = '<!-- roadmap-diagram:begin -->';
const DIAGRAM_END = '<!-- roadmap-diagram:end -->';

test('status --format mermaid --write replaces only the marked block, or appends or creates it', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  writeItem(dir, { id: 'a' });
  const readme = path.join(dir, 'roadmap', 'README.md');
  const graph = runInFixture(dir, ['status', '--format', 'mermaid']).stdout;
  const block = `${DIAGRAM_BEGIN}\n\`\`\`mermaid\n${graph}\n\`\`\`\n${DIAGRAM_END}`;

  const created = runInFixture(dir, ['status', '--format', 'mermaid', '--write', 'roadmap/README.md']);
  assert.equal(created.exitCode, 0, created.stderr);
  assert.equal(fs.readFileSync(readme, 'utf8'), `${block}\n`);

  fs.writeFileSync(readme, '# Roadmap\n\nIntro.\n', 'utf8');
  assert.equal(runInFixture(dir, ['status', '--format', 'mermaid', '--write', 'roadmap/README.md']).exitCode, 0);
  assert.equal(fs.readFileSync(readme, 'utf8'), `# Roadmap\n\nIntro.\n\n${block}\n`);

  fs.writeFileSync(readme, `# Roadmap\r\n\r\n${DIAGRAM_BEGIN}\r\nold\r\n${DIAGRAM_END}\r\n\r\nLegend.\r\n`, 'utf8');
  assert.equal(runInFixture(dir, ['status', '--format', 'mermaid', '--write', 'roadmap/README.md']).exitCode, 0);
  assert.equal(fs.readFileSync(readme, 'utf8'), `# Roadmap\r\n\r\n${block.replace(/\n/g, '\r\n')}\r\n\r\nLegend.\r\n`);
});

test('status --format mermaid --check passes on a current block and fails on a stale or missing one', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, {});
  writeItem(dir, { id: 'a' });
  const readme = path.join(dir, 'roadmap', 'README.md');
  const check = () => runInFixture(dir, ['status', '--format', 'mermaid', '--check', 'roadmap/README.md']);

  const missingFile = check();
  assert.equal(missingFile.exitCode, 1);
  assert.match(missingFile.stderr, /roadmap\/README\.md: .*status --format mermaid --write roadmap\/README\.md/);

  fs.writeFileSync(readme, '# Roadmap\n', 'utf8');
  const noMarkers = check();
  assert.equal(noMarkers.exitCode, 1);
  assert.match(noMarkers.stderr, /roadmap\/README\.md: no roadmap diagram block/);

  runInFixture(dir, ['status', '--format', 'mermaid', '--write', 'roadmap/README.md']);
  const current = check();
  assert.equal(current.exitCode, 0, current.stderr);
  fs.writeFileSync(readme, fs.readFileSync(readme, 'utf8').replace(/\n/g, '\r\n'), 'utf8');
  assert.equal(check().exitCode, 0, 'CRLF checkout of a current block is current');

  writeItem(dir, { id: 'b', needs: ['a'] });
  const stale = check();
  assert.equal(stale.exitCode, 1);
  assert.match(stale.stderr, /roadmap\/README\.md: the roadmap diagram is stale; run: .*status --format mermaid --write roadmap\/README\.md/);

  const bad = runInFixture(dir, ['status', '--write', 'roadmap/README.md']);
  assert.equal(bad.exitCode, 1);
  assert.match(bad.stderr, /--write and --check need --format mermaid/);
});

test('import stamps proposed_on on an item for an open change, so archiving it marks the item done', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 5 });
  addActiveChange(dir, 'open-work');
  fs.writeFileSync(path.join(dir, 'openspec', 'changes', 'open-work', '.openspec.yaml'), 'schema: spec-driven\ncreated: 2026-11-20\n', 'utf8');
  addActiveChange(dir, 'undated-work');
  const plan = writePlan(t, {
    items: [
      { id: 'open-work', title: 'Open' },
      { id: 'undated-work', title: 'Undated' },
      { id: 'new-idea', title: 'New' },
    ],
  });
  const prevToday = process.env.ROADMAP_TODAY;
  process.env.ROADMAP_TODAY = '2026-12-09';
  t.after(() => {
    if (prevToday === undefined) delete process.env.ROADMAP_TODAY;
    else process.env.ROADMAP_TODAY = prevToday;
  });

  const res = runInFixture(dir, ['import', plan]);
  assert.equal(res.exitCode, 0, res.stderr);
  const read = (id) => fs.readFileSync(path.join(dir, 'roadmap', `${id}.md`), 'utf8');
  assert.match(read('open-work'), /^proposed_on: 2026-11-20$/m);
  assert.match(read('undated-work'), /^proposed_on: 2026-12-09$/m);
  assert.doesNotMatch(read('new-idea'), /proposed_on/);

  fs.renameSync(path.join(dir, 'openspec', 'changes', 'open-work'), path.join(dir, 'openspec', 'changes', 'archive', '2026-12-09-open-work'));
  assert.equal(statusById(dir)['open-work'].state, 'done');
});

test('check reports an open change whose item has no proposed_on', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 5 });
  writeItem(dir, { id: 'hand-made' });
  addActiveChange(dir, 'hand-made');
  fs.writeFileSync(path.join(dir, 'openspec', 'changes', 'hand-made', '.openspec.yaml'), 'created: 2026-11-02\n', 'utf8');
  writeItem(dir, { id: 'stamped', proposedOn: '2026-11-03' });
  addActiveChange(dir, 'stamped');

  const check = checkLines(dir);
  assert.equal(check.exitCode, 1);
  const idLine = fileLineOf(dir, 'hand-made', 'id:');
  assert.ok(
    check.lines.includes(
      `roadmap/hand-made.md:${idLine}: unstamped-open-change: open change 'hand-made' has an item without proposed_on, so archiving it will not mark the item done; add proposed_on: 2026-11-02`
    ),
    check.stdout
  );
  assert.equal(check.lines.filter((l) => l.includes('unstamped-open-change')).length, 1, check.stdout);
});

// ---------------------------------------------------------------------------
// touches: declared areas (spec capabilities, modules) an item changes

test('touches is read from the front matter and check reports a malformed one', (t) => {
  const dir = makeFixtureRepo(t);
  writeItem(dir, { id: 'good', extra: ['touches: [conformance-gates, engine/rhi]'] });
  writeItem(dir, { id: 'spaced', extra: ['touches: [conformance gates]'] });
  writeItem(dir, { id: 'scalar', extra: ['touches: conformance-gates'] });
  const byId = statusById(dir);
  assert.deepEqual(byId.good.touches, ['conformance-gates', 'engine/rhi']);
  assert.deepEqual(byId.spaced.touches, []);
  const { exitCode, stdout } = checkLines(dir);
  assert.equal(exitCode, 1);
  assert.match(stdout, new RegExp(`roadmap/spaced\\.md:${fileLineOf(dir, 'spaced', 'touches:')}: invalid-touches: touches entry 'conformance gates' contains whitespace`));
  assert.match(stdout, /roadmap\/scalar\.md:\d+: invalid-touches: 'touches' must be a list/);
  assert.doesNotMatch(stdout, /good\.md:\d+: invalid-touches/);
});

test('status reports open changes whose declared touches overlap, beside spec deltas', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 3 });
  writeItem(dir, { id: 'one', proposedOn: '2026-12-01', extra: ['touches: [engine/rhi]'] });
  writeItem(dir, { id: 'two', proposedOn: '2026-12-01', extra: ['touches: [engine/rhi, auth]'] });
  writeItem(dir, { id: 'three', proposedOn: '2026-12-01' });
  for (const id of ['one', 'two', 'three']) addActiveChange(dir, id);
  fs.mkdirSync(path.join(dir, 'openspec', 'changes', 'three', 'specs', 'auth'), { recursive: true });
  const text = runInFixture(dir, ['status']).stdout;
  assert.match(text, /- one and two both touch 'engine\/rhi'/);
  assert.match(text, /- three and two both touch 'auth'/);
  const json = JSON.parse(runInFixture(dir, ['status', '--json']).stdout);
  assert.deepEqual(json.specOverlaps, [
    { changes: ['one', 'two'], capabilities: [], touches: ['engine/rhi'] },
    { changes: ['three', 'two'], capabilities: [], touches: ['auth'] },
  ]);
});

test('next prefers a ready item that shares no touch with an open change, and names the overlap', (t) => {
  const dir = makeFixtureRepo(t);
  writeConfig(dir, { wip_limit: 3 });
  writeItem(dir, { id: 'held', proposedOn: '2026-12-01', extra: ['touches: [conformance-gates]'] });
  addActiveChange(dir, 'held');
  writeItem(dir, { id: 'aaa-gates', extra: ['touches: [conformance-gates]'] });
  writeItem(dir, { id: 'bbb-free', extra: ['touches: [engine/rhi]'] });
  const json = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.equal(json.suggested.id, 'bbb-free');
  assert.deepEqual(json.suggested.touchOverlaps, []);
  assert.deepEqual(json.frontier.map((f) => f.id), ['bbb-free', 'aaa-gates']);

  fs.rmSync(path.join(dir, 'roadmap', 'bbb-free.md'));
  const only = runInFixture(dir, ['next']);
  assert.match(only.stdout, /Suggested next: aaa-gates/);
  assert.match(only.stdout, /Touches 'conformance-gates', which open change held also touches/);
  const onlyJson = JSON.parse(runInFixture(dir, ['next', '--json']).stdout);
  assert.deepEqual(onlyJson.suggested.touchOverlaps, [{ change: 'held', touches: ['conformance-gates'] }]);
});

test('import writes a declared touches and refuses a malformed one', (t) => {
  const dir = makeFixtureRepo(t);
  const ok = writePlan(t, { items: [{ id: 'gates', title: 'Gates', touches: ['conformance-gates'] }] });
  const res = runInFixture(dir, ['import', ok]);
  assert.equal(res.exitCode, 0, res.stderr);
  assert.deepEqual(statusById(dir).gates.touches, ['conformance-gates']);
  const bad = writePlan(t, { items: [{ id: 'spaced', title: 'Spaced', touches: ['two words'] }] });
  const refused = runInFixture(dir, ['import', bad]);
  assert.equal(refused.exitCode, 1);
  assert.match(refused.stderr, /"touches" must be a list of names without whitespace/);
});
