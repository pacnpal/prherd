<script lang="ts">
	import { accountLabel, accounts, loadAccounts } from '#lib/accounts.svelte.js';
	import { cancelDeviceFlow, deviceFlow, disconnect, errorMessage, pasteToken, startDeviceFlow } from '#lib/api.js';
	import { refresh } from '#lib/live.svelte.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import CopyButton from '#lib/components/CopyButton.svelte';
	import type { Account, DeviceFlow } from '#lib/types.js';

	$effect(() => {
		void loadAccounts();
	});

	// Grouped by host, github.com first: most people only ever see that one.
	const hosts = $derived(
		[...new Set(['github.com', ...accounts.list.map((a) => a.host)])].filter((host) =>
			accounts.list.some((a) => a.host === host)
		)
	);

	let flow = $state<DeviceFlow | null>(null);
	let host = $state('github.com');
	let token = $state('');
	let pasting = $state(false);
	let leaving = $state<string | null>(null);

	const waiting = $derived(flow !== null && ['starting', 'waiting'].includes(flow.state));

	/** GitHub's device flow: prherd shows a code, the person approves it on github.com, and the backend waits. */
	async function signIn() {
		const known = new Set(accounts.list.filter((a) => a.host === 'github.com').map((a) => a.login));
		try {
			flow = await startDeviceFlow('github.com');
		} catch (err) {
			flashToast(errorMessage(err));
			return;
		}
		while (flow && ['starting', 'waiting'].includes(flow.state)) {
			await new Promise((r) => setTimeout(r, 2000));
			try {
				flow = await deviceFlow('github.com');
			} catch {
				// a blip: keep waiting
			}
		}
		if (flow?.state === 'done') {
			const login = flow.login ?? '';
			flashToast(
				known.has(login)
					? `@${login} was already connected, so its sign-in is renewed. To add another account, switch accounts on GitHub first.`
					: `Connected @${login}.`,
				'info'
			);
			flow = null;
			await Promise.all([loadAccounts(), refresh()]);
		}
	}


	async function paste(event: SubmitEvent) {
		event.preventDefault();
		if (!token.trim() || !host.trim()) return;
		pasting = true;
		try {
			const who = await pasteToken(host.trim().toLowerCase(), token.trim());
			flashToast(`Connected @${who.login} on ${who.host}.`, 'info');
			token = '';
			await Promise.all([loadAccounts(), refresh()]);
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			pasting = false;
		}
	}

	async function leave(account: Account) {
		leaving = account.host + account.name;
		try {
			const { moved } = await disconnect(account.host, account.name);
			flashToast(
				`Disconnected @${account.name}.` +
					(moved.length ? ` ${moved.length} ${moved.length === 1 ? 'repository moved' : 'repositories moved'} to another account.` : ''),
				'info'
			);
			await Promise.all([loadAccounts(), refresh()]);
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			leaving = null;
		}
	}

	function how(account: Account): string {
		if (account.env) return `From $${account.env} on the container`;
		const via = { browser: 'GitHub sign-in', pasted: 'a pasted token', gh: "gh's sign-in" }[account.via] ?? 'a saved sign-in';
		return `Connected with ${via}`;
	}
	const missing = (account: Account) => (account.scopes ? ['repo', 'workflow'].filter((s) => !account.scopes?.includes(s)) : []);

	const field = 'min-w-0 rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-sm placeholder:text-ink-dim';
	const primary = 'inline-flex items-center justify-center gap-2 rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-ink transition active:translate-y-px hover:bg-accent-strong disabled:cursor-not-allowed disabled:opacity-50';
	const secondary = 'inline-flex items-center justify-center gap-2 rounded-lg border border-line px-3 py-2 text-sm text-ink transition hover:bg-surface-2 disabled:opacity-50';
</script>

<svelte:head><title>GitHub accounts · prherd</title></svelte:head>

