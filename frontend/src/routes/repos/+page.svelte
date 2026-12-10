<script lang="ts">
	import { accountLabel, accounts, loadAccounts } from '#lib/accounts.svelte.js';
	import { addRepo, errorMessage, getAvailableRepos, orderRepos, removeRepo, setRepoAccount, setRepoActive } from '#lib/api.js';
	import { live, refresh } from '#lib/live.svelte.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import type { AvailableRepos, Repo, RepoStatus } from '#lib/types.js';

	const repos = $derived(live.state?.repos ?? []);
	const watched = $derived(repos.filter((r) => r.active));
	const inactive = $derived(repos.filter((r) => !r.active));
	let target = $state('');
	let adding = $state(false);
	let error = $state<string | null>(null);
	let removed = $state<{ repo: Repo; at: number } | null>(null);
	let available = $state<AvailableRepos[] | null>(null);
	let sort = $state<'pushed' | 'name'>('pushed');

	async function loadAvailable() {
		try {
			available = await getAvailableRepos();
		} catch (err) {
			available = [];
			flashToast(`Couldn't list your repositories: ${errorMessage(err)}`);
		}
	}

	$effect(() => {
		void loadAccounts();
		void loadAvailable();
	});

	/** Each account's repos, filtered by what's typed: last pushed first unless sorted by name. */
	const picks = $derived.by(() => {
		const query = target.trim().toLowerCase();
		return (available ?? [])
			.map((group) => {
				const repos = group.repos.filter((r) => r.name.toLowerCase().includes(query));
				if (sort === 'name') repos.sort((a, b) => a.name.localeCompare(b.name));
				return { ...group, repos };
			})
			.filter((group) => group.repos.length || group.error);
	});
	const groupLabel = (group: AvailableRepos) => {
		const found = accounts.list.find((a) => a.host === group.host && a.name === group.name);
		const label = found ? accountLabel(found) : group.name ? `@${group.name}` : '$GH_TOKEN';
		return group.host === 'github.com' ? label : `${label} · ${group.host}`;
	};
	const pushed = (at: string | null) => (at ? new Date(at).toLocaleDateString() : 'never pushed');
	const hostOf = (repo: Pick<Repo, 'id'>) => repo.id.split('/', 1)[0];
	const choices = (repo: Pick<Repo, 'id'>) => accounts.list.filter((a) => a.host === hostOf(repo));
	const who = (repo: Pick<Repo, 'id'>, name: string) => {
		const found = choices(repo).find((a) => a.name === name);
		return found ? accountLabel(found) : name ? `@${name}` : '$GH_TOKEN';
	};

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (target.trim() && (await watch(target.trim()))) target = '';
	}

	/** Watch a repo, as account if one's given, else as the connected one that can do the most there. */
	async function watch(repo: string, account?: string): Promise<boolean> {
		if (adding) return false;
		adding = true;
		error = null;
		try {
			const row = await addRepo(repo, account === undefined ? {} : { account });
			await Promise.all([loadAccounts(), loadAvailable()]);
			flashToast(
				row.can_merge
					? `Watching ${row.name} as ${who(row, row.account)}. Its first poll starts now.`
					: `Watching ${row.name} as ${who(row, row.account)}, but no connected account can merge there. Connect one that can.`,
				row.can_merge ? 'info' : 'error'
			);
			await refresh();
			return true;
		} catch (err) {
			error = errorMessage(err);
			return false;
		} finally {
			adding = false;
		}
	}

	async function change(fn: () => Promise<unknown>) {
		try {
			await fn();
		} catch (err) {
			flashToast(errorMessage(err));
		}
		await refresh();
	}

	/** Move a repo within its own group, watched or inactive, as the window does. */
	function move(repo: Repo, by: number) {
		const group = repo.active ? watched : inactive;
		const i = group.findIndex((r) => r.id === repo.id);
		const j = Math.min(Math.max(i + by, 0), group.length - 1);
		if (i === j) return;
		const ids = group.map((r) => r.id);
		ids.splice(j, 0, ...ids.splice(i, 1));
		const others = repos.filter((r) => r.active !== repo.active).map((r) => r.id);
		void change(() => orderRepos(repo.active ? [...ids, ...others] : [...others, ...ids]));
	}

	async function pick(repo: Repo, account: string) {
		try {
			const row = await setRepoAccount(repo.id, account);
			flashToast(
				row.can_merge === false
					? `${repo.name} is watched as ${who(repo, account)} now, but that account can't merge there.`
					: `${repo.name} is watched as ${who(repo, account)} now.`,
				row.can_merge === false ? 'error' : 'info'
			);
		} catch (err) {
			flashToast(errorMessage(err));
		}
		await Promise.all([refresh(), loadAccounts()]);
	}

	async function remove(repo: Repo) {
		removed = { repo, at: repos.findIndex((r) => r.id === repo.id) };
		await change(() => removeRepo(repo.id));
		await loadAvailable();
	}

	async function undo() {
		if (!removed) return;
		const { repo, at } = removed;
		removed = null;
		await change(async () => {
			// Back as it was, account and all, in one request: a poll in between could merge as the wrong account.
			try {
				await addRepo(repo.id, { account: repo.account, active: repo.active });
			} catch (err) {
				// Its account was disconnected since: back, but inactive until one is picked.
				await addRepo(repo.id, { active: false });
				flashToast(`${repo.name} is back, inactive: ${errorMessage(err)} Pick an account and switch it on.`);
			}
			const ids = repos.map((r) => r.id).filter((id) => id !== repo.id);
			ids.splice(at, 0, repo.id);
			await orderRepos(ids);
		});
		await loadAvailable();
	}

	const SIGNED_OUT = { label: 'Signed out: connect its account again', color: 'var(--color-state-failed)' };
	const STATUS: Record<RepoStatus, { label: string; color: string }> = {
		ok: { label: 'Watching', color: 'var(--color-state-running)' },
		attention: { label: 'Needs attention', color: 'var(--color-state-unhealthy)' },
		failed: { label: 'Last poll failed', color: 'var(--color-state-failed)' },
		waiting: { label: 'First poll pending', color: 'var(--color-state-starting)' },
		paused: { label: 'Inactive', color: 'var(--color-state-stopped)' }
	};
	const small = 'rounded-lg border border-line px-2 py-1 text-xs disabled:opacity-40';
