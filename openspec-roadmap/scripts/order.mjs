#!/usr/bin/env node
// Read-only facts for the order check: which open items hold up the most others and
// through which need, the next items in order, and what changed since a commit.
// It counts `idea` items too, which `roadmap.mjs next` leaves out. Whether a need is
// real is for the agent to judge: see references/ordering.md.
// It imports its sibling roadmap.mjs, so that both read an item file the same way.

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { isSkippedItemFile, loadConfig, loadRoadmapModel, parseItemContent, parseYamlWithLines, proposeBlocker, rankFrontier } from './roadmap.mjs';

const DEFAULT_TOP = 10;
const THROUGH_SHOWN = 4;
const GIT_MAX_BUFFER = 256 * 1024 * 1024;
const CLOSED_STATES = new Set(['done', 'dropped']);
const HOLD_STATES = new Set(['parked', 'dropped']);
const CONFIG_PATH = 'roadmap/config.yaml';
const RECORD_NAME = '_order.md';
const NEED_ABSENT = new Set(['removed', 'rejected']);
const UNDER_WAY = new Set(['proposed', 'applying']);
const CONFIG_DEFAULTS = { items_dir: 'roadmap', milestones: [], pins: [] };

const USAGE = `Usage: node order.mjs [--repo <path>] [--since <commit>] [--top <n>] [--json]
       node order.mjs [--repo <path>] --due [--top <n>]

Prints facts for the roadmap order check; writes nothing.
  --repo <path>     repository root (default: current directory)
  --due             only the items to judge since the last check in _order.md, and
                    the next items; decides whether a check is needed at all
  --since <commit>  also list roadmap changes from that commit to the working tree,
                    without items that are done; most waited for first
  --top <n>         rows of the two ranked lists (default ${DEFAULT_TOP})
  --json            the same facts as JSON, with every need of a chokepoint;
                    --top limits only the chokepoints
Exit codes: 0 printed, 1 bad input or no roadmap.`;

class InputError extends Error {}

function parseArgs(argv) {
  const opts = { repo: '.', since: null, top: DEFAULT_TOP, json: false, due: false, help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--json') opts.json = true;
    else if (arg === '--due') opts.due = true;
    else if (arg === '--help' || arg === '-h') opts.help = true;
    else if (arg === '--repo' || arg === '--since' || arg === '--top') {
      const value = argv[(i += 1)];
      if (!value || value.startsWith('-')) throw new InputError(`${arg} needs a value`);
      opts[arg.slice(2)] = arg === '--top' ? Number(value) : value;
    } else throw new InputError(`unknown argument '${arg}'`);
  }
  if (!Number.isInteger(opts.top) || opts.top < 1) throw new InputError('--top needs a whole number above 0');
  if (opts.due && (opts.json || opts.since !== null)) throw new InputError('--due takes only --repo and --top');
  return opts;
}

function analyse(model) {
  const isOpen = (it) => !CLOSED_STATES.has(it.derivedState);
  const open = [...model.itemsById.values()].filter(isOpen);
  const dependents = new Map(open.map((it) => [it.id, []]));
  for (const it of open) for (const dep of new Set(it.needs)) dependents.get(dep)?.push(it.id);

  // Everything that waits for `start`, optionally as if `without` no longer needed it.
  const waitersOf = (start, without = null) => {
    const seen = new Set([start]);
    const queue = dependents.get(start).filter((id) => id !== without);
    for (const id of queue) {
      if (seen.has(id)) continue;
      seen.add(id);
      queue.push(...dependents.get(id));
    }
    seen.delete(start);
    return seen;
  };
  const workOnly = (ids) => [...ids].filter((id) => !model.itemsById.get(id).isMilestone).length;
  const byWaiting = (a, b) => b.waiting - a.waiting || (a.id < b.id ? -1 : 1);

  const rows = open
    .filter((it) => !it.isMilestone)
    .map((it) => {
      const waiters = waitersOf(it.id);
      return {
        id: it.id,
        state: it.derivedState,
        waiting: workOnly(waiters),
        milestone: model.config.milestones.find((m) => waiters.has(m)) ?? null,
        openNeeds: it.needs.filter((dep) => !model.isIdDone(dep)),
      };
    })
    .sort(byWaiting);

  const throughNeeds = (row) =>
    dependents
      .get(row.id)
      .map((id) => ({ id, freed: row.waiting - workOnly(waitersOf(row.id, id)) }))
      .sort((a, b) => b.freed - a.freed || (a.id < b.id ? -1 : 1));

  const startable = rows.filter((r) => r.openNeeds.length === 0 && (r.state === 'idea' || r.state === 'ready'));
  const { ordered, idlePins } = inOrder(model, startable);
  return {
    open: rows.length,
    ideas: rows.filter((r) => r.state === 'idea').length,
    chokepoints: rows.filter((r) => r.waiting > 0).map(({ id, state, waiting }) => ({ id, state, waiting })),
    next: ordered.map(({ id, state, waiting, milestone, pin }) => ({ id, state, waiting, milestone, pin })),
    idlePins,
    stuck: open
      .map((it) => ({ id: it.id, needs: it.needs.filter((d) => HOLD_STATES.has(model.itemsById.get(d)?.derivedState)) }))
      .filter((r) => r.needs.length > 0),
    waiting: new Map(rows.map((r) => [r.id, r.waiting])),
    unplaced: startable.filter((r) => r.waiting === 0 && r.milestone === null).map((r) => r.id),
    throughNeeds,
  };
}

