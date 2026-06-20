import type { ProductionRequest, RequestLine } from '../api/types';

const STORAGE_PREFIX = 'feeding-system:tl-seen:';

function normalizeIso(iso: string): string {
  return iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`;
}

function isTodayIso(iso: string): boolean {
  const d = new Date(normalizeIso(iso));
  if (Number.isNaN(d.getTime())) return false;
  return d.toDateString() === new Date().toDateString();
}

function decisionKey(request: ProductionRequest): string | null {
  if (request.is_planned) return null;
  if (request.unplanned_status === null || request.unplanned_status === 'PENDING') return null;
  if (!request.approved_at || !isTodayIso(request.approved_at)) return null;
  return `decision:${request.id}:${request.unplanned_status}:${normalizeIso(request.approved_at)}`;
}

function warehouseLineKey(line: RequestLine): string | null {
  if (line.status !== 'IN_PROGRESS' && line.status !== 'DONE') return null;
  const stamp = line.prepared_at ?? line.created_at;
  if (!isTodayIso(stamp)) return null;
  return `line:${line.id}:${line.status}:${normalizeIso(stamp)}`;
}

export function buildTeamLeaderUpdateKeys(requests: ProductionRequest[]): string[] {
  const keys = new Set<string>();
  for (const request of requests) {
    const dec = decisionKey(request);
    if (dec) keys.add(dec);
    for (const line of request.lines) {
      const wk = warehouseLineKey(line);
      if (wk) keys.add(wk);
    }
  }
  return [...keys];
}

export function buildRowUpdateKeys(request: ProductionRequest, line: RequestLine): string[] {
  const keys: string[] = [];
  const dec = decisionKey(request);
  if (dec) keys.push(dec);
  const wk = warehouseLineKey(line);
  if (wk) keys.push(wk);
  return keys;
}

export function loadSeenTeamLeaderUpdateKeys(personnelId: string): Set<string> {
  try {
    const raw = localStorage.getItem(`${STORAGE_PREFIX}${personnelId}`);
    if (!raw) return new Set<string>();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set<string>();
    return new Set(parsed.filter((v): v is string => typeof v === 'string'));
  } catch {
    return new Set<string>();
  }
}

export function saveSeenTeamLeaderUpdateKeys(personnelId: string, keys: string[]): void {
  const seen = loadSeenTeamLeaderUpdateKeys(personnelId);
  for (const key of keys) seen.add(key);
  // keep storage bounded; newest keys are enough for daily workflow
  const compact = [...seen].slice(-800);
  localStorage.setItem(`${STORAGE_PREFIX}${personnelId}`, JSON.stringify(compact));
}
