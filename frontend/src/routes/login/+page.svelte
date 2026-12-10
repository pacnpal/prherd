<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { errorMessage, getAuthStatus } from '#lib/api.js';
	import { clearToken, setToken } from '#lib/auth.js';
	import type { AuthStatus } from '#lib/types.js';

	// Everything below is derived from the current URL: SvelteKit reuses this component
	// when only the query changes.
	const params = $derived(page.url.searchParams);

	// A same-origin path only.
	const next = $derived.by(() => {
		const raw = params.get('next') ?? '/';
		return raw.startsWith('/') && !raw.startsWith('//') && !raw.startsWith('/\\') ? raw : '/';
	});

	let authStatus = $state<AuthStatus | null>(null);
	$effect(() => {
		getAuthStatus()
			.then((status) => (authStatus = status))
			.catch(() => {
				// best effort: the token form works without it
			});
	});

	let token = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	const valid = $derived(token.trim().length > 0);

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		if (busy || !valid) return;
		busy = true;
		error = null;
		// Store it, then ask the backend whether it's valid. Clear it again if not,
		// so a bad value doesn't linger and 401 every later request.
		setToken(token.trim());
		try {
			const status = await getAuthStatus();
			if (status.ok) {
				await goto(next);
			} else {
				clearToken();
				error = 'That token was not accepted. Check the value and try again.';
			}
		} catch (err) {
			clearToken();
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head>
	<title>Sign in · prherd</title>
</svelte:head>

<section class="mx-auto flex w-full max-w-md flex-col gap-6 py-8">
	<div class="flex flex-col gap-2">
		<h1 class="text-2xl font-semibold tracking-tight text-[var(--color-ink)]">Sign in</h1>
		{#if authStatus}
			<p class="text-sm text-[var(--color-ink-muted)]">
				{authStatus.required
					? 'This instance is reachable off its own machine, so it needs its sign-in token.'
					: 'You can use this instance without signing in.'}
			</p>
		{/if}
	</div>



	<form
		onsubmit={submit}
		class="flex flex-col gap-3 rounded-[var(--radius-card)] border border-[var(--color-line)] bg-[var(--color-surface)] p-5"
	>
		<label for="login-token" class="text-xs font-medium text-[var(--color-ink-muted)]">
			Sign-in token
		</label>
		<input
			id="login-token"
			type="password"
			bind:value={token}
			autocomplete="off"
			spellcheck="false"
			placeholder="prh_…"
			class="rounded-lg border border-[var(--color-line)] bg-[var(--color-surface-2)] px-3 py-2 font-mono text-sm text-[var(--color-ink)] outline-none transition placeholder:text-[var(--color-ink-dim)] focus:border-[var(--color-line-strong)]"
		/>
		{#if error}
			<p class="text-xs" style="color: var(--color-state-failed);">{error}</p>
		{/if}
		<button
			type="submit"
			disabled={!valid || busy}
			aria-busy={busy}
			class="inline-flex items-center justify-center gap-2 rounded-lg bg-[var(--color-accent)] px-4 py-2 text-sm font-semibold text-[var(--color-accent-ink)] transition active:translate-y-px hover:bg-[var(--color-accent-strong)] disabled:cursor-not-allowed disabled:opacity-50"
		>
			{#if busy}
				<svg class="size-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
					<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="2.5" stroke-opacity="0.25" />
					<path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" />
				</svg>
			{/if}
			Sign in
		</button>
		{#if authStatus?.required}
			<details class="text-xs leading-relaxed text-[var(--color-ink-muted)]">
				<summary class="cursor-pointer font-medium">Where's the token?</summary>
				<p class="mt-2">
					If you set <code class="font-mono">PRHERD_ADMIN_TOKEN</code>, enter its value.
					Otherwise, the token is printed once in the container log at first start, after
					<code class="font-mono">Your token, shown this once</code>. Lost it? Run
					<code class="font-mono">docker exec &lt;container&gt; python -m app.mint</code> for another.
				</p>
			</details>
		{/if}
	</form>
</section>