// The user's pins first; a pin that cannot start is represented by what it waits for.
// Then ready items as `roadmap.mjs next` ranks them, then ideas by milestone.
function inOrder(model, startable) {
  // `next` leaves out ready items that `propose` refuses; `check` reports those.
  const refused = (r) => r.state === 'ready' && proposeBlocker(model.itemsById.get(r.id)) !== null;
  const left = new Map(startable.filter((r) => !refused(r)).map((r) => [r.id, r]));
  const ordered = [];
  const idlePins = [];
  const canStart = new Set(left.keys());
  const take = (id, pin = null) => {
    if (!left.has(id)) return;
    ordered.push({ ...left.get(id), pin });
    left.delete(id);
  };
  const { activePins, frontier } = rankFrontier(model);
  const pinsById = new Map(activePins.map((p) => [p.id, p])); // a pin may be listed twice
  for (const [pin, { blocker }] of pinsById) {
    const needed = new Set([pin]);
    for (const id of needed) {
      if (CLOSED_STATES.has(model.itemsById.get(id)?.derivedState)) continue;
      for (const dep of model.itemsById.get(id)?.needs ?? []) needed.add(dep);
    }
    for (const row of startable) if (needed.has(row.id)) take(row.id, pin);
    if (![...needed].some((id) => canStart.has(id))) {
      const { derivedState, needs } = model.itemsById.get(pin);
      const openNeeds = needs.filter((d) => !model.isIdDone(d));
      idlePins.push({ id: pin, state: derivedState, openNeeds, blocker: derivedState === 'ready' ? blocker : null });
    }
  }
  for (const item of frontier) take(item.id);
  const { milestones } = model.config;
  const milestoneRank = (r) => (r.milestone === null ? milestones.length : milestones.indexOf(r.milestone));
  // The sort is stable, so within a milestone the item with the most waiting stays first.
  const rest = [...left.values()].sort((a, b) => milestoneRank(a) - milestoneRank(b));
  for (const row of rest) take(row.id);
  return { ordered, idlePins };
}

function git(repoRoot, args, input) {
  const res = spawnSync('git', args, { cwd: repoRoot, input, maxBuffer: GIT_MAX_BUFFER, windowsHide: true });
  if (res.error) throw new InputError(`git could not run: ${res.error.message}`);
  if (res.status !== 0) throw new InputError(`git ${args[0]} failed: ${res.stderr.toString().trim()}`);
  return res.stdout;
}

function resolveCommit(repoRoot, ref) {
  try {
    return git(repoRoot, ['rev-parse', '--verify', `${ref}^{commit}`]).toString().trim();
  } catch (err) {
    if (!(err instanceof InputError)) throw err;
    git(repoRoot, ['rev-parse', '--git-dir']); // outside a repository, git's own message is the clearer one
    throw new InputError(
      `commit '${ref}' is not in this clone (shallow clone or rewritten history?); fetch it or run without --since`
    );
  }
}

