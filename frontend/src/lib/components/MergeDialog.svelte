<script lang="ts">
	// Merge now's confirmation, as the desktop window's sheet: what merges and at which commit, what's skipped and
	// why, and how the mode treats branch protection. A merge can't be undone, so Cancel has the focus, and Merge
	// waits a moment after opening so the click that opened it can't confirm it.
	import { run } from '#lib/actions.js';
	import { mergeable } from '#lib/pulls.js';
	import type { Pull } from '#lib/types.js';

	let { prs, admin, ondone }: { prs: Pull[]; admin: boolean; ondone?: () => void } = $props();
	let dialog: HTMLDialogElement;
	let armed = $state(false);
	let busy = $state(false);
	const split = $derived(mergeable(prs));

	export function open() {
		armed = false;
		dialog.showModal();
		setTimeout(() => (armed = true), 600);
	}

	async function merge() {
		busy = true;
		const ok = await run(
			'merge',
			split.merge.map((pr) => pr.id),
			Object.fromEntries(split.merge.map((pr) => [pr.id, pr.head_oid]))
		);
		busy = false;
		dialog.close();
		if (ok) ondone?.();
	}
	const name = (pr: Pull) => `${pr.repo.replace(/^github\.com\//, '')}#${pr.number}`;
</script>

<dialog bind:this={dialog} aria-labelledby="merge-title" class="merge-dialog">
	<div class="flex flex-col gap-4 p-5">
		<header class="space-y-1">
			<h2 id="merge-title" class="text-lg font-semibold text-ink">
				Merge {split.merge.length} pull {split.merge.length === 1 ? 'request' : 'requests'} now?
			</h2>
			<p class="text-sm text-ink-muted">
				Squash merges without waiting for Codex. Each merge is limited to the commit shown, so GitHub refuses it
				if someone has pushed since. A merge can't be undone.
			</p>
		</header>
		{#if split.merge.length}
			<ul class="divide-y divide-line rounded-xl border border-line bg-surface-2 text-sm">
				{#each split.merge as pr (pr.id)}
					<li class="flex items-baseline gap-3 px-3 py-2">
						<span class="font-mono text-xs text-ink-muted">{name(pr)}</span>
						<span class="min-w-0 flex-1 truncate">{pr.title}</span>
						<span class="font-mono text-xs text-ink-dim">{pr.head}</span>
					</li>
				{/each}
			</ul>
		{/if}
		{#if split.skip.length}
			<div class="space-y-1">
				<p class="text-xs font-semibold text-ink-muted">Skipped</p>
				<ul class="text-sm text-ink-muted">
					{#each split.skip as pr (pr.id)}<li>{name(pr)} · {pr.verdict.label}</li>{/each}
				</ul>
			</div>
		{/if}
		<p class="rounded-lg border px-3 py-2 text-sm" style="border-color: color-mix(in oklab, var(--color-state-starting) 35%, var(--color-line)); color: var(--color-ink);">
			{admin
				? 'Admin mode: merges with --admin, bypassing branch protection.'
				: 'Merges as Force: branch protection still applies.'}
		</p>
		<div class="flex flex-wrap justify-end gap-2">
			<!-- svelte-ignore a11y_autofocus -->
			<button type="button" autofocus onclick={() => dialog.close()} class="rounded-lg border border-line px-3 py-2 text-sm font-medium">Cancel</button>
			<button
				type="button"
				disabled={!armed || busy || !split.merge.length}
				aria-busy={busy}
				onclick={merge}
				class="rounded-lg bg-state-failed px-3 py-2 text-sm font-semibold text-on-failed transition active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
			>
				{busy ? 'Merging…' : `Merge ${split.merge.length}`}
			</button>
		</div>
	</div>
</dialog>

<style>
	.merge-dialog {
		margin: auto;
		width: min(36rem, calc(100vw - 2rem));
		border: 1px solid var(--color-line);
		border-radius: var(--radius-card);
		background: var(--color-elevated);
		color: var(--color-ink);
	}
	.merge-dialog::backdrop { background: var(--color-scrim); }
</style>
