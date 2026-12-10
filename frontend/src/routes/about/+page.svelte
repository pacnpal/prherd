<script lang="ts">
	// About shows what this is, which build is running, and where it lives, as mcpelevator's does. The version is
	// the layout's health poll result (`build`), the same value the footer shows, so it names the release the image
	// was built from and follows an upgrade on the next poll.
	import { page } from '$app/state';
	import { accountLabel, accounts, loadAccounts } from '#lib/accounts.svelte.js';
	import { build } from '#lib/build.svelte.js';
	import { live } from '#lib/live.svelte.js';
	import CopyButton from '#lib/components/CopyButton.svelte';
	import Logo from '#lib/components/Logo.svelte';

	$effect(() => {
		void loadAccounts();
	});

	const REPO = 'https://github.com/pacnpal/prherd';
	const version = $derived(build.version ?? live.state?.version);
	const baseUrl = $derived(page.url.origin);
	const watched = $derived(live.state?.repos.filter((r) => r.active).length);

	const links = [
		{ href: REPO, label: 'Source code', hint: 'The repository and README' },
		{ href: `${REPO}/releases`, label: 'Release notes', hint: 'What changed in each version' },
		{ href: `${REPO}/releases/latest`, label: 'Desktop app', hint: 'prherd for macOS, Windows and Linux' },
		{ href: `${REPO}/issues/new`, label: 'Report an issue', hint: 'Bugs and feature requests' },
		{ href: `${REPO}/blob/main/LICENSE`, label: 'License', hint: 'MIT' }
	];
</script>

<svelte:head><title>About · prherd</title></svelte:head>
<section class="flex max-w-3xl flex-col gap-5">
	<h1 id="about" class="text-2xl font-semibold tracking-tight text-ink">About</h1>

	<div class="flex flex-col gap-5">
		<div class="flex flex-col gap-4 rounded-[var(--radius-card)] border border-line bg-surface p-5 sm:flex-row sm:items-center">
			<div class="flex items-center gap-3">
				<Logo />
			</div>
			<p class="max-w-prose text-sm text-ink-muted sm:ml-2">
				Watches your GitHub repositories' open pull requests and squash-merges each one Codex has cleared, with the
				same engine as the desktop app.
			</p>
		</div>

		<dl class="grid gap-x-6 gap-y-4 rounded-[var(--radius-card)] border border-line bg-surface p-5 sm:grid-cols-2">
			<div class="flex flex-col gap-1">
				<dt class="text-xs font-medium text-ink-dim">Version</dt>
				<dd class="font-mono text-sm text-ink">
					{#if version}v{version}{:else}<span class="text-ink-dim">…</span>{/if}
				</dd>
			</div>
			<div class="flex min-w-0 flex-col gap-1">
				<dt class="text-xs font-medium text-ink-dim">GitHub accounts</dt>
				<dd class="flex min-w-0 flex-wrap items-center gap-1.5 text-sm text-ink">
					{#if !accounts.loaded}
						<span class="text-ink-dim">…</span>
					{:else if accounts.list.length}
						{#each accounts.list as account (account.host + account.name)}
							<span class="truncate rounded-full border border-line px-2 py-0.5 text-xs" title={account.host}>{accountLabel(account)}</span>
						{/each}
					{:else}
						<a href="/instance/account" class="text-accent underline">None yet. Connect one</a>
					{/if}
				</dd>
			</div>
			<div class="flex min-w-0 flex-col gap-1 sm:col-span-2">
				<dt class="text-xs font-medium text-ink-dim">Instance URL</dt>
				<dd class="flex min-w-0 items-center gap-2">
					<code class="min-w-0 flex-1 truncate rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-xs text-ink" title={baseUrl}>{baseUrl}</code>
					<CopyButton value={baseUrl} label="Instance" text="Copy" />
				</dd>
			</div>
			<div class="flex flex-col gap-1">
				<dt class="text-xs font-medium text-ink-dim">Repositories watched</dt>
				<dd class="font-mono text-sm text-ink">{watched ?? '…'}</dd>
			</div>
			<div class="flex flex-col gap-1">
				<dt class="text-xs font-medium text-ink-dim">Merged today</dt>
				<dd class="font-mono text-sm text-ink">{live.state?.merged_today ?? '…'}</dd>
			</div>
		</dl>

		<ul class="grid gap-2 sm:grid-cols-2">
			{#each links as link (link.href)}
				<li>
					<a href={link.href} target="_blank" rel="noopener noreferrer"
						class="flex h-full flex-col gap-0.5 rounded-lg border border-line bg-surface px-4 py-3 transition hover:border-line-strong">
						<span class="flex items-center gap-1.5 text-sm font-medium text-ink">
							{link.label}
							<svg class="size-3 text-ink-dim" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
								<path d="M7 17 17 7M8 7h9v9" />
							</svg>
						</span>
						<span class="text-xs text-ink-dim">{link.hint}</span>
					</a>
				</li>
			{/each}
		</ul>
	</div>
</section>
