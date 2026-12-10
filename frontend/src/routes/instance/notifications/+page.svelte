<script lang="ts">
	import { KINDS, allow, notify, setKind, wanted } from '#lib/notify.svelte.js';
	import Switch from '#lib/components/Switch.svelte';

	const NOTES: Record<string, string> = {
		unsupported: "This browser can't show notifications here. Browsers only allow them on https or localhost, so open prherd through one of those.",
		denied: 'This browser blocks notifications from prherd. Allow them in the site settings, next to the address bar, then reload.'
	};
</script>

<svelte:head><title>Notifications · prherd</title></svelte:head>
<section class="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-8">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">Notifications</h1>
		<p class="text-sm text-ink-muted">
			What a poll finds, shown by this browser while prherd is open in a tab. Each browser keeps its own choices.
		</p>
	</header>

	{#if NOTES[notify.permission]}
		<p role="status" class="rounded-xl border px-4 py-3 text-sm text-ink" style="border-color: color-mix(in oklab, var(--color-state-starting) 40%, var(--color-line)); background: color-mix(in oklab, var(--color-state-starting) 8%, var(--color-surface));">
			{NOTES[notify.permission]}
		</p>
	{:else if notify.permission === 'default'}
		<div class="flex flex-wrap items-center gap-3 rounded-xl border border-line bg-surface px-4 py-3">
			<p class="mr-auto text-sm text-ink">This browser hasn't been asked yet.</p>
			<button type="button" onclick={allow} class="rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-accent-ink">Allow notifications</button>
		</div>
	{/if}

	<fieldset disabled={notify.permission !== 'granted'} class="min-w-0 divide-y divide-line rounded-xl border border-line bg-surface">
		<legend class="sr-only">Notify me when</legend>
		{#each KINDS as k (k.kind)}
			<div class="p-5">
				<Switch label={k.label} detail={k.detail} checked={wanted(k.kind)} disabled={notify.permission !== 'granted'} onchange={(v) => setKind(k.kind, v)} />
			</div>
		{/each}
	</fieldset>
	<p class="text-sm text-ink-muted">
		None of them fires on the first poll after prherd starts, or for a pull request it hasn't seen before. Every
		merge counts toward Merged today, whether or not it's shown.
	</p>
</section>
