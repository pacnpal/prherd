import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { LogLine } from '#lib/types.js';
import LiveLog from './LiveLog.svelte';

const api = vi.hoisted(() => ({ getLog: vi.fn() }));

vi.mock('#lib/api.js', () => ({
	getLog: api.getLog,
	errorMessage: (err: unknown) => (err instanceof Error ? err.message : String(err))
}));

const line = (id: number, kind = 'poll'): LogLine => ({ id, at: 1_700_000_000 + id, text: `o/r: line ${id}`, kind });
/** The server's order: newest first. */
const newestFirst = (...ids: number[]) => ids.map((id) => line(id)).sort((a, b) => b.id - a.id);

let target: HTMLElement;
let dispose: (() => void) | undefined;

function render(props: { open?: boolean; ontoggle?: (open: boolean) => void } = {}) {
	target = document.createElement('div');
	document.body.append(target);
	const component = mount(LiveLog, { target, props });
	dispose = () => void unmount(component);
	flushSync();
}

const shown = () => [...target.querySelectorAll('li')].map((li) => li.textContent?.match(/line (\d+)/)?.[1]);
const button = (name: string) =>
	[...target.querySelectorAll('button')].find((b) => b.textContent?.trim() === name) as HTMLButtonElement;
async function settle(ms = 0) {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers();
	api.getLog.mockResolvedValue([]);
});

afterEach(() => {
	dispose?.();
	dispose = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.clearAllMocks();
});

describe('LiveLog', () => {
	it('shows the oldest line first and asks for what came after the newest', async () => {
		api.getLog.mockResolvedValueOnce(newestFirst(1, 2, 3)).mockResolvedValueOnce(newestFirst(4));
		render();
		await settle();
		expect(shown()).toEqual(['1', '2', '3']);
		expect(api.getLog).toHaveBeenLastCalledWith(0);

		await settle(3000);
		expect(api.getLog).toHaveBeenLastCalledWith(3);
		expect(shown()).toEqual(['1', '2', '3', '4']);
	});

	it('stops polling while paused and catches up on resume', async () => {
		api.getLog.mockResolvedValueOnce(newestFirst(1, 2));
		render();
		await settle();
		button('Pause').click();
		flushSync();
		const calls = api.getLog.mock.calls.length;
		await settle(10_000);
		expect(api.getLog.mock.calls.length).toBe(calls);
		expect(target.textContent).toContain('paused');

		api.getLog.mockResolvedValueOnce(newestFirst(3, 4));
		button('Resume').click();
		await settle();
		expect(api.getLog).toHaveBeenLastCalledWith(2);
		expect(shown()).toEqual(['1', '2', '3', '4']);
	});

	it("doesn't bring cleared lines back", async () => {
		api.getLog.mockResolvedValueOnce(newestFirst(1, 2));
		render();
		await settle();
		button('Clear').click();
		flushSync();
		expect(shown()).toEqual([]);
		await settle(3000);
		expect(api.getLog).toHaveBeenLastCalledWith(2);
	});

	it('filters by kind and by text', async () => {
		api.getLog.mockResolvedValueOnce([line(3, 'merge'), line(2), line(1, 'merge')]);
		render();
		await settle();
		const select = target.querySelector('select') as HTMLSelectElement;
		select.value = 'merge';
		select.dispatchEvent(new Event('change'));
		flushSync();
		expect(shown()).toEqual(['1', '3']);

		const input = target.querySelector('input[type="search"]') as HTMLInputElement;
		input.value = 'line 3';
		input.dispatchEvent(new Event('input'));
		flushSync();
		expect(shown()).toEqual(['3']);
	});

	it("folded, shows only its heading and doesn't poll", async () => {
		const ontoggle = vi.fn();
		render({ open: false, ontoggle });
		await settle(10_000);
		expect(api.getLog).not.toHaveBeenCalled();
		expect(target.querySelector('[role="region"]')).toBeNull();
		const heading = button('Live log');
		expect(heading.getAttribute('aria-expanded')).toBe('false');
		heading.click();
		expect(ontoggle).toHaveBeenCalledWith(true);
	});
});

describe('logPanel', () => {
	it('starts closed and remembers the choice in this browser', async () => {
		localStorage.removeItem('prherd-live-log');
		vi.resetModules();
		const first = await import('#lib/log.svelte.js');
		expect(first.logPanel.open).toBe(false);
		first.setLogOpen(true);

		vi.resetModules();
		const second = await import('#lib/log.svelte.js');
		expect(second.logPanel.open).toBe(true);
	});
});
