<script lang="ts">
	import { SvelteSet } from 'svelte/reactivity';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { ACTIONS, run } from '#lib/actions.js';
	import { errorMessage, pollNow, refreshRepo, saveSettings } from '#lib/api.js';
	import { writeClipboard } from '#lib/clipboard.js';
	import { live, refresh } from '#lib/live.svelte.js';
	import { count, grouped, mergeable, nextPoll, until } from '#lib/pulls.js';
	import { countdown } from '#lib/countdown.svelte.js';
	import { board, setCollapsed, setColumns } from '#lib/board.svelte.js';
	import { logPanel, setLogOpen } from '#lib/log.svelte.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import LiveLog from '#lib/components/LiveLog.svelte';
	import MergeDialog from '#lib/components/MergeDialog.svelte';
	import VerdictPill from '#lib/components/VerdictPill.svelte';
	import type { Pull, RepoStatus } from '#lib/types.js';

	const snap = $derived(live.state);
	const next = $derived(snap && countdown.shown ? nextPoll(snap, (countdown.now - live.at) / 1000) : null);
	// The view and repo live in the URL, so a reload or a shared link keeps them.
	const viewKey = $derived(page.url.searchParams.get('view') ?? 'all');
	const repoFilter = $derived(page.url.searchParams.get('repo') ?? '');
	let query = $state('');

	const view = $derived(snap?.views.find((v) => v.key === viewKey));
	const groups = $derived(snap ? grouped(snap, view, query, repoFilter) : []);
	const listed = $derived(groups.flatMap((g) => g.prs));
	const allFolded = $derived(groups.every((g) => board.collapsed.includes(g.repo.id)));
	const selected = new SvelteSet<string>();
	const chosen = $derived(listed.filter((pr) => selected.has(pr.id)));
	const count_ = (key: string) => {
		const v = snap?.views.find((x) => x.key === key);
		return snap && v ? count(snap, v, repoFilter) : 0;
	};
	const activeRepos = $derived(snap?.repos.filter((r) => r.active) ?? []);
	const refused = $derived(snap?.repos.filter((r) => r.signed_out) ?? []);
	const open = $derived(snap ? snap.prs.filter((pr) => !repoFilter || pr.repo === repoFilter).length : 0);
	// The selection bar offers what would do something, as the window's menu does.
	const offered = $derived(ACTIONS.filter((a) =>
		a.action === 'hold' ? chosen.some((pr) => pr.verdict.key !== 'held')
		: a.action === 'allow' ? chosen.some((pr) => pr.verdict.key === 'held') : true));
	let search: HTMLInputElement | undefined = $state();

	async function copyLinks() {
		const ok = await writeClipboard(chosen.map((pr) => pr.url).join('\n'));
		flashToast(ok ? `Copied ${chosen.length === 1 ? 'the link' : `${chosen.length} links`}.` : "Couldn't copy the links.", ok ? 'info' : 'error');
	}

	let refreshing = $state('');
	async function refreshOne(repo: string) {
		refreshing = repo;
		try {
			await refreshRepo(repo);
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			refreshing = '';
			void refresh();
		}
	}

	/** The window's keys: ⌘K, ⌃K or / to search, Esc to clear the search or the selection, ⌘A / ⌃A to select all. */
	function keys(event: KeyboardEvent) {
		const typing = event.target instanceof HTMLElement && event.target.matches('input, select, textarea, [contenteditable]');
		const mod = event.metaKey || event.ctrlKey;
		if ((mod && event.key === 'k') || (event.key === '/' && !typing)) {
			event.preventDefault();
			search?.focus();
		} else if (event.key === 'Escape' && event.target === search && query) {
			query = '';
		} else if (event.key === 'Escape' && !typing && selected.size && !document.querySelector('dialog[open]')) {
			selected.clear();
		} else if (mod && event.key === 'a' && !typing && listed.length) {
			event.preventDefault();
			selectAll(listed, true);
		}
	}
	let merging: MergeDialog;

	function setParam(key: string, value: string) {
		const url = new URL(page.url.href);
		if (value) url.searchParams.set(key, value);
		else url.searchParams.delete(key);
		void goto(url, { replace: true });
	}

	function toggle(pr: Pull) {
		if (selected.has(pr.id)) selected.delete(pr.id);
		else selected.add(pr.id);
	}

	function selectAll(prs: Pull[], on: boolean) {
		for (const pr of prs) on ? selected.add(pr.id) : selected.delete(pr.id);
	}

	let polling = $state(false);
	async function poll() {
		polling = true;
		try {
			await pollNow();
			flashToast('Polling now.', 'info');
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			polling = false;
			setTimeout(refresh, 1500);
		}
	}

	async function resume() {
		try {
			await saveSettings({ auto_merge: true });
			await refresh();
		} catch (err) {
			flashToast(errorMessage(err));
		}
	}

	const SIGNED_OUT = { label: 'Signed out: connect its account again', color: 'var(--color-state-failed)' };
	const STATUS: Record<RepoStatus, { label: string; color: string }> = {
		ok: { label: 'Watching', color: 'var(--color-state-running)' },
		attention: { label: 'Needs attention', color: 'var(--color-state-unhealthy)' },
		failed: { label: 'Last poll failed', color: 'var(--color-state-failed)' },
		waiting: { label: 'First poll pending', color: 'var(--color-state-starting)' },
		paused: { label: 'Inactive', color: 'var(--color-state-stopped)' }
	};
	const stateColor = (s: Pull['state']) =>
		s === 'Queued' ? 'var(--color-accent)' : s === 'Draft' ? 'var(--color-ink-dim)' : 'var(--color-ink-muted)';
