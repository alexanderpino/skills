#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HAND_STATES = new Set(['idea', 'ready', 'parked', 'dropped']);
const SIZE_RANKS = { xs: 1, s: 2, m: 3, l: 4, xl: 5 };
const VALID_CHANGE_ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
// OpenSpec rejects change names longer than this (its archive adds an 11-character date prefix).
const MAX_CHANGE_NAME_LENGTH = 200;
const ARCHIVE_DATE_PREFIX = /^\d{4}-\d{2}-\d{2}-/;
const HOLD_STATES = new Set(['parked', 'dropped']);
const TASK_CHECKBOX_RE = /^\s*[-*]\s*\[([ xX])\]/gm;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const VALID_SIZE_RE = /^(xs|s|m|l|xl|[1-5])$/i;
const SKIPPED_ITEM_FILES = new Set(['inbox.md', 'readme.md']);
const OPENSPEC_EXEC_ENV = { NO_COLOR: '1', CI: '1', OPENSPEC_TELEMETRY: '0' };
const BOOLEAN_FLAGS = new Set(['json', 'help', 'force', 'dry-run']);
const VALUE_FLAGS = new Set(['repo', 'ref', 'reason', 'schema', 'format', 'add', 'remove', 'write', 'check']);
const STATUS_FORMATS = new Set(['text', 'html', 'mermaid']);

// Canonical adoption snippet; references/templates.md repeats it verbatim (a test keeps them identical).
export const ADOPTION_SNIPPET = [
  '## Roadmap and OpenSpec Rules',
  '',
  '1. Propose an OpenSpec change only when its roadmap item is next (confirmed via the roadmap `next` and `check` commands under the WIP limit); capture future ideas in `roadmap/inbox.md` instead of creating change folders early.',
  '2. Archive the OpenSpec change in the pull request that merges it, recording any manual post-merge checks or follow-ups as new roadmap items.',
].join('\n');

function toPosix(p) {
  return p.split(path.sep).join('/');
}

function relToRepo(repoRoot, absPath) {
  const rel = path.relative(repoRoot, absPath);
  return toPosix(rel || '.');
}

function displayPath(repoRoot, absPath) {
  const rel = path.relative(repoRoot, absPath);
  if (rel === '' || rel.startsWith('..') || path.isAbsolute(rel)) {
    return toPosix(absPath);
  }
  return toPosix(rel);
}

