import { beforeAll, expect, test, vi } from 'vitest';
import type { Notice } from './types';

const shown: string[] = [];
beforeAll(() => {
	vi.stubGlobal('Notification', Object.assign(function (this: unknown, title: string) { shown.push(title); }, { permission: 'granted' }));
});

const n = (id: number, kind: Notice['kind'] = 'merged'): Notice => ({ id, kind, title: `#${id}`, body: '', repo: 'o/a' });

test('shows only notices newer than the first state seen, and the kinds switched on', async () => {
	const { deliver, setKind } = await import('./notify.svelte');
	deliver([n(1), n(2)]); // already happened when the page opened
	deliver([n(1), n(2), n(3), n(4, 'conflict')]);
	setKind('conflict', false);
	deliver([n(3), n(4), n(5, 'conflict'), n(6)]);
	deliver([]); // the server restarted: its ids start over
	deliver([n(1)]);
	expect(shown).toEqual(['#3', '#4', '#6', '#1']);
});
