// The countdown to the next poll, in the top bar and on Poll now. Whether it's shown is this browser's own choice,
// kept in localStorage like the notification choices. It ticks every second between snapshots of the state.

const KEY = 'prherd-countdown';

function load(): boolean {
	try {
		return localStorage.getItem(KEY) !== 'off';
	} catch {
		return true;
	}
}

export const countdown = $state({ shown: load(), now: Date.now() });

export function setShown(on: boolean) {
	countdown.shown = on;
	try {
		localStorage.setItem(KEY, on ? 'on' : 'off');
	} catch {
		// Still applies until the page is closed.
	}
}

/** Tick once a second until the returned function is called. */
export function tick(): () => void {
	const timer = setInterval(() => (countdown.now = Date.now()), 1000);
	return () => clearInterval(timer);
}