</script>

<svelte:head><title>Repositories · prherd</title></svelte:head>

<section class="flex flex-col gap-6">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">Repositories</h1>
		<p class="text-sm text-ink-muted">
			{watched.length} watched · {inactive.length} inactive. An inactive repository stays listed but isn't polled, merged or counted.
		</p>
	</header>

	<form onsubmit={add} class="flex flex-col gap-3 rounded-[var(--radius-card)] border border-line bg-surface p-5">
		<label for="repo-target" class="text-xs font-medium text-ink-muted">Add a repository</label>
		<div class="flex flex-wrap gap-2">
			<input id="repo-target" bind:value={target} placeholder="Filter your repositories, or owner/repo or a URL" autocomplete="off" spellcheck="false"
				class="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-sm placeholder:text-ink-dim" />
			<button type="submit" disabled={!target.trim() || adding} aria-busy={adding}
				class="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-ink transition active:translate-y-px hover:bg-accent-strong disabled:cursor-not-allowed disabled:opacity-50">
				{adding ? 'Adding…' : 'Add'}
			</button>
		</div>
		{#if error}<p role="alert" class="text-xs text-state-failed">{error}</p>{/if}
		{#if available === null}
			<p class="text-xs text-ink-muted">Listing your repositories…</p>
		{:else if picks.length}
			<div class="flex items-center gap-2 text-xs text-ink-muted">
				<span class="mr-auto">Your repositories, by account. Pick one to watch it as that account.</span>
				<label for="repo-sort">Sort</label>
				<select id="repo-sort" bind:value={sort} class="rounded-lg border border-line bg-surface-2 px-2 py-1 text-xs text-ink">
					<option value="pushed">Last pushed</option>
					<option value="name">Name</option>
				</select>
			</div>
			<div class="max-h-80 overflow-y-auto rounded-lg border border-line bg-surface-2">
				{#each picks as group (`${group.host}@${group.name}`)}
					<section aria-label="Repositories of {groupLabel(group)}">
						<h3 class="sticky top-0 border-b border-line bg-surface-2 px-3 py-1.5 text-xs font-semibold text-ink-muted">{groupLabel(group)}</h3>
						{#if group.error}<p class="px-3 py-1.5 text-xs text-state-failed">{group.error}</p>{/if}
						<ul>
							{#each group.repos as repo (repo.id)}
								<li>
									<button type="button" disabled={adding} onclick={() => watch(repo.id, group.name)}
										class="flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-surface disabled:opacity-50">
										<span class="min-w-0 flex-1 truncate font-mono text-sm text-ink">{repo.name}</span>
										{#if repo.private}<span class="text-xs text-ink-dim">private</span>{/if}
										{#if !repo.can_merge}<span class="text-xs text-ink-dim" title="This account can't merge there">read only</span>{/if}
										<span class="shrink-0 text-xs text-ink-dim">{pushed(repo.pushed_at)}</span>
									</button>
								</li>
							{/each}
						</ul>
					</section>
				{/each}
			</div>
		{/if}
		<p class="text-xs text-ink-muted">
			Typed, prherd watches it as the <a href="/instance/account" class="text-accent underline">connected account</a> with the
			most access there: write, maintain or admin can merge. GitHub Enterprise works too: give the full URL.
		</p>
	</form>

	{#if removed}
		<div class="flex items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-sm">
			<span class="mr-auto">Removed {removed.repo.name}.</span>
			<button type="button" onclick={undo} class="rounded-lg border border-line px-3 py-1.5">Undo</button>
		</div>
	{/if}

	{#each [{ label: 'Watched', list: watched }, { label: 'Inactive', list: inactive }] as group (group.label)}
		{#if group.list.length}
			<section aria-label={group.label} class="flex flex-col gap-2">
				<h2 class="text-sm font-semibold text-ink-muted">{group.label}</h2>
				<ul class="divide-y divide-line rounded-xl border border-line bg-surface">
					{#each group.list as repo, i (repo.id)}
						{@const status = repo.signed_out ? SIGNED_OUT : STATUS[repo.status]}
						<li class="flex flex-wrap items-center gap-3 px-4 py-3">
							<div class="min-w-0 flex-1">
								<a href="/?repo={encodeURIComponent(repo.id)}" class="font-mono text-sm font-semibold text-ink hover:text-accent">{repo.name}</a>
								<p class="mt-0.5 flex items-center gap-1.5 text-xs" style="color: {status.color};">
									<span class="size-1.5 rounded-full" style="background-color: {status.color};"></span>
									{status.label}{#if repo.active} · {repo.open} open{/if}
								</p>
							</div>
							{#if choices(repo).length > 1 || !choices(repo).some((a) => a.name === repo.account)}
								<label class="flex items-center gap-2 text-xs text-ink-muted">
									<span class="max-sm:sr-only">As</span>
									<select value={repo.account} onchange={(e) => pick(repo, e.currentTarget.value)} aria-label="Account {repo.name} is watched as"
										class="max-w-44 rounded-lg border border-line bg-surface-2 px-2 py-1.5 text-xs text-ink">
										{#if !choices(repo).some((a) => a.name === repo.account)}
											<option value={repo.account} disabled>{who(repo, repo.account)} (not connected)</option>
										{/if}
										{#each choices(repo) as account (account.name)}
											<option value={account.name}>{accountLabel(account)}</option>
										{/each}
									</select>
								</label>
							{:else}
								<span class="text-xs text-ink-muted" title="The account it's watched as">{who(repo, repo.account)}</span>
							{/if}
							<div class="flex items-center gap-1">
								<button type="button" class={small} disabled={i === 0} aria-label="Move {repo.name} up" onclick={() => move(repo, -1)}>↑</button>
								<button type="button" class={small} disabled={i === group.list.length - 1} aria-label="Move {repo.name} down" onclick={() => move(repo, 1)}>↓</button>
							</div>
							<button type="button" role="switch" aria-checked={repo.active} aria-label="Watch {repo.name}"
								onclick={() => change(() => setRepoActive(repo.id, !repo.active))}
								class="relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition {repo.active ? 'bg-accent' : 'bg-line-strong'}">
								<span class="switch-thumb inline-block size-4 rounded-full transition {repo.active ? 'translate-x-[18px]' : 'translate-x-0.5'}"></span>
							</button>
							<button type="button" class="rounded-lg border border-line px-3 py-1.5 text-sm" onclick={() => remove(repo)}>Remove</button>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	{/each}
</section>