<section class="flex flex-col gap-6">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">GitHub accounts</h1>
		<p class="max-w-2xl text-sm text-ink-muted">
			Connect every account you merge with. When you add a repository, prherd watches it as the connected account
			that can merge there. You can change that on <a href="/repos" class="text-accent underline">Repositories</a>.
		</p>
	</header>

	{#if !accounts.loaded}
		<div class="h-20 animate-pulse rounded-xl border border-line bg-surface" aria-hidden="true"></div>
		<p role="status" class="sr-only">Checking your accounts…</p>
	{:else if accounts.error}
		<p role="alert" class="rounded-xl border border-line bg-surface p-4 text-sm text-state-failed">{accounts.error}</p>
	{/if}

	{#each hosts as h (h)}
		<section aria-label="Accounts on {h}" class="flex flex-col gap-2">
			{#if hosts.length > 1}<h2 class="font-mono text-sm font-semibold text-ink-muted">{h}</h2>{/if}
			<ul class="divide-y divide-line rounded-xl border border-line bg-surface">
				{#each accounts.list.filter((a) => a.host === h) as account (account.host + account.name)}
					{@const gaps = missing(account)}
					<li class="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:px-5">
						{#if account.login}
							<img src="https://{account.host}/{account.login}.png?size=96" alt="" width="40" height="40"
								class="size-10 shrink-0 rounded-full border border-line bg-surface-2"
								onerror={(e) => ((e.currentTarget as HTMLImageElement).style.visibility = 'hidden')} />
						{:else}
							<span class="size-10 shrink-0 rounded-full border border-line bg-surface-2" aria-hidden="true"></span>
						{/if}
						<div class="min-w-0 flex-1 space-y-0.5">
							<p class="truncate text-sm font-semibold text-ink">{accountLabel(account)}</p>
							<p class="text-xs text-ink-muted">
								{how(account)} · {account.repos ? `watching ${account.repos} ${account.repos === 1 ? 'repository' : 'repositories'}` : 'no repositories yet'}
							</p>
							{#if account.error}
								<p role="alert" class="text-xs text-state-failed">{account.error}</p>
							{:else if gaps.length}
								<p class="text-xs" style="color: var(--color-state-unhealthy);">
									Missing the {gaps.join(' and ')} {gaps.length === 1 ? 'scope' : 'scopes'}.
									{gaps.includes('repo') ? "It can't merge or comment." : "Update branch fails when a PR's base changed workflow files."}
									Connect it again to fix this.
								</p>
							{/if}
						</div>
						{#if account.name}
							<button type="button" class={secondary} disabled={leaving === account.host + account.name} onclick={() => leave(account)}>
								{leaving === account.host + account.name ? 'Disconnecting…' : 'Disconnect'}
							</button>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/each}

	<section aria-labelledby="connect-title" class="flex flex-col gap-4 rounded-xl border border-line bg-surface p-5">
		<div class="space-y-1">
			<h2 id="connect-title" class="text-base font-semibold text-ink">
				{accounts.list.length ? 'Connect another account' : 'Connect a GitHub account'}
			</h2>
			<p class="text-sm text-ink-muted">
				Sign in on GitHub and approve prherd. It asks for the <code class="font-mono">repo</code> and
				<code class="font-mono">workflow</code> scopes, and the sign-in renews itself.
			</p>
		</div>

		{#if flow && waiting}
			<ol class="grid gap-4 text-sm text-ink">
				<li class="grid gap-2">
					<span><span class="font-semibold">1.</span> Copy this code:</span>
					{#if flow.code}
						<div class="flex flex-wrap items-center gap-3">
							<span class="rounded-lg border border-line bg-surface-2 px-4 py-2 font-mono text-2xl font-semibold tracking-[0.2em] select-all">{flow.code}</span>
							<CopyButton value={flow.code} label="Sign-in" kind="code" text="Copy code" />
						</div>
					{:else}
						<span role="status" class="text-ink-muted">Asking GitHub for a code…</span>
					{/if}
				</li>
				<li class="grid gap-2">
					<span><span class="font-semibold">2.</span> Enter it on GitHub, signed in as the account you want to connect, and approve prherd.</span>
					<div><a href={flow.url ?? 'https://github.com/login/device'} target="_blank" rel="noopener noreferrer" class={primary}>Open github.com/login/device ↗</a></div>
				</li>
			</ol>
			<p role="status" class="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
				<svg class="size-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.5" stroke-opacity="0.25" /><path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" /></svg>
				Waiting for you to approve it on GitHub…
				<button type="button" class="rounded-lg border border-line px-2 py-1 text-xs" onclick={() => cancelDeviceFlow('github.com')}>Cancel</button>
			</p>
		{:else}
			{#if flow?.error}<p role="alert" class="text-sm text-state-failed">{flow.error}</p>{/if}
			<div class="flex flex-wrap items-center gap-3">
				<button type="button" class={primary} onclick={signIn}>
					<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>
					Sign in with GitHub
				</button>
			</div>
			{#if accounts.list.some((a) => a.host === 'github.com')}
				<p class="text-xs text-ink-muted">
					GitHub connects whichever account is signed in on github.com in your browser. To add a different one, switch
					accounts there first (your avatar, then <strong>Switch account</strong>), or open the code page in a private window.
				</p>
			{/if}
		{/if}

		<details class="group border-t border-line pt-4">
			<summary class="cursor-pointer text-sm font-medium text-ink">Use a token, or GitHub Enterprise</summary>
			<form onsubmit={paste} class="mt-3 grid gap-3">
				<div class="grid gap-3 sm:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]">
					<label class="grid gap-1 text-xs font-medium text-ink-muted">
						Host
						<input bind:value={host} autocomplete="off" spellcheck="false" placeholder="github.com" class={field} />
					</label>
					<label class="grid gap-1 text-xs font-medium text-ink-muted">
						Classic token with the repo and workflow scopes
						<input type="password" bind:value={token} autocomplete="off" spellcheck="false" placeholder="ghp_…" class={field} />
					</label>
				</div>
				<div class="flex flex-wrap items-center gap-3">
					<button type="submit" disabled={!token.trim() || !host.trim() || pasting} class={primary}>{pasting ? 'Checking…' : 'Connect'}</button>
					<a class="text-xs text-accent underline" target="_blank" rel="noopener noreferrer"
						href="https://{host.trim() || 'github.com'}/settings/tokens/new?scopes=repo,workflow&description=prherd">Create a token on {host.trim() || 'github.com'} ↗</a>
				</div>
				<p class="text-xs text-ink-muted">
					GitHub Enterprise Server and GHE.com connect this way. Fine-grained tokens don't work: GitHub won't let them
					merge through the API prherd uses.
				</p>
			</form>
		</details>
	</section>
</section>