// The date OpenSpec recorded when a repo-local change was created (`created:` in its
// .openspec.yaml), or null when there is none.
export function changeCreatedOn(repoRoot, id) {
  const meta = path.join(repoRoot, 'openspec', 'changes', id, '.openspec.yaml');
  if (!fs.existsSync(meta)) return null;
  const m = fs.readFileSync(meta, 'utf8').match(/^created:\s*['"]?(\d{4}-\d{2}-\d{2})['"]?\s*$/m);
  return m && isValidProposedOn(m[1]) ? m[1] : null;
}

export function todayLocal() {
  const override = (process.env.ROADMAP_TODAY || '').trim();
  if (ISO_DATE_RE.test(override)) return override;
  const d = new Date();
  return [
    String(d.getFullYear()),
    String(d.getMonth() + 1).padStart(2, '0'),
    String(d.getDate()).padStart(2, '0'),
  ].join('-');
}

export function isSkippedItemFile(fileName) {
  return SKIPPED_ITEM_FILES.has(fileName.toLowerCase()) || fileName.startsWith('_');
}

function stripInlineComment(raw) {
  let inSingle = false;
  let inDouble = false;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (inDouble && ch === '\\') {
      i += 1; // skip the escaped character inside a double-quoted string
    } else if (ch === "'" && !inDouble) {
      inSingle = !inSingle;
    } else if (ch === '"' && !inSingle) {
      inDouble = !inDouble;
    } else if (ch === '#' && !inSingle && !inDouble) {
      if (i === 0 || /\s/.test(raw[i - 1])) {
        return raw.slice(0, i).trimEnd();
      }
    }
  }
  return raw.trimEnd();
}

function parseScalar(raw) {
  const s = stripInlineComment(raw).trim();
  if (s === '' || s === 'null' || s === '~') return null;
  if (s === 'true') return true;
  if (s === 'false') return false;
  if (s.startsWith('"') && s.endsWith('"') && s.length >= 2) {
    try {
      const decoded = JSON.parse(s);
      if (typeof decoded === 'string') return decoded;
    } catch {
      // Not strict JSON (e.g. a YAML-only escape); fall back to the common escapes.
    }
    return s
      .slice(1, -1)
      .replace(/\\(["\\/nrt])/g, (_, c) => ({ n: '\n', r: '\r', t: '\t' })[c] || c);
  }
  if (s.startsWith("'") && s.endsWith("'") && s.length >= 2) {
    return s.slice(1, -1).replace(/''/g, "'");
  }
  if (/^-?\d+$/.test(s)) {
    return Number.parseInt(s, 10);
  }
  return s;
}

function splitFlowItems(inner) {
  const out = [];
  let cur = '';
  let inSingle = false;
  let inDouble = false;
  let depth = 0;
  for (let i = 0; i < inner.length; i += 1) {
    const ch = inner[i];
    if (inDouble && ch === '\\' && i + 1 < inner.length) {
      cur += ch + inner[i + 1];
      i += 1;
      continue;
    }
    if (ch === "'" && !inDouble) inSingle = !inSingle;
    else if (ch === '"' && !inSingle) inDouble = !inDouble;
    else if (!inSingle && !inDouble) {
      if (ch === '[' || ch === '{') depth += 1;
      else if (ch === ']' || ch === '}') depth -= 1;
      else if (ch === ',' && depth === 0) {
        if (cur.trim() !== '') out.push(cur.trim());
        cur = '';
        continue;
      }
    }
    cur += ch;
  }
  if (cur.trim() !== '') out.push(cur.trim());
  return out;
}

function parseFlowValue(raw) {
  const s = stripInlineComment(raw).trim();
  if (s.startsWith('[') && s.endsWith(']')) {
    const inner = s.slice(1, -1).trim();
    if (!inner) return [];
    return splitFlowItems(inner).map((part) => parseFlowValue(part));
  }
  if (s.startsWith('{') && s.endsWith('}')) {
    const inner = s.slice(1, -1).trim();
    const obj = {};
    if (!inner) return obj;
    for (const part of splitFlowItems(inner)) {
      const idx = part.indexOf(':');
      if (idx !== -1) {
        const k = part.slice(0, idx).trim();
        const v = part.slice(idx + 1).trim();
        obj[k] = parseFlowValue(v);
      }
    }
    return obj;
  }
  return parseScalar(s);
}

export function parseYamlWithLines(text, lineOffset = 0) {
  const rawLines = text.replace(/\r\n/g, '\n').split('\n');
  const data = {};
  const lineMap = {};
  let i = 0;

  while (i < rawLines.length) {
    const rawLine = rawLines[i];
    const cleaned = stripInlineComment(rawLine);
    if (!cleaned.trim()) {
      i += 1;
      continue;
    }
    const topMatch = cleaned.match(/^([A-Za-z0-9_-]+)\s*:(?=\s|$)\s*(.*)$/);
    if (!topMatch) {
      i += 1;
      continue;
    }
    const key = topMatch[1];
    const rest = topMatch[2].trim();
    const keyLine = i + 1 + lineOffset;
    lineMap[key] = keyLine;

    if (rest === '|' || rest === '>') {
      const fold = rest === '>';
      i += 1;
      const blockLines = [];
      let blockIndent = null;
      while (i < rawLines.length) {
        const bl = rawLines[i];
        if (!bl.trim()) {
          blockLines.push('');
          i += 1;
          continue;
        }
        const ind = bl.match(/^(\s*)/)[1].length;
        if (ind === 0) break;
        if (blockIndent === null) blockIndent = ind;
        blockLines.push(bl.slice(Math.min(ind, blockIndent)));
        i += 1;
      }
      data[key] = (fold ? blockLines.join(' ') : blockLines.join('\n')).trim();
      continue;
    }

    if (rest !== '') {
      data[key] = parseFlowValue(rest);
      i += 1;
      continue;
    }

    i += 1;
    const list = [];
    let listIndent = null;
    while (i < rawLines.length) {
      const nl = rawLines[i];
      const nlClean = stripInlineComment(nl);
      if (!nlClean.trim()) {
        i += 1;
        continue;
      }
      const ind = nlClean.match(/^(\s*)/)[1].length;
      if (ind === 0 && !nlClean.trimStart().startsWith('-')) {
        break;
      }
      if (listIndent === null) listIndent = ind;
      if (ind < listIndent) break;

      const trimmed = nlClean.trimStart();
      if (!trimmed.startsWith('-')) {
        break;
      }
      const itemIdx = list.length;
      const itemLine = i + 1 + lineOffset;
      lineMap[`${key}.${itemIdx}`] = itemLine;
      const afterDash = trimmed.slice(1).trim();

      if (afterDash === '') {
        i += 1;
        const obj = {};
        while (i < rawLines.length) {
          const sl = stripInlineComment(rawLines[i]);
          if (!sl.trim()) {
            i += 1;
            continue;
          }
          const sInd = sl.match(/^(\s*)/)[1].length;
          if (sInd <= listIndent) break;
          const kv = sl.trim().match(/^([A-Za-z0-9_-]+)\s*:(?=\s|$)\s*(.*)$/);
          if (kv) {
            obj[kv[1]] = parseFlowValue(kv[2]);
            lineMap[`${key}.${itemIdx}.${kv[1]}`] = i + 1 + lineOffset;
          }
          i += 1;
        }
        list.push(obj);
      } else if (afterDash.startsWith('{') && afterDash.endsWith('}')) {
        list.push(parseFlowValue(afterDash));
        i += 1;
      } else {
        const kvMatch =
          !afterDash.startsWith('"') &&
          !afterDash.startsWith("'") &&
          afterDash.match(/^([A-Za-z0-9_-]+)\s*:(?=\s|$)\s*(.*)$/);
        if (kvMatch) {
          const obj = { [kvMatch[1]]: parseFlowValue(kvMatch[2]) };
          lineMap[`${key}.${itemIdx}.${kvMatch[1]}`] = itemLine;
          i += 1;
          while (i < rawLines.length) {
            const sl = stripInlineComment(rawLines[i]);
            if (!sl.trim()) {
              i += 1;
              continue;
            }
            const sInd = sl.match(/^(\s*)/)[1].length;
            if (sInd <= listIndent) break;
            if (sl.trimStart().startsWith('-')) break;
            const kv2 = sl.trim().match(/^([A-Za-z0-9_-]+)\s*:(?=\s|$)\s*(.*)$/);
            if (kv2) {
              obj[kv2[1]] = parseFlowValue(kv2[2]);
              lineMap[`${key}.${itemIdx}.${kv2[1]}`] = i + 1 + lineOffset;
            }
            i += 1;
          }
          list.push(obj);
        } else {
          list.push(parseFlowValue(afterDash));
          i += 1;
        }
      }
    }
    data[key] = list;
  }

  return { data, lineMap };
}

export function loadConfig(repoRoot) {
  const configPath = path.join(repoRoot, 'roadmap', 'config.yaml');
  const defaults = {
    items_dir: 'roadmap',
    tracks: [],
    wip_limit: 2,
    wip_count: 'proposed+applying',
    milestones: [],
    pins: [],
    on_done: 'keep',
  };
  if (!fs.existsSync(configPath)) {
    return {
      config: defaults,
      raw: {},
      lineMap: {},
      configRelPath: 'roadmap/config.yaml',
      exists: false,
    };
  }
  const raw = fs.readFileSync(configPath, 'utf8');
  const { data, lineMap } = parseYamlWithLines(raw, 0);
  const config = {
    items_dir: typeof data.items_dir === 'string' && data.items_dir.trim() ? data.items_dir.trim() : defaults.items_dir,
    tracks: Array.isArray(data.tracks) ? data.tracks.map(String) : defaults.tracks,
    // An invalid wip_limit (check reports invalid-config) falls back to the default.
    wip_limit: Number.isInteger(data.wip_limit) && data.wip_limit >= 1 ? data.wip_limit : defaults.wip_limit,
    wip_count: typeof data.wip_count === 'string' ? data.wip_count : defaults.wip_count,
    milestones: Array.isArray(data.milestones) ? data.milestones.map(String) : defaults.milestones,
    pins: Array.isArray(data.pins) ? data.pins : defaults.pins,
    on_done: typeof data.on_done === 'string' ? data.on_done : defaults.on_done,
  };
  return {
    config,
    raw: data,
    lineMap,
    configRelPath: relToRepo(repoRoot, configPath),
    exists: true,
  };
}

export function parseItemContent(content, relPath) {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  if (lines[0]?.trim() !== '---') {
    return {
      error: { file: relPath, line: 1, rule: 'invalid-frontmatter', message: 'missing opening YAML front matter delimiter (---)' },
    };
  }
  let endIdx = -1;
  for (let i = 1; i < lines.length; i += 1) {
    if (lines[i].trim() === '---') {
      endIdx = i;
      break;
    }
  }
  if (endIdx === -1) {
    return {
      error: { file: relPath, line: 1, rule: 'invalid-frontmatter', message: 'missing closing YAML front matter delimiter (---)' },
    };
  }
  const fmText = lines.slice(1, endIdx).join('\n');
  const { data, lineMap } = parseYamlWithLines(fmText, 1);

  const sections = {
    why: '',
    outcome: '',
    proof: '',
    openQuestions: '',
  };
  const presentSections = [];
  const sectionLines = {};
  let currentHeading = null;
  let currentHeadingLine = 0;
  let buffer = [];

  const flushSection = () => {
    if (!currentHeading) return;
    const body = buffer.join('\n').trim();
    const key = currentHeading.toLowerCase();
    presentSections.push(key);
    if (!(key in sectionLines)) sectionLines[key] = currentHeadingLine;
    if (key === 'why') sections.why = body;
    else if (key === 'outcome') sections.outcome = body;
    else if (key === 'proof') sections.proof = body;
    else if (key === 'open questions') sections.openQuestions = body;
  };

  for (let i = endIdx + 1; i < lines.length; i += 1) {
    const hMatch = lines[i].match(/^##\s+(.+?)\s*$/);
    if (hMatch) {
      flushSection();
      currentHeading = hMatch[1];
      currentHeadingLine = i + 1;
      buffer = [];
    } else if (currentHeading !== null) {
      buffer.push(lines[i]);
    }
  }
  flushSection();

  const needs = Array.isArray(data.needs)
    ? data.needs.filter((x) => x !== null && x !== '').map(String)
    : [];

  return {
    item: {
      id: data.id !== undefined && data.id !== null ? String(data.id) : '',
      title: data.title !== undefined && data.title !== null ? String(data.title) : '',
      track: data.track !== undefined && data.track !== null ? String(data.track) : null,
      needs,
      size: data.size !== undefined && data.size !== null ? String(data.size) : null,
      state: data.state !== undefined && data.state !== null ? String(data.state) : '',
      ref: data.ref !== undefined && data.ref !== null ? String(data.ref) : null,
      reason: data.reason !== undefined && data.reason !== null ? String(data.reason) : null,
      ...parseLinks(data, lineMap),
      ...parseTouches(data, lineMap),
      proposedOn:
        data.proposed_on !== undefined && data.proposed_on !== null && String(data.proposed_on).trim()
          ? String(data.proposed_on).trim()
          : null,
      sections,
      presentSections,
      sectionLines,
      file: relPath,
      lineMap,
    },
  };
}

// Areas an item changes (spec capabilities, modules, paths): `touches` holds a
// list of names without whitespace. Returns the usable names plus any problems
// for check's invalid-touches rule; a malformed entry is left out, never guessed.
export function parseTouches(data, lineMap = {}) {
  if (!Object.prototype.hasOwnProperty.call(data, 'touches')) return { touches: [], touchesProblems: [] };
  const raw = data.touches;
  if (raw === null || raw === undefined) return { touches: [], touchesProblems: [] };
  if (!Array.isArray(raw)) {
    return {
      touches: [],
      touchesProblems: [{ line: lineMap.touches, message: "'touches' must be a list of names, e.g. [conformance-gates]" }],
    };
  }
  const touches = [];
  const touchesProblems = [];
  raw.forEach((entry, idx) => {
    const line = lineMap[`touches.${idx}`] || lineMap.touches;
    const s = entry === null || entry === undefined || typeof entry === 'object' ? '' : String(entry).trim();
    if (!s || /\s/.test(s)) {
      touchesProblems.push({ line, message: s ? `touches entry '${s}' contains whitespace` : "'touches' has an empty entry" });
      return;
    }
    if (!touches.includes(s)) touches.push(s);
  });
  return { touches, touchesProblems };
}

const EMPTY_LINK_MESSAGE =
  "'link' is empty; remove it or add a ticket (an unquoted '#12' starts a YAML comment: write \"#12\" or owner/repo#12)";

// Tracker references: `link` holds one ticket key or URL, or a list of them.
// Returns the usable links plus any problems for check's invalid-link rule.
export function parseLinks(data, lineMap = {}) {
  if (!Object.prototype.hasOwnProperty.call(data, 'link')) return { links: [], linkProblems: [] };
  const raw = data.link;
  const values = Array.isArray(raw) ? raw : [raw];
  const links = [];
  const linkProblems = [];
  values.forEach((v, idx) => {
    const line = Array.isArray(raw) ? lineMap[`link.${idx}`] || lineMap.link : lineMap.link;
    if (typeof v !== 'string' && typeof v !== 'number') {
      linkProblems.push({
        line,
        message:
          v === null || v === undefined
            ? EMPTY_LINK_MESSAGE
            : "'link' must be a ticket key or URL, or a list of them",
      });
      return;
    }
    const s = String(v).trim();
    if (!s || /\s/.test(s)) {
      linkProblems.push({
        line,
        message: s ? `link '${s}' contains whitespace` : "'link' has an empty entry",
      });
      return;
    }
    links.push(s);
  });
  if (Array.isArray(raw) && raw.length === 0) {
    linkProblems.push({ line: lineMap.link, message: EMPTY_LINK_MESSAGE });
  }
  return { links, linkProblems };
}

export function isWebLink(link) {
  return /^https?:\/\/[^\s]+$/i.test(link);
}

// OpenSpec archives a name that already starts with YYYY-MM-DD- without adding a
// date, so such ids would be indistinguishable from archive entries; reject them.
// OpenSpec also caps change names at 200 characters.
export function isValidChangeName(id) {
  return (
    Boolean(id) &&
    id.length <= MAX_CHANGE_NAME_LENGTH &&
    id !== 'archive' &&
    VALID_CHANGE_ID.test(id) &&
    !ARCHIVE_DATE_PREFIX.test(id)
  );
}

// A usable proposed_on stamp is a real calendar date (YYYY-MM-DD). Its value is
// not compared with archive dates (those come from other machines' clocks); the
// stamp only records that `propose` created the change for this item.
export function isValidProposedOn(value) {
  if (typeof value !== 'string' || !ISO_DATE_RE.test(value)) return false;
  const [y, m, d] = value.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

export function matchesArchivedId(archiveEntryName, itemId) {
  if (archiveEntryName === itemId) return true;
  if (
    archiveEntryName.length === itemId.length + 11 &&
    ARCHIVE_DATE_PREFIX.test(archiveEntryName) &&
    archiveEntryName.slice(11) === itemId
  ) {
    return true;
  }
  return false;
}

// Date (YYYY-MM-DD) an archive entry was archived on, or null when the entry
// carries no date prefix (an exact-name archive). Assumes matchesArchivedId is true.
function archiveDateFor(archiveEntryName, itemId) {
  if (archiveEntryName === itemId) return null;
  return archiveEntryName.slice(0, 10);
}

// An archived change completes an item only when the item carries a proposed_on
// stamp. No date comparison is needed: propose refuses an id that an archived
// change already uses, so a stamped item can only match its own archive.
export function archiveCompletesItem(archiveEntryName, itemId, proposedOn) {
  return Boolean(proposedOn) && matchesArchivedId(archiveEntryName, itemId);
}

export function archivedIdReuseMessage(item) {
  const archiveName = item.archivedIdReuse;
  const date = archiveDateFor(archiveName, item.id) || todayLocal();
  return `id '${item.id}' is already used by archived change '${archiveName}'; rename this item (or add proposed_on: ${date} if it is the same work)`;
}

function countTasksInMarkdown(mdContent) {
  let completedTasks = 0;
  let totalTasks = 0;
  for (const match of mdContent.matchAll(TASK_CHECKBOX_RE)) {
    totalTasks += 1;
    if (match[1].toLowerCase() === 'x') {
      completedTasks += 1;
    }
  }
  return { completedTasks, totalTasks };
}

function scanArchiveDirOnDisk(repoRoot) {
  const archiveDir = path.join(repoRoot, 'openspec', 'changes', 'archive');
  if (!fs.existsSync(archiveDir)) return [];
  return fs
    .readdirSync(archiveDir, { withFileTypes: true })
    .filter((d) => d.isDirectory() && !d.name.startsWith('.'))
    .map((d) => d.name);
}

function scanActiveChangesOnDisk(repoRoot) {
  const changesDir = path.join(repoRoot, 'openspec', 'changes');
  const activeMap = new Map();
  if (!fs.existsSync(changesDir)) return activeMap;
  for (const entry of fs.readdirSync(changesDir, { withFileTypes: true })) {
    if (!entry.isDirectory() || entry.name === 'archive' || entry.name.startsWith('.')) {
      continue;
    }
    const tasksPath = path.join(changesDir, entry.name, 'tasks.md');
    let completedTasks = 0;
    let totalTasks = 0;
    if (fs.existsSync(tasksPath)) {
      const counts = countTasksInMarkdown(fs.readFileSync(tasksPath, 'utf8'));
      completedTasks = counts.completedTasks;
      totalTasks = counts.totalTasks;
    }
    activeMap.set(entry.name, {
      name: entry.name,
      completedTasks,
      totalTasks,
      status: totalTasks === 0 ? 'no-tasks' : completedTasks >= totalTasks ? 'complete' : 'in-progress',
    });
  }
  return activeMap;
}

// OpenSpec 2.3+ still lists a folder that only wraps nested changes
// (changes/<area>/<name>/, unsupported), marked with `nested` plus a
// `nested_change_directory` warning. It is not a change: keep it out of
// activeMap (no WIP slot, no derived state) and report it separately.
function changesFromListJson(parsed, includeArchived) {
  const activeMap = new Map();
  const archivedNames = [];
  const nestedWrappers = [];
  const warnings = Array.isArray(parsed.warnings) ? parsed.warnings : [];
  for (const ch of parsed.changes) {
    if (includeArchived && ch.archived) {
      archivedNames.push(String(ch.name));
    } else if (ch.nested) {
      const warning = warnings.find(
        (w) => w && w.code === 'nested_change_directory' && String(w.name) === String(ch.name)
      );
      nestedWrappers.push({
        name: String(ch.name),
        message: warning && warning.message ? String(warning.message) : null,
      });
    } else {
      activeMap.set(String(ch.name), {
        name: String(ch.name),
        completedTasks: Number(ch.completedTasks || 0),
        totalTasks: Number(ch.totalTasks || 0),
        status: String(ch.status || 'no-tasks'),
      });
    }
  }
  return { activeMap, archivedNames, nestedWrappers };
}

// First error diagnostic from an OpenSpec JSON payload ({ status: [{ severity, code, message, fix }] }),
// e.g. a root-selection failure such as an unregistered store or no OpenSpec root.
export function openSpecDiagnostic(parsed) {
  if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.status)) return null;
  const diag = parsed.status.find((st) => st && typeof st === 'object' && st.severity !== 'warning' && st.message);
  if (!diag) return null;
  return { code: String(diag.code || 'error'), message: String(diag.message), fix: diag.fix ? String(diag.fix) : null };
}

function formatDiagnostic(diag) {
  return `${diag.message}${diag.fix ? ` Fix: ${diag.fix}` : ''}`;
}

const REPO_LOCAL_ONLY = 'only repo-local changes under openspec/changes are seen';

// Active and archived changes come from one `openspec list --all --json` call
// (split on `archived`). If the CLI is missing, it falls back to scanning the
// repo-local openspec/changes; if the CLI reports an error diagnostic (for
// example an unregistered store), that is surfaced as rootError instead of
// silently showing an empty world. A CLI that rejects --all is asked for
// active changes only (`openspec list --json`) and archives are scanned on disk.
// ---------------------------------------------------------------------------
// Locating the openspec CLI.
//
// On Windows, npm and pnpm install `openspec` as a .cmd shim. execFileSync cannot
// run a .cmd without a shell (Node refuses since the CVE-2024-27980 fix, and a
// bare 'openspec' fails with ENOENT), and a shell would let cmd.exe interpret
// characters such as & | % in arguments that come from item text. So the shim
// is skipped: its target, the package's bin/openspec.js, runs with this node.
// ROADMAP_OPENSPEC_BIN overrides the lookup (an executable, a .cmd/.bat shim,
// or a .js entry). On other platforms 'openspec' is found on PATH as before.

const JS_ENTRY_RE = /\.[cm]?js$/i;
// npm (cmd-shim) writes "%dp0%\node_modules\...\openspec.js"; pnpm writes "%~dp0\...".
const SHIM_TARGET_RE = /"%~?dp0%?[\\/]([^"%]+?\.[cm]?js)"/i;

function shimTarget(cmdPath, exists, readFile) {
  const dir = path.dirname(cmdPath);
  const candidates = [];
  try {
    const m = String(readFile(cmdPath)).match(SHIM_TARGET_RE);
    if (m) candidates.push(path.join(dir, m[1].replace(/\\/g, '/')));
  } catch {
    // Unreadable shim: fall back to npm's conventional layout below.
  }
  candidates.push(path.join(dir, 'node_modules', '@fission-ai', 'openspec', 'bin', 'openspec.js'));
  return candidates.find((c) => exists(c)) || null;
}

// Returns { file, prefix } to pass to execFileSync, or null when not found.
export function resolveOpenspecCommand({
  platform = process.platform,
  env = process.env,
  execPath = process.execPath,
  exists = fs.existsSync,
  readFile = (p) => fs.readFileSync(p, 'utf8'),
} = {}) {
  const forFile = (file) => {
    if (JS_ENTRY_RE.test(file)) return { file: execPath, prefix: [file] };
    if (/\.(cmd|bat)$/i.test(file)) {
      const js = shimTarget(file, exists, readFile);
      return js ? { file: execPath, prefix: [js] } : null;
    }
    return { file, prefix: [] };
  };

  const override = (env.ROADMAP_OPENSPEC_BIN || '').trim();
  if (override) return exists(override) ? forFile(override) : null;
  if (platform !== 'win32') return { file: 'openspec', prefix: [] };

  // Windows environment keys are case-insensitive (PATH, Path).
  const lookup = (name) => {
    const key = Object.keys(env).find((k) => k.toUpperCase() === name);
    return key ? env[key] || '' : '';
  };
  const exts = (lookup('PATHEXT') || '.COM;.EXE;.BAT;.CMD')
    .split(';')
    .map((e) => e.trim())
    .filter(Boolean);
  for (const dir of lookup('PATH').split(';').map((d) => d.trim().replace(/^"|"$/g, '')).filter(Boolean)) {
    for (const ext of exts) {
      const candidate = path.join(dir, `openspec${ext.toLowerCase()}`);
      if (exists(candidate)) {
        const cmd = forFile(candidate);
        if (cmd) return cmd;
      }
    }
  }
  return null;
}

function execOpenspec(args, options) {
  const cmd = resolveOpenspecCommand();
  if (!cmd) {
    const err = new Error('openspec CLI not found');
    err.code = 'ENOENT';
    throw err;
  }
  return execFileSync(cmd.file, [...cmd.prefix, ...args], { windowsHide: true, ...options });
}

export function discoverOpenSpecState(repoRoot) {
  const fsState = () => ({
    activeMap: scanActiveChangesOnDisk(repoRoot),
    archivedNames: scanArchiveDirOnDisk(repoRoot),
    nestedWrappers: [],
  });
  if (process.env.ROADMAP_DISABLE_OPENSPEC_CLI === '1') {
    return { ...fsState(), source: 'filesystem', root: undefined, rootError: null, warning: null };
  }
  const execEnv = { ...process.env, ...OPENSPEC_EXEC_ENV };
  const runList = (args) =>
    execOpenspec(args, {
      cwd: repoRoot,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      timeout: 5000,
      env: execEnv,
    });

  let firstError = null;
  try {
    const parsed = parseJsonOutput(runList(['list', '--all', '--json']));
    if (parsed && Array.isArray(parsed.changes)) {
      return { ...changesFromListJson(parsed, true), source: 'cli-all', root: parsed.root, rootError: null, warning: null };
    }
    firstError = new Error('unexpected output from openspec list --all --json');
  } catch (err) {
    firstError = err;
  }

  if (firstError && firstError.code === 'ENOENT') {
    return {
      ...fsState(),
      source: 'filesystem',
      root: undefined,
      rootError: null,
      warning: `openspec CLI not found on PATH (set ROADMAP_OPENSPEC_BIN to its executable, .cmd shim, or bin/openspec.js if it is installed elsewhere); ${REPO_LOCAL_ONLY}.`,
    };
  }
  const diag = openSpecDiagnostic(parseJsonOutput(firstError && firstError.stdout));
  if (diag) {
    return {
      ...fsState(),
      source: 'filesystem',
      root: null,
      rootError: diag,
      warning: `openspec could not resolve this repository's OpenSpec root (${formatDiagnostic(diag)}); ${REPO_LOCAL_ONLY}, so the board may be wrong.`,
    };
  }

  try {
    const parsed = parseJsonOutput(runList(['list', '--json']));
    if (parsed && Array.isArray(parsed.changes)) {
      return {
        ...changesFromListJson(parsed, false),
        archivedNames: scanArchiveDirOnDisk(repoRoot),
        source: 'cli-active+fs-archive',
        root: parsed.root,
        rootError: null,
        warning: `openspec list --all --json failed; archived changes are read from repo-local openspec/changes/archive only.`,
      };
    }
  } catch {
    // Fall back to direct filesystem inspection below.
  }
  const detail = firstError && firstError.stderr ? String(firstError.stderr).trim().split('\n')[0] : firstError?.message;
  return {
    ...fsState(),
    source: 'filesystem',
    root: undefined,
    rootError: null,
    warning: `openspec list failed (${detail || 'unknown error'}); ${REPO_LOCAL_ONLY}.`,
  };
}

export function isMilestoneItem(item, config) {
  return config.milestones.includes(item.id);
}

// `overlay` lets import validate a plan as if it were written: overlayFiles are
// parsed as item files ({abs, content}), extraMilestones are appended to
// config.milestones, and a preset openspec state avoids running the CLI twice.
export function loadRoadmapModel(repoRoot, overlay = {}) {
  const { overlayFiles = [], extraMilestones = [], openspec: presetOpenspec = null } = overlay;
  const {
    config: loadedConfig,
    raw: configRaw,
    lineMap: configLineMap,
    configRelPath,
    exists: configExists,
  } = loadConfig(repoRoot);
  const config =
    extraMilestones.length > 0
      ? { ...loadedConfig, milestones: [...loadedConfig.milestones, ...extraMilestones] }
      : loadedConfig;
  const itemsDirAbs = path.resolve(repoRoot, config.items_dir);
  const inboxAbs = path.resolve(repoRoot, 'roadmap', 'inbox.md');

  const items = [];
  const parseErrors = [];

  if (fs.existsSync(itemsDirAbs)) {
    const entries = fs
      .readdirSync(itemsDirAbs, { withFileTypes: true })
      .filter((e) => e.isFile() && e.name.endsWith('.md') && !isSkippedItemFile(e.name))
      .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));

    const overlaid = new Set(overlayFiles.map((f) => path.resolve(f.abs)));
    for (const entry of entries) {
      const abs = path.join(itemsDirAbs, entry.name);
      if (path.resolve(abs) === inboxAbs) continue;
      if (overlaid.has(path.resolve(abs))) continue;
      const rel = relToRepo(repoRoot, abs);
      const parsed = parseItemContent(fs.readFileSync(abs, 'utf8'), rel);
      if (parsed.error) {
        parseErrors.push(parsed.error);
      } else {
        items.push({ ...parsed.item, absPath: abs });
      }
    }
  }

  for (const f of overlayFiles) {
    if (isSkippedItemFile(path.basename(f.abs)) || path.resolve(f.abs) === inboxAbs) continue;
    const rel = relToRepo(repoRoot, f.abs);
    const parsed = parseItemContent(f.content, rel);
    if (parsed.error) parseErrors.push(parsed.error);
    else items.push({ ...parsed.item, absPath: f.abs });
  }
  items.sort((a, b) => (a.file < b.file ? -1 : a.file > b.file ? 1 : 0));

  const openspec = presetOpenspec || discoverOpenSpecState(repoRoot);
  const isArchived = (id) => openspec.archivedNames.some((arch) => matchesArchivedId(arch, id));
  const archivedMatchesFor = (id) =>
    openspec.archivedNames.filter((arch) => matchesArchivedId(arch, id)).sort();

  const itemsById = new Map();
  for (const item of items) {
    item.isMilestone = isMilestoneItem(item, config);
    // A malformed proposed_on is ignored (check reports invalid-proposed-on).
    item.proposedOnValid = item.proposedOn !== null && isValidProposedOn(item.proposedOn);
    if (item.id && !itemsById.has(item.id)) {
      itemsById.set(item.id, item);
    }
  }

  // First pass: derive state for regular items.
  // An archived change only completes an item that was stamped with proposed_on
  // (by `propose`); an unstamped item that reuses an
  // archived id keeps its typed state and is flagged as archived-id-reuse. A typed
  // parked/dropped state wins over a completing archive (the work was set aside,
  // e.g. its change was archived to clear the way for park or drop).
  for (const item of items) {
    item.archivedIdReuse = null;
    if (item.isMilestone) continue;
    if (openspec.activeMap.has(item.id)) {
      const ch = openspec.activeMap.get(item.id);
      item.derivedState = ch.completedTasks > 0 ? 'applying' : 'proposed';
      item.taskProgress = { completed: ch.completedTasks, total: ch.totalTasks };
      continue;
    }
    item.taskProgress = null;
    const stamp = item.proposedOnValid ? item.proposedOn : null;
    const archiveMatches = item.id ? archivedMatchesFor(item.id) : [];
    const completingArchive = archiveMatches.find((arch) => archiveCompletesItem(arch, item.id, stamp));
    if (completingArchive && !HOLD_STATES.has(item.state)) {
      item.derivedState = 'done';
    } else {
      // Only hand states pass through; a typed derived-only state such as 'done'
      // (reported by check as invalid-state) must not count as done or be pruned.
      item.derivedState = HAND_STATES.has(item.state) ? item.state : 'idea';
      if (!stamp && archiveMatches.length > 0) {
        item.archivedIdReuse = archiveMatches[archiveMatches.length - 1];
      }
    }
  }

  const isIdDone = (depId) => {
    if (itemsById.has(depId)) {
      return itemsById.get(depId).derivedState === 'done';
    }
    return isArchived(depId);
  };

  // Second pass: derive state for milestones to fixed point.
  const milestones = items.filter((it) => it.isMilestone);
  for (const ms of milestones) {
    ms.derivedState = HAND_STATES.has(ms.state) ? ms.state : 'ready';
  }
  let changed = true;
  let guard = 0;
  while (changed && guard <= milestones.length + 1) {
    changed = false;
    guard += 1;
    for (const ms of milestones) {
      if (ms.state === 'parked' || ms.state === 'dropped') continue;
      if (ms.needs.length > 0 && ms.needs.every((depId) => isIdDone(depId))) {
        if (ms.derivedState !== 'done') {
          ms.derivedState = 'done';
          changed = true;
        }
      }
    }
  }

  const countsProposed = config.wip_count !== 'applying';
  const wipItems = items.filter(
    (it) =>
      !it.isMilestone &&
      (it.derivedState === 'applying' || (countsProposed && it.derivedState === 'proposed'))
  );
  // A change is an orphan when no regular item owns it; milestones are never
  // proposed, so a change named after a milestone is an orphan too.
  const isOrphanChange = (chName) => !itemsById.has(chName) || itemsById.get(chName).isMilestone;
  const orphanWipChanges = [];
  for (const [chName, ch] of openspec.activeMap.entries()) {
    if (isOrphanChange(chName)) {
      if (ch.completedTasks > 0 || countsProposed) {
        orphanWipChanges.push(chName);
      }
    }
  }
  const wipCount = wipItems.length + orphanWipChanges.length;

  return {
    repoRoot,
    config,
    configRaw,
    configLineMap,
    configRelPath,
    configExists,
    items,
    itemsById,
    parseErrors,
    openspec,
    isArchived,
    isIdDone,
    isOrphanChange,
    wipItems,
    orphanWipChanges,
    wipCount,
  };
}

