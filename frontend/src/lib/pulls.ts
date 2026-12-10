// Which pull requests a view and a search list, as the desktop window decides it (prherd.matches).

import type { Pull, Repo, State, View } from './types';

/** Every word typed must be in the PR's number, title, branch or author. */
export function matches(pr: Pull, view: View | undefined, query: string): boolean {
	if (view?.verdicts && !view.verdicts.includes(pr.verdict.key)) return false;
	const haystack = `#${pr.number} ${pr.number} ${pr.title} ${pr.branch} ${pr.author}`.toLowerCase();
	return query
		.toLowerCase()
		.split(/\s+/)
		.filter(Boolean)
		.every((word) => haystack.includes(word));
}

/** How many PRs a view lists, in one repo or in all of them. */
export function count(state: State, view: View, repo = ''): number {
	return state.prs.filter((pr) => (!repo || pr.repo === repo) && matches(pr, view, '')).length;
}

/** The listed PRs, grouped under their repo in the sidebar's order; repos with none listed are left out. */
export function grouped(state: State, view: View | undefined, query: string, repo = ''): { repo: Repo; prs: Pull[] }[] {
	return state.repos
		.filter((r) => r.active && (!repo || r.id === repo))
		.map((r) => ({ repo: r, prs: state.prs.filter((pr) => pr.repo === r.id && matches(pr, view, query)) }))
		.filter((group) => group.prs.length);
}

/** Merge now's split, as the window's sheet lists it: what merges, and what's skipped with why. */
export function mergeable(prs: Pull[]): { merge: Pull[]; skip: Pull[] } {
	const blocked = (pr: Pull) => pr.verdict.key === 'held' || pr.verdict.key === 'conflict';
	return { merge: prs.filter((pr) => !blocked(pr)), skip: prs.filter(blocked) };
}

export const toneColor: Record<string, string> = {
	ok: 'var(--color-state-running)',
	warn: 'var(--color-state-starting)',
	bad: 'var(--color-state-failed)',
	err: 'var(--color-state-unhealthy)',
	hold: 'var(--color-state-stopped)',
	none: 'var(--color-state-stopped)',
	acc: 'var(--color-accent)'
};

/** Seconds until the next poll, elapsed seconds after state said next_poll_in: 'polling' while one runs, null
 * with nothing to poll. */
export function nextPoll(state: Pick<State, 'repos' | 'next_poll_in'>, elapsed: number): number | 'polling' | null {
	if (!state.repos.some((r) => r.active)) return null;
	return state.next_poll_in === null ? 'polling' : Math.max(0, state.next_poll_in - elapsed);
}

/** Time until the next poll, short, as the window has it: seconds up to 2 minutes, then minutes rounded up: 42s,
 * 119s, 58m, 1h 5m. */
export function until(seconds: number): string {
	if (seconds < 120) return `${Math.max(0, Math.round(seconds))}s`;
	const minutes = Math.ceil(seconds / 60);
	if (minutes < 60) return `${minutes}m`;
	return minutes % 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m` : `${minutes / 60}h`;
}
