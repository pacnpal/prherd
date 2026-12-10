<script lang="ts">
	import { page } from '$app/state';
	import { build } from '#lib/build.svelte.js';
	import { live } from '#lib/live.svelte.js';
</script>

<svelte:head><title>About · prherd</title></svelte:head>
<section class="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-6 sm:px-8">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">About</h1>
		<p class="text-sm text-ink-muted">prherd watches GitHub repositories' open pull requests and squash-merges each one Codex has cleared.</p>
	</header>
	<dl class="divide-y divide-line rounded-xl border border-line bg-surface text-sm">
		<div class="grid gap-1 p-5 sm:grid-cols-[12rem_1fr]"><dt class="text-ink-muted">Version</dt><dd class="font-mono">{build.version ?? live.state?.version ?? '…'}</dd></div>
		<div class="grid gap-1 p-5 sm:grid-cols-[12rem_1fr]"><dt class="text-ink-muted">Instance URL</dt><dd class="break-all font-mono">{page.url.origin}</dd></div>
		<div class="grid gap-1 p-5 sm:grid-cols-[12rem_1fr]"><dt class="text-ink-muted">Source</dt><dd><a class="text-accent underline" href="https://github.com/pacnpal/prherd" target="_blank" rel="noopener noreferrer">github.com/pacnpal/prherd</a></dd></div>
		<div class="grid gap-1 p-5 sm:grid-cols-[12rem_1fr]"><dt class="text-ink-muted">Desktop app</dt><dd><a class="text-accent underline" href="https://github.com/pacnpal/prherd/releases/latest" target="_blank" rel="noopener noreferrer">macOS, Windows and Linux releases</a></dd></div>
	</dl>
</section>
