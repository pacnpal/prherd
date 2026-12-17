<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { KINDS, follow, split } from '#lib/log.svelte.js';
	import { toneColor } from '#lib/pulls.js';
	import type { LogLine } from '#lib/types.js';

	const kind = $derived(page.url.searchParams.get('kind') ?? '');
	let lines = $state<LogLine[]>([]);
	let loading = $state(true);
	let error = $state<string | null>(null);
	const shown = $derived(kind ? lines.filter((l) => l.kind === kind) : lines);
	const absolute = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' });
	const clock = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });

	$effect(() =>
		follow(
			() => lines[0]?.id ?? 0,
			(fresh) => (lines = [...fresh, ...lines].slice(0, 2000)),
			(err) => {
				error = err;
				loading = false;
			}
		)
	);

	function filter(value: string) {
		const url = new URL(page.url.href);
		if (value) url.searchParams.set('kind', value);
		else url.searchParams.delete('kind');
		void goto(url, { replace: true });
	}
</script>

<svelte:head><title>Activity · prherd</title></svelte:head>

<section class="flex flex-col gap-6">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">Activity</h1>
		<p class="text-sm text-ink-muted">What every poll and action did, newest first. The container log has the same lines.</p>
	</header>
	<div role="group" aria-label="Kinds" class="flex flex-wrap gap-2">
		<button type="button" class="nav-item px-3" aria-pressed={!kind} onclick={() => filter('')}>All</button>
		{#each Object.entries(KINDS) as [key, meta] (key)}
			<button type="button" class="nav-item px-3" aria-pressed={kind === key} onclick={() => filter(key)}>{meta.label}</button>
		{/each}
	</div>
	{#if error}<p role="alert" class="text-sm text-state-failed">{error}</p>{/if}
	{#if loading}
		<p role="status" class="text-sm text-ink-muted">Loading activity…</p>
	{:else if shown.length}
		<ol aria-label="Activity events" class="divide-y divide-line overflow-hidden rounded-xl border border-line bg-surface">
			{#each shown as line (line.id)}
				{@const meta = KINDS[line.kind] ?? KINDS.info}
				{@const parts = split(line.text)}
				<li class="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_auto]">
					<div class="grid min-w-0 gap-1">
						<span class="inline-flex items-center gap-1.5 text-xs font-medium" style="color: {toneColor[meta.tone]};">
							<span class="size-1.5 rounded-full" style="background-color: {toneColor[meta.tone]};"></span>{meta.label}
						</span>
						<strong class="break-words text-sm font-semibold">{parts.what}</strong>
						{#if parts.subject}<span class="break-all font-mono text-xs text-ink-muted">{parts.subject}</span>{/if}
					</div>
					<div class="grid content-start gap-1 text-xs text-ink-muted sm:text-right">
						<span>{clock.format(line.at * 1000)}</span>
						<time datetime={new Date(line.at * 1000).toISOString()}>{absolute.format(line.at * 1000)}</time>
					</div>
				</li>
			{/each}
		</ol>
	{:else}
		<div class="rounded-xl border border-dashed border-line bg-surface p-6">
			<h2 class="font-semibold">No activity {kind ? 'of this kind' : 'yet'}</h2>
			<p class="mt-1 text-sm text-ink-muted">Lines appear here as prherd polls, merges, comments and signs in.</p>
		</div>
	{/if}
</section>