// One `cat-file --batch` instead of one `git show` per item: a roadmap can hold hundreds.
function readFilesAt(repoRoot, commit, names) {
  const out = git(repoRoot, ['cat-file', '--batch'], names.map((n) => `${commit}:./${n}\n`).join(''));
  const files = new Map();
  let at = 0;
  for (const name of names) {
    const eol = out.indexOf(0x0a, at);
    const header = out.toString('utf8', at, eol);
    at = eol + 1;
    if (header.endsWith(' missing')) continue;
    const size = Number(header.split(' ').at(-1));
    files.set(name, out.toString('utf8', at, at + size));
    at += size + 1;
  }
  return files;
}

function watchedConfig(text) {
  const { data } = parseYamlWithLines(text);
  const values = Object.keys(CONFIG_DEFAULTS).map((key) => [key, data[key] ?? CONFIG_DEFAULTS[key]]);
  const config = Object.fromEntries(values);
  // An empty or non-text value means the default, as in loadConfig.
  if (typeof config.items_dir !== 'string' || !config.items_dir.trim()) config.items_dir = CONFIG_DEFAULTS.items_dir;
  config.items_dir = path.posix.normalize(config.items_dir.trim().replaceAll('\\', '/')).replace(/\/$/, '');
  return config;
}

function changesSince(model, ref, waiting) {
  const { repoRoot } = model;
  const commit = resolveCommit(repoRoot, ref);
  const oldConfig = watchedConfig(readFilesAt(repoRoot, commit, [CONFIG_PATH]).get(CONFIG_PATH) ?? '');
  const newConfig = watchedConfig(fs.readFileSync(path.join(repoRoot, CONFIG_PATH), 'utf8'));
  // The items may have lived in another folder at that commit.
  const names = git(repoRoot, ['ls-tree', '-z', '--name-only', commit, `${oldConfig.items_dir}/`])
    .toString()
    .split('\0')
    .filter((n) => n.endsWith('.md') && !isSkippedItemFile(path.posix.basename(n)));

  const unreadable = new Set(model.parseErrors.map((e) => path.posix.basename(e.file)));
  const unreadableThen = new Set();
  const before = new Map();
  for (const [name, text] of readFilesAt(repoRoot, commit, names)) {
    const { item, error } = parseItemContent(text, name);
    if (error) unreadableThen.add(path.posix.basename(name));
    // The first file wins a duplicate id, as in the model.
    if (item?.id && !before.has(item.id)) before.set(item.id, { ...item, unreadableNow: unreadable.has(path.posix.basename(name)) });
  }
  const now = model.itemsById;
  const byWaiting = (a, b) => (waiting.get(b) ?? 0) - (waiting.get(a) ?? 0) || (a < b ? -1 : 1);
  const needs = [];
  const states = [];
  for (const [id, item] of now) {
    const old = before.get(id);
    if (!old || item.derivedState === 'done') continue;
    const added = item.needs.filter((d) => !old.needs.includes(d));
    const removed = old.needs.filter((d) => !item.needs.includes(d));
    if (added.length + removed.length > 0) needs.push({ id, added, removed });
    if (item.state !== old.state) states.push({ id, from: old.state, to: item.state });
  }
  return {
    commit,
    added: [...now]
      .filter(([id, item]) => item.derivedState !== 'done' && !before.has(id) && !unreadableThen.has(path.posix.basename(item.file)))
      .map(([id]) => id)
      .sort(byWaiting),
    removed: [...before].filter(([id, old]) => !now.has(id) && !old.unreadableNow).map(([id]) => id).sort(),
    needs: needs.sort((a, b) => byWaiting(a.id, b.id)),
    states,
    config: Object.keys(CONFIG_DEFAULTS).filter((k) => JSON.stringify(oldConfig[k]) !== JSON.stringify(newConfig[k])),
  };
}

