import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { promisify } from 'node:util';
import { executeOrder } from './order.mjs';

const ORDER = path.join(path.dirname(fileURLToPath(import.meta.url)), 'order.mjs');
// A missing binary keeps the tests off a globally installed OpenSpec CLI.
process.env.ROADMAP_OPENSPEC_BIN = path.join(os.tmpdir(), 'no-such-openspec');

const RUN_TIMEOUT_MS = 20_000;
const PARALLEL_TESTS = 4;
const exec = promisify(execFile);

function repo(t, items, { milestones = [], pins = '[]' } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'openspec-roadmap-order-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  fs.mkdirSync(path.join(dir, 'roadmap'));
  config(dir, { milestones, pins });
  for (const [id, needs, state] of items) item(dir, id, needs, state);
  return dir;
}

function config(dir, { milestones = [], pins = '[]', itemsDir = 'roadmap' }) {
  fs.writeFileSync(
    path.join(dir, 'roadmap', 'config.yaml'),
    `items_dir: ${itemsDir}\nmilestones: [${milestones.join(', ')}]\npins: ${pins}\n`
  );
}

function item(dir, id, needs = [], state = 'idea', { folder = 'roadmap', extra = '' } = {}) {
  fs.writeFileSync(
    path.join(dir, folder, `${id}.md`),
    `---\nid: ${id}\ntitle: ${id}\nneeds: [${needs.join(', ')}]\nstate: ${state}\n${extra}---\n\n## Why\n\nx\n`
  );
}

async function commit(dir) {
  const git = async (...a) => (await exec('git', a, { cwd: dir })).stdout.trim();
  if (!fs.existsSync(path.join(dir, '.git'))) await git('init', '-q');
  await git('add', '-A');
  await git('-c', 'user.email=t@example.invalid', '-c', 'user.name=T', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'x');
  return git('rev-parse', 'HEAD');
}

const run = (dir, ...args) => {
  const { exitCode, ...out } = executeOrder(['--repo', dir, ...args]);
  return { status: exitCode, ...out };
};

// As its own process, so that a hang ends: it resolves with status null.
const runProcess = (dir, ...args) => runScript(ORDER, '--repo', dir, ...args);
const runScript = (script, ...args) =>
  new Promise((resolve) => {
    const child = execFile(
      process.execPath,
      [script, ...args],
      { timeout: RUN_TIMEOUT_MS },
      (error, stdout, stderr) => resolve({ status: child.exitCode, stdout, stderr })
    );
  });
const json = (dir, ...args) => {
  const r = run(dir, '--json', ...args);
  assert.equal(r.status, 0, r.stderr);
  return JSON.parse(r.stdout);
};

