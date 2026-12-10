import { describe, expect, it } from 'vitest';
import { grouped, matches, mergeable, nextPoll, until } from './pulls';
import type { Pull, State } from './types';

const pull = (number: number, key: string, extra: Partial<Pull> = {}): Pull =>
	({
		id: `github.com/o/a#${number}`,
		repo: 'github.com/o/a',
		number,
		title: `Fix the thing ${number}`,
		branch: 'feature/thing',
		author: 'octocat',
		verdict: { key, label: key, tone: 'ok', icon: '' },
		...extra
	}) as Pull;

const ready = { key: 'ready', label: 'Ready', icon: 'check', verdicts: ['thumbs', 'clean'] };

describe('matches', () => {
	it('needs every word, in any searched field', () => {
		expect(matches(pull(12, 'thumbs'), undefined, 'thing octo')).toBe(true);
		expect(matches(pull(12, 'thumbs'), undefined, '#12')).toBe(true);
		expect(matches(pull(12, 'thumbs'), undefined, 'thing missing')).toBe(false);
	});
	it('filters by the view', () => {
		expect(matches(pull(1, 'clean'), ready, '')).toBe(true);
		expect(matches(pull(1, 'waiting'), ready, '')).toBe(false);
	});
});

describe('grouped', () => {
	it('keeps the sidebar order and leaves out inactive and empty repos', () => {
		const state = {
			repos: [
				{ id: 'github.com/o/b', active: true },
				{ id: 'github.com/o/a', active: true },
				{ id: 'github.com/o/c', active: false }
			],
			prs: [pull(1, 'thumbs'), pull(2, 'thumbs', { repo: 'github.com/o/c' })]
		} as unknown as State;
		expect(grouped(state, undefined, '').map((g) => g.repo.id)).toEqual(['github.com/o/a']);
	});
});

describe('mergeable', () => {
	it("skips Don't merge and Merge conflict", () => {
		const split = mergeable([pull(1, 'thumbs'), pull(2, 'held'), pull(3, 'conflict'), pull(4, 'waiting')]);
		expect(split.merge.map((p) => p.number)).toEqual([1, 4]);
		expect(split.skip.map((p) => p.number)).toEqual([2, 3]);
	});
});

describe('until', () => {
	it('reads seconds up to two minutes, then minutes rounded up, then hours', () => {
		expect([0, 42, 119, 120, 3436, 3600, 3900].map(until)).toEqual(['0s', '42s', '119s', '2m', '58m', '1h', '1h 5m']);
	});
});

describe('nextPoll', () => {
	const repo = (active: boolean) => ({ active }) as State['repos'][number];
	it('counts down from the snapshot, says when a poll runs, and is nothing with nothing to poll', () => {
		expect(nextPoll({ repos: [repo(true)], next_poll_in: 42 }, 2.4)).toBe(39.6);
		expect(nextPoll({ repos: [repo(true)], next_poll_in: 1 }, 5)).toBe(0);
		expect(nextPoll({ repos: [repo(true)], next_poll_in: null }, 0)).toBe('polling');
		expect(nextPoll({ repos: [repo(false)], next_poll_in: 42 }, 0)).toBeNull();
	});
});