function renderSince(since) {
  const lines = [];
  if (since.added.length) lines.push(`  added: ${since.added.join(', ')}`);
  if (since.removed.length) lines.push(`  removed: ${since.removed.join(', ')}`);
  for (const n of since.needs) {
    lines.push(`  needs of ${n.id}: ${[...n.added.map((d) => `+${d}`), ...n.removed.map((d) => `-${d}`)].join(' ')}`);
  }
  for (const s of since.states) lines.push(`  state of ${s.id}: ${s.from ?? 'none'} -> ${s.to ?? 'none'}`);
  if (since.config.length) lines.push(`  config: ${since.config.join(', ')}`);
  if (lines.length === 0) lines.push('  no roadmap change');
  return [`Since ${since.commit.slice(0, 12)}:`, ...lines];
}

const cutLine = (total, top) => (total > top ? [`  and ${total - top} more (raise --top)`] : []);

function renderNext(next, top) {
  const lines = ['Next, of the items that wait for nothing (pins, then ready, then ideas by milestone):'];
  for (const n of next.slice(0, top)) {
    const place = n.pin === n.id ? 'pinned' : n.pin ? `for pin ${n.pin}` : (n.milestone ?? 'no milestone');
    lines.push(`  ${n.id} [${n.state}] ${place}, ${n.waiting} waiting`);
  }
  return [...lines, ...cutLine(next.length, top)];
}

function renderText(facts, since, top) {
  const lines = [
    `${facts.open} open items, ${facts.ideas} of them ideas`,
    '',
    'Holds up the most (items waiting, directly or through others; needs that cause it, with the items each would free):',
  ];
  for (const c of facts.chokepoints) {
    const shown = c.through.slice(0, THROUGH_SHOWN).map((n) => `${n.id} (${n.freed})`);
    const rest = c.through.length - shown.length;
    lines.push(`  ${c.waiting}  ${c.id} [${c.state}] <- ${shown.join(', ')}${rest > 0 ? `, and ${rest} more (--json)` : ''}`);
  }
  lines.push(...cutLine(facts.chokepointCount, top));
  lines.push('', ...renderNext(facts.next, top));
  const { unplaced, stuck, idlePins } = facts;
  if (idlePins.length) {
    const reason = (p) => (p.openNeeds.length ? ` <- ${p.openNeeds.join(', ')}` : p.blocker ? `: ${p.blocker}` : '');
    const shown = idlePins.map((p) => `${p.id} [${p.state}]${reason(p)}`);
    lines.push(`Pins with nothing to start: ${shown.join('; ')}`);
  }
  lines.push('', `No open needs, nothing waits for it, no milestone: ${unplaced.length}${unplaced.length ? ` (${unplaced.join(', ')})` : ''}`);
  if (stuck.length) {
    lines.push(`Needs a dropped or parked item, so cannot start: ${stuck.map((r) => `${r.id} <- ${r.needs.join(', ')}`).join('; ')}`);
  }
  if (since) lines.push('', ...renderSince(since));
  return lines.join('\n');
}

