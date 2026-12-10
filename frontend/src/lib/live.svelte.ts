// The watcher's state, polled once for every page: the shell's counts, the list and the detail page all read
// this one copy, so they agree. The layout starts and stops it.

import { getState } from './api';
import type { State } from './types';

export const POLL_MS = 3000;

export const live = $state<{ state: State | null; error: string | null; loaded: boolean }>({
	state: null,
	error: null,
	loaded: false
});

export async function refresh(): Promise<void> {
	try {
		live.state = await getState();
		live.error = null;
	} catch (err) {
		live.error = err instanceof Error ? err.message : String(err);
	} finally {
		live.loaded = true;
	}
}

/** Poll until the returned function is called. */
export function follow(intervalMs = POLL_MS): () => void {
	let timer: ReturnType<typeof setTimeout>;
	let stopped = false;
	const tick = async () => {
		await refresh();
		if (!stopped) timer = setTimeout(tick, intervalMs);
	};
	void tick();
	return () => {
		stopped = true;
		clearTimeout(timer);
	};
}