</script>

<svelte:head><title>Pull requests · prherd</title></svelte:head>
<svelte:window onkeydown={keys} />

<section class="flex flex-col gap-6">
	<!-- Page heading -->
	<div class="flex flex-wrap items-end justify-between gap-4">
		<div>
			<h1 class="text-2xl font-semibold tracking-tight text-[var(--color-ink)]">Pull requests</h1>
			<p class="mt-1 text-sm text-[var(--color-ink-muted)]">
				{#if snap}
					{open} open · {count_('ready')} ready · {count_('reviewing')} reviewing · {count_('attention')} {count_('attention') === 1 ? 'needs' : 'need'} attention · {snap.merged_today} merged today
				{:else}
					Watch open pull requests and squash-merge each one Codex has cleared
				{/if}
			</p>
		</div>

		{#if snap?.repos.length}
			<div class="flex items-center gap-2">
				<button
					type="button"
					onclick={poll}
					disabled={polling}
					aria-busy={polling}
					class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--color-line)] bg-[var(--color-surface)] px-3 py-2 text-sm font-medium text-[var(--color-ink)] transition active:translate-y-px hover:border-[var(--color-line-strong)] disabled:cursor-not-allowed disabled:opacity-50"
				>
					<svg class="size-4" class:animate-spin={polling} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
						<path d="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5" />
					</svg>
					Poll now{#if typeof next === 'number'}<span class="font-mono text-xs text-ink-dim tabular-nums">{until(next)}</span>{/if}
				</button>
				<a
					href="/repos"
					class="inline-flex items-center gap-1.5 rounded-lg bg-[var(--color-accent)] px-3 py-2 text-sm font-semibold text-[var(--color-accent-ink)] transition active:translate-y-px hover:bg-[var(--color-accent-strong)]"
				>
					<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true">
						<path d="M12 5v14M5 12h14" />
					</svg>
					Add repository
				</a>
			</div>
		{/if}
	</div>

	{#if snap && !snap.settings.auto_merge}
		<div class="flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3" style="border-color: color-mix(in oklab, var(--color-state-starting) 40%, var(--color-line)); background: color-mix(in oklab, var(--color-state-starting) 8%, var(--color-surface));">
			<p class="mr-auto text-sm text-ink"><strong>Auto-merge is off.</strong> prherd watches and comments on conflicts, but merges nothing on its own.</p>
			<button type="button" onclick={resume} class="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-accent-ink">Resume merging</button>
		</div>
	{/if}
	{#if refused.length}
		<div class="flex flex-wrap items-center gap-3 rounded-xl border px-4 py-3" style="border-color: color-mix(in oklab, var(--color-state-failed) 40%, var(--color-line)); background: color-mix(in oklab, var(--color-state-failed) 8%, var(--color-surface));">
			<p class="mr-auto text-sm text-ink"><strong>GitHub refused a sign-in.</strong> {refused.map((r) => r.name).join(', ')} {refused.length === 1 ? "isn't" : "aren't"} polled until it's connected again.</p>
			<a href="/instance/account" class="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-accent-ink">Connect again</a>
		</div>
	{/if}
	{#if snap?.settings.mode === 'admin'}
		<div class="rounded-xl border px-4 py-3 text-sm text-ink" style="border-color: color-mix(in oklab, var(--color-state-unhealthy) 40%, var(--color-line)); background: color-mix(in oklab, var(--color-state-unhealthy) 8%, var(--color-surface));">
			<strong>Admin mode.</strong> Merges bypass branch protection. Change it in <a href="/instance/merging" class="text-accent underline">Merging</a>.
		</div>
	{/if}

	{#if snap}
		<!-- The log as it happens, folded until this browser opens it -->
		<LiveLog open={logPanel.open} ontoggle={setLogOpen} />
	{/if}

	<!-- Content states -->
	{#if !live.loaded}
		<div aria-label="Loading pull requests" class="grid gap-1">
			{#each Array(6) as _, i (i)}
				<div class="h-14 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-line)] bg-[var(--color-surface)]"></div>
			{/each}
		</div>
	{:else if !snap}
		<div class="flex flex-col items-center justify-center gap-4 rounded-[var(--radius-card)] border border-dashed border-[var(--color-line-strong)] px-6 py-16 text-center">
			<div class="space-y-1">
				<p class="text-base font-semibold text-[var(--color-ink)]">Backend unreachable</p>
				<p class="mx-auto max-w-sm text-sm text-[var(--color-ink-muted)]">prherd couldn't load your pull requests. {live.error}</p>
			</div>
			<button type="button" onclick={() => refresh()} class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--color-line)] bg-[var(--color-surface)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] transition active:translate-y-px hover:border-[var(--color-line-strong)]">
				Try again
			</button>
		</div>
	{:else if !snap.repos.length}
		<!-- First run -->
		<div class="flex flex-col gap-4 rounded-[var(--radius-card)] border border-dashed border-[var(--color-line-strong)] px-6 py-10">
			<div class="space-y-1">
				<h2 class="text-lg font-semibold text-ink">Watch your first repository</h2>
				<p class="max-w-prose text-sm text-ink-muted">prherd squash-merges each open pull request Codex has cleared: a 👍 on the pull request, or its "Didn't find any major issues" review on the current head. Both must be newer than the latest push.</p>
			</div>
			<ol class="grid gap-2 text-sm">
				<li><a href="/instance/account" class="text-accent underline">Connect a GitHub account</a> that can merge there. Connect as many as you need.</li>
				<li><a href="/repos" class="text-accent underline">Add a repository</a> as owner/repo or its URL.</li>
				<li>Label a pull request <code class="font-mono">do-not-merge</code> to keep prherd off it.</li>
			</ol>
		</div>
	{:else}
		<!-- Filters -->
		<div class="flex flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<input
					bind:this={search}
					type="search"
					bind:value={query}
					placeholder="Search #, title, branch or author"
					aria-label="Search pull requests"
					class="w-full min-w-0 rounded-lg border border-line bg-surface px-3 py-2 text-sm placeholder:text-ink-dim sm:w-0 sm:flex-1"
				/>
				<select aria-label="Repository" value={repoFilter} onchange={(e) => setParam('repo', e.currentTarget.value)} class="w-full rounded-lg border border-line bg-surface px-2 py-2 text-sm sm:w-auto">
					<option value="">All repositories</option>
					{#each activeRepos as repo (repo.id)}<option value={repo.id}>{repo.name}</option>{/each}
				</select>
			</div>
			<div class="flex flex-wrap items-center gap-2">
				<div role="group" aria-label="Views" class="flex flex-wrap gap-2">
					{#each snap.views as v (v.key)}
						<button type="button" class="nav-item px-3" aria-pressed={viewKey === v.key} onclick={() => setParam('view', v.key === 'all' ? '' : v.key)}>
							{v.label}<span class="font-mono text-xs tabular-nums opacity-70">{count(snap, v, repoFilter)}</span>
						</button>
					{/each}
				</div>
				<div class="ml-auto flex flex-wrap gap-2">
					{#if groups.length}
						<button type="button" class="nav-item px-3" onclick={() => setCollapsed(groups.map((g) => g.repo.id), !allFolded)}>
							{allFolded ? 'Expand all' : 'Collapse all'}
						</button>
					{/if}
					<div role="group" aria-label="Layout" class="flex gap-2">
						<button type="button" class="nav-item px-3" aria-pressed={!board.columns} onclick={() => setColumns(false)}>List</button>
						<button type="button" class="nav-item px-3" aria-pressed={board.columns} onclick={() => setColumns(true)}>Columns</button>
					</div>
				</div>
			</div>
		</div>

		{#if chosen.length}
			<div class="sticky top-16 z-30 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-3">
				<p class="mr-auto text-sm font-medium text-ink">{chosen.length} selected</p>
				{#each offered as a (a.action)}
					<button type="button" onclick={() => run(a.action, chosen.map((pr) => pr.id))} class="rounded-lg border border-line px-3 py-1.5 text-sm">{a.label}</button>
				{/each}
				<button type="button" onclick={copyLinks} class="rounded-lg border border-line px-3 py-1.5 text-sm">Copy {chosen.length === 1 ? 'link' : 'links'}</button>
				<button type="button" disabled={!mergeable(chosen).merge.length} onclick={() => merging.open()} class="rounded-lg bg-accent px-3 py-1.5 text-sm font-semibold text-accent-ink disabled:cursor-not-allowed disabled:opacity-50">Merge now…</button>
				<button type="button" onclick={() => selected.clear()} class="rounded-lg px-2 py-1.5 text-sm text-ink-muted">Clear</button>
			</div>
		{/if}

		{#if !activeRepos.length}
			<div class="rounded-xl border border-dashed border-line bg-surface p-6">
				<h2 class="font-semibold">Nothing is polled</h2>
				<p class="mt-1 text-sm text-ink-muted">Every repository is inactive. Switch one on in <a href="/repos" class="text-accent underline">Repositories</a> to watch it.</p>
			</div>
		{:else if !groups.length}
			<div class="rounded-xl border border-dashed border-line bg-surface p-6">
				<h2 class="font-semibold">No pull requests {query || viewKey !== 'all' || repoFilter ? 'match these filters' : 'open'}</h2>
				<p class="mt-1 text-sm text-ink-muted">Open pull requests in the watched repositories appear here after each poll.</p>
			</div>
		{/if}

		<!-- Columns flow like a newspaper's, so a short repo doesn't leave a gap beside a tall one, as a grid's rows would. -->
		<div class={[board.columns && 'lg:columns-2 lg:gap-6']}>
		{#each groups as group (group.repo.id)}
			{@const status = group.repo.signed_out ? SIGNED_OUT : STATUS[group.repo.status]}
			{@const folded = board.collapsed.includes(group.repo.id)}
			<section aria-label={group.repo.name} class="@container mb-6 break-inside-avoid overflow-hidden rounded-xl border border-line bg-surface">
				<header class="flex flex-wrap items-center gap-3 border-line bg-surface-2 px-4 py-2.5" class:border-b={!folded}>
					<button type="button" onclick={() => setCollapsed([group.repo.id], !folded)} aria-expanded={!folded} aria-controls="prs-{group.repo.id}" aria-label="{folded ? 'Expand' : 'Collapse'} {group.repo.name}" class="-ml-1 rounded p-0.5 text-ink-muted hover:text-ink">
						<svg class={['size-4 transition-transform', folded && '-rotate-90']} viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
							<path d="m6 9 6 6 6-6" />
						</svg>
					</button>
					<input type="checkbox" aria-label="Select all in {group.repo.name}" checked={group.prs.every((pr) => selected.has(pr.id))} onchange={(e) => selectAll(group.prs, e.currentTarget.checked)} class="accent-[var(--color-accent)]" />
					<a href="https://{group.repo.id}" target="_blank" rel="noopener noreferrer" class="font-mono text-sm font-semibold text-ink hover:underline">{group.repo.name}</a>
					<span class="inline-flex items-center gap-1.5 text-xs" style="color: {status.color};">
						<span class="size-1.5 rounded-full" class:animate-pulse-dot={group.repo.polling} style="background-color: {status.color};"></span>
						{group.repo.polling ? 'Polling' : status.label}
					</span>
					<button type="button" onclick={() => refreshOne(group.repo.id)} disabled={refreshing === group.repo.id} aria-busy={refreshing === group.repo.id} title="Poll it now, without merging" class="ml-auto rounded-lg px-2 py-0.5 text-xs text-ink-muted hover:text-ink disabled:opacity-50">{refreshing === group.repo.id ? 'Refreshing…' : 'Refresh'}</button>
					<span class="font-mono text-xs text-ink-dim tabular-nums">{group.prs.length}</span>
				</header>
				<ul id="prs-{group.repo.id}" hidden={folded} class="divide-y divide-line">
					{#each group.prs as pr (pr.id)}
						<li class="grid grid-cols-[auto_1fr] items-start gap-3 px-4 py-3 transition hover:bg-surface-2 @lg:grid-cols-[auto_1fr_auto]" style={pr.verdict.tone === 'bad' ? 'background: color-mix(in oklab, var(--color-state-failed) 5%, transparent);' : pr.verdict.tone === 'err' ? 'background: color-mix(in oklab, var(--color-state-unhealthy) 5%, transparent);' : ''}>
							<input type="checkbox" aria-label="Select #{pr.number}" checked={selected.has(pr.id)} onchange={() => toggle(pr)} class="mt-1 accent-[var(--color-accent)]" />
							<div class="min-w-0">
								<a href="/pull?id={encodeURIComponent(pr.id)}" class="block truncate text-sm font-semibold text-ink hover:text-accent">
									<span class="font-mono text-ink-muted">#{pr.number}</span> {pr.title}
								</a>
								<p class="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-ink-muted">
									<span class="font-mono">{pr.branch} → {pr.base}</span>
									<span>{pr.author}</span>
									<span class="font-mono">{pr.head}</span>
									{#if pr.age}<span>{pr.age}</span>{/if}
									<span style="color: {stateColor(pr.state)};">{pr.state}</span>
								</p>
							</div>
							<div class="col-start-2 @lg:col-start-auto">
								<VerdictPill label={pr.verdict.label} tone={pr.verdict.tone} pulse={pr.verdict.key === 'reviewing'} />
							</div>
						</li>
					{/each}
				</ul>
			</section>
		{/each}
		</div>
	{/if}
</section>

<MergeDialog bind:this={merging} prs={chosen} admin={snap?.settings.mode === 'admin'} ondone={() => selected.clear()} />
