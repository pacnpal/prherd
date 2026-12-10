<script lang="ts">
	import '../app.css';
	import { flushSync } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getAuthStatus } from '#lib/api.js';
	import { clearToken } from '#lib/auth.js';
	import { build } from '#lib/build.svelte.js';
	import { countdown, tick } from '#lib/countdown.svelte.js';
	import { follow, live } from '#lib/live.svelte.js';
	import { deliver } from '#lib/notify.svelte.js';
	import { count, nextPoll, until } from '#lib/pulls.js';
	import type { AuthStatus } from '#lib/types.js';
	import favicon from '#lib/assets/favicon.svg';
	import HealthDot from '#lib/components/HealthDot.svelte';
	import Logo from '#lib/components/Logo.svelte';
	import ShellNavigation from '#lib/components/ShellNavigation.svelte';
	import Toast from '#lib/components/Toast.svelte';
	import UserMenu from '#lib/components/UserMenu.svelte';
	import { toast, dismissToast } from '#lib/toast.svelte.js';

	let { children } = $props();
	let main: HTMLElement;

	function skipNavigation(event: MouseEvent) {
		if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
		event.preventDefault();
		main.focus({ preventScroll: true });
		window.scrollTo(0, 0);
	}

	let auth = $state<AuthStatus | null>(null);
	const inConsole = $derived(page.url.pathname !== '/login');
	const signedIn = $derived(Boolean(auth && (auth.ok || !auth.required)));
	let drawer = $state<HTMLDialogElement>();
	let drawerOpen = $state(false);
	function openDrawer() {
		flushSync(() => { drawerOpen = true; });
		drawer?.showModal();
	}

	// The auth guard: re-checked on every navigation.
	$effect(() => {
		const { pathname, search } = page.url;
		if (pathname === '/login') {
			auth = null;
			return;
		}
		getAuthStatus()
			.then((status) => {
				auth = status;
				if (status.required && !status.ok) void goto('/login?next=' + encodeURIComponent(pathname + search));
			})
			.catch(() => (auth = null));
	});

	// One poll of the watcher's snap for the whole console, while signed in.
	$effect(() => {
		if (signedIn && inConsole) return follow();
	});

	const snap = $derived(live.state);
	$effect(() => {
		if (signedIn && inConsole && countdown.shown) return tick();
	});
	const next = $derived(snap && countdown.shown ? nextPoll(snap, (countdown.now - live.at) / 1000) : null);
	$effect(() => {
		if (snap) deliver(snap.notices);
	});
	const signedOut = $derived(Boolean(snap?.repos.some((r) => r.signed_out)));
	const counts = $derived.by(() => {
		if (!snap) return undefined;
		const view = (key: string) => snap.views.find((v) => v.key === key);
		const ready = view('ready'), attention = view('attention');
		return { ready: ready ? count(snap, ready) : 0, attention: attention ? count(snap, attention) : 0 };
	});

	let instanceMenu: HTMLDetailsElement;
	let instanceUrl = $state('');
	function switchInstance(event: SubmitEvent) {
		event.preventDefault();
		const url = new URL(instanceUrl);
		if (url.protocol === 'http:' || url.protocol === 'https:') window.location.assign(url.origin);
	}

	function reserveStickyHeader(height: number) {
		document.documentElement.style.scrollPaddingTop = `${height}px`;
	}

	function logout() {
		clearToken();
		auth = null;
		void goto('/login');
	}
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
	<title>prherd</title>
</svelte:head>

<svelte:window
	onkeydown={(event) => {
		if (event.key === 'Escape' && instanceMenu?.open) {
			instanceMenu.open = false;
			instanceMenu.querySelector('summary')?.focus();
		}
	}}
	onpointerdown={(event) => {
		if (instanceMenu?.open && !instanceMenu.contains(event.target as Node)) instanceMenu.open = false;
	}}
/>