// A ref starting with '-' would be read by git as an option; never pass it on.
export function isOptionLikeRef(ref) {
  return String(ref).trim().startsWith('-');
}

function gitRefExists(repoRoot, ref) {
  if (isOptionLikeRef(ref)) return false;
  try {
    execFileSync('git', ['rev-parse', '--verify', '--quiet', `${ref}^{object}`], {
      cwd: repoRoot,
      stdio: ['ignore', 'pipe', 'pipe'],
      timeout: 3000,
    });
    return true;
  } catch {
    return false;
  }
}

function detectCycles(itemsById) {
  const color = new Map();
  const stack = [];
  const cycles = [];
  const seenKeys = new Set();

  const sortedIds = [...itemsById.keys()].sort();

  function dfs(u) {
    color.set(u, 1);
    stack.push(u);
    const item = itemsById.get(u);
    const deps = item ? [...item.needs].sort() : [];
    for (const v of deps) {
      if (!itemsById.has(v)) continue;
      const c = color.get(v) || 0;
      if (c === 1) {
        const idx = stack.indexOf(v);
        const loop = stack.slice(idx);
        let minPos = 0;
        for (let k = 1; k < loop.length; k += 1) {
          if (loop[k] < loop[minPos]) minPos = k;
        }
        const canonical = [...loop.slice(minPos), ...loop.slice(0, minPos)];
        const key = canonical.join('->');
        if (!seenKeys.has(key)) {
          seenKeys.add(key);
          cycles.push({
            startId: canonical[0],
            path: [...canonical, canonical[0]].join(' -> '),
          });
        }
      } else if (c === 0) {
        dfs(v);
      }
    }
    stack.pop();
    color.set(u, 2);
  }

  for (const id of sortedIds) {
    if ((color.get(id) || 0) === 0) {
      dfs(id);
    }
  }
  return cycles;
}

export function runCheck(model) {
  const findings = [...model.parseErrors];
  const { config, configLineMap, configRelPath, items, itemsById, openspec, isArchived, repoRoot, wipCount } = model;
  const configRaw = model.configRaw || {};

  if (configRaw.wip_limit !== undefined && !(Number.isInteger(configRaw.wip_limit) && configRaw.wip_limit >= 1)) {
    findings.push({
      file: configRelPath,
      line: configLineMap.wip_limit || 1,
      rule: 'invalid-config',
      message: `wip_limit must be an integer >= 1 (got '${configRaw.wip_limit}')`,
    });
  }

  // Test the raw values: loadConfig falls back to the defaults for non-strings
  // (for example `wip_count: 1` or `on_done: true`), which must still be reported.
  const rawWipCount = configRaw.wip_count !== undefined ? configRaw.wip_count : config.wip_count;
  if (rawWipCount !== 'proposed+applying' && rawWipCount !== 'applying') {
    findings.push({
      file: configRelPath,
      line: configLineMap.wip_count || 1,
      rule: 'invalid-config',
      message: `wip_count must be 'proposed+applying' or 'applying' (got '${rawWipCount}')`,
    });
  }
  const rawOnDone = configRaw.on_done !== undefined ? configRaw.on_done : config.on_done;
  if (rawOnDone !== 'keep' && rawOnDone !== 'delete') {
    findings.push({
      file: configRelPath,
      line: configLineMap.on_done || 1,
      rule: 'invalid-config',
      message: `on_done must be 'keep' or 'delete' (got '${rawOnDone}')`,
    });
  }

  const seenIds = new Map();
  for (const item of items) {
    const idLine = item.lineMap.id || 1;
    if (!isValidChangeName(item.id)) {
      findings.push({
        file: item.file,
        line: idLine,
        rule: 'invalid-id',
        message: `'${item.id}' is not a valid OpenSpec change name (expected lowercase kebab-case, at most ${MAX_CHANGE_NAME_LENGTH} characters, not 'archive', not starting with a YYYY-MM-DD- date)`,
      });
    } else if (seenIds.has(item.id)) {
      findings.push({
        file: item.file,
        line: idLine,
        rule: 'duplicate-id',
        message: `duplicate item id '${item.id}' (already defined in ${seenIds.get(item.id)})`,
      });
    } else {
      seenIds.set(item.id, item.file);
    }

    if (item.proposedOn !== null && !item.proposedOnValid) {
      findings.push({
        file: item.file,
        line: item.lineMap.proposed_on || idLine,
        rule: 'invalid-proposed-on',
        message: `proposed_on '${item.proposedOn}' is not a valid YYYY-MM-DD date; it is ignored, so an archived change cannot mark this item done`,
      });
    }

    if (item.archivedIdReuse) {
      findings.push({
        file: item.file,
        line: idLine,
        rule: 'archived-id-reuse',
        message: archivedIdReuseMessage(item),
      });
    }

    if (!item.title.trim()) {
      findings.push({
        file: item.file,
        line: item.lineMap.title || idLine,
        rule: 'missing-title',
        message: "item has an empty 'title'",
      });
    }

    for (const problem of item.linkProblems || []) {
      findings.push({
        file: item.file,
        line: problem.line || idLine,
        rule: 'invalid-link',
        message: problem.message,
      });
    }

    for (const problem of item.touchesProblems || []) {
      findings.push({
        file: item.file,
        line: problem.line || idLine,
        rule: 'invalid-touches',
        message: problem.message,
      });
    }

    if (item.size !== null && !VALID_SIZE_RE.test(item.size.trim())) {
      findings.push({
        file: item.file,
        line: item.lineMap.size || 1,
        rule: 'invalid-size',
        message: `size '${item.size}' is not valid (allowed: xs, s, m, l, xl, or an integer 1-5)`,
      });
    }

    if (!HAND_STATES.has(item.state)) {
      findings.push({
        file: item.file,
        line: item.lineMap.state || 1,
        rule: 'invalid-state',
        message: `state '${item.state}' cannot be typed by hand (allowed: idea, ready, parked, dropped)`,
      });
    }

    if ((item.state === 'parked' || item.state === 'dropped') && (!item.reason || !item.reason.trim())) {
      findings.push({
        file: item.file,
        line: item.lineMap.reason || item.lineMap.state || 1,
        rule: 'missing-reason',
        message: `state '${item.state}' requires a non-empty 'reason'`,
      });
    }

    if ((item.state === 'parked' || item.state === 'dropped') && item.id && openspec.activeMap.has(item.id)) {
      findings.push({
        file: item.file,
        line: item.lineMap.state || 1,
        rule: 'parked-with-open-change',
        message: `state '${item.state}' but OpenSpec change '${item.id}' is still open; commit/push the work to the git ref, then remove or archive the change folder`,
      });
    }

    if (!item.isMilestone && item.id && openspec.activeMap.has(item.id) && item.proposedOn === null) {
      findings.push({
        file: item.file,
        line: idLine,
        rule: 'unstamped-open-change',
        message: `open change '${item.id}' has an item without proposed_on, so archiving it will not mark the item done; add proposed_on: ${
          changeCreatedOn(repoRoot, item.id) || todayLocal()
        }`,
      });
    }

    if (item.ref !== null && item.ref !== '') {
      if (isOptionLikeRef(item.ref)) {
        findings.push({
          file: item.file,
          line: item.lineMap.ref || 1,
          rule: 'missing-ref',
          message: `git ref '${item.ref}' is not a valid ref name (it starts with '-')`,
        });
      } else if (!gitRefExists(repoRoot, item.ref)) {
        findings.push({
          file: item.file,
          line: item.lineMap.ref || 1,
          rule: 'missing-ref',
          message: `git ref '${item.ref}' does not exist`,
        });
      }
    }

    if (item.track && config.tracks.length > 0 && !config.tracks.includes(item.track)) {
      findings.push({
        file: item.file,
        line: item.lineMap.track || 1,
        rule: 'invalid-track',
        message: `track '${item.track}' is not in configured tracks [${config.tracks.join(', ')}]`,
      });
    }

    item.needs.forEach((depId, idx) => {
      if (!itemsById.has(depId) && !isArchived(depId)) {
        findings.push({
          file: item.file,
          line: item.lineMap[`needs.${idx}`] || item.lineMap.needs || 1,
          rule: 'unknown-need',
          message: `needs unknown item id '${depId}'`,
        });
      } else if (!item.isMilestone && openspec.activeMap.has(item.id) && !model.isIdDone(depId)) {
        // needs gate only propose, so a change opened ahead of them (by hand or by
        // import) would otherwise look free on the board.
        findings.push({
          file: item.file,
          line: item.lineMap[`needs.${idx}`] || item.lineMap.needs || 1,
          rule: 'active-unmet-needs',
          message: `open change '${item.id}' needs '${depId}', which is not done; apply it after its needs, or remove the need if it does not hold`,
        });
      }
    });
  }

  for (const cyc of detectCycles(itemsById)) {
    const startItem = itemsById.get(cyc.startId);
    findings.push({
      file: startItem ? startItem.file : configRelPath,
      line: startItem ? startItem.lineMap.needs || 1 : 1,
      rule: 'dependency-cycle',
      message: `needs form a cycle: ${cyc.path}`,
    });
  }

  for (const chName of [...openspec.activeMap.keys()].sort()) {
    if (!model.isOrphanChange(chName)) continue;
    // Point at the repo-local change when it exists; a change the openspec CLI
    // lists from a planning home or store is reported against the config file.
    const metaAbs = path.join(repoRoot, 'openspec', 'changes', chName, '.openspec.yaml');
    const changeAbs = path.join(repoRoot, 'openspec', 'changes', chName);
    let reportFile = configRelPath;
    let where = ` (listed by the openspec CLI outside openspec/changes; see openspec status --change ${chName})`;
    if (fs.existsSync(metaAbs)) {
      reportFile = relToRepo(repoRoot, metaAbs);
      where = '';
    } else if (fs.existsSync(changeAbs)) {
      reportFile = relToRepo(repoRoot, changeAbs);
      where = '';
    }
    const ms = itemsById.get(chName);
    findings.push({
      file: reportFile,
      line: 1,
      rule: 'orphan-change',
      message: ms
        ? `open change '${chName}' is named after milestone '${chName}'; milestones are never proposed, so no roadmap item tracks it${where}`
        : `open change '${chName}' has no matching roadmap item${where}`,
    });
  }

  // Folders OpenSpec lists only because they wrap nested changes: not changes,
  // so they hold no WIP slot, but the nested work is invisible to OpenSpec.
  for (const wrapper of [...(openspec.nestedWrappers || [])].sort((a, b) => (a.name < b.name ? -1 : 1))) {
    const wrapperAbs = path.join(repoRoot, 'openspec', 'changes', wrapper.name);
    findings.push({
      file: fs.existsSync(wrapperAbs) ? relToRepo(repoRoot, wrapperAbs) : configRelPath,
      line: 1,
      rule: 'nested-change-directory',
      message: `'${wrapper.name}' is not a change: it wraps nested change folders, which OpenSpec does not support; move each nested change directly under the changes folder${
        wrapper.message ? ` (openspec: ${wrapper.message})` : ''
      }`,
    });
  }

  config.pins.forEach((pin, idx) => {
    const pinLine = configLineMap[`pins.${idx}`] || configLineMap.pins || 1;
    const pinId = pin && typeof pin === 'object' ? String(pin.id || '') : '';
    const pinReason = pin && typeof pin === 'object' ? String(pin.reason || '').trim() : '';
    if (!pinId || !itemsById.has(pinId)) {
      findings.push({
        file: configRelPath,
        line: pinLine,
        rule: 'invalid-pin',
        message: `pin references unknown item id '${pinId}'`,
      });
    }
    if (!pinReason) {
      findings.push({
        file: configRelPath,
        line: configLineMap[`pins.${idx}.reason`] || pinLine,
        rule: 'invalid-pin',
        message: `pin '${pinId || idx}' requires a non-empty 'reason'`,
      });
    }
  });

  const checkedMilestones = new Set();
  config.milestones.forEach((msId, idx) => {
    if (checkedMilestones.has(msId)) return;
    checkedMilestones.add(msId);
    if (!itemsById.has(msId)) {
      findings.push({
        file: configRelPath,
        line: configLineMap[`milestones.${idx}`] || configLineMap.milestones || 1,
        rule: 'invalid-milestone',
        message: `milestone '${msId}' has no matching item file`,
      });
      return;
    }
    const ms = itemsById.get(msId);
    if (ms.needs.length === 0) {
      findings.push({
        file: ms.file,
        line: ms.lineMap.needs || ms.lineMap.id || 1,
        rule: 'milestone-shape',
        message: `milestone '${msId}' has no needs, so it can never become done`,
      });
    }
    const extraSections = ms.presentSections.filter((sec) => sec !== 'outcome');
    if (extraSections.length > 0) {
      findings.push({
        file: ms.file,
        line: ms.sectionLines[extraSections[0]] || 1,
        rule: 'milestone-shape',
        message: `milestone '${msId}' may only have a '## Outcome' section (found: ${[...new Set(extraSections)].map((sec) => `'## ${sec}'`).join(', ')})`,
      });
    }
  });

  if (wipCount > config.wip_limit) {
    const activeLabels = [
      ...model.wipItems.map((it) => `${it.id} (${it.derivedState})`),
      ...model.orphanWipChanges.map((name) => `${name} (orphan)`),
    ];
    findings.push({
      file: configRelPath,
      line: configLineMap.wip_limit || 1,
      rule: 'wip-limit',
      message: `work in progress (${wipCount}) exceeds wip_limit (${config.wip_limit}): ${activeLabels.join(', ')}`,
      // The labels change when an open change gets an item; import compares by count and limit.
      key: `wip-limit:${wipCount}>${config.wip_limit}`,
    });
  }

  findings.sort((a, b) => {
    if (a.file !== b.file) return a.file < b.file ? -1 : 1;
    if (a.line !== b.line) return a.line - b.line;
    if (a.rule !== b.rule) return a.rule < b.rule ? -1 : 1;
    return a.message < b.message ? -1 : a.message > b.message ? 1 : 0;
  });

  return findings;
}

