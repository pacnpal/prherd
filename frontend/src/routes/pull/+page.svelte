<script lang="ts">
	import { page } from '$app/state';
	import { run } from '#lib/actions.js';
	import { live } from '#lib/live.svelte.js';
	import { toneColor } from '#lib/pulls.js';
	import { writeClipboard } from '#lib/clipboard.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import MergeDialog from '#lib/components/MergeDialog.svelte';
	import VerdictPill from '#lib/components/VerdictPill.svelte';

	const id = $derived(page.url.searchParams.get('id') ?? '');
	const pr = $derived(live.state?.prs.find((p) => p.id === id));
	const held = $derived(pr?.verdict.key === 'held');
	const blocked = $derived(held || pr?.verdict.key === 'conflict');
	const repoName = $derived(pr ? pr.repo.replace(/^github\.com\//, '') : '');
	let merging = $state<MergeDialog>();

	async function copyLink() {
		if (!pr) return;
		const ok = await writeClipboard(pr.url);
		flashToast(ok ? 'Copied the link.' : "Couldn't copy the link.", ok ? 'info' : 'error');
	}
	const button = 'rounded-lg border border-line bg-surface px-3 py-2 text-sm font-medium transition active:translate-y-px hover:border-line-strong disabled:cursor-not-allowed disabled:opacity-50';
</script>

<svelte:head><title>{pr ? `#${pr.number} ${pr.title}` : 'Pull request'} · prherd</title></svelte:head>

<section class="flex flex-col gap-6">
	<a href="/" class="w-fit text-sm text-accent underline">← Pull requests</a>
	{#if !live.loaded}
		<p role="status" class="text-sm text-ink-muted">Loading pull request…</p>
	{:else if !pr}
		<div class="rounded-xl border border-dashed border-line bg-surface p-6">
			<h1 class="font-semibold">Not in the last poll</h1>
			<p class="mt-1 text-sm text-ink-muted">It may have merged or closed, or its repository isn't watched any more.</p>
		</div>
	{:else}
		<header class="flex flex-wrap items-start justify-between gap-4">
			<div class="min-w-0 space-y-1">
				<p class="font-mono text-xs text-ink-muted">{repoName} #{pr.number}</p>
				<h1 class="text-2xl font-semibold tracking-tight text-ink">{pr.title}</h1>
				<p class="font-mono text-sm text-ink-muted">{pr.branch} → {pr.base} · {pr.author} · {pr.state}</p>
			</div>
			<VerdictPill label={pr.verdict.label} tone={pr.verdict.tone} pulse={pr.verdict.key === 'reviewing'} />
		</header>

		<div class="rounded-xl border px-4 py-3" style="border-color: color-mix(in oklab, {toneColor[pr.headline.tone] ?? toneColor.none} 40%, var(--color-line)); background: color-mix(in oklab, {toneColor[pr.headline.tone] ?? toneColor.none} 8%, var(--color-surface));">
			<p class="font-semibold text-ink">{pr.headline.title}</p>
			<p class="mt-1 text-sm text-ink-muted">{pr.headline.note}</p>
		</div>

		<div class="flex flex-wrap gap-2">
			<button type="button" disabled={blocked} onclick={() => merging?.open()} class="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-accent-ink transition active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50">Merge now…</button>
			<button type="button" class={button} onclick={() => run('review', [pr.id])}>Request review</button>
			{#if held}
				<button type="button" class={button} onclick={() => run('allow', [pr.id])}>Allow merge</button>
			{:else}
				<button type="button" class={button} onclick={() => run('hold', [pr.id])}>Don't merge</button>
			{/if}
			<button type="button" class={button} onclick={() => run('update', [pr.id])}>Update branch</button>
			<button type="button" class={button} onclick={copyLink}>Copy link</button>
			<a href={pr.url} target="_blank" rel="noopener noreferrer" class={button}>Open on GitHub ↗</a>
		</div>

		<div class="grid gap-6 lg:grid-cols-2">
			<section aria-labelledby="readiness" class="flex flex-col gap-2">
				<h2 id="readiness" class="text-lg font-semibold text-ink">Merge readiness</h2>
				<ul class="divide-y divide-line rounded-xl border border-line bg-surface">
					{#each pr.readiness as check (check.title)}
						<li class="flex items-start gap-3 px-4 py-3">
							<span class="mt-1.5 size-2 shrink-0 rounded-full" style="background-color: {toneColor[check.tone]};"></span>
							<div>
								<p class="text-sm font-medium text-ink">{check.title}</p>
								{#if check.note}<p class="text-xs text-ink-muted">{check.note}</p>{/if}
							</div>
						</li>
					{/each}
				</ul>
			</section>
			<section aria-labelledby="timeline" class="flex flex-col gap-2">
				<h2 id="timeline" class="text-lg font-semibold text-ink">Timeline</h2>
				{#if pr.timeline.length}
					<ol class="divide-y divide-line rounded-xl border border-line bg-surface">
						{#each pr.timeline as event (event.at + event.text)}
							<li class="grid grid-cols-[auto_1fr_auto] items-center gap-3 px-4 py-3 text-sm">
								<span class="size-2 rounded-full" style="background-color: {toneColor[event.tone]};"></span>
								<span class="text-ink">{event.text}</span>
								<time datetime={event.at} class="text-xs text-ink-muted">{event.when}</time>
							</li>
						{/each}
					</ol>
				{:else}
					<p class="rounded-xl border border-dashed border-line bg-surface p-4 text-sm text-ink-muted">No times for a held or conflicting pull request: prherd doesn't look them up.</p>
				{/if}
			</section>
		</div>
	{/if}
</section>

{#if pr}<MergeDialog bind:this={merging} prs={[pr]} admin={live.state?.settings.mode === 'admin'} />{/if}