<div class="flex min-h-[100dvh] flex-col">
	<a href="#main-content" onclick={skipNavigation} class="fixed left-2 top-2 z-50 rounded-lg bg-surface px-3 py-2 text-sm font-semibold text-ink not-focus:sr-only">
		Skip to main content
	</a>
	<header bind:offsetHeight={null, reserveStickyHeader} class="sticky top-0 z-40 flex min-h-14 flex-wrap items-center gap-2 border-b border-line bg-top-bar px-3 pt-2 pb-3 sm:gap-3 sm:px-5 sm:py-2.5">
		{#if signedIn && inConsole}
			<button class="nav-item top-bar-control size-9 md:hidden" aria-label="Open navigation" onclick={openDrawer}>
				<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 6h18M3 12h18M3 18h18"/></svg>
			</button>
		{/if}
		<a href="/" class="top-bar-control shrink-0 rounded-lg" aria-label="prherd home"><Logo /></a>
		<details bind:this={instanceMenu} class="relative">
			<summary class="nav-item top-bar-control cursor-pointer gap-1.5 whitespace-nowrap px-2.5" aria-label="Switch instance">
				<span class="max-w-20 truncate sm:max-w-28">{page.url.hostname}</span>
				{#if build.version}<span class="hidden font-mono text-xs lg:inline">v{build.version}</span>{/if}
				<span aria-hidden="true">▾</span>
			</summary>
			<div class="absolute left-0 z-50 mt-2 w-56 rounded-card border border-line bg-surface p-3 text-sm text-ink">
				<strong>Current instance</strong>
				<p class="break-all font-mono text-xs">{page.url.origin}</p>
				{#if build.version}<p class="text-xs text-ink-muted">Version {build.version}</p>{/if}
				<HealthDot onhealth={(health) => (build.version = health.version)} />
				<form class="mt-3 grid gap-2 border-t border-line pt-3" onsubmit={switchInstance}>
					<label class="grid gap-1">Open another instance
						<input type="url" required pattern="https?://.+" placeholder="https://instance.example" bind:value={instanceUrl} class="min-w-0 rounded-lg border border-line bg-surface-2 p-2" />
					</label>
					<button class="rounded-lg border border-line py-1">Open instance</button>
				</form>
			</div>
		</details>
		<div class="ml-auto flex items-center gap-2">
			{#if signedIn && inConsole}
				<a href="/help" class="nav-item top-bar-control px-2.5 max-sm:hidden" aria-label="Help">Help</a>
			{/if}
			<UserMenu loggedIn={Boolean(auth?.required && auth.ok)} {logout} />
		</div>
		{#if inConsole}
			<div aria-label="Merge posture" role="status" class="posture">
				{#if auth}
					<span><span class="max-sm:hidden">Sign-in token</span><span class="sm:hidden">Token</span> {auth.required ? 'required' : 'off'}</span>
					{#if snap}
						<span class:warning={snap.settings.mode === 'admin'}>
							{snap.modes.find((m) => m.value === snap.settings.mode)?.label ?? 'Queue'} mode{#if snap.settings.mode === 'admin'}<span class="max-sm:hidden"> · merges bypass branch protection</span>{/if}
						</span>
						<span class:warning={!snap.settings.auto_merge}>Auto-merge {snap.settings.auto_merge ? 'on' : 'off'}</span>
						{#if next !== null}
							<!-- Ticks every second: kept out of the posture's announcements, or a screen reader reads it all each time. -->
							<span aria-live="off" class="tabular-nums">{next === 'polling' ? 'Polling…' : `Next poll in ${until(next)}`}</span>
						{/if}
					{/if}
				{:else}
					<span>Posture unavailable</span>
				{/if}
			</div>
		{/if}
	</header>

	<div class="flex flex-1">
		{#if signedIn && inConsole}
			<aside class="hidden w-64 shrink-0 border-r border-line bg-surface md:block">
				<ShellNavigation ready={counts?.ready} attention={counts?.attention} repoCount={snap?.repos.length} {signedOut} />
			</aside>
			<dialog bind:this={drawer} onclose={() => (drawerOpen = false)} aria-label="Navigation" class="shell-drawer">
				{#if drawerOpen}
				<button type="button" class="m-3 rounded-lg border border-line px-3 py-1.5" onclick={() => drawer?.close()}>Close navigation</button>
				<ShellNavigation ready={counts?.ready} attention={counts?.attention} repoCount={snap?.repos.length} {signedOut} onfollow={() => drawer?.close()} />
				{/if}
			</dialog>
		{/if}
		<main bind:this={main} id="main-content" tabindex="-1" class="mx-auto w-full min-w-0 max-w-6xl flex-1 px-4 py-6 sm:px-6 sm:py-10">
			{#if !inConsole || signedIn}
				{@render children()}
			{:else}
				<p role="status" class="text-sm text-ink-muted">Checking sign-in…</p>
			{/if}
		</main>
	</div>

	<footer class="border-t border-[var(--color-line)]">
		<div class="mx-auto flex w-full max-w-6xl items-center justify-center gap-2 px-4 py-5 sm:px-6">
			<a
				href="https://github.com/pacnpal/prherd"
				target="_blank"
				rel="noopener noreferrer"
				aria-label="prherd on GitHub"
				class="inline-flex items-center gap-2 rounded-lg text-sm text-[var(--color-ink-muted)] outline-offset-4 transition hover:text-[var(--color-ink)]"
			>
				<svg class="size-5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
					<path
						d="M8 0C3.58 0 0 3.58 0 8a8 8 0 0 0 5.47 7.59c.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82a7.6 7.6 0 0 1 2-.27c.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8 8 0 0 0 16 8c0-4.42-3.58-8-8-8Z"
					/>
				</svg>
				<span>GitHub</span>
			</a>
			{#if build.version}
				<span class="text-sm text-[var(--color-ink-muted)]" aria-hidden="true">·</span>
				<span class="text-sm text-[var(--color-ink-muted)]">v{build.version}</span>
			{/if}
		</div>
	</footer>
</div>

{#if toast.current}
	<div
		class="pointer-events-none fixed inset-x-0 bottom-0 z-50 flex justify-center px-4 pb-[max(1rem,env(safe-area-inset-bottom))] sm:justify-end sm:px-6"
	>
		<div class="w-full max-w-sm">
			<Toast message={toast.current.message} tone={toast.current.tone} onclose={dismissToast} />
		</div>
	</div>
{/if}

<style>
	.posture {
		display: flex;
		flex-wrap: wrap;
		gap: .15rem .65rem;
		width: fit-content;
		margin-top: .125rem;
		max-width: 100%;
		border: 1px solid color-mix(in srgb, var(--color-on-bar) 30%, transparent);
		border-radius: .5rem;
		padding: .2rem .5rem;
		color: var(--color-on-bar);
		font-size: .75rem;
	}
	.posture .warning { color: var(--color-bar-warning); }
	.shell-drawer {
		inset: 0 auto 0 0;
		margin: 0;
		width: min(18rem, 90vw);
		max-height: 100dvh;
		height: 100dvh;
		overflow-y: auto;
		background: var(--color-surface);
		color: var(--color-ink);
		border-right: 1px solid var(--color-line);
	}
	.shell-drawer::backdrop { background: var(--color-scrim); }
	@media (min-width: 72rem) {
		.posture { order: 0; width: auto; max-width: 40rem; }
		header > div.ml-auto { order: 1; }
	}
</style>