// Each test has its own folder and waits for git, so they run side by side.
describe('order.mjs', { concurrency: PARALLEL_TESTS }, () => {
  test('a chokepoint names the one need through which most items wait, ideas included', async (t) => {
    // handle <- input <- jump, climb; handle <- a-preview
    const dir = repo(t, [
      ['handle'], ['input', ['handle']], ['jump', ['input']], ['climb', ['input']], ['a-preview', ['handle']],
    ]);
    const top = json(dir).chokepoints[0];
    assert.equal(top.id, 'handle');
    assert.equal(top.waiting, 4);
    assert.deepEqual(top.through, [
      { id: 'input', freed: 3 },
      { id: 'a-preview', freed: 1 },
    ]);
  });

  test('an edge frees nothing for items that also wait by another route', async (t) => {
    const dir = repo(t, [['base'], ['a', ['base']], ['b', ['base']], ['c', ['a', 'b']]]);
    const base = json(dir).chokepoints.find((c) => c.id === 'base');
    assert.equal(base.waiting, 3);
    assert.deepEqual(base.through, [{ id: 'a', freed: 1 }, { id: 'b', freed: 1 }]);
  });

  test('done, dropped and milestone items neither wait nor hold up; parked ones hold up', async (t) => {
    const dir = repo(
      t,
      [['old', [], 'dropped'], ['held', [], 'parked'], ['x', ['held']], ['gone', ['held'], 'dropped'], ['m1', ['x']]],
      { milestones: ['m1'] }
    );
    const out = json(dir);
    assert.deepEqual(out.chokepoints.map((c) => [c.id, c.waiting]), [['held', 1]]);
  });

  test('next: pins or what a blocked pin waits for, then ready items, then ideas by milestone and items waiting', async (t) => {
    const dir = repo(
      t,
      [
        ['lone'], ['popular'], ['p1', ['popular']], ['p2', ['popular']], ['p3', ['popular']],
        ['late'], ['early'], ['m1', ['early']], ['m2', ['late', 'early', 'go']],
        ['go', [], 'ready'], ['base'], ['pinned', ['base']], ['held', [], 'parked'],
      ],
      { milestones: ['m1', 'm2'], pins: '\n  - id: pinned\n    reason: "owner"' }
    );
    const out = json(dir);
    assert.deepEqual(
      out.next.map((n) => [n.id, n.state, n.milestone, n.pin]),
      [
        ['base', 'idea', null, 'pinned'], ['go', 'ready', 'm2', null], ['early', 'idea', 'm1', null],
        ['late', 'idea', 'm2', null], ['popular', 'idea', null, null], ['lone', 'idea', null, null],
      ]
    );
    assert.deepEqual(out.unplaced, ['lone']);
    assert.equal(out.ideas, 9);
  });

  test('next: a pin that can start is itself; ready items follow the longest chain, as in roadmap.mjs next', async (t) => {
    const dir = repo(
      t,
      [
        ['wide', [], 'ready'], ['w1', ['wide']], ['w2', ['wide']], ['w3', ['wide']], ['w4', ['wide']],
        ['long', [], 'ready'], ['l1', ['long']], ['l2', ['l1']], ['x'],
      ],
      { pins: '\n  - id: x\n    reason: "owner"' }
    );
    assert.deepEqual(json(dir).next.map((n) => n.id), ['x', 'long', 'wide']);
    assert.match(run(dir).stdout, /\n  x \[idea\] pinned, 0 waiting\n/);
  });

  test('next follows a pin through all its open needs, but not through a dropped one', async (t) => {
    const dir = repo(
      t,
      [['go', [], 'ready'], ['base'], ['mid', ['base']], ['pinned', ['mid', 'gone']], ['gone', ['side'], 'dropped'], ['side']],
      { pins: '\n  - id: pinned\n    reason: "owner"' }
    );
    assert.deepEqual(json(dir).next.map((n) => [n.id, n.pin]), [['base', 'pinned'], ['go', null], ['side', null]]);
    assert.match(run(dir).stdout, /\n  base \[idea\] for pin pinned, 2 waiting\n/);
  });

  test('several pins keep the order of the config; one with nothing to start is named', async (t) => {
    const pins = ['zeta', 'alpha', 'stuck', 'busy'].map((id) => `\n  - id: ${id}\n    reason: "owner"`).join('');
    const dir = repo(
      t,
      [['alpha'], ['zeta'], ['stuck', ['held', 'nope']], ['held', [], 'parked'], ['busy', [], 'ready']],
      { pins }
    );
    fs.mkdirSync(path.join(dir, 'openspec/changes/busy'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'openspec/changes/busy/proposal.md'), '# busy\n');
    const out = json(dir);
    assert.deepEqual(out.next.map((n) => n.id), ['zeta', 'alpha']);
    assert.deepEqual(out.idlePins, [
      { id: 'stuck', state: 'idea', openNeeds: ['held', 'nope'], blocker: null },
      { id: 'busy', state: 'proposed', openNeeds: [], blocker: null },
    ]);
    assert.match(run(dir).stdout, /\nPins with nothing to start: stuck \[idea\] <- held, nope; busy \[proposed\]\n/);
  });

  test('a pin whose work an earlier pin already lists is not idle', async (t) => {
    const pins = ['a', 'b'].map((id) => `\n  - id: ${id}\n    reason: "owner"`).join('');
    const dir = repo(t, [['base'], ['a', ['base']], ['b', ['base']]], { pins });
    assert.deepEqual(json(dir).idlePins, []);
  });

  test('a missing items_dir is named on stderr', async (t) => {
    const dir = repo(t, [['a']]);
    config(dir, { itemsDir: 'plan' });
    assert.match(run(dir).stderr, /Warning: items_dir 'plan' does not exist/);
  });

  test('next leaves out ready items that propose refuses', async (t) => {
    const dir = repo(t, [['fine', [], 'ready'], ['Bad_Id', [], 'ready'], ['reused', [], 'ready'], ['Bad_Idea']]);
    fs.mkdirSync(path.join(dir, 'openspec/changes/archive/2026-01-03-reused'), { recursive: true });
    assert.deepEqual(json(dir).next.map((n) => n.id), ['fine', 'Bad_Idea']);
  });

  test('equal chokepoints are listed by id, and needs past the fourth are counted', async (t) => {
    const fans = ['f1', 'f2', 'f3', 'f4', 'f5'].map((id) => [id, ['b', 'a']]);
    const dir = repo(t, [['b'], ['a'], ...fans]);
    const { stdout } = run(dir, '--top', '2');
    assert.match(stdout, /  5  a \[idea\] <- f1 \(1\), f2 \(1\), f3 \(1\), f4 \(1\), and 1 more \(--json\)\n  5  b /);
    assert.doesNotMatch(stdout, /raise --top/);
  });

  test('--since reports added and removed items, changed needs, milestones and pins, uncommitted work included', async (t) => {
    const dir = repo(t, [['a'], ['b', ['a']], ['c']], { milestones: [] });
    const base = await commit(dir);
    item(dir, 'b', ['c']);
    item(dir, 'd', ['b']);
    fs.rmSync(path.join(dir, 'roadmap', 'a.md'));
    item(dir, 'm1', ['d']);
    config(dir, { milestones: ['m1'], pins: '\n  - id: d\n    reason: "owner"' });
    const { since } = json(dir, '--since', base);
    assert.deepEqual(since.added, ['d', 'm1']);
    assert.deepEqual(since.removed, ['a']);
    assert.deepEqual(since.needs, [{ id: 'b', added: ['c'], removed: ['a'] }]);
    assert.deepEqual(since.config, ['milestones', 'pins']);
    assert.match(run(dir, '--since', base).stdout, /\n  removed: a\n[^]*\n  config: milestones, pins$/);
  });

  test('--since with nothing changed says so', async (t) => {
    const dir = repo(t, [['a']]);
    const base = await commit(dir);
    const r = run(dir, '--since', base);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stdout, /no roadmap change/);
    fs.writeFileSync(path.join(dir, 'roadmap', 'config.yaml'), 'items_dir: roadmap\n');
    assert.deepEqual(json(dir, '--since', base).since.config, []);
  });

  test('--since leaves out work that is done, however it changed', async (t) => {
    const dir = repo(t, [['a'], ['shipped']]);
    const base = await commit(dir);
    for (const id of ['shipped', 'quick']) {
      item(dir, id, ['a'], 'ready', { extra: 'proposed_on: 2026-01-02\n' });
      fs.mkdirSync(path.join(dir, `openspec/changes/archive/2026-01-03-${id}`), { recursive: true });
    }
    const { since } = json(dir, '--since', base);
    assert.deepEqual([since.added, since.needs, since.states], [[], [], []]);
  });

  test('--since lists the items that most others wait for first', async (t) => {
    const dir = repo(t, [['base'], ['a'], ['z']]);
    const base = await commit(dir);
    item(dir, 'a', ['base']);
    item(dir, 'z', ['base']);
    item(dir, 'a-new');
    item(dir, 'z-new', ['z']);
    item(dir, 'last', ['z-new']);
    const { since } = json(dir, '--since', base);
    assert.deepEqual(since.added, ['z-new', 'a-new', 'last']);
    assert.deepEqual(since.needs.map((n) => n.id), ['z', 'a']);
  });

  test('an item in two milestones counts for the first one in the config', async (t) => {
    const dir = repo(t, [['both'], ['z1', ['both']], ['a2', ['both']]], { milestones: ['z1', 'a2'] });
    assert.equal(json(dir).next[0].milestone, 'z1');
  });

  test('a pin listed twice is named once, and a pin that propose refuses with the reason', async (t) => {
    const pin = (id) => `\n  - id: ${id}\n    reason: "owner"`;
    const dir = repo(t, [['held', [], 'parked'], ['Bad_Id', [], 'ready']], { pins: pin('held') + pin('held') + pin('Bad_Id') });
    assert.deepEqual(json(dir).idlePins.map((p) => p.id), ['held', 'Bad_Id']);
    assert.match(run(dir).stdout, /held \[parked\]; Bad_Id \[ready\]: invalid id 'Bad_Id'/);
  });

  test('an items_dir that is a file is an input error', async (t) => {
    const dir = repo(t, []);
    config(dir, { itemsDir: 'plan.md' });
    fs.writeFileSync(path.join(dir, 'plan.md'), 'x');
    const r = run(dir);
    assert.equal(r.status, 1);
    assert.match(r.stderr, /items_dir 'plan.md' is not a folder/);
  });

  const record = (dir, base, ...lines) =>
    fs.writeFileSync(path.join(dir, 'roadmap', '_order.md'), `# Order check\n\nLast check: 2026-01-31, at commit ${base}\n\n${lines.join('\n')}\n`);
  const due = (dir) => {
    const r = run(dir, '--due');
    assert.equal(r.status, 0, r.stderr);
    return r.stdout.split('\n\n')[0].split('\n');
  };

  test('--due names what changed since the last check, and nothing once the record has a verdict on it', async (t) => {
    const dir = repo(t, [['a'], ['b', ['a']], ['c']]);
    const base = await commit(dir);
    record(dir, base.slice(0, 12));
    assert.deepEqual(due(dir), ['Nothing to judge since the last check.']);
    item(dir, 'b', ['c']);
    item(dir, 'd');
    item(dir, 'e', ['b']);
    assert.deepEqual(due(dir), ['3 items to judge:', '  b: +c -a, 1 waiting', '  d: new, 0 waiting', '  e: new, 0 waiting']);
    record(dir, base, '- b needs c: added, real', '- b needs a: removed, convenience', '- d needs a: rejected, no use', '', '## Nothing missing', '', 'e, x (2026-01-31)');
    assert.deepEqual(due(dir), ['Nothing to judge since the last check.']);
    assert.match(run(dir, '--due').stdout, /\n\nNext[^\n]*\n  c \[idea\]/);
  });

  test('--due brings back a need that was judged the other way', async (t) => {
    const dir = repo(t, [['a'], ['b']]);
    const base = await commit(dir);
    item(dir, 'b', ['a']);
    for (const verdict of ['removed, convenience', 'rejected, no use']) {
      record(dir, base, `- b needs a: ${verdict}`);
      assert.deepEqual(due(dir), ['1 item to judge:', '  b: +a, 0 waiting']);
    }
    record(dir, base, '- b needs a: real, uses it');
    assert.deepEqual(due(dir), ['Nothing to judge since the last check.']);
  });

  test('--due leaves out milestones and work under way, and an id that the record only mentions counts as new', async (t) => {
    const dir = repo(t, [['a'], ['m1', ['a']], ['busy']], { milestones: ['m1'] });
    const base = await commit(dir);
    record(dir, base, '- swim-far needs swim: real, swim floats', '', '## Nothing missing', '', 'swim-on');
    item(dir, 'm1', ['a', 'busy']);
    item(dir, 'busy', ['a']);
    fs.mkdirSync(path.join(dir, 'openspec/changes/busy'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'openspec/changes/busy/proposal.md'), '# busy\n');
    item(dir, 'swim');
    assert.deepEqual(due(dir), ['1 item to judge:', '  swim: new, 0 waiting']);
  });

  test('--due without a record says that there was no check; a lost commit falls back to the last one of the record', async (t) => {
    const dir = repo(t, [['a']]);
    await commit(dir);
    assert.deepEqual(due(dir), ['No order check has been recorded yet (roadmap/_order.md).']);
    record(dir, '0123456789ab');
    await commit(dir);
    item(dir, 'b');
    assert.deepEqual(due(dir), ['1 item to judge:', '  b: new, 0 waiting']);
    fs.writeFileSync(path.join(dir, 'roadmap', '_order.md'), '# Order check\n');
    assert.equal(run(dir, '--due').status, 1);
    assert.match(run(dir, '--due').stderr, /names no commit/);
  });

  test('a cycle terminates, also one that does not contain the item it hangs from', async (t) => {
    const dir = repo(t, [['a'], ['b', ['a', 'c']], ['c', ['b']]]);
    const r = await runProcess(dir, '--json');
    assert.equal(r.status, 0, r.stderr);
    assert.equal(JSON.parse(r.stdout).chokepoints.find((c) => c.id === 'a').waiting, 2);
  });

  test('done work neither waits nor holds up; a proposed item is not startable', async (t) => {
    const pins = '\n  - id: next\n    reason: "owner"';
    const dir = repo(t, [['next', ['shipped']], ['busy'], ['later']], { pins });
    item(dir, 'shipped', ['later'], 'ready', { extra: 'proposed_on: 2026-01-02\n' });
    fs.mkdirSync(path.join(dir, 'openspec/changes/archive/2026-01-03-shipped'), { recursive: true });
    fs.mkdirSync(path.join(dir, 'openspec/changes/busy'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'openspec/changes/busy/proposal.md'), '# busy\n');
    const out = json(dir);
    assert.equal(out.open, 3);
    assert.deepEqual(out.chokepoints, []);
    assert.deepEqual(out.next.map((s) => [s.id, s.pin]), [['next', 'next'], ['later', null]]);
    assert.deepEqual(json(dir, '--since', await commit(dir)).since.states, []);
    assert.match(run(dir).stdout, /No open needs, nothing waits for it, no milestone: 2 \(later, next\)/);
  });

  test('an item only a milestone waits for is placed', async (t) => {
    const dir = repo(t, [['a'], ['m1', ['a']]], { milestones: ['m1'] });
    const out = json(dir);
    assert.equal(out.open, 1);
    assert.deepEqual(out.unplaced, []);
  });

  test('a need listed twice counts once', async (t) => {
    const dir = repo(t, [['a'], ['b', ['a', 'a']]]);
    assert.deepEqual(json(dir).chokepoints[0].through, [{ id: 'b', freed: 1 }]);
  });

  test('an open item that needs a dropped or parked one is reported as stuck', async (t) => {
    const dir = repo(t, [['d', [], 'dropped'], ['e', ['d']], ['f', ['d'], 'dropped'], ['h', [], 'parked'], ['g', ['h']], ['m1', ['d']]], {
      milestones: ['m1'],
    });
    assert.deepEqual(json(dir).stuck, [
      { id: 'e', needs: ['d'] },
      { id: 'g', needs: ['h'] },
      { id: 'm1', needs: ['d'] },
    ]);
    assert.match(run(dir).stdout, /Needs a dropped or parked item, so cannot start: e <- d; g <- h; m1 <- d/);
  });

  test('--since reports a changed state', async (t) => {
    const dir = repo(t, [['a'], ['b']]);
    const base = await commit(dir);
    item(dir, 'a', [], 'dropped');
    assert.deepEqual(json(dir, '--since', base).since.states, [{ id: 'a', from: 'idea', to: 'dropped' }]);
    assert.match(run(dir, '--since', base).stdout, /state of a: idea -> dropped/);
  });

  for (const [itemsDir, folder, root] of [
    ['roadmap', 'roadmap', '.'],
    ['./plan/', 'plan', '.'],
    ['docs/plan', 'docs/plan', '.'],
    ['roadmap', 'roadmap', 'pkg/sub'],
    ['docs/plan', 'docs/plan', 'pkg/sub'],
  ]) {
    test(`--since reads items_dir ${itemsDir} with the roadmap root at ${root}`, async (t) => {
      const top = repo(t, []);
      const dir = path.join(top, root);
      fs.mkdirSync(path.join(dir, 'roadmap'), { recursive: true });
      fs.mkdirSync(path.join(dir, folder), { recursive: true });
      config(dir, { itemsDir });
      item(dir, 'a', [], 'idea', { folder });
      item(dir, 'é-ü', ['a'], 'idea', { folder });
      fs.writeFileSync(path.join(dir, folder, 'inbox.md'), '---\nid: inbox-line\nneeds: []\n---\n');
      fs.writeFileSync(path.join(dir, folder, '_order.md'), '---\nid: order-note\nneeds: []\n---\n');
      const base = await commit(top);
      const same = json(dir, '--since', base).since;
      assert.deepEqual([same.added, same.removed, same.needs, same.states, same.config], [[], [], [], [], []]);
      config(dir, { itemsDir: `${itemsDir}/` });
      assert.deepEqual(json(dir, '--since', base).since.config, []);
      item(dir, 'é-ü', [], 'idea', { folder });
      assert.deepEqual(json(dir, '--since', base).since.needs, [{ id: 'é-ü', added: [], removed: ['a'] }]);
    });
  }

  test('--since does not call an item new because its file was unreadable then', async (t) => {
    const dir = repo(t, [['a'], ['b']]);
    const file = path.join(dir, 'roadmap/b.md');
    const good = fs.readFileSync(file, 'utf8');
    fs.writeFileSync(file, good.replace('---\n', ''));
    const base = await commit(dir);
    fs.writeFileSync(file, good);
    assert.deepEqual(json(dir, '--since', base).since.added, []);
  });

  test('--since follows a moved items_dir and works from before the roadmap existed', async (t) => {
    const dir = repo(t, []);
    fs.rmSync(path.join(dir, 'roadmap'), { recursive: true });
    fs.writeFileSync(path.join(dir, 'README.md'), 'x\n');
    const empty = await commit(dir);
    fs.mkdirSync(path.join(dir, 'roadmap'));
    config(dir, {});
    item(dir, 'a');
    const old = await commit(dir);
    assert.deepEqual(json(dir, '--since', empty).since.added, ['a']);
    fs.mkdirSync(path.join(dir, 'items'));
    fs.renameSync(path.join(dir, 'roadmap/a.md'), path.join(dir, 'items/a.md'));
    config(dir, { itemsDir: 'items' });
    const { since } = json(dir, '--since', old);
    assert.deepEqual([since.added, since.removed, since.config], [[], [], ['items_dir']]);
  });

  test('--since reads an empty items_dir as the default, as the model does', async (t) => {
    const dir = repo(t, [['a']]);
    config(dir, { itemsDir: '' });
    assert.deepEqual(json(dir, '--since', await commit(dir)).since.added, []);
  });

  test('both scripts run through a linked skill folder, with their exit code and messages', async (t) => {
    const dir = repo(t, [['a']]);
    const link = path.join(dir, 'link');
    fs.symlinkSync(path.dirname(ORDER), link, 'junction');
    const [good, bad, roadmap] = await Promise.all([
      runScript(path.join(link, 'order.mjs'), '--repo', dir),
      runScript(path.join(link, 'order.mjs'), '--repo', dir, '--top', '0'),
      runScript(path.join(link, 'roadmap.mjs'), 'help'),
    ]);
    assert.match(good.stdout, /1 open items/);
    assert.equal(good.status, 0);
    assert.equal(bad.status, 1);
    assert.match(bad.stderr, /Error: --top/);
    assert.match(roadmap.stdout, /propose/);
  });

  test('importing the scripts runs nothing and works without a script file', async () => {
    const modules = ['order.mjs', 'roadmap.mjs'].map((f) => pathToFileURL(path.join(path.dirname(ORDER), f)).href);
    const code = modules.map((m) => `await import(${JSON.stringify(m)});`).join('');
    const r = await runScript('--input-type=module', '-e', code, 'no-such-file');
    assert.deepEqual(r, { status: 0, stdout: '', stderr: '' });
  });

  test('duplicate ids: --since compares the same file as the model', async (t) => {
    const dir = repo(t, [['a'], ['q']]);
    fs.writeFileSync(path.join(dir, 'roadmap/z.md'), '---\nid: a\ntitle: a\nneeds: [q]\nstate: idea\n---\n');
    assert.deepEqual(json(dir, '--since', await commit(dir)).since.needs, []);
  });

  test('an unreadable item file is named on stderr and is not reported as removed', async (t) => {
    const dir = repo(t, [['a'], ['b']]);
    const base = await commit(dir);
    const file = path.join(dir, 'roadmap/a.md');
    fs.writeFileSync(file, fs.readFileSync(file, 'utf8').replace('---\n', ''));
    const r = run(dir, '--json', '--since', base);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /Warning: 1 item file\(s\) could not be read \(roadmap\/a\.md/);
    assert.deepEqual(JSON.parse(r.stdout).since.removed, []);
  });

  test('the text output names every added item and changed need, and says what --top cut', async (t) => {
    const dir = repo(t, [['a'], ['b', ['a']]], { milestones: ['m1'] });
    const base = await commit(dir);
    item(dir, 'b');
    item(dir, 'c', ['a']);
    item(dir, 'd', ['b']);
    item(dir, 'e', ['d']);
    item(dir, 'm1', ['e']);
    const r = run(dir, '--since', base, '--top', '1');
    assert.match(r.stderr, /Warning: .*openspec/i);
    assert.equal(
      r.stdout,
      `5 open items, 5 of them ideas

Holds up the most (items waiting, directly or through others; needs that cause it, with the items each would free):
  2  b [idea] <- d (2)
  and 2 more (raise --top)

Next, of the items that wait for nothing (pins, then ready, then ideas by milestone):
  b [idea] m1, 2 waiting
  and 1 more (raise --top)

No open needs, nothing waits for it, no milestone: 0

Since ${base.slice(0, 12)}:
  added: d, c, e, m1
  needs of b: -a`
    );
  });

  test('bad input exits 1 with a message; --help exits 0', async (t) => {
    const dir = repo(t, [['a']]);
    await commit(dir);
    for (const args of [['--since', '--output=x'], ['--top', '0'], ['--top', '1.5'], ['--top', 'abc'], ['--bogus']]) {
      const r = run(dir, ...args);
      assert.equal(r.status, 1, args.join(' '));
      assert.match(r.stderr, /Error:/);
    }
    assert.equal(run(dir, '--help').status, 0);
    assert.equal(run(path.join(dir, 'missing')).status, 1);
  });

  test('--since with a commit this clone lacks says what to do', async (t) => {
    const dir = repo(t, [['a']]);
    const gone = await commit(dir);
    item(dir, 'b');
    await commit(dir);
    const clone = path.join(dir, 'clone');
    await exec('git', ['clone', '-q', '--depth', '1', pathToFileURL(dir).href, clone]);
    for (const ref of [gone, 'nope']) {
      const r = run(clone, '--since', ref);
      assert.equal(r.status, 1);
      assert.match(r.stderr, /is not in this clone .*run without --since/);
    }
  });

  test('--since outside a git repository passes on what git says', async (t) => {
    const dir = repo(t, [['a']]);
    const r = run(dir, '--since', 'HEAD');
    assert.equal(r.status, 1);
    assert.match(r.stderr, /not a git repository/);
  });
});