// Why propose would refuse an otherwise ready item, or null.
export function proposeBlocker(item) {
  if (!isValidChangeName(item.id)) return `invalid id '${item.id}'`;
  if (item.archivedIdReuse) return `id already used by archived change '${item.archivedIdReuse}'`;
  return null;
}

// Short readiness note for a pin that is not in the frontier.
function pinNote(p, needsLabel) {
  if (p.unmetNeeds.length > 0) return `${needsLabel}: ${p.unmetNeeds.join(', ')}`;
  if (p.derivedState === 'ready' && p.blocker) return `blocked: ${p.blocker}`;
  return p.derivedState;
}

function sizeToRank(size) {
  if (size === null || size === undefined || size === '') return Number.POSITIVE_INFINITY;
  const lower = String(size).trim().toLowerCase();
  if (Object.prototype.hasOwnProperty.call(SIZE_RANKS, lower)) {
    return SIZE_RANKS[lower];
  }
  const num = Number(lower);
  return Number.isFinite(num) && num > 0 ? num : Number.POSITIVE_INFINITY;
}

export function rankFrontier(model) {
  const { config, items, itemsById, isIdDone } = model;

  const dependents = new Map();
  for (const it of items) {
    dependents.set(it.id, []);
  }
  for (const it of items) {
    if (it.derivedState === 'done' || it.derivedState === 'dropped') continue;
    for (const depId of it.needs) {
      if (dependents.has(depId)) {
        dependents.get(depId).push(it.id);
      }
    }
  }

  const unfinishedMilestones = config.milestones.filter((mId) => {
    const ms = itemsById.get(mId);
    return ms && ms.derivedState !== 'done' && ms.derivedState !== 'dropped';
  });

  // Longest chain of unfinished work items hanging off a node, memoized per node.
  // The graph is a DAG once check passes; the in-progress set guards cycles so a
  // cyclic roadmap still terminates (dependency-cycle is reported by check).
  const chainMemo = new Map();
  const chainInProgress = new Set();
  function longestWorkChain(nodeId) {
    if (chainMemo.has(nodeId)) return chainMemo.get(nodeId);
    chainInProgress.add(nodeId);
    let best = 0;
    for (const nxt of dependents.get(nodeId) || []) {
      if (chainInProgress.has(nxt)) continue;
      const nxtItem = itemsById.get(nxt);
      if (!nxtItem || nxtItem.derivedState === 'done' || nxtItem.derivedState === 'dropped') continue;
      const sub = longestWorkChain(nxt);
      const step = nxtItem.isMilestone ? sub : 1 + sub;
      if (step > best) best = step;
    }
    chainInProgress.delete(nodeId);
    chainMemo.set(nodeId, best);
    return best;
  }

  function computeMetrics(startId) {
    const reachableAll = new Set();
    const queue = [startId];
    for (let qi = 0; qi < queue.length; qi += 1) {
      const cur = queue[qi];
      for (const nxt of dependents.get(cur) || []) {
        if (!reachableAll.has(nxt) && nxt !== startId) {
          reachableAll.add(nxt);
          queue.push(nxt);
        }
      }
    }

    let milestoneIdx = Number.POSITIVE_INFINITY;
    let servedMilestone = null;
    for (let i = 0; i < unfinishedMilestones.length; i += 1) {
      if (reachableAll.has(unfinishedMilestones[i])) {
        milestoneIdx = i;
        servedMilestone = unfinishedMilestones[i];
        break;
      }
    }

    let unblocksCount = 0;
    let unblocksIdeas = 0;
    for (const rId of reachableAll) {
      const rItem = itemsById.get(rId);
      if (rItem && !rItem.isMilestone && rItem.derivedState !== 'done' && rItem.derivedState !== 'dropped') {
        unblocksCount += 1;
        if (rItem.derivedState === 'idea') unblocksIdeas += 1;
      }
    }

    const chainLength = 1 + longestWorkChain(startId);
    const item = itemsById.get(startId);
    const sizeRank = sizeToRank(item?.size);

    return {
      milestoneIdx,
      servedMilestone,
      chainLength,
      unblocksCount,
      unblocksIdeas,
      sizeRank,
    };
  }

  const metricsById = new Map();
  for (const it of items) {
    if (!it.isMilestone) {
      metricsById.set(it.id, computeMetrics(it.id));
    }
  }

  // Items propose would refuse (invalid id, or an id already used by an archived
  // change) never enter the frontier; the board lists them as blocked.
  const frontier = items.filter(
    (it) =>
      !it.isMilestone &&
      it.derivedState === 'ready' &&
      proposeBlocker(it) === null &&
      it.needs.every((depId) => isIdDone(depId))
  );

  // A declared `touches` shared with an open change only reorders; it never blocks.
  const touchOverlapsById = new Map(frontier.map((it) => [it.id, touchOverlapsFor(model, it)]));

  frontier.sort((a, b) => {
    const ma = metricsById.get(a.id);
    const mb = metricsById.get(b.id);
    if (ma.milestoneIdx !== mb.milestoneIdx) {
      return ma.milestoneIdx - mb.milestoneIdx;
    }
    const oa = touchOverlapsById.get(a.id).length > 0 ? 1 : 0;
    const ob = touchOverlapsById.get(b.id).length > 0 ? 1 : 0;
    if (oa !== ob) {
      return oa - ob;
    }
    if (ma.chainLength !== mb.chainLength) {
      return mb.chainLength - ma.chainLength;
    }
    if (ma.unblocksCount !== mb.unblocksCount) {
      return mb.unblocksCount - ma.unblocksCount;
    }
    if (ma.sizeRank !== mb.sizeRank) {
      return ma.sizeRank - mb.sizeRank;
    }
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });

  const activePins = [];
  const frontierSet = new Set(frontier.map((it) => it.id));
  for (const pin of config.pins) {
    if (!pin || typeof pin !== 'object' || !pin.id) continue;
    const item = itemsById.get(String(pin.id));
    if (!item || item.derivedState === 'done' || item.derivedState === 'dropped') continue;
    const unmetNeeds = item.needs.filter((depId) => !isIdDone(depId));
    activePins.push({
      id: item.id,
      title: item.title,
      reason: String(pin.reason || '').trim(),
      derivedState: item.derivedState,
      inFrontier: frontierSet.has(item.id),
      unmetNeeds,
      blocker: proposeBlocker(item),
      item,
    });
  }

  const wipReached = model.wipCount >= config.wip_limit;
  let suggested = null;
  let suggestedSource = null;
  let suggestedPinReason = null;

  if (!wipReached) {
    const readyPin = activePins.find((p) => p.inFrontier);
    if (readyPin) {
      suggested = readyPin.item;
      suggestedSource = 'pin';
      suggestedPinReason = readyPin.reason;
    } else if (frontier.length > 0) {
      suggested = frontier[0];
      suggestedSource = 'frontier';
    }
  }

  return {
    frontier,
    metricsById,
    touchOverlapsById,
    activePins,
    unfinishedMilestones,
    wipReached,
    suggested,
    suggestedSource,
    suggestedPinReason,
  };
}

export function buildSeed(item) {
  const firstWhyLine = (item.sections.why || '')
    .split('\n')
    .map((l) => l.trim())
    .find((l) => l.length > 0);
  const description = firstWhyLine ? `${item.title} - ${firstWhyLine}` : item.title;

  const goal = (item.sections.outcome || item.title)
    .split('\n')
    .map((l) => l.replace(/^\s*[-*]\s+/, '').trim())
    .filter(Boolean)
    .join('; ');

  const links = item.links || [];
  const whyBody = item.sections.why || 'See roadmap item motivation.';
  const whyText = links.length > 0 ? `${whyBody}\n\nTracker: ${links.join(', ')}` : whyBody;
  const outcomeText = item.sections.outcome || `- ${item.title}`;

  const proposalParts = [
    `# Proposal: ${item.title}`,
    '',
    '## Why',
    '',
    whyText,
    '',
    '## What Changes',
    '',
    outcomeText,
    '',
  ];

  return {
    id: item.id,
    title: item.title,
    description,
    goal,
    proposal: proposalParts.join('\n'),
    proof: item.sections.proof || '',
    openQuestions: item.sections.openQuestions || '',
    links,
  };
}