// The changes since the last check on which the record holds no verdict, or the opposite
// one. `null` when there is no record.
function dueItems(model, waiting) {
  const { repoRoot } = model;
  const file = path.resolve(repoRoot, model.config.items_dir, RECORD_NAME);
  if (!fs.existsSync(file)) return null;
  const record = fs.readFileSync(file, 'utf8');
  const commit = record.match(/^Last check:.*\bcommit ([0-9a-f]{7,40})\b/m)?.[1];
  if (!commit) throw new InputError(`${file} names no commit on its 'Last check:' line`);
  const complete = record.split(/^## Nothing missing\s*$/m)[1]?.split(/^## /m)[0] ?? '';
  const seen = new Set(complete.match(/[^\s,()]+/g));
  const absent = new Map(); // per pair: whether the verdict is that the need should not be there
  for (const [, id, dep, verdict] of record.matchAll(/^- (\S+) needs (\S+): (\w+)/gm)) {
    seen.add(id);
    absent.set(`${id} ${dep}`, NEED_ABSENT.has(verdict));
  }

  let since;
  try {
    since = changesSince(model, commit, waiting);
  } catch (err) {
    // A squash-merge or rebase dropped the commit: use the last one that changed the record.
    const last = err instanceof InputError ? git(repoRoot, ['log', '-1', '--format=%H', '--', file]).toString().trim() : '';
    if (!last) throw err;
    since = changesSince(model, last, waiting);
  }
  const rows = [
    ...since.added.filter((id) => !seen.has(id)).map((id) => ({ id, what: 'new' })),
    ...since.needs.map(({ id, added, removed: gone }) => {
      const open = [
        ...added.filter((d) => absent.get(`${id} ${d}`) !== false).map((d) => `+${d}`),
        ...gone.filter((d) => absent.get(`${id} ${d}`) !== true).map((d) => `-${d}`),
      ];
      return { id, what: open.join(' ') };
    }),
  ];
  return rows
    .filter(({ id, what }) => {
      const { isMilestone, derivedState } = model.itemsById.get(id);
      return what && !isMilestone && !UNDER_WAY.has(derivedState) && !CLOSED_STATES.has(derivedState);
    })
    .map((r) => ({ ...r, waiting: waiting.get(r.id) }))
    .sort((a, b) => b.waiting - a.waiting || (a.id < b.id ? -1 : 1));
}

function renderDue(due, facts, top) {
  const lines = [];
  if (due === null) lines.push(`No order check has been recorded yet (roadmap/${RECORD_NAME}).`);
  else if (due.length === 0) lines.push('Nothing to judge since the last check.');
  else lines.push(`${due.length} item${due.length === 1 ? '' : 's'} to judge:`);
  for (const r of (due ?? []).slice(0, top)) lines.push(`  ${r.id}: ${r.what}, ${r.waiting} waiting`);
  lines.push(...cutLine(due?.length ?? 0, top));
  return [...lines, '', ...renderNext(facts.next, top)].join('\n');
}

// One line per key: readable with grep, and half the size of indented JSON.
function jsonByKey(facts) {
  const lines = Object.entries(facts).map(([key, value]) => `${JSON.stringify(key)}: ${JSON.stringify(value)}`);
  return `{\n${lines.join(',\n')}\n}`;
}

function report(argv) {
  const opts = parseArgs(argv);
  if (opts.help) return { stdout: USAGE, stderr: '' };
  const repoRoot = path.resolve(opts.repo);
  if (!fs.existsSync(path.join(repoRoot, CONFIG_PATH))) throw new InputError(`no ${CONFIG_PATH} in ${repoRoot}`);
  const itemsDir = loadConfig(repoRoot).config.items_dir;
  const itemsDirStat = fs.statSync(path.resolve(repoRoot, itemsDir), { throwIfNoEntry: false });
  if (itemsDirStat && !itemsDirStat.isDirectory()) throw new InputError(`items_dir '${itemsDir}' is not a folder`);
  const model = loadRoadmapModel(repoRoot);
  const warnings = [];
  if (!itemsDirStat) warnings.push(`Warning: items_dir '${itemsDir}' does not exist`);
  if (model.openspec.warning) warnings.push(`Warning: ${model.openspec.warning}`);
  if (model.parseErrors.length > 0) {
    const [first] = model.parseErrors;
    warnings.push(
      `Warning: ${model.parseErrors.length} item file(s) could not be read (${first.file}: ${first.message}); run roadmap.mjs check`
    );
  }
  const { throughNeeds, waiting, ...facts } = analyse(model);
  if (opts.due) return { stdout: renderDue(dueItems(model, waiting), facts, opts.top), stderr: warnings.join('\n') };
  facts.chokepointCount = facts.chokepoints.length;
  facts.chokepoints = facts.chokepoints.slice(0, opts.top).map((c) => ({ ...c, through: throughNeeds(c) }));
  const since = opts.since === null ? null : changesSince(model, opts.since, waiting);
  const stdout = opts.json ? jsonByKey({ ...facts, since }) : renderText(facts, since, opts.top);
  return { stdout, stderr: warnings.join('\n') };
}

export function executeOrder(argv) {
  try {
    return { exitCode: 0, ...report(argv) };
  } catch (err) {
    if (!(err instanceof InputError)) throw err;
    return { exitCode: 1, stdout: '', stderr: `Error: ${err.message}` };
  }
}

const isMain = fs.existsSync(process.argv[1] ?? '') && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const res = executeOrder(process.argv.slice(2));
  if (res.stdout) console.log(res.stdout);
  if (res.stderr) console.error(res.stderr);
  process.exitCode = res.exitCode;
}
