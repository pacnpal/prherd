<script lang="ts">
	import { cancelDeviceFlow, deviceFlow, errorMessage, getAccount, pasteToken, signOut, startDeviceFlow } from '#lib/api.js';
	import { live, refresh } from '#lib/live.svelte.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import type { Account, DeviceFlow } from '#lib/types.js';

	const hosts = $derived(live.state?.hosts ?? ['github.com']);
	let accounts = $state<Record<string, Account | 'loading' | string>>({});
	let flows = $state<Record<string, DeviceFlow>>({});
	let tokens = $state<Record<string, string>>({});
	let busy = $state<Record<string, boolean>>({});

	async function load(host: string) {
		accounts[host] = 'loading';
		try {
			accounts[host] = await getAccount(host);
		} catch (err) {
			accounts[host] = errorMessage(err);
		}
	}
	$effect(() => {
		for (const host of hosts) if (!(host in accounts)) void load(host);
	});

	async function device(host: string) {
		try {
			flows[host] = await startDeviceFlow(host);
		} catch (err) {
			flashToast(errorMessage(err));
			return;
		}
		// Polled until GitHub answers; the backend does the waiting.
		while (flows[host] && ['starting', 'waiting'].includes(flows[host].state)) {
			await new Promise((r) => setTimeout(r, 2000));
			try {
				flows[host] = await deviceFlow(host);
			} catch {
				// a blip: keep waiting
			}
		}
		if (flows[host]?.state === 'done') {
			flashToast(`Signed in as ${flows[host].login}.`, 'info');
			delete flows[host];
			await Promise.all([load(host), refresh()]);
		}
	}

	async function paste(event: SubmitEvent, host: string) {
		event.preventDefault();
		busy[host] = true;
		try {
			const who = await pasteToken(host, tokens[host] ?? '');
			flashToast(`Signed in as ${who.login}.`, 'info');
			tokens[host] = '';
			await Promise.all([load(host), refresh()]);
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			busy[host] = false;
		}
	}

	async function leave(host: string) {
		try {
			await signOut(host);
			await load(host);
		} catch (err) {
			flashToast(errorMessage(err));
		}
	}

	const SCOPES: Record<string, string> = {
		repo: 'Read, comment on, label and merge pull requests, including in private repositories.',
		workflow: "Update branch on a pull request whose base changed workflow files. GitHub refuses it without this."
	};
	const field = 'min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-sm placeholder:text-ink-dim';
	const primary = 'rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-ink transition active:translate-y-px hover:bg-accent-strong disabled:cursor-not-allowed disabled:opacity-50';
</script>

<svelte:head><title>GitHub account · prherd</title></svelte:head>
<section class="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-8">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">GitHub account</h1>
		<p class="text-sm text-ink-muted">One sign-in per GitHub host you watch repositories on. It's kept on the data volume, readable only by prherd.</p>
	</header>

	{#each hosts as host (host)}
		{@const account = accounts[host]}
		{@const flow = flows[host]}
		<div class="divide-y divide-line rounded-xl border border-line bg-surface">
			<div class="flex flex-wrap items-start justify-between gap-4 p-5">
				<div class="space-y-1">
					<p class="font-mono text-sm font-semibold text-ink">{host}</p>
					{#if account === 'loading' || account === undefined}
						<p role="status" class="text-sm text-ink-muted">Checking…</p>
					{:else if typeof account === 'string'}
						<p role="alert" class="text-sm text-state-failed">{account}</p>
					{:else if account.signed_in}
						<p class="text-sm text-ink">Signed in as <strong>{account.login}</strong></p>
						<p class="text-xs text-ink-muted">
							{account.env ? `From $${account.env}` : `Through ${account.via === 'browser' ? 'GitHub sign-in' : account.via || 'a saved sign-in'}`}{account.where ? `, kept in ${account.where}` : ''}
						</p>
					{:else}
						<p class="text-sm" style="color: var(--color-state-unhealthy);">{account.error || 'Not signed in'}</p>
					{/if}
				</div>
				{#if typeof account === 'object' && account.signed_in && !account.env}
					<button type="button" onclick={() => leave(host)} class="rounded-lg border border-line px-3 py-1.5 text-sm">Sign out</button>
				{/if}
			</div>

			{#if typeof account === 'object' && account.signed_in && account.scopes}
				<ul class="grid gap-1 p-5 text-sm">
					{#each ['repo', 'workflow'] as scope (scope)}
						<li class="flex gap-2">
							<span class="font-mono" style="color: {account.scopes.includes(scope) ? 'var(--color-state-running)' : 'var(--color-state-failed)'};">{account.scopes.includes(scope) ? '✓' : '✗'} {scope}</span>
							<span class="text-ink-muted">{SCOPES[scope]}</span>
						</li>
					{/each}
				</ul>
			{/if}

			{#if typeof account === 'object' && !account.signed_in && !account.env}
				{#if account.device_flow}
					<div class="grid gap-3 p-5">
						{#if flow && ['starting', 'waiting'].includes(flow.state)}
							{#if flow.code}
								<p class="text-sm text-ink">Enter this code at <a href={flow.url} target="_blank" rel="noopener noreferrer" class="text-accent underline">{flow.url?.replace(/^https:\/\//, '')}</a> and approve prherd:</p>
								<p class="font-mono text-2xl font-semibold tracking-widest text-ink select-all">{flow.code}</p>
							{/if}
							<p role="status" class="flex items-center gap-2 text-sm text-ink-muted">
								<svg class="size-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.5" stroke-opacity="0.25" /><path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" /></svg>
								Waiting for GitHub…
								<button type="button" class="ml-2 rounded-lg border border-line px-2 py-1 text-xs" onclick={() => cancelDeviceFlow(host)}>Cancel</button>
							</p>
						{:else}
							{#if flow?.error}<p role="alert" class="text-sm text-state-failed">{flow.error}</p>{/if}
							<div><button type="button" class={primary} onclick={() => device(host)}>Sign in with GitHub</button></div>
							<p class="text-xs text-ink-muted">Shows a code to enter on github.com. prherd asks for the repo and workflow scopes.</p>
						{/if}
					</div>
				{/if}
				<form onsubmit={(e) => paste(e, host)} class="grid gap-2 p-5">
					<label for="token-{host}" class="text-xs font-medium text-ink-muted">Or paste a classic token with the repo and workflow scopes</label>
					<div class="flex flex-wrap gap-2">
						<input id="token-{host}" type="password" bind:value={tokens[host]} autocomplete="off" spellcheck="false" placeholder="ghp_…" class={field} />
						<button type="submit" disabled={!tokens[host]?.trim() || busy[host]} class={primary}>Use token</button>
					</div>
					<p class="text-xs text-ink-muted">
						<a class="text-accent underline" target="_blank" rel="noopener noreferrer" href="https://{host}/settings/tokens/new?scopes=repo,workflow&description=prherd">Create one on {host}</a>.
						Fine-grained tokens don't work: GitHub doesn't let them merge through the API prherd uses.
					</p>
				</form>
			{/if}
		</div>
	{/each}
	<p class="text-sm text-ink-muted">Set <code class="font-mono">GH_TOKEN</code> (or <code class="font-mono">GH_ENTERPRISE_TOKEN</code> for an Enterprise Server) on the container to sign in from the environment instead. It wins over a saved sign-in.</p>
</section>
