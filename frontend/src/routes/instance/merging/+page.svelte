<script lang="ts">
	import { beforeNavigate } from '$app/navigation';
	import { errorMessage, saveSettings } from '#lib/api.js';
	import { live, refresh } from '#lib/live.svelte.js';
	import Switch from '#lib/components/Switch.svelte';
	import { countdown, setShown } from '#lib/countdown.svelte.js';
	import type { Settings } from '#lib/types.js';

	// mcpelevator's instance form: edit a draft, then save or discard it from the sticky bar.
	let draft = $state<Settings | null>(null);
	let saving = $state(false);
	let saved = $state(false);
	let error = $state<string | null>(null);
	const current = $derived(live.state?.settings);
	const dirty = $derived(Boolean(draft && current && JSON.stringify(draft) !== JSON.stringify(current)));
	$effect(() => {
		if (current && !draft) draft = { ...current };
	});

	const MODES: Record<string, string> = {
		'': 'Squash merges once required checks pass, through GitHub auto-merge or the merge queue. Merges at once when nothing is required.',
		force: 'Squash merges now. Branch protection still applies, so a required check that has not passed stops it.',
		admin: 'Squash merges now with --admin, bypassing branch protection and an out-of-date branch. Not a conflict.'
	};

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (!draft) return;
		saving = true;
		error = null;
		try {
			draft = { ...(await saveSettings(draft)) };
			await refresh();
			saved = true;
		} catch (err) {
			error = errorMessage(err);
		} finally {
			saving = false;
		}
	}

	beforeNavigate((navigation) => {
		if (!dirty) return;
		if (navigation.type === 'leave' || !window.confirm('Discard unsaved changes and leave this page?')) navigation.cancel();
	});
</script>

<svelte:head><title>Merging · prherd</title></svelte:head>
<section class="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-8">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">Merging</h1>
		<p class="text-sm text-ink-muted">How prherd merges a pull request Codex has cleared, and how often it polls.</p>
	</header>
	{#if !draft || !live.state}
		<p role="status">Loading settings…</p>
	{:else}
		<form onsubmit={submit} class="flex flex-col gap-4">
			<fieldset disabled={saving} class="min-w-0 divide-y divide-line rounded-xl border border-line bg-surface">
				<div class="p-5" id="auto-merge">
					<Switch label="Auto-merge" detail="Off, prherd only watches: it still comments on conflicts, and Merge now still works." checked={draft.auto_merge} onchange={(v) => draft && (draft.auto_merge = v)} />
				</div>
				<div class="grid gap-3 p-5" id="mode">
					<p class="text-sm font-semibold text-ink">Merge mode</p>
					{#each live.state.modes as mode (mode.value)}
						<label class="flex items-start gap-3 rounded-lg border p-3 {draft.mode === mode.value ? 'border-accent' : 'border-line'}">
							<input type="radio" name="mode" value={mode.value} bind:group={draft.mode} class="mt-1 accent-[var(--color-accent)]" />
							<span>
								<span class="text-sm font-semibold text-ink">{mode.label}</span>
								<span class="mt-0.5 block text-sm text-ink-muted">{MODES[mode.value]}</span>
							</span>
						</label>
					{/each}
				</div>
				<div class="flex flex-wrap items-start justify-between gap-5 p-5" id="interval">
					<div>
						<label for="interval-input" class="text-sm font-semibold text-ink">Polling interval</label>
						<p class="mt-1 max-w-prose text-sm text-ink-muted">Seconds between polls. Each poll asks GitHub about every open pull request, so a short one spends more of the account's rate limit.</p>
					</div>
					<input id="interval-input" type="number" min="1" max={live.state.max_interval} required bind:value={draft.interval} class="w-28 rounded-lg border border-line-strong bg-surface-2 px-2 py-1.5 text-right font-mono" />
				</div>
				<div class="grid gap-2 p-5 text-sm text-ink-muted" id="rules">
					<p class="font-semibold text-ink">Rules that aren't settings</p>
					<p>Squash merges are pinned to the head commit Codex cleared, so a push after it makes GitHub refuse.</p>
					<p>A pull request labeled <code class="font-mono">do-not-merge</code> is never merged, and any auto-merge queued on it is cancelled.</p>
					<p>A conflicting pull request gets one comment per head commit.</p>
					<p>Codex is the <code class="font-mono">chatgpt-codex-connector</code> account. A 👍 on the pull request, or its "Didn't find any major issues" review naming the current head, counts as its go-ahead when it's newer than the latest push.</p>
				</div>
			</fieldset>
			{#if error}<p role="alert" class="text-sm text-state-failed">{error}</p>{/if}
			{#if dirty}
				<div class="sticky bottom-3 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-3">
					<p class="mr-auto text-sm font-medium text-ink">Unsaved changes</p>
					<button type="button" disabled={saving} onclick={() => current && (draft = { ...current })} class="rounded-lg border border-line px-3 py-2 text-sm">Discard</button>
					<button type="submit" disabled={saving} class="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-accent-ink">{saving ? 'Saving…' : 'Save changes'}</button>
				</div>
			{:else if saved}<p role="status" class="text-sm text-ink-muted">Changes saved.</p>{/if}
		</form>
	{/if}
	<div class="rounded-xl border border-line bg-surface p-5" id="countdown">
		<Switch label="Countdown to the next poll" detail="In the top bar and on Poll now. Saved in this browser only, and applies at once." checked={countdown.shown} onchange={setShown} />
	</div>
</section>
