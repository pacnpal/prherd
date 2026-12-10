// Browser notifications for what a poll found, as the window posts desktop ones (prherd.notices). Which kinds to
// show is this browser's own choice, kept in localStorage: a notification is for whoever is at this screen.

import type { Notice } from './types';

export const KINDS: { kind: Notice['kind']; label: string; detail: string }[] = [
	{ kind: 'merged', label: 'A pull request merges', detail: 'One notification per merge, naming its repo.' },
	{ kind: 'conflict', label: 'A pull request starts conflicting', detail: 'Sent when prherd posts its conflict comment.' },
	{ kind: 'failed', label: 'A verdict lookup fails', detail: 'After two failed polls in a row.' },
	{ kind: 'cleared', label: 'Codex clears a pull request', detail: 'Useful while Auto-merge is off.' }
];

const KEY = 'prherd-notify';
const supported = typeof Notification !== 'undefined';

function load(): Record<string, boolean> {
	try {
		return JSON.parse(localStorage.getItem(KEY) ?? '{}');
	} catch {
		return {};
	}
}

export const notify = $state({
	/** default, granted or denied; unsupported where the browser has no notifications or the page isn't https. */
	permission: supported ? Notification.permission : 'unsupported',
	kinds: load()
});

export const wanted = (kind: string) => notify.kinds[kind] !== false;

export function setKind(kind: string, on: boolean) {
	notify.kinds = { ...notify.kinds, [kind]: on };
	try {
		localStorage.setItem(KEY, JSON.stringify(notify.kinds));
	} catch {
		// Still applies until the page is closed.
	}
}

export async function allow() {
	if (supported) notify.permission = await Notification.requestPermission();
}

let last: number | null = null;

/** Show each notice newer than the last one seen. The first state seen only sets the mark, so opening the page
 * doesn't replay what's already happened. */
export function deliver(notices: Notice[]) {
	const newest = notices.at(-1)?.id ?? 0;
	if (last === null || newest < last) {
		last = newest; // first load, or the server restarted and counts from 0 again
		return;
	}
	for (const n of notices) {
		if (n.id <= last) continue;
		if (notify.permission === 'granted' && wanted(n.kind)) new Notification(n.title, { body: n.body, tag: `prherd-${n.id}` });
	}
	last = newest;
}
