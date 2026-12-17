// The activity log: what each kind of line means, the poll that brings new lines in, and whether the live log on
// Pull requests is open in this browser. Activity and the live log both read the log through follow().

import { untrack } from 'svelte';
import { errorMessage, getLog } from './api';
import type { LogLine } from './types';

/** prherd.KINDS: what each kind of line is about, and its tone. */
export const KINDS: Record<string, { label: string; tone: string }> = {
	merge: { label: 'Merge', tone: 'acc' },
	codex: { label: 'Codex', tone: 'ok' },
	conflict: { label: 'Conflict', tone: 'bad' },
	review: { label: 'Review', tone: 'warn' },
	error: { label: 'Error', tone: 'err' },
	poll: { label: 'Poll', tone: 'none' },
	notice: { label: 'Notice', tone: 'acc' },
	info: { label: 'Info', tone: 'none' }
};

/** A line's repo or pull request, when it starts with one, and the rest. */
export function split(text: string): { subject: string; what: string } {
	const m = text.match(/^(\S+\/\S+?): ([\s\S]*)$/);
	return m ? { subject: m[1].replace(/^github\.com\//, ''), what: m[2] } : { subject: '', what: text };
}

export const LOG_POLL_MS = 3000;
/** What the server sends at most per request: a full page means there are more behind it. */
const PAGE = 500;

/**
 * Poll the log until the returned function is called. newest() is the id of the newest line the reader has, or 0
 * for none, and lines() gets what came after it, newest first. A reader that fell behind by more than a page gets
 * the rest straight away rather than one page per poll. settled() is told after each request, with its error or
 * null.
 */
export function follow(
	newest: () => number,
	lines: (fresh: LogLine[]) => void,
	settled: (error: string | null) => void,
	intervalMs = LOG_POLL_MS
): () => void {
	let stopped = false;
	let timer: ReturnType<typeof setTimeout>;
	async function tick() {
		try {
			const after = newest();
			const fresh = await getLog(after);
			if (stopped) return;
			if (fresh.length) lines(fresh);
			settled(null);
			if (after && fresh.length === PAGE) {
				timer = setTimeout(tick, 0); // more behind these: page through them now
				return;
			}
		} catch (err) {
			if (stopped) return;
			settled(errorMessage(err));
		}
		if (!stopped) timer = setTimeout(tick, intervalMs);
	}
	// Untracked: an effect that starts this mustn't restart it each time the lines it reads change.
	untrack(() => void tick());
	return () => {
		stopped = true;
		clearTimeout(timer);
	};
}

// Whether the live log on Pull requests is open is this browser's own choice, kept in localStorage like the
// countdown's. It starts closed.
const KEY = 'prherd-live-log';

function load(): boolean {
	try {
		return localStorage.getItem(KEY) === 'open';
	} catch {
		return false;
	}
}

export const logPanel = $state({ open: load() });

export function setLogOpen(open: boolean) {
	logPanel.open = open;
	try {
		localStorage.setItem(KEY, open ? 'open' : 'closed');
	} catch {
		// Still applies until the page is closed.
	}
}
