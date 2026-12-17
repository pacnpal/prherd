<script lang="ts">
	import { writeClipboard } from '#lib/clipboard.js';
	import { KINDS, follow, split } from '#lib/log.svelte.js';
	import { toneColor } from '#lib/pulls.js';
	import type { LogLine } from '#lib/types.js';

	// The activity log as it happens, oldest at the top and the newest at the bottom, with mcpelevator's log
	// viewer's controls. With ontoggle it folds: closed, it shows only its heading and doesn't poll.
	let { open = true, ontoggle }: { open?: boolean; ontoggle?: (open: boolean) => void } = $props();

	const MAX_LINES = 1000;
	const id = $props.id();

	let lines = $state<LogLine[]>([]);
	// The newest id fetched. Clear empties the pane but keeps this, so the cleared lines don't come back.
	let newest = 0;
	let loaded = $state(false);
	let error = $state<string | null>(null);
	// Pause stops polling, so the pane holds still to read or select. Resume asks for everything since the
	// newest line it has, so nothing is missed.
	let paused = $state(false);
	let following = $state(true);
	let kind = $state('');
	let filter = $state('');
	let pane = $state<HTMLDivElement | undefined>(undefined);

	const visible = $derived.by(() => {
		const q = filter.trim().toLowerCase();
		return lines.filter((l) => (!kind || l.kind === kind) && (!q || l.text.toLowerCase().includes(q)));
	});
	const dot = $derived(
		paused ? { color: 'var(--color-state-starting)', pulse: false, label: 'paused' }
		: error ? { color: 'var(--color-state-failed)', pulse: false, label: 'not live' }
		: loaded ? { color: 'var(--color-state-running)', pulse: false, label: 'live' }
		: { color: 'var(--color-state-starting)', pulse: true, label: 'connecting' }
	);
	const clock = new Intl.DateTimeFormat(undefined, { timeStyle: 'medium' });

	$effect(() => {
		if (!open || paused) return;
		return follow(
			() => newest,
			(fresh) => {
				newest = fresh[0].id;
				lines.push(...[...fresh].reverse());
				if (lines.length > MAX_LINES) lines.splice(0, lines.length - MAX_LINES);
			},
			(err) => {
				error = err;
				loaded = true;
			}
		);
	});

	// Follow: keep the newest line in view unless the reader has scrolled up to older ones.
	$effect(() => {
		void visible.length;
		if (pane && following) pane.scrollTop = pane.scrollHeight;
	});

	function onScroll() {
		if (pane) following = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 24;
	}

	function toggleFollow() {
		following = !following;
		if (following && pane) pane.scrollTop = pane.scrollHeight;
	}

	const asText = () =>
		visible.map((l) => `${new Date(l.at * 1000).toISOString()}  ${l.kind.padEnd(8)}  ${l.text}`).join('\n');

	let copied = $state<'copied' | 'failed' | null>(null);
	let copyTimer: ReturnType<typeof setTimeout> | undefined;
	async function copy() {
		copied = (await writeClipboard(asText())) ? 'copied' : 'failed';
		clearTimeout(copyTimer);
		copyTimer = setTimeout(() => (copied = null), 1400);
	}
	$effect(() => () => clearTimeout(copyTimer));

	function download() {
		const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
		const url = URL.createObjectURL(new Blob([asText() + '\n'], { type: 'text/plain' }));
		const a = document.createElement('a');
		a.href = url;
		a.download = `prherd-log-${stamp}.txt`;
		a.click();
		URL.revokeObjectURL(url);
	}

	const control =
		'rounded-md border border-line px-2.5 py-1 text-xs font-medium text-ink-muted transition hover:border-line-strong hover:text-ink disabled:opacity-40';
</script>