function readInboxLines(repoRoot) {
  const inboxPath = path.join(repoRoot, 'roadmap', 'inbox.md');
  if (!fs.existsSync(inboxPath)) return [];
  return fs
    .readFileSync(inboxPath, 'utf8')
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#') && !l.startsWith('<!--'));
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// Board groups shared by the text and HTML boards, in display order.
function boardGroups(model, ranking) {
  const regular = model.items.filter((it) => !it.isMilestone);
  const frontierIds = new Set(ranking.frontier.map((f) => f.id));
  return [
    { key: 'applying', label: 'Applying', items: regular.filter((it) => it.derivedState === 'applying') },
    { key: 'proposed', label: 'Proposed', items: regular.filter((it) => it.derivedState === 'proposed') },
    { key: 'ready', label: 'Ready (Frontier)', items: ranking.frontier },
    {
      key: 'blocked',
      label: 'Blocked',
      items: regular.filter((it) => it.derivedState === 'ready' && !frontierIds.has(it.id)),
    },
    { key: 'idea', label: 'Ideas', items: regular.filter((it) => it.derivedState === 'idea') },
    { key: 'parked', label: 'Parked', items: regular.filter((it) => it.derivedState === 'parked') },
    { key: 'done', label: 'Done', items: regular.filter((it) => it.derivedState === 'done') },
    { key: 'dropped', label: 'Dropped', items: regular.filter((it) => it.derivedState === 'dropped') },
  ];
}

// Configured milestones (config order, duplicates removed) with need progress.
function boardMilestones(model) {
  return [...new Set(model.config.milestones)]
    .map((id) => model.itemsById.get(id))
    .filter(Boolean)
    .map((ms) => ({
      item: ms,
      doneNeeds: ms.needs.filter((d) => model.isIdDone(d)).length,
      totalNeeds: ms.needs.length,
    }));
}

function itemExtras(model, it) {
  const extras = [];
  if (it.track) extras.push(`track:${it.track}`);
  if (it.size) extras.push(`size:${it.size}`);
  if (it.taskProgress && it.taskProgress.total > 0) {
    extras.push(`tasks:${it.taskProgress.completed}/${it.taskProgress.total}`);
  }
  if (it.derivedState === 'ready') {
    const unmet = it.needs.filter((d) => !model.isIdDone(d));
    if (unmet.length > 0) extras.push(`needs:${unmet.join(',')}`);
    const blocker = proposeBlocker(it);
    if (blocker) extras.push(`blocked:${blocker}`);
  }
  if (it.ref) extras.push(`ref:${it.ref}`);
  if (it.links && it.links.length > 0) extras.push(`link:${it.links.join(',')}`);
  return extras;
}

function renderStatusText(model, ranking) {
  const { config, wipCount, repoRoot } = model;
  const out = [];
  out.push(`Roadmap Board (WIP: ${wipCount}/${config.wip_limit}, mode: ${config.wip_count})`);
  out.push('='.repeat(64));

  if (ranking.activePins.length > 0) {
    out.push('');
    out.push('Pins (config order):');
    for (const p of ranking.activePins) {
      const tag = p.inFrontier ? 'ready' : pinNote(p, 'blocked by');
      out.push(`  * ${p.id} [${tag}] - ${p.title}`);
      out.push(`    reason: ${p.reason}`);
    }
  }

  const milestones = boardMilestones(model);
  if (milestones.length > 0) {
    out.push('');
    out.push('Milestones:');
    for (const { item: ms, doneNeeds, totalNeeds } of milestones) {
      out.push(`  - [${ms.derivedState === 'done' ? 'x' : ' '}] ${ms.id}: ${ms.title} (${doneNeeds}/${totalNeeds} needs done)`);
    }
  }

  for (const { label, items: list } of boardGroups(model, ranking)) {
    if (list.length === 0) continue;
    out.push('');
    out.push(`${label} (${list.length}):`);
    for (const it of list) {
      const extras = itemExtras(model, it);
      const suffix = extras.length > 0 ? ` (${extras.join(', ')})` : '';
      out.push(`  - ${it.id}: ${it.title}${suffix}`);
      if ((it.derivedState === 'parked' || it.derivedState === 'dropped') && it.reason) {
        out.push(`    reason: ${it.reason}`);
      }
    }
  }

  const overlaps = findSpecOverlaps(model);
  if (overlaps.length > 0) {
    out.push('');
    out.push('Spec overlap between active changes (sequence them or expect conflicting requirements):');
    out.push(...overlapLines(overlaps));
  }

  const inbox = readInboxLines(repoRoot);
  if (inbox.length > 0) {
    out.push('');
    out.push(`Inbox (${inbox.length}):`);
    for (const line of inbox) {
      out.push(`  ${line.startsWith('-') ? line : `- ${line}`}`);
    }
  }

  return out.join('\n');
}

// What each active change touches: its specs/<capability>/ deltas (`specs`)
// and the `touches` its item declares (`declared`). Computed once per model.
function activeTouchSets(model) {
  if (model.activeTouchSetsCache) return model.activeTouchSetsCache;
  const caps = specDeltaCapabilities(model);
  const sets = new Map();
  for (const [id, specs] of caps) {
    const item = model.itemsById.get(id);
    sets.set(id, { specs, declared: item ? item.touches || [] : [] });
  }
  model.activeTouchSetsCache = sets;
  return sets;
}

// Every pair of active changes that modify the same spec capability (`capabilities`)
// or share a name through a declared `touches` on either side (`touches`).
export function findSpecOverlaps(model) {
  const sets = activeTouchSets(model);
  const ids = [...sets.keys()];
  const overlaps = [];
  for (let i = 0; i < ids.length; i += 1) {
    for (let j = i + 1; j < ids.length; j += 1) {
      const a = sets.get(ids[i]);
      const b = sets.get(ids[j]);
      const capabilities = a.specs.filter((c) => b.specs.includes(c));
      const aAll = new Set([...a.specs, ...a.declared]);
      const bAll = new Set([...b.specs, ...b.declared]);
      const touches = [...aAll].filter((c) => bAll.has(c) && !capabilities.includes(c)).sort();
      if (capabilities.length > 0 || touches.length > 0) overlaps.push({ changes: [ids[i], ids[j]], capabilities, touches });
    }
  }
  return overlaps;
}

// Active changes that touch a name the item declares in `touches`.
export function touchOverlapsFor(model, item) {
  const out = [];
  if (!item || !item.touches || item.touches.length === 0) return out;
  for (const [id, set] of activeTouchSets(model)) {
    if (id === item.id) continue;
    const all = new Set([...set.specs, ...set.declared]);
    const shared = item.touches.filter((c) => all.has(c));
    if (shared.length > 0) out.push({ change: id, touches: shared });
  }
  return out;
}

function specDeltaCapabilities(model) {
  const caps = new Map();
  for (const id of [...model.openspec.activeMap.keys()].sort()) {
    let dir = path.join(model.repoRoot, 'openspec', 'changes', id);
    if (!fs.existsSync(dir) && model.openspec.source !== 'filesystem') {
      const st = queryChangeStatus(model.repoRoot, id);
      const root = st && typeof st.changeRoot === 'string' && st.changeRoot.trim() ? st.changeRoot : null;
      if (root) dir = path.isAbsolute(root) ? root : path.resolve(model.repoRoot, root);
    }
    let names = [];
    try {
      names = fs
        .readdirSync(path.join(dir, 'specs'), { withFileTypes: true })
        .filter((d) => d.isDirectory() && !d.name.startsWith('.'))
        .map((d) => d.name)
        .sort();
    } catch {
      names = [];
    }
    caps.set(id, names);
  }
  return caps;
}

function overlapText(o, esc = (s) => s) {
  const names = (list) => list.map((c) => `'${esc(c)}'`).join(', ');
  const parts = [];
  if (o.capabilities.length > 0) parts.push(`both modify spec ${names(o.capabilities)}`);
  if (o.touches.length > 0) parts.push(`both touch ${names(o.touches)}`);
  return `${esc(o.changes[0])} and ${esc(o.changes[1])} ${parts.join('; ')}`;
}

function overlapLines(overlaps) {
  return overlaps.map((o) => `  - ${overlapText(o)}`);
}

// Dependency graph as a Mermaid flowchart: an arrow points from a need to the
// item that needs it. Dropped items are left out.
export function renderStatusMermaid(model, ranking) {
  const frontier = new Set(ranking.frontier.map((it) => it.id));
  const visible = model.items.filter((it) => it.derivedState !== 'dropped' && it.id);
  const nodeId = new Map(visible.map((it, i) => [it.id, `n${i}`]));
  const label = (it) =>
    `${it.id}: ${it.title}`
      .replace(/[\r\n\u2028\u2029]+/g, ' ')
      .replace(/#/g, '#35;')
      .replace(/"/g, '#quot;')
      .replace(/</g, '#lt;')
      .replace(/>/g, '#gt;');
  const cls = (it) => {
    if (it.isMilestone) return it.derivedState === 'done' ? 'milestoneDone' : 'milestone';
    if (it.derivedState === 'ready') return frontier.has(it.id) ? 'frontier' : 'blocked';
    return it.derivedState;
  };
  const out = [
    'flowchart LR',
    '  classDef idea fill:#f1f5f9,stroke:#94a3b8,stroke-dasharray:4 3',
    '  classDef frontier fill:#dcfce7,stroke:#16a34a',
    '  classDef blocked fill:#fef9c3,stroke:#ca8a04',
    '  classDef proposed fill:#dbeafe,stroke:#2563eb',
    '  classDef applying fill:#bfdbfe,stroke:#1d4ed8',
    '  classDef parked fill:#e5e7eb,stroke:#6b7280',
    '  classDef done fill:#e2e8f0,stroke:#64748b,color:#64748b',
    '  classDef milestone fill:#fae8ff,stroke:#a21caf',
    '  classDef milestoneDone fill:#f5d0fe,stroke:#86198f,color:#64748b',
  ];
  for (const it of visible) {
    const shape = it.isMilestone ? `(["${label(it)}"])` : `["${label(it)}"]`;
    out.push(`  ${nodeId.get(it.id)}${shape}:::${cls(it)}`);
  }
  // A need that is no item but an archived change is finished work: draw it as done.
  const archivedNeeds = [
    ...new Set(visible.flatMap((it) => it.needs).filter((dep) => !nodeId.has(dep) && !model.itemsById.has(dep) && model.isArchived(dep))),
  ].sort();
  archivedNeeds.forEach((dep, i) => {
    nodeId.set(dep, `d${i}`);
    out.push(`  d${i}["${label({ id: dep, title: '' }).replace(/: $/, '')}"]:::done`);
  });
  for (const it of visible) {
    for (const dep of it.needs) {
      if (nodeId.has(dep)) out.push(`  ${nodeId.get(dep)} --> ${nodeId.get(it.id)}`);
    }
  }
  return out.join('\n');
}

// The diagram block a Markdown file carries between these markers: written by
// status --format mermaid --write, verified by --check (paths relative to the repository).
const DIAGRAM_BEGIN = '<!-- roadmap-diagram:begin -->';
const DIAGRAM_END = '<!-- roadmap-diagram:end -->';
const FENCE = '`'.repeat(3);

function diagramBlock(graph) {
  return [DIAGRAM_BEGIN, `${FENCE}mermaid`, graph, FENCE, DIAGRAM_END].join('\n');
}

// LF text in, LF text out: the block replaced between the markers, or appended when
// they are missing (found tells which).
function spliceDiagramBlock(text, block) {
  const begin = text.indexOf(DIAGRAM_BEGIN);
  const end = begin === -1 ? -1 : text.indexOf(DIAGRAM_END, begin);
  if (begin !== -1 && end !== -1) {
    return { text: text.slice(0, begin) + block + text.slice(end + DIAGRAM_END.length), found: true };
  }
  if (text === '') return { text: `${block}\n`, found: false };
  return { text: `${text.replace(/\n*$/, '\n')}\n${block}\n`, found: false };
}

function writeDiagramBlock(repoRoot, file, graph) {
  const abs = path.resolve(repoRoot, file);
  const raw = fs.existsSync(abs) ? fs.readFileSync(abs, 'utf8') : '';
  const eol = raw.includes('\r\n') ? '\r\n' : '\n';
  const next = spliceDiagramBlock(raw.replace(/\r\n/g, '\n'), diagramBlock(graph)).text.replace(/\n/g, eol);
  if (next === raw) return { exitCode: 0, stdout: `${file}: the roadmap diagram is current`, stderr: '' };
  try {
    fs.mkdirSync(path.dirname(abs), { recursive: true });
    fs.writeFileSync(abs, next, 'utf8');
  } catch (err) {
    return { exitCode: 1, stdout: '', stderr: `Error: writing ${file} failed (${err.message}).` };
  }
  return { exitCode: 0, stdout: `Wrote the roadmap diagram to ${file}`, stderr: '' };
}

function checkDiagramBlock(repoRoot, file, graph) {
  const abs = path.resolve(repoRoot, file);
  const fix = `run: roadmap.mjs status --format mermaid --write ${file}`;
  if (!fs.existsSync(abs)) {
    return { exitCode: 1, stdout: '', stderr: `${file}: the file does not exist; ${fix}` };
  }
  const text = fs.readFileSync(abs, 'utf8').replace(/\r\n/g, '\n');
  const spliced = spliceDiagramBlock(text, diagramBlock(graph));
  if (!spliced.found) {
    return { exitCode: 1, stdout: '', stderr: `${file}: no roadmap diagram block (${DIAGRAM_BEGIN} ... ${DIAGRAM_END}); ${fix}` };
  }
  if (spliced.text !== text) {
    return { exitCode: 1, stdout: '', stderr: `${file}: the roadmap diagram is stale; ${fix}` };
  }
  return { exitCode: 0, stdout: `${file}: the roadmap diagram is current`, stderr: '' };
}

function renderStatusHtml(model, ranking) {
  const { config, wipCount, repoRoot } = model;
  const card = (it) => {
    const extras = itemExtras(model, it).filter((e) => !e.startsWith('link:'));
    const links = (it.links || []).map((l) =>
      isWebLink(l)
        ? `<a href="${escapeHtml(l)}" rel="noopener noreferrer">${escapeHtml(l)}</a>`
        : escapeHtml(l)
    );
    return [
      '<div class="card">',
      `<strong>${escapeHtml(it.id)}</strong>`,
      `<div>${escapeHtml(it.title)}</div>`,
      extras.length > 0 ? `<div class="meta">${escapeHtml(extras.join(' · '))}</div>` : '',
      links.length > 0 ? `<div class="meta">link: ${links.join(', ')}</div>` : '',
      (it.derivedState === 'parked' || it.derivedState === 'dropped') && it.reason
        ? `<small>reason: ${escapeHtml(it.reason)}</small>`
        : '',
      '</div>',
    ].join('');
  };

  const pinsHtml =
    ranking.activePins.length > 0
      ? `<section class="panel"><h2>Pins</h2><ul>${ranking.activePins
          .map((p) => {
            const tag = p.inFrontier ? 'ready' : pinNote(p, 'blocked by');
            return `<li><strong>${escapeHtml(p.id)}</strong> [${escapeHtml(tag)}] ${escapeHtml(p.title)}<br><small>reason: ${escapeHtml(p.reason)}</small></li>`;
          })
          .join('')}</ul></section>`
      : '';

  const milestones = boardMilestones(model);
  const milestonesHtml =
    milestones.length > 0
      ? `<section class="panel"><h2>Milestones</h2><ul>${milestones
          .map(
            ({ item: ms, doneNeeds, totalNeeds }) =>
              `<li><strong>${escapeHtml(ms.id)}</strong>: ${escapeHtml(ms.title)} ` +
              `<progress max="${totalNeeds || 1}" value="${doneNeeds}"></progress> ` +
              `${doneNeeds}/${totalNeeds} needs done${ms.derivedState === 'done' ? ' (done)' : ''}</li>`
          )
          .join('')}</ul></section>`
      : '';

  const colsHtml = boardGroups(model, ranking)
    .map(
      ({ key, label, items: list }) =>
        `<section class="col col-${escapeHtml(key)}"><h2>${escapeHtml(label)} (${list.length})</h2>${list
          .map(card)
          .join('')}</section>`
    )
    .join('');

  const overlaps = findSpecOverlaps(model);
  const overlapsHtml =
    overlaps.length > 0
      ? `<section class="panel"><h2>Spec overlap between active changes</h2><ul>${overlaps
          .map((o) => `<li>${overlapText(o, escapeHtml)}</li>`)
          .join('')}</ul></section>`
      : '';

  const inbox = readInboxLines(repoRoot);
  const inboxHtml =
    inbox.length > 0
      ? `<section class="panel"><h2>Inbox (${inbox.length})</h2><ul>${inbox
          .map((line) => `<li>${escapeHtml(line.replace(/^-\s*/, ''))}</li>`)
          .join('')}</ul></section>`
      : '';

  return [
    '<!doctype html>',
    '<html lang="en"><head><meta charset="utf-8"><title>Roadmap Board</title>',
    '<style>body{font-family:system-ui,sans-serif;margin:1.5rem;background:#f8fafc;color:#0f172a}',
    '.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:1rem}',
    '.col,.panel{background:#e2e8f0;padding:.75rem;border-radius:8px}',
    '.panel{margin-bottom:1rem}.panel ul{margin:.25rem 0;padding-left:1.25rem}',
    '.card{background:#fff;padding:.6rem;margin-top:.5rem;border-radius:6px;box-shadow:0 1px 2px rgba(0,0,0,.08)}',
    '.meta{color:#475569;font-size:.85em}</style>',
    `</head><body><h1>Roadmap Board (WIP ${wipCount}/${config.wip_limit}, mode: ${escapeHtml(config.wip_count)})</h1>`,
    pinsHtml,
    milestonesHtml,
    overlapsHtml,
    `<div class="grid">${colsHtml}</div>`,
    inboxHtml,
    '</body></html>',
  ]
    .filter(Boolean)
    .join('\n');
}

// Format a string for a front matter line so parseScalar reads it back as the
// same string: double-quote (JSON) anything that would otherwise parse as a
// non-string or be mangled by the line-based YAML reader.
// Double-quoted YAML string. JSON.stringify leaves U+2028/U+2029 raw, and the
// line-based parser would treat them as line ends, so escape them too.
function quoteYamlString(s) {
  return JSON.stringify(s).replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029');
}

export function formatFrontMatterString(value) {
  const s = String(value);
  const needsQuotes =
    s === '' ||
    s === 'null' ||
    s === '~' ||
    s === 'true' ||
    s === 'false' ||
    /^-?\d+$/.test(s) ||
    /^\s|\s$/.test(s) ||
    /^['"\-|>[{]/.test(s) ||
    /[:#]/.test(s) ||
    /[\u0000-\u001f\u007f\u2028\u2029]/.test(s);
  return needsQuotes ? quoteYamlString(s) : s;
}

// A front matter / config value: strings are quoted when needed; arrays are
// written as a one-line flow list of such strings.
export function formatYamlValue(value) {
  if (Array.isArray(value)) {
    return `[${value
      .map((v) => {
        const f = formatFrontMatterString(v);
        // Inside a flow list, commas and brackets also need quoting.
        return !f.startsWith('"') && /[,[\]{}'"]/.test(f) ? quoteYamlString(String(v)) : f;
      })
      .join(', ')}]`;
  }
  return formatFrontMatterString(value);
}

export function updateItemFrontMatter(absPath, updates) {
  const raw = fs.readFileSync(absPath, 'utf8').replace(/\r\n/g, '\n');
  const lines = raw.split('\n');
  let endIdx = -1;
  for (let i = 1; i < lines.length; i += 1) {
    if (lines[i].trim() === '---') {
      endIdx = i;
      break;
    }
  }
  if (lines[0]?.trim() !== '---' || endIdx === -1) {
    throw new Error(`Cannot update malformed front matter in ${absPath}`);
  }
  const fmLines = lines.slice(1, endIdx);
  const bodyLines = lines.slice(endIdx);
  fs.writeFileSync(absPath, ['---', ...rewriteYamlLines(fmLines, updates), ...bodyLines].join('\n'), 'utf8');
}

// Rewrite top-level keys in YAML lines (front matter or config.yaml).
export function rewriteYamlLines(fmLines, updates) {
  const pending = new Map(Object.entries(updates).filter(([, v]) => v !== undefined));
  const updatedKeys = new Set(pending.keys());

  // Replace the first occurrence of each updated key in place, and drop the old
  // value's continuation lines (block scalar or list) plus any later duplicate
  // of the key, so the parser reads back exactly the value written here.
  const updatedFm = [];
  let skippingContinuation = false;
  for (const line of fmLines) {
    const m = line.match(/^([A-Za-z0-9_-]+)\s*:(?=\s|$)/);
    if (m) {
      skippingContinuation = false;
      if (updatedKeys.has(m[1])) {
        skippingContinuation = true;
        if (pending.has(m[1])) {
          updatedFm.push(`${m[1]}: ${formatYamlValue(pending.get(m[1]))}`);
          pending.delete(m[1]);
        }
        continue;
      }
    } else if (skippingContinuation && /^(\s+\S|-|#)/.test(line)) {
      continue;
    } else if (!line.trim()) {
      // Blank lines keep the current skipping mode (block scalars may contain them).
    } else {
      skippingContinuation = false;
    }
    updatedFm.push(line);
  }

  for (const [k, val] of pending.entries()) {
    updatedFm.push(`${k}: ${formatYamlValue(val)}`);
  }
  return updatedFm;
}

function parseJsonOutput(out) {
  const text = String(out || '').trim();
  try {
    return JSON.parse(text);
  } catch {
    const start = text.indexOf('{');
    const end = text.lastIndexOf('}');
    if (start === -1 || end <= start) return null;
    try {
      return JSON.parse(text.slice(start, end + 1));
    } catch {
      return null;
    }
  }
}

function nonEmptyString(v) {
  return typeof v === 'string' && v.trim() ? v.trim() : null;
}

// Resolve where proposal.md belongs from `openspec status --change <id> --json`
// output (OpenSpec 2.x: changeRoot, artifactPaths.<id>.resolvedOutputPath,
// planningHome.changesDir), then from the change.path that `openspec new change
// --json` reported (createdChangeDir). Falls back to the repo-local
// openspec/changes/<id> only when the CLI output names no path.
export function resolveProposalTarget(status, repoRoot, changeId, createdChangeDir = null) {
  const abs = (p) => path.resolve(repoRoot, p);
  if (status && typeof status === 'object') {
    const changeRoot = nonEmptyString(status.changeRoot);
    const artifactPaths =
      status.artifactPaths && typeof status.artifactPaths === 'object' ? status.artifactPaths : {};
    const candidates = [
      artifactPaths.proposal,
      ...Object.values(artifactPaths).filter((entry) => entry && entry.outputPath === 'proposal.md'),
    ];
    for (const entry of candidates) {
      const resolved = entry && typeof entry === 'object' ? nonEmptyString(entry.resolvedOutputPath) : null;
      if (resolved && !/[*?]/.test(resolved)) {
        const proposalPath = abs(resolved);
        return {
          changeDir: changeRoot ? abs(changeRoot) : path.dirname(proposalPath),
          proposalPath,
          source: 'openspec-status',
        };
      }
    }
    if (changeRoot) {
      return { changeDir: abs(changeRoot), proposalPath: path.join(abs(changeRoot), 'proposal.md'), source: 'openspec-status' };
    }
    const changesDir = status.planningHome && typeof status.planningHome === 'object'
      ? nonEmptyString(status.planningHome.changesDir)
      : null;
    if (changesDir) {
      const changeDir = path.join(abs(changesDir), changeId);
      return { changeDir, proposalPath: path.join(changeDir, 'proposal.md'), source: 'openspec-status' };
    }
  }
  const created = nonEmptyString(createdChangeDir);
  if (created) {
    const changeDir = abs(created);
    return { changeDir, proposalPath: path.join(changeDir, 'proposal.md'), source: 'openspec-new' };
  }
  const changeDir = path.join(repoRoot, 'openspec', 'changes', changeId);
  return { changeDir, proposalPath: path.join(changeDir, 'proposal.md'), source: 'fallback' };
}

// Run an openspec subcommand that prints JSON. In JSON mode OpenSpec reports
// errors on stdout ({ status: [diagnostic] }) with a non-zero exit, so stdout is
// parsed on failure too. Returns { ok, parsed, stderr, error }.
function runOpenspecJson(repoRoot, args, timeout = 15000) {
  try {
    const out = execOpenspec(args, {
      cwd: repoRoot,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      timeout,
      env: { ...process.env, ...OPENSPEC_EXEC_ENV },
    });
    return { ok: true, parsed: parseJsonOutput(out), stderr: '', error: null };
  } catch (err) {
    return {
      ok: false,
      parsed: parseJsonOutput(err.stdout),
      stderr: err.stderr ? String(err.stderr).trim() : '',
      error: err,
    };
  }
}

// `openspec instructions create --json` is OpenSpec's project check for creating
// a change: it reports a missing root (root: null) instead of creating one, plus
// any change.create lifecycle actions. Null when the CLI cannot answer (older CLI).
function queryCreateInstructions(repoRoot) {
  const res = runOpenspecJson(repoRoot, ['instructions', 'create', '--json']);
  return res.parsed && typeof res.parsed === 'object' ? res.parsed : null;
}

function describeLifecycleActions(lifecycle, checkpoint) {
  const actions = Array.isArray(lifecycle?.[checkpoint]) ? lifecycle[checkpoint] : [];
  return actions.map((a) => {
    const head = `  - ${a.id || a.title || 'action'} (${a.mode || 'suggest'}): ${a.title || ''}`.trimEnd();
    // OpenSpec's handling text offers suggest-mode actions by title and description.
    const description = String(a.description || '').trim();
    const descLines = description
      ? description.split('\n').filter((l) => l.trim()).map((l, i) => `    ${i === 0 ? 'Description: ' : '  '}${l.trim()}`)
      : [];
    const body = String(a.instructions || '')
      .split('\n')
      .filter((l) => l.trim())
      .map((l) => `    | ${l}`);
    return [head, ...descLines, ...body].join('\n');
  });
}

function queryChangeStatus(repoRoot, changeId) {
  const res = runOpenspecJson(repoRoot, ['status', '--change', changeId, '--json']);
  return res.ok ? res.parsed : null;
}

function openChangeRefusal(subcommand, id) {
  return [
    `Refused: '${id}' still has an open OpenSpec change, which keeps it in progress and holding a WIP slot.`,
    `${
      subcommand === 'park'
        ? 'Commit and push the work to the git ref you will record'
        : 'Commit and push any work worth keeping to a git ref'
    }, remove or archive the change folder (openspec status --change ${id} shows where it lives), then re-run ${subcommand}.`,
    'Prefer removing it for unfinished work: archiving merges its spec deltas into the main specs.',
  ].join('\n');
}

// Boolean flags never consume the next argument; value flags take the next
// argument (or --flag=value). A value flag with no value is recorded as true so
// callers report their usage message. '--' ends flag parsing.
export function parseArgs(argv) {
  const positional = [];
  const flags = {};
  const errors = [];
  let flagsDone = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (flagsDone || !arg.startsWith('--') || arg === '--') {
      if (arg === '--' && !flagsDone) {
        flagsDone = true;
      } else {
        positional.push(arg);
      }
      continue;
    }
    const eqIdx = arg.indexOf('=');
    const key = eqIdx === -1 ? arg.slice(2) : arg.slice(2, eqIdx);
    const inlineValue = eqIdx === -1 ? undefined : arg.slice(eqIdx + 1);
    if (BOOLEAN_FLAGS.has(key)) {
      if (inlineValue !== undefined) {
        errors.push(`--${key} does not take a value`);
      }
      flags[key] = true;
    } else if (VALUE_FLAGS.has(key)) {
      if (inlineValue !== undefined) {
        flags[key] = inlineValue;
      } else {
        const next = argv[i + 1];
        const nextIsFlag =
          next !== undefined && next.startsWith('--') && (BOOLEAN_FLAGS.has(next.slice(2).split('=')[0]) || VALUE_FLAGS.has(next.slice(2).split('=')[0]));
        if (next !== undefined && !nextIsFlag) {
          flags[key] = next;
          i += 1;
        } else {
          flags[key] = true;
        }
      }
    } else {
      errors.push(`unknown option --${key}`);
    }
  }
  return { positional, flags, errors };
}

const USAGE_TEXT = [
  'Usage: roadmap.mjs <subcommand> [options]',
  '',
  'Subcommands:',
  '  status [--json | --format text|html|mermaid]      Print the derived roadmap board (mermaid: dependency graph)',
  '  next [--json]                                     Suggest the next item under the WIP cap and explain why',
  '  check                                             Run gate checks (<file>:<line>: <rule>: <message>), exit 1 on findings',
  '  seed <id> [--json]                                Print seeded description, goal, and proposal',
  '  init                                              Create roadmap/config.yaml, inbox.md, and sample item; print the adoption snippet',
  '  add "<idea>"                                      Append a one-line idea to roadmap/inbox.md',
  '  propose <id> [--schema <name>] [--force]          Gate-check, run openspec new change, stamp proposed_on, write proposal.md',
  '  park <id> --ref <git-ref> --reason "<why>"        Park an item on an existing git ref (refused while its change is open)',
  '  drop <id> --reason "<why>"                        Drop an item with a recorded reason (refused while its change is open)',
  '  prune                                             Delete done non-milestone item files when on_done: delete',
  '  import <plan.json|-> [--dry-run]                  Validate a plan (milestones, items, inbox) and add it; never overwrites',
  '  needs <id> [--add <ids>] [--remove <ids>]         Add or remove dependencies (comma-separated ids), refusing cycles',
  '  help                                              Show this help',
  '',
  'Options:',
  '  --repo <path>      Repository root to operate on (default: current directory)',
  '  --json             Machine-readable output (status, next, seed)',
  '  --format <fmt>     Board format for status: text (default), html, or mermaid',
  '  --write <file>     With --format mermaid: put the graph in the marked block of <file> (created or appended if missing)',
  '  --check <file>     With --format mermaid: exit 1 when the marked block of <file> is missing or stale',
  '  --schema <name>    OpenSpec schema passed to openspec new change (propose)',
  '  --ref <git-ref>    Existing git ref holding parked work (park; must not start with -)',
  '  --reason "<why>"   Reason recorded for park or drop',
  '  --force            propose: confirm change.create.before lifecycle actions were handled',
  '  --dry-run          import: validate and show what would be written, write nothing',
  '  --add, --remove    needs: comma-separated item ids to add or remove',
  '  --help             Show this help',
  '  --                 Treat all following arguments as positional',
  '',
  'Environment:',
  '  ROADMAP_TODAY=YYYY-MM-DD          Override the date propose stamps as proposed_on',
  '  ROADMAP_DISABLE_OPENSPEC_CLI=1    Skip the openspec CLI and read repo-local openspec/changes only (no warning)',
  '  ROADMAP_OPENSPEC_BIN=<path>       Use this openspec (executable, .cmd/.bat shim, or bin/openspec.js) instead of PATH lookup',
].join('\n');

// ---------------------------------------------------------------------------
// import: write a validated plan (skeleton) of milestones, items, inbox lines.

const PLAN_ITEM_KEYS = new Set(['id', 'title', 'state', 'track', 'size', 'needs', 'touches', 'link', 'why', 'outcome', 'proof', 'openQuestions']);
const PLAN_MILESTONE_KEYS = new Set(['id', 'title', 'outcome', 'needs']);
const IMPORT_STATES = new Set(['idea', 'ready']);

// Render an item (or milestone) file from a plan entry. Front matter is written
// with the same quoting rules the script uses elsewhere, so it parses back exactly.
export function renderItemFile(entry, { milestone = false } = {}) {
  const fm = [['id', entry.id], ['title', entry.title]];
  if (!milestone && entry.track) fm.push(['track', entry.track]);
  fm.push(['needs', entry.needs || []]);
  if (!milestone && entry.size !== undefined && entry.size !== null && entry.size !== '') fm.push(['size', String(entry.size)]);
  fm.push(['state', milestone ? 'ready' : entry.state || 'idea']);
  if (!milestone && entry.proposedOn) fm.push(['proposed_on', entry.proposedOn]);
  if (!milestone && Array.isArray(entry.touches) && entry.touches.length > 0) fm.push(['touches', entry.touches]);
  if (!milestone && entry.link !== undefined) fm.push(['link', Array.isArray(entry.link) ? entry.link : String(entry.link)]);
  const lines = ['---', ...fm.map(([k, v]) => `${k}: ${formatYamlValue(v)}`), '---', ''];
  const section = (heading, text) => {
    const body = typeof text === 'string' ? text.trim() : '';
    if (body) lines.push(`## ${heading}`, '', body, '');
  };
  if (milestone) {
    section('Outcome', entry.outcome);
  } else {
    section('Why', entry.why);
    section('Outcome', entry.outcome);
    section('Proof', entry.proof);
    section('Open questions', entry.openQuestions);
  }
  return lines.join('\n');
}

function validatePlanShape(plan) {
  const errors = [];
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) {
    return ['plan must be a JSON object with optional "milestones", "items", and "inbox" arrays'];
  }
  for (const key of Object.keys(plan)) {
    if (!['milestones', 'items', 'inbox'].includes(key)) errors.push(`unknown top-level key "${key}"`);
  }
  for (const key of ['milestones', 'items', 'inbox']) {
    if (plan[key] !== undefined && !Array.isArray(plan[key])) errors.push(`"${key}" must be an array`);
  }
  if (errors.length > 0) return errors;

  const isText = (v) => v === undefined || typeof v === 'string';
  const isIdList = (v) => v === undefined || (Array.isArray(v) && v.every((x) => typeof x === 'string' && x.trim()));
  (plan.milestones || []).forEach((m, i) => {
    const where = `milestones[${i}]${m && typeof m.id === 'string' ? ` (${m.id})` : ''}`;
    if (!m || typeof m !== 'object' || Array.isArray(m)) return errors.push(`${where} must be an object`);
    for (const k of Object.keys(m)) if (!PLAN_MILESTONE_KEYS.has(k)) errors.push(`${where}: unknown key "${k}"`);
    if (typeof m.id !== 'string' || !m.id.trim()) errors.push(`${where}: "id" is required`);
    if (typeof m.title !== 'string' || !m.title.trim()) errors.push(`${where}: "title" is required`);
    if (typeof m.outcome !== 'string' || !m.outcome.trim()) errors.push(`${where}: "outcome" is required`);
    else if (/^##\s/m.test(m.outcome)) errors.push(`${where}: "outcome" must not contain a '## ' heading line`);
    if (!isIdList(m.needs) || !m.needs || m.needs.length === 0) errors.push(`${where}: "needs" must be a non-empty list of item ids`);
    return undefined;
  });
  (plan.items || []).forEach((it, i) => {
    const where = `items[${i}]${it && typeof it.id === 'string' ? ` (${it.id})` : ''}`;
    if (!it || typeof it !== 'object' || Array.isArray(it)) return errors.push(`${where} must be an object`);
    for (const k of Object.keys(it)) if (!PLAN_ITEM_KEYS.has(k)) errors.push(`${where}: unknown key "${k}"`);
    if (typeof it.id !== 'string' || !it.id.trim()) errors.push(`${where}: "id" is required`);
    if (typeof it.title !== 'string' || !it.title.trim()) errors.push(`${where}: "title" is required`);
    if (it.state !== undefined && !IMPORT_STATES.has(it.state)) errors.push(`${where}: "state" must be "idea" or "ready" (got ${JSON.stringify(it.state)})`);
    if (!isIdList(it.needs)) errors.push(`${where}: "needs" must be a list of item ids`);
    if (it.touches !== undefined && !(Array.isArray(it.touches) && it.touches.every((x) => typeof x === 'string' && x.trim() !== '' && !/\s/.test(x)))) {
      errors.push(`${where}: "touches" must be a list of names without whitespace`);
    }
    for (const k of ['track', 'why', 'outcome', 'proof', 'openQuestions']) {
      if (!isText(it[k])) errors.push(`${where}: "${k}" must be text`);
      else if (k !== 'track' && typeof it[k] === 'string' && /^##\s/m.test(it[k])) {
        errors.push(`${where}: "${k}" must not contain a '## ' heading line (it would start a new section)`);
      }
    }
    if (it.size !== undefined && typeof it.size !== 'string' && typeof it.size !== 'number') errors.push(`${where}: "size" must be text or a number`);
    if (it.link !== undefined && typeof it.link !== 'string' && !Array.isArray(it.link)) errors.push(`${where}: "link" must be text or a list`);
    if (it.state === 'ready') {
      for (const k of ['why', 'outcome', 'proof']) {
        if (typeof it[k] !== 'string' || !it[k].trim()) errors.push(`${where}: a "ready" item needs a concrete "${k}"`);
      }
    }
    return undefined;
  });
  (plan.inbox || []).forEach((line, i) => {
    if (typeof line !== 'string' || !line.trim() || /\n/.test(line)) errors.push(`inbox[${i}] must be one non-empty line of text`);
  });
  return errors;
}

// Validate a plan against the current roadmap without writing anything.
// Returns { errors, files, milestoneIds, inbox, newFindings, notedFindings }.
export function planImport(repoRoot, plan, baseModel = loadRoadmapModel(repoRoot)) {
  const errors = validatePlanShape(plan);
  if (errors.length > 0) return { errors, files: [], milestoneIds: [], inbox: [], newFindings: [], notedFindings: [] };

  const itemsDirAbs = path.resolve(repoRoot, baseModel.config.items_dir);
  const entries = [
    ...(plan.milestones || []).map((m) => ({ entry: m, milestone: true })),
    ...(plan.items || []).map((it) => ({ entry: it, milestone: false })),
  ];
  const seen = new Set();
  const files = [];
  for (const { entry, milestone } of entries) {
    const id = entry.id.trim();
    if (seen.has(id)) errors.push(`id '${id}' appears more than once in the plan`);
    seen.add(id);
    if (baseModel.itemsById.has(id)) {
      errors.push(`id '${id}' already exists in ${baseModel.itemsById.get(id).file}; import only adds items (use 'needs' or edit the item to change it)`);
    }
    const abs = path.join(itemsDirAbs, `${id}.md`);
    if (isSkippedItemFile(`${id}.md`) || path.resolve(abs) === path.resolve(repoRoot, 'roadmap', 'inbox.md')) {
      errors.push(`id '${id}' would be written as ${relToRepo(repoRoot, abs)}, which the roadmap skips as a non-item file; choose another id`);
    }
    if (fs.existsSync(abs) && !baseModel.itemsById.has(id)) {
      errors.push(`${relToRepo(repoRoot, abs)} already exists; import never overwrites files`);
    }
    // An item for a change that is already open is stamped as propose would have stamped it,
    // so archiving that change marks the item done.
    const proposedOn =
      !milestone && baseModel.openspec.activeMap.has(id) ? changeCreatedOn(repoRoot, id) || todayLocal() : undefined;
    files.push({ abs, content: renderItemFile({ ...entry, id, proposedOn }, { milestone }), id, milestone });
  }
  // A milestone already listed in config (but missing its file) is not listed twice.
  const milestoneIds = (plan.milestones || [])
    .map((m) => m.id.trim())
    .filter((id) => !baseModel.config.milestones.includes(id));
  const inbox = (plan.inbox || []).map((l) => l.trim());
  if (errors.length > 0) return { errors, files, milestoneIds, inbox, newFindings: [], notedFindings: [] };

  // Any check finding that appears only once the plan is overlaid is the plan's fault.
  // A finding with a key (wip-limit) is compared by that key, not by its wording.
  const fmt = (f) => `${f.file}:${f.line}: ${f.rule}: ${f.message}`;
  const keyOf = (f) => f.key || fmt(f);
  const before = new Set(runCheck(baseModel).map(keyOf));
  const after = loadRoadmapModel(repoRoot, {
    overlayFiles: files,
    extraMilestones: milestoneIds,
    openspec: baseModel.openspec,
  });
  const added = runCheck(after).filter((f) => !before.has(keyOf(f)));
  // An unmet need of an open change states the repository's truth, not a plan error:
  // reported, never a reason to refuse (refusing would push the plan to hide the need).
  const isNoted = (f) => f.rule === 'active-unmet-needs';
  const newFindings = added.filter((f) => !isNoted(f)).map(fmt);
  const notedFindings = added.filter(isNoted).map(fmt);
  return { errors, files, milestoneIds, inbox, newFindings, notedFindings };
}

function appendInboxLines(repoRoot, lines) {
  if (lines.length === 0) return;
  const inboxFile = path.join(repoRoot, 'roadmap', 'inbox.md');
  fs.mkdirSync(path.dirname(inboxFile), { recursive: true });
  if (!fs.existsSync(inboxFile)) fs.writeFileSync(inboxFile, '# Roadmap Inbox\n\n', 'utf8');
  const existing = fs.readFileSync(inboxFile, 'utf8');
  const prefix = existing.endsWith('\n') || existing.length === 0 ? '' : '\n';
  fs.appendFileSync(inboxFile, prefix + lines.map((l) => (l.startsWith('- ') ? l : `- ${l}`)).join('\n') + '\n', 'utf8');
}

function writeConfigMilestones(repoRoot, model, milestoneIds) {
  if (milestoneIds.length === 0) return;
  const configPath = path.join(repoRoot, 'roadmap', 'config.yaml');
  const all = [...model.config.milestones, ...milestoneIds];
  if (!fs.existsSync(configPath)) {
    fs.mkdirSync(path.dirname(configPath), { recursive: true });
    fs.writeFileSync(configPath, `milestones: ${formatYamlValue(all)}\n`, 'utf8');
    return;
  }
  const lines = fs.readFileSync(configPath, 'utf8').replace(/\r\n/g, '\n').split('\n');
  const trailing = lines.length > 0 && lines[lines.length - 1] === '' ? lines.pop() : null;
  const out = rewriteYamlLines(lines, { milestones: all });
  if (trailing !== null) out.push('');
  fs.writeFileSync(configPath, out.join('\n'), 'utf8');
}

// ---------------------------------------------------------------------------
// needs: add or remove dependencies without hand-editing YAML lists.

export function planNeedsChange(model, id, add, remove) {
  const item = model.itemsById.get(id);
  if (!item) return { error: `Unknown roadmap item '${id}'.` };
  const errors = [];
  for (const dep of add) {
    if (dep === id) errors.push(`'${id}' cannot need itself`);
    else if (!model.itemsById.has(dep) && !model.isArchived(dep)) errors.push(`unknown item id '${dep}'`);
    else if (item.needs.includes(dep)) errors.push(`'${id}' already needs '${dep}'`);
  }
  for (const dep of remove) {
    if (!item.needs.includes(dep)) errors.push(`'${id}' does not need '${dep}'`);
  }
  const next = [...item.needs.filter((d) => !remove.includes(d)), ...add.filter((d, i) => add.indexOf(d) === i)];
  if (item.isMilestone && next.length === 0) {
    errors.push(`milestone '${id}' must keep at least one need (an empty milestone can never be done)`);
  }
  if (errors.length === 0) {
    const trial = new Map(model.itemsById);
    trial.set(id, { ...item, needs: next });
    const cycles = detectCycles(trial).filter((c) => c.path.split(' -> ').includes(id));
    if (cycles.length > 0) errors.push(`that would create a dependency cycle: ${cycles[0].path}`);
  }
  return errors.length > 0 ? { error: `Refused: ${errors.join('; ')}.` } : { item, next };
}

function splitIdList(v) {
  if (v === undefined) return [];
  if (v === true) return null;
  return String(v)
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean);
}

export function executeCli(argv, cwd = process.cwd()) {
  const { positional, flags, errors } = parseArgs(argv);
  const subcommand = positional[0];

  if (!subcommand || subcommand === 'help' || flags.help) {
    return { exitCode: 0, stdout: USAGE_TEXT, stderr: '' };
  }
  if (errors.length > 0) {
    return {
      exitCode: 1,
      stdout: '',
      stderr: `${errors.map((e) => `Error: ${e}`).join('\n')}\nRun 'roadmap.mjs help' for usage.`,
    };
  }
  if (flags.repo === true) {
    return { exitCode: 1, stdout: '', stderr: 'Error: --repo requires a path.' };
  }
  // A bare --schema must not silently fall back to the default schema.
  if (flags.schema !== undefined && !(typeof flags.schema === 'string' && flags.schema.trim())) {
    return { exitCode: 1, stdout: '', stderr: 'Error: --schema requires a name.' };
  }
  if (flags.format !== undefined && !(typeof flags.format === 'string' && STATUS_FORMATS.has(flags.format))) {
    return { exitCode: 1, stdout: '', stderr: "Error: --format must be 'text', 'html', or 'mermaid'." };
  }
  for (const key of ['write', 'check']) {
    if (flags[key] === undefined) continue;
    if (flags[key] === true || !String(flags[key]).trim()) {
      return { exitCode: 1, stdout: '', stderr: `Error: --${key} requires a file path.` };
    }
    if (flags.format !== 'mermaid') {
      return { exitCode: 1, stdout: '', stderr: 'Error: --write and --check need --format mermaid.' };
    }
  }
  if (flags.write !== undefined && flags.check !== undefined) {
    return { exitCode: 1, stdout: '', stderr: 'Error: use --write or --check, not both.' };
  }
  const repoRoot = flags.repo ? path.resolve(cwd, String(flags.repo)) : path.resolve(cwd);

  if (subcommand === 'init') {
    const roadmapDir = path.join(repoRoot, 'roadmap');
    fs.mkdirSync(roadmapDir, { recursive: true });
    const configFile = path.join(roadmapDir, 'config.yaml');
    const inboxFile = path.join(roadmapDir, 'inbox.md');
    const sampleFile = path.join(roadmapDir, 'example-first-item.md');
    const created = [];

    if (!fs.existsSync(configFile)) {
      fs.writeFileSync(
        configFile,
        [
          'items_dir: roadmap',
          'tracks: []',
          'wip_limit: 2',
          'wip_count: proposed+applying',
          'milestones: []',
          'pins: []',
          'on_done: keep',
          '',
        ].join('\n'),
        'utf8'
      );
      created.push('roadmap/config.yaml');
    }
    if (!fs.existsSync(inboxFile)) {
      fs.writeFileSync(
        inboxFile,
        ['# Roadmap Inbox', '', '<!-- One-line ideas go here before shaping. -->', ''].join('\n'),
        'utf8'
      );
      created.push('roadmap/inbox.md');
    }
    if (!fs.existsSync(sampleFile)) {
      fs.writeFileSync(
        sampleFile,
        [
          '---',
          'id: example-first-item',
          'title: Replace this example item with your first shaped change',
          'needs: []',
          'size: xs',
          'state: idea',
          '---',
          '',
          '## Why',
          '',
          'Capture why the change matters before creating an OpenSpec change folder.',
          '',
          '## Outcome',
          '',
          '- Describe the observable behavior or structural outcome.',
          '',
          '## Proof',
          '',
          '- Automated check or test command verifying the outcome.',
          '',
          '## Open questions',
          '',
          '- Shape this item and mark `state: ready` when ready to enter the frontier.',
          '',
        ].join('\n'),
        'utf8'
      );
      created.push('roadmap/example-first-item.md');
    }

    return {
      exitCode: 0,
      stdout: [
        created.length > 0 ? `Initialized: ${created.join(', ')}` : 'Roadmap files already present.',
        '',
        'Add the following snippet to your repository agent instructions (printed only, not auto-applied):',
        '',
        ADOPTION_SNIPPET,
      ].join('\n'),
      stderr: '',
    };
  }

  if (subcommand === 'add') {
    const ideaText = positional.slice(1).join(' ').trim();
    if (!ideaText) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs add "<idea>"' };
    }
    const roadmapDir = path.join(repoRoot, 'roadmap');
    fs.mkdirSync(roadmapDir, { recursive: true });
    const inboxFile = path.join(roadmapDir, 'inbox.md');
    if (!fs.existsSync(inboxFile)) {
      fs.writeFileSync(inboxFile, '# Roadmap Inbox\n\n', 'utf8');
    }
    const existing = fs.readFileSync(inboxFile, 'utf8');
    const prefix = existing.endsWith('\n') || existing.length === 0 ? '' : '\n';
    const bullet = ideaText.startsWith('- ') ? ideaText : `- ${ideaText}`;
    fs.appendFileSync(inboxFile, `${prefix}${bullet}\n`, 'utf8');
    return { exitCode: 0, stdout: `Added to roadmap/inbox.md: ${bullet}`, stderr: '' };
  }

  const model = loadRoadmapModel(repoRoot);
  // Read-only commands still run when OpenSpec was not fully consulted, but say so on stderr.
  const openspecWarning = model.openspec.warning ? `Warning: ${model.openspec.warning}` : '';
  const withWarning = (res) => ({
    ...res,
    stderr: [openspecWarning, res.stderr].filter(Boolean).join('\n'),
  });
  const activeList = () => [
    ...model.wipItems.map((it) => ({ id: it.id, state: it.derivedState })),
    ...model.orphanWipChanges.map((name) => ({ id: name, state: 'orphan' })),
  ];

  if (subcommand === 'check') {
    const findings = runCheck(model);
    if (findings.length === 0) {
      return withWarning({ exitCode: 0, stdout: 'OK: roadmap check passed.', stderr: '' });
    }
    const lines = findings.map((f) => `${f.file}:${f.line}: ${f.rule}: ${f.message}`);
    return withWarning({ exitCode: 1, stdout: lines.join('\n'), stderr: '' });
  }

  if (subcommand === 'import') {
    const source = positional[1];
    if (!source) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs import <plan.json|-> [--dry-run]' };
    }
    let plan;
    try {
      const text = source === '-' ? fs.readFileSync(0, 'utf8') : fs.readFileSync(path.resolve(cwd, source), 'utf8');
      plan = JSON.parse(text);
    } catch (err) {
      return { exitCode: 1, stdout: '', stderr: `Error: cannot read plan ${source}: ${err.message}` };
    }
    const result = planImport(repoRoot, plan, model);
    const summary = [
      ...result.files.map((f) => `  ${f.milestone ? 'milestone' : 'item     '} ${relToRepo(repoRoot, f.abs)}`),
      ...(result.milestoneIds.length > 0
        ? [`  config    ${model.configRelPath}: milestones += ${result.milestoneIds.join(', ')}`]
        : []),
      ...result.inbox.map((l) => `  inbox     ${l}`),
      ...(result.notedFindings.length > 0
        ? ['', 'Check will report (open changes ahead of their needs):', ...result.notedFindings.map((f) => `  ${f}`)]
        : []),
    ];
    if (result.errors.length > 0 || result.newFindings.length > 0) {
      return withWarning({
        exitCode: 1,
        stdout: '',
        stderr: [
          'Refused: the plan is not valid; nothing was written.',
          ...result.errors.map((e) => `  - ${e}`),
          ...(result.newFindings.length > 0 ? ['Check findings the plan would add:', ...result.newFindings.map((f) => `  ${f}`)] : []),
        ].join('\n'),
      });
    }
    if (flags['dry-run']) {
      return withWarning({
        exitCode: 0,
        stdout: ['Dry run: the plan is valid. It would write:', ...summary, '', 'Run again without --dry-run to write it.'].join('\n'),
        stderr: '',
      });
    }
    // Write item files first and roll them back if any write fails, so a failed
    // import leaves the roadmap as it was; config and inbox are touched last.
    const written = [];
    try {
      for (const f of result.files) {
        fs.mkdirSync(path.dirname(f.abs), { recursive: true });
        fs.writeFileSync(f.abs, f.content, { encoding: 'utf8', flag: 'wx' });
        written.push(f.abs);
      }
    } catch (err) {
      for (const abs of written) fs.rmSync(abs, { force: true });
      return withWarning({
        exitCode: 1,
        stdout: '',
        stderr: `Error: writing the plan failed (${err.message}); the files written so far were removed, nothing else changed.`,
      });
    }
    try {
      writeConfigMilestones(repoRoot, model, result.milestoneIds);
      appendInboxLines(repoRoot, result.inbox);
    } catch (err) {
      return withWarning({
        exitCode: 1,
        stdout: '',
        stderr: [
          `Error: the item files were written, but updating config.yaml or inbox.md failed (${err.message}).`,
          result.milestoneIds.length > 0 ? `Add these ids to 'milestones' in ${model.configRelPath} by hand: ${result.milestoneIds.join(', ')}` : '',
          result.inbox.length > 0 ? `Add these lines to roadmap/inbox.md by hand: ${result.inbox.join(' | ')}` : '',
        ]
          .filter(Boolean)
          .join('\n'),
      });
    }
    return withWarning({ exitCode: 0, stdout: ['Imported:', ...summary].join('\n'), stderr: '' });
  }

  if (subcommand === 'needs') {
    const id = positional[1];
    const add = splitIdList(flags.add);
    const remove = splitIdList(flags.remove);
    if (!id || add === null || remove === null || add.length + remove.length === 0) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs needs <id> [--add <dep>[,<dep>...]] [--remove <dep>[,<dep>...]]' };
    }
    const change = planNeedsChange(model, id, add, remove);
    if (change.error) return withWarning({ exitCode: 1, stdout: '', stderr: change.error });
    updateItemFrontMatter(change.item.absPath, { needs: change.next });
    return withWarning({
      exitCode: 0,
      stdout: `Updated ${change.item.file}: needs: [${change.next.join(', ')}]`,
      stderr: '',
    });
  }

  if (subcommand === 'status') {
    const ranking = rankFrontier(model);
    if (flags.json) {
      return withWarning({
        exitCode: 0,
        stdout: JSON.stringify(
          {
            wip: { count: model.wipCount, limit: model.config.wip_limit, mode: model.config.wip_count },
            active: activeList(),
            pins: ranking.activePins.map(({ item, ...rest }) => rest),
            // Board groups in display order (ids; 'ready' is the ranked frontier).
            groups: Object.fromEntries(
              boardGroups(model, ranking).map(({ key, items: list }) => [key, list.map((it) => it.id)])
            ),
            milestones: boardMilestones(model).map(({ item: ms, doneNeeds, totalNeeds }) => ({
              id: ms.id,
              title: ms.title,
              state: ms.derivedState,
              doneNeeds,
              totalNeeds,
            })),
            openspec: { source: model.openspec.source, warning: model.openspec.warning },
            specOverlaps: findSpecOverlaps(model),
            items: model.items.map((it) => ({
              id: it.id,
              title: it.title,
              isMilestone: it.isMilestone,
              typedState: it.state,
              state: it.derivedState,
              track: it.track,
              size: it.size,
              needs: it.needs,
              ref: it.ref,
              reason: it.reason,
              proposedOn: it.proposedOn,
              links: it.links,
              touches: it.touches,
              archivedIdReuse: it.archivedIdReuse || null,
              taskProgress: it.taskProgress,
            })),
          },
          null,
          2
        ),
        stderr: '',
      });
    }
    if (flags.format === 'html') {
      return withWarning({ exitCode: 0, stdout: renderStatusHtml(model, ranking), stderr: '' });
    }
    if (flags.format === 'mermaid') {
      const graph = renderStatusMermaid(model, ranking);
      if (flags.write !== undefined) return withWarning(writeDiagramBlock(repoRoot, String(flags.write), graph));
      if (flags.check !== undefined) return withWarning(checkDiagramBlock(repoRoot, String(flags.check), graph));
      return withWarning({ exitCode: 0, stdout: graph, stderr: '' });
    }
    return withWarning({ exitCode: 0, stdout: renderStatusText(model, ranking), stderr: '' });
  }

  if (subcommand === 'next') {
    const ranking = rankFrontier(model);
    const unproposableReady = () =>
      model.items.filter((it) => !it.isMilestone && it.derivedState === 'ready' && proposeBlocker(it) !== null);
    if (flags.json) {
      const m = ranking.suggested ? ranking.metricsById.get(ranking.suggested.id) : null;
      return withWarning({
        exitCode: 0,
        stdout: JSON.stringify(
          {
            wip: { count: model.wipCount, limit: model.config.wip_limit, reached: ranking.wipReached },
            // Items and orphan changes holding WIP slots (what blocks new work when reached).
            active: activeList(),
            pins: ranking.activePins.map(({ item, ...rest }) => rest),
            notProposable: unproposableReady().map((it) => ({ id: it.id, reason: proposeBlocker(it) })),
            suggested: ranking.suggested
              ? {
                  id: ranking.suggested.id,
                  title: ranking.suggested.title,
                  source: ranking.suggestedSource,
                  pinReason: ranking.suggestedPinReason,
                  links: ranking.suggested.links,
                  touches: ranking.suggested.touches,
                  touchOverlaps: touchOverlapsFor(model, ranking.suggested),
                  metrics: {
                    servedMilestone: m.servedMilestone,
                    chainLength: m.chainLength,
                    unblocksCount: m.unblocksCount,
                    unblocksIdeas: m.unblocksIdeas,
                    size: ranking.suggested.size,
                  },
                }
              : null,
            frontier: ranking.frontier.map((it) => ({
              id: it.id,
              title: it.title,
              touchOverlaps: ranking.touchOverlapsById.get(it.id),
            })),
          },
          null,
          2
        ),
        stderr: '',
      });
    }

    const lines = [];
    if (ranking.activePins.length > 0) {
      lines.push('Pins (in config order):');
      for (const p of ranking.activePins) {
        const stateNote = p.inFrontier ? 'ready' : pinNote(p, 'blocked by needs');
        lines.push(`  - ${p.id} [${stateNote}]: ${p.reason}`);
      }
      lines.push('');
    }

    if (ranking.wipReached) {
      const activeNames = [
        ...model.wipItems.map((it) => `${it.id} (${it.derivedState})`),
        ...model.orphanWipChanges.map((n) => `${n} (orphan)`),
      ];
      lines.push(
        `WIP limit reached (${model.wipCount}/${model.config.wip_limit}, mode: ${model.config.wip_count}).`
      );
      lines.push(
        `New changes start only under a work-in-progress cap (default 2), set by wip_limit in roadmap/config.yaml. Finish and archive active work before starting another item: ${activeNames.join(', ')}`
      );
      return withWarning({ exitCode: 0, stdout: lines.join('\n'), stderr: '' });
    }

    const skipped = unproposableReady();
    const skippedLines = skipped.length > 0
      ? [
          '',
          'Ready but not suggested, because propose would refuse them (run check for details):',
          ...skipped.map((it) => `  - ${it.id}: ${proposeBlocker(it)}`),
        ]
      : [];

    if (!ranking.suggested) {
      lines.push('No ready items in the frontier (all items are done, blocked on needs, ideas, parked, or dropped).');
      lines.push(...skippedLines);
      return withWarning({ exitCode: 0, stdout: lines.join('\n'), stderr: '' });
    }

    const s = ranking.suggested;
    const m = ranking.metricsById.get(s.id);
    lines.push(`Suggested next: ${s.id} - ${s.title}`);
    if (s.links && s.links.length > 0) lines.push(`Tracker: ${s.links.join(', ')}`);
    lines.push('Why:');
    if (ranking.suggestedSource === 'pin') {
      lines.push(`  - Pinned in roadmap/config.yaml: ${ranking.suggestedPinReason}`);
    }
    lines.push(`  - Ready in frontier (needs done: ${s.needs.length > 0 ? s.needs.join(', ') : 'none'})`);
    lines.push(
      `  - Earliest unfinished milestone served: ${m.servedMilestone ? m.servedMilestone : 'none'}`
    );
    lines.push(`  - Remaining dependency chain length: ${m.chainLength}`);
    lines.push(
      `  - Remaining work items unblocked: ${m.unblocksCount}${
        m.unblocksIdeas > 0
          ? ` (${m.unblocksIdeas} still unshaped ideas, so this ranking leans on dependencies that may change when they are shaped)`
          : ''
      }`
    );
    lines.push(`  - Size: ${s.size || 'unsized'}`);
    for (const o of touchOverlapsFor(model, s)) {
      lines.push(
        `Touches ${o.touches.map((c) => `'${c}'`).join(', ')}, which open change ${o.change} also touches: sequence them or expect conflicting edits`
      );
    }
    lines.push(
      `  - Work in progress: ${model.wipCount}/${model.config.wip_limit} (mode: ${model.config.wip_count}); changes run under a work-in-progress cap (default 2), set by wip_limit`
    );
    lines.push('');
    lines.push(`Confirm with a human before running: propose ${s.id}`);
    lines.push(...skippedLines);
    return withWarning({ exitCode: 0, stdout: lines.join('\n'), stderr: '' });
  }

  if (subcommand === 'seed') {
    const id = positional[1];
    if (!id) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs seed <id> [--json]' };
    }
    const item = model.itemsById.get(id);
    if (!item) {
      return { exitCode: 1, stdout: '', stderr: `Unknown roadmap item '${id}'.` };
    }
    if (item.isMilestone) {
      return { exitCode: 1, stdout: '', stderr: `Item '${id}' is a milestone and cannot be seeded as a change.` };
    }
    const seed = buildSeed(item);
    if (flags.json) {
      return { exitCode: 0, stdout: JSON.stringify(seed, null, 2), stderr: '' };
    }
    const lines = [
      `Description: ${seed.description}`,
      `Goal: ${seed.goal}`,
      '',
      '--- proposal.md ---',
      seed.proposal.trimEnd(),
    ];
    if (seed.proof) {
      lines.push('', '--- first tasks (from ## Proof) ---', seed.proof);
    }
    if (seed.openQuestions) {
      lines.push('', '--- open questions ---', seed.openQuestions);
    }
    return { exitCode: 0, stdout: lines.join('\n'), stderr: '' };
  }

  if (subcommand === 'propose') {
    const id = positional[1];
    if (!id) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs propose <id> [--schema <name>]' };
    }
    const item = model.itemsById.get(id);
    if (!item) {
      return { exitCode: 1, stdout: '', stderr: `Refused: unknown roadmap item '${id}'.` };
    }
    if (item.isMilestone) {
      return { exitCode: 1, stdout: '', stderr: `Refused: '${id}' is a milestone, not a change.` };
    }
    if (!isValidChangeName(item.id)) {
      return { exitCode: 1, stdout: '', stderr: `Refused: '${item.id}' is not a valid OpenSpec change name.` };
    }
    if (item.archivedIdReuse) {
      return { exitCode: 1, stdout: '', stderr: `Refused: ${archivedIdReuseMessage(item)}.` };
    }
    if (item.derivedState !== 'ready') {
      return {
        exitCode: 1,
        stdout: '',
        stderr: `Refused: item '${id}' is in state '${item.derivedState}' (must be 'ready').`,
      };
    }
    const unmet = item.needs.filter((depId) => !model.isIdDone(depId));
    if (unmet.length > 0) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: `Refused: item '${id}' has unfinished needs: ${unmet.join(', ')}.`,
      };
    }
    if (model.wipCount >= model.config.wip_limit) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: `Refused: WIP limit reached (${model.wipCount}/${model.config.wip_limit}). Finish and archive active work first.`,
      };
    }

    if (model.openspec.rootError) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: `Refused: openspec cannot resolve this repository's OpenSpec root: ${formatDiagnostic(model.openspec.rootError)}`,
      };
    }
    const createInfo = queryCreateInstructions(repoRoot);
    if (createInfo && createInfo.root === null) {
      const diag = openSpecDiagnostic(createInfo);
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          `Refused: no OpenSpec root was found for this repository${diag ? ` (${formatDiagnostic(diag)})` : ''}.`,
          'propose never lets `openspec new change` create a root as a side effect; run `openspec init` (or select a store) first.',
        ].join('\n'),
      };
    }
    const lifecycleError = createInfo && createInfo.lifecycleError;
    if (lifecycleError) {
      const issues = Array.isArray(lifecycleError.issues) ? lifecycleError.issues : [];
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          'Refused: the OpenSpec lifecycle config is invalid, so no change was created.',
          ...issues.map((issue) => `  - ${issue}`),
          lifecycleError.fix ? `Fix: ${lifecycleError.fix}` : '',
        ].filter(Boolean).join('\n'),
      };
    }
    const lifecycle = createInfo && createInfo.lifecycle && typeof createInfo.lifecycle === 'object'
      ? createInfo.lifecycle
      : null;
    const beforeActions = describeLifecycleActions(lifecycle, 'before');
    if (beforeActions.length > 0 && !flags.force) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          `Refused: this project runs change.create.before lifecycle actions, which must be handled before the change is created:`,
          ...beforeActions,
          lifecycle.handling ? `Handling: ${lifecycle.handling}` : '',
          `Handle them (openspec instructions create --json lists them), then re-run: propose ${item.id} --force`,
        ].filter(Boolean).join('\n'),
      };
    }

    const seed = buildSeed(item);
    const args = ['new', 'change', item.id, '--description', seed.description, '--goal', seed.goal];
    if (typeof flags.schema === 'string' && flags.schema.trim()) {
      args.push('--schema', flags.schema.trim());
    }

    // --json makes OpenSpec report the created change's path; a CLI that does not
    // know the option rejects it before creating anything, so retry without it.
    let created = runOpenspecJson(repoRoot, [...args, '--json']);
    if (!created.ok && /unknown option.*--json/i.test(created.stderr)) {
      created = runOpenspecJson(repoRoot, args);
    }
    if (!created.ok) {
      const diag = openSpecDiagnostic(created.parsed);
      const detail = diag ? formatDiagnostic(diag) : created.stderr || created.error.message;
      return {
        exitCode: 1,
        stdout: '',
        stderr: `openspec new change failed: ${detail}`,
      };
    }
    const createdChangeDir =
      created.parsed && created.parsed.change && typeof created.parsed.change === 'object'
        ? nonEmptyString(created.parsed.change.path)
        : null;

    // Stamp proposed_on first: from here on the change exists, so an archive of it
    // (any date) marks the item done.
    const proposedOn = todayLocal();
    let stampError = null;
    try {
      updateItemFrontMatter(item.absPath, { proposed_on: proposedOn });
    } catch (err) {
      stampError = err.message;
    }
    const stampNote = stampError
      ? `Stamping proposed_on: ${proposedOn} into ${item.file} also failed (${stampError}); add 'proposed_on: ${proposedOn}' to the item front matter by hand.`
      : `proposed_on: ${proposedOn} is already stamped in ${item.file}.`;

    const target = resolveProposalTarget(queryChangeStatus(repoRoot, item.id), repoRoot, item.id, createdChangeDir);
    const changeDisplay = displayPath(repoRoot, target.changeDir);
    const proposalDisplay = displayPath(repoRoot, target.proposalPath);

    if (target.source === 'fallback' && !fs.existsSync(target.changeDir)) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          `OpenSpec change '${item.id}' WAS created, but its location could not be determined (openspec reported no path and ${changeDisplay} does not exist), so proposal.md was not written.`,
          `Find the change with 'openspec status --change ${item.id}' or 'openspec list', then write proposal.md there (roadmap.mjs seed ${item.id} prints it). Do not re-run propose.`,
          stampNote,
        ].join('\n'),
      };
    }

    const completedActions = describeLifecycleActions(lifecycle, 'completed');
    if (completedActions.length > 0) {
      // OpenSpec wants change.create.completed actions handled before any planning
      // artifact is written, so leave proposal.md to the agent.
      const out = [
        `Created change '${item.id}' at ${changeDisplay}; proposal.md was NOT written yet.`,
        'This project runs change.create.completed lifecycle actions; handle them now, before writing any planning artifact:',
        ...completedActions,
        lifecycle.handling ? `Handling: ${lifecycle.handling}` : '',
        `Then write proposal.md to ${proposalDisplay} from 'roadmap.mjs seed ${item.id}' and hand off to openspec-propose.`,
      ].filter(Boolean);
      if (stampError) {
        return { exitCode: 1, stdout: out.join('\n'), stderr: stampNote };
      }
      return { exitCode: 0, stdout: [...out, stampNote].join('\n'), stderr: '' };
    }

    try {
      fs.writeFileSync(target.proposalPath, seed.proposal, 'utf8');
    } catch (err) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          `OpenSpec change '${item.id}' WAS created (change folder: ${changeDisplay}), but writing proposal.md to ${proposalDisplay} failed: ${err.message}`,
          `Write the proposal manually at that path (roadmap.mjs seed ${item.id} prints it); do not re-run propose.`,
          stampNote,
        ].join('\n'),
      };
    }
    if (stampError) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: [
          `OpenSpec change '${item.id}' WAS created and proposal.md written to ${proposalDisplay},`,
          `but stamping proposed_on: ${proposedOn} into ${item.file} failed: ${stampError}`,
          `Add 'proposed_on: ${proposedOn}' to the item front matter by hand so the archived change marks it done. Do not rewrite proposal.md or re-run propose.`,
        ].join('\n'),
      };
    }

    const handoff = [
      `Proposed change '${item.id}' at ${proposalDisplay} (stamped proposed_on: ${proposedOn} in ${item.file})`,
      'Next step: hand off to the `openspec-propose` skill to CONTINUE existing change `' + item.id + '`: complete proposal.md against `openspec instructions proposal --change ' + item.id + ' --json`, then draft the remaining artifacts.',
    ];
    if (seed.proof) {
      handoff.push('', 'Seeded first tasks (from ## Proof):', seed.proof);
    }
    if (seed.openQuestions) {
      handoff.push('', 'Open questions to resolve during propose:', seed.openQuestions);
    }
    return { exitCode: 0, stdout: handoff.join('\n'), stderr: '' };
  }

  if (subcommand === 'park') {
    const id = positional[1];
    const ref = typeof flags.ref === 'string' ? flags.ref.trim() : '';
    const reason = typeof flags.reason === 'string' ? flags.reason.trim() : '';
    if (!id || !ref || !reason) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: 'Usage: roadmap.mjs park <id> --ref <git-ref> --reason "<why>"',
      };
    }
    const item = model.itemsById.get(id);
    if (!item) {
      return { exitCode: 1, stdout: '', stderr: `Unknown roadmap item '${id}'.` };
    }
    if (isOptionLikeRef(ref)) {
      return { exitCode: 1, stdout: '', stderr: `Refused: git ref '${ref}' starts with '-' and is not a valid ref name.` };
    }
    if (model.openspec.activeMap.has(id)) {
      return { exitCode: 1, stdout: '', stderr: openChangeRefusal('park', id) };
    }
    if (!gitRefExists(repoRoot, ref)) {
      return { exitCode: 1, stdout: '', stderr: `Git ref '${ref}' does not exist.` };
    }
    updateItemFrontMatter(item.absPath, { state: 'parked', ref, reason });
    return { exitCode: 0, stdout: `Parked '${id}' at ref '${ref}': ${reason}`, stderr: '' };
  }

  if (subcommand === 'drop') {
    const id = positional[1];
    const reason = typeof flags.reason === 'string' ? flags.reason.trim() : '';
    if (!id || !reason) {
      return { exitCode: 1, stdout: '', stderr: 'Usage: roadmap.mjs drop <id> --reason "<why>"' };
    }
    const item = model.itemsById.get(id);
    if (!item) {
      return { exitCode: 1, stdout: '', stderr: `Unknown roadmap item '${id}'.` };
    }
    if (model.openspec.activeMap.has(id)) {
      return { exitCode: 1, stdout: '', stderr: openChangeRefusal('drop', id) };
    }
    updateItemFrontMatter(item.absPath, { state: 'dropped', reason });
    return { exitCode: 0, stdout: `Dropped '${id}': ${reason}`, stderr: '' };
  }

  if (subcommand === 'prune') {
    if (model.config.on_done !== 'delete') {
      return {
        exitCode: 0,
        stdout: "on_done is 'keep'; no archived item files deleted.",
        stderr: '',
      };
    }
    if (model.openspec.rootError) {
      return {
        exitCode: 1,
        stdout: '',
        stderr: `Refused: openspec cannot resolve this repository's OpenSpec root, so archived state is unknown: ${formatDiagnostic(model.openspec.rootError)}`,
      };
    }
    const deleted = [];
    for (const item of model.items) {
      if (!item.isMilestone && item.derivedState === 'done') {
        fs.unlinkSync(item.absPath);
        deleted.push(item.file);
      }
    }
    return {
      exitCode: 0,
      stdout: deleted.length > 0 ? `Pruned archived item files: ${deleted.join(', ')}` : 'No archived item files to prune.',
      stderr: '',
    };
  }

  return { exitCode: 1, stdout: '', stderr: `Unknown subcommand '${subcommand}'.` };
}

const isMain = fs.existsSync(process.argv[1] ?? '') && fs.realpathSync(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const res = executeCli(process.argv.slice(2));
  if (res.stdout) process.stdout.write(`${res.stdout}\n`);
  if (res.stderr) process.stderr.write(`${res.stderr}\n`);
  process.exitCode = res.exitCode;
}
