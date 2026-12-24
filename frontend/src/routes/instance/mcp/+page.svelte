<script lang="ts">
	import { page } from '$app/state';
	import { createToken, errorMessage, getMcp, getTokens, revokeToken, setMcp } from '#lib/api.js';
	import { flashToast } from '#lib/toast.svelte.js';
	import CopyButton from '#lib/components/CopyButton.svelte';
	import Switch from '#lib/components/Switch.svelte';
	import type { McpStatus, SignInToken } from '#lib/types.js';

	let status = $state<McpStatus | null>(null);
	let tokens = $state<SignInToken[]>([]);
	let error = $state<string | null>(null);
	let busy = $state(false);
	let name = $state('');
	/** The token just made. The backend never shows it again. */
	let fresh = $state<string | null>(null);

	async function load() {
		try {
			[status, tokens] = await Promise.all([getMcp(), getTokens()]);
		} catch (err) {
			error = errorMessage(err);
		}
	}
	$effect(() => {
		void load();
	});

	/** Run one change, with its controls disabled and any failure in a toast. */
	async function change(work: () => Promise<void>) {
		busy = true;
		try {
			await work();
		} catch (err) {
			flashToast(errorMessage(err));
		} finally {
			busy = false;
		}
	}

	const toggle = (enabled: boolean) => change(async () => { status = await setMcp(enabled); });

	function create(event: SubmitEvent) {
		event.preventDefault();
		if (!name.trim()) return;
		void change(async () => {
			fresh = (await createToken(name.trim())).token;
			name = '';
			tokens = await getTokens();
		});
	}

	function revoke(token: SignInToken) {
		if (!window.confirm(`Revoke ${token.name} (${token.prefix}…)? Whatever signs in with it stops working.`)) return;
		void change(async () => {
			await revokeToken(token.id);
			if (fresh?.startsWith(token.prefix)) fresh = null;
			tokens = await getTokens();
		});
	}

	const url = $derived(page.url.origin + '/mcp');
	const secret = $derived(fresh ?? '<token>');
	const command = $derived(
		`claude mcp add --transport http prherd ${url}` +
			(status?.token_required ? ` --header "Authorization: Bearer ${secret}"` : '')
	);
	const config = $derived(
		JSON.stringify(
			{
				mcpServers: {
					prherd: {
						type: 'http',
						url,
						...(status?.token_required ? { headers: { Authorization: `Bearer ${secret}` } } : {})
					}
				}
			},
			null,
			2
		)
	);
	const block = 'overflow-x-auto rounded-lg border border-line bg-surface-2 p-3 font-mono text-xs text-ink';
</script>

<svelte:head><title>MCP server · prherd</title></svelte:head>
<section class="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-8">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">MCP server</h1>
		<p class="text-sm text-ink-muted">Let an AI client, like Claude Code, check on pull requests and run prherd for you.</p>
	</header>
	{#if error}
		<p role="alert" class="rounded-xl border border-line bg-surface p-4 text-sm text-state-failed">{error}</p>
	{:else if !status}
		<p role="status">Loading…</p>
	{:else}
		<div class="rounded-xl border border-line bg-surface p-5">
			<Switch label="MCP server" detail="A connected client can do what you can here, including merging, which can't be undone. Applies at once."
				checked={status.enabled} disabled={busy} onchange={toggle} />
		</div>

		{#if status.enabled}
			<section aria-labelledby="connect-title" class="grid gap-4 rounded-xl border border-line bg-surface p-5">
				<h2 id="connect-title" class="text-base font-semibold text-ink">Connect a client</h2>
				<div class="grid min-w-0 gap-2">
					<div class="flex items-center justify-between gap-3">
						<h3 class="text-sm font-semibold text-ink">Address (streamable HTTP)</h3>
						<CopyButton value={url} label="MCP server" text="Copy" />
					</div>
					<pre class={block}>{url}</pre>
				</div>
				<div class="grid min-w-0 gap-2">
					<div class="flex items-center justify-between gap-3">
						<h3 class="text-sm font-semibold text-ink">Claude Code</h3>
						<CopyButton value={command} label="Claude Code" kind="command" text="Copy" />
					</div>
					<pre class={block}>{command}</pre>
				</div>
				<div class="grid min-w-0 gap-2">
					<div class="flex items-center justify-between gap-3">
						<h3 class="text-sm font-semibold text-ink">Other clients</h3>
						<CopyButton value={config} label="Client" kind="configuration" text="Copy" />
					</div>
					<pre class={block}>{config}</pre>
				</div>
				<p class="text-sm text-ink-muted">
					{#if !status.token_required}
						No token needed: prherd only answers this machine, or sign-in is turned off.
					{:else if fresh}
						These include the token you just made.
					{:else}
						Make a token below and it's filled in here, or put one you have in place of <code class="font-mono">&lt;token&gt;</code>.
					{/if}
				</p>
			</section>
		{/if}

		{#if status.token_required}
			<section aria-labelledby="tokens-title" class="grid gap-4 rounded-xl border border-line bg-surface p-5">
				<div class="space-y-1">
					<h2 id="tokens-title" class="text-base font-semibold text-ink">Sign-in tokens</h2>
					<p class="text-sm text-ink-muted">Give each client its own, so you can revoke one without the rest. A token signs in to this console too.</p>
				</div>
				{#if tokens.length}
					<ul class="divide-y divide-line rounded-lg border border-line">
						{#each tokens as token (token.id)}
							<li class="flex flex-wrap items-center justify-between gap-3 p-3">
								<div class="min-w-0">
									<p class="truncate text-sm font-semibold text-ink">{token.name}</p>
									<p class="text-xs text-ink-muted"><span class="font-mono">{token.prefix}…</span> · made {new Date(token.created_at * 1000).toLocaleDateString()}</p>
								</div>
								{#if token.current}
									<span class="text-xs text-ink-muted">This browser</span>
								{:else}
									<button type="button" disabled={busy} onclick={() => revoke(token)} aria-label="Revoke {token.name}" class="rounded-lg border border-line px-3 py-2 text-sm text-ink transition hover:bg-surface-2 disabled:opacity-50">Revoke</button>
								{/if}
							</li>
						{/each}
					</ul>
				{/if}
				{#if fresh}
					<div role="status" class="grid min-w-0 gap-2">
						<div class="flex items-center justify-between gap-3">
							<p class="text-sm font-semibold text-ink">Your new token. Copy it now, it isn't shown again.</p>
							<CopyButton value={fresh} label="New" kind="token" text="Copy" />
						</div>
						<pre class={block}>{fresh}</pre>
					</div>
				{/if}
				<form onsubmit={create} class="flex flex-wrap items-end gap-3">
					<label class="grid min-w-0 flex-1 gap-1 text-xs font-medium text-ink-muted">
						Name
						<input bind:value={name} maxlength="100" autocomplete="off" placeholder="Claude Code on my laptop" class="min-w-0 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm text-ink placeholder:text-ink-dim" />
					</label>
					<button type="submit" disabled={busy || !name.trim()} class="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-accent-ink disabled:cursor-not-allowed disabled:opacity-50">Make a token</button>
				</form>
			</section>
		{/if}
	{/if}
</section>