<section aria-labelledby="{id}-title" class="flex flex-col gap-3 rounded-[var(--radius-card)] border border-line bg-surface {open ? 'p-4' : 'px-4 py-2.5'}">
	<div class="flex flex-wrap items-center justify-between gap-3">
		<div class="flex items-center gap-2">
			{#if ontoggle}
				<button type="button" id="{id}-title" aria-expanded={open} aria-controls="{id}-body" onclick={() => ontoggle?.(!open)} class="inline-flex items-center gap-1.5 text-sm font-semibold text-ink">
					<svg class="size-4 text-ink-muted transition-transform" class:rotate-90={open} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
						<path d="m9 6 6 6-6 6" />
					</svg>
					Live log
				</button>
			{:else}
				<h2 id="{id}-title" class="text-sm font-semibold text-ink">Live log</h2>
			{/if}
			{#if open}
				<span class="inline-flex items-center gap-1.5 text-xs text-ink-dim" title={error ?? undefined}>
					<span class="size-1.5 rounded-full" class:animate-pulse-dot={dot.pulse} style="background-color: {dot.color};"></span>
					{dot.label}
				</span>
			{/if}
		</div>
		{#if open}
			<div class="flex flex-wrap items-center justify-end gap-2">
				<select bind:value={kind} aria-label="Kind of line" class="h-[26px] rounded-md border border-line bg-canvas px-1.5 text-xs text-ink">
					<option value="">All kinds</option>
					{#each Object.entries(KINDS) as [key, meta] (key)}<option value={key}>{meta.label}</option>{/each}
				</select>
				<input type="search" bind:value={filter} placeholder="Filter…" aria-label="Filter the log" class="h-[26px] w-28 rounded-md border border-line bg-canvas px-2 text-xs text-ink placeholder:text-ink-dim focus:border-accent focus:outline-none" />
				<button type="button" onclick={toggleFollow} aria-pressed={following} title={following ? 'Following new lines' : 'Jump to the newest and follow'}
					class="rounded-md border px-2.5 py-1 text-xs font-medium transition {following ? 'border-accent text-accent' : 'border-line text-ink-muted hover:border-line-strong hover:text-ink'}">Follow</button>
				<button type="button" onclick={() => (paused = !paused)} aria-pressed={paused} class={control}>{paused ? 'Resume' : 'Pause'}</button>
				<button type="button" onclick={copy} disabled={!visible.length} class={control}>{copied === 'copied' ? 'Copied' : copied === 'failed' ? 'Copy failed' : 'Copy'}</button>
				<button type="button" onclick={download} disabled={!visible.length} class={control}>Download</button>
				<button type="button" onclick={() => (lines = [])} disabled={!lines.length} class={control}>Clear</button>
			</div>
		{/if}
	</div>
	{#if open}
		<div id="{id}-body" bind:this={pane} onscroll={onScroll} role="region" aria-label="Live log lines"
			class="h-56 overflow-auto rounded-lg border border-line bg-canvas p-3 font-mono text-xs leading-relaxed">
			{#if visible.length}
				<ol class="grid gap-0.5">
					{#each visible as line (line.id)}
						{@const meta = KINDS[line.kind] ?? KINDS.info}
						{@const parts = split(line.text)}
						<li class="grid grid-cols-[auto_5.5rem_1fr] gap-x-3">
							<time datetime={new Date(line.at * 1000).toISOString()} class="text-ink-dim tabular-nums">{clock.format(line.at * 1000)}</time>
							<span style="color: {toneColor[meta.tone]};">{meta.label}</span>
							<span class="min-w-0 whitespace-pre-wrap break-words text-ink-muted">{#if parts.subject}<span class="text-ink">{parts.subject}</span> {/if}{parts.what}</span>
						</li>
					{/each}
				</ol>
			{:else if lines.length}
				<p class="text-ink-dim">No lines match these filters.</p>
			{:else if error}
				<p class="text-state-failed">Couldn't load the log. {error}</p>
			{:else if !loaded}
				<p class="text-ink-dim">Loading the log…</p>
			{:else}
				<p class="text-ink-dim">{paused ? 'Paused.' : 'Waiting for lines.'} They appear as prherd polls, merges, comments and signs in.</p>
			{/if}
		</div>
	{/if}
</section>
