<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { errorMessage, getLog } from '#lib/api.js';
	import { toneColor } from '#lib/pulls.js';
	import type { LogLine } from '#lib/types.js';

	// prherd.KINDS: what each kind of line is about, and its tone.
	const KINDS: Record<string, { label: string; tone: string }> = {
		merge: { label: 'Merge', tone: 'acc' },
		codex: { label: 'Codex', tone: 'ok' },
		conflict: { label: 'Conflict', tone: 'bad' },
		review: { label: 'Review', tone: 'warn' },
		error: { label: 'Error', tone: 'err' },
		poll: { label: 'Poll', tone: 'none' },
		notice: { label: 'Notice', tone: 'acc' },
		info: { label: 'Info', tone: 'none' }
	};
	const kind = $derived(page.url.searchParams.get('kind') ?? '');
	let lines = $state<LogLine[]>([]);
	let loading = $state(true);
	let error = $state<string | null>(null);
	const shown = $derived(kind ? lines.filter((l) => l.kind === kind) : lines);
	const absolute = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' });
	const clock = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });

	$effect(() => {
		let stopped = false;
		let timer: ReturnType<typeof setTimeout>;
		async function tick() {
			try {
				const after = lines[0]?.id ?? 0;
				const fresh = await getLog(after);
				if (!stopped && fresh.length) lines = [...fresh, ...lines].slice(0, 2000);
				error = null;
				if (!stopped && after && fresh.length === 500) {
					timer = setTimeout(tick, 0); // more behind these: page through them now
					return;
				}
			} catch (err) {
				error = errorMessage(err);
			} finally {
				loading = false;
			}
			if (!stopped) timer = setTimeout(tick, 3000);
		}
		void tick();
		return () => {
			stopped = true;
			clearTimeout(timer);
		};
	});

	function filter(value: string) {
		const url = new URL(page.url.href);
		if (value) url.searchParams.set('kind', value);
		else url.searchParams.delete('kind');
		void goto(url, { replace: true });
	}
	const split = (text: string) => {
		const m = text.match(/^(\S+\/\S+?): ([\s\S]*)$/);
		return m ? { subject: m[1].replace(/^github\.com\//, ''), what: m[2] } : { subject: '', what: text };
	};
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
