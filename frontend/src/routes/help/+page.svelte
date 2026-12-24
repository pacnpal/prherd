<script lang="ts">
	import { page } from '$app/state';
</script>

<svelte:head><title>Help · prherd</title></svelte:head>
<section class="flex max-w-3xl flex-col gap-5">
	<header class="space-y-1">
		<h1 class="text-2xl font-semibold tracking-tight text-ink">Help</h1>
		<p class="text-sm text-ink-muted">Where common jobs live, and first steps when something breaks.</p>
	</header>
	<div class="divide-y divide-line rounded-xl border border-line bg-surface">
		<div class="grid gap-2 p-5 text-sm">
			<h2 class="font-semibold text-ink">This instance</h2>
			<p class="break-all font-mono text-xs text-ink-muted">{page.url.origin}</p>
		</div>
		<div class="grid gap-2 p-5 text-sm">
			<h2 class="font-semibold text-ink">Common tasks</h2>
			<ul class="grid gap-1 text-ink-muted">
				<li><a class="text-accent underline" href="/instance/account">Connect your GitHub accounts</a>, or set <code class="font-mono">GH_TOKEN</code> on the container.</li>
				<li><a class="text-accent underline" href="/repos">Add, pause, reorder or remove repositories.</a></li>
				<li><a class="text-accent underline" href="/instance/merging">Change the merge mode, the interval, or turn Auto-merge off.</a></li>
				<li><a class="text-accent underline" href="/instance/mcp">Let an AI client run prherd</a> through its MCP server.</li>
				<li>Select pull requests in <a class="text-accent underline" href="/">Pull requests</a> to request a Codex review, hold, allow, update or merge them.</li>
			</ul>
		</div>
		<div class="grid gap-2 p-5 text-sm">
			<h2 class="font-semibold text-ink">When something breaks</h2>
			<ul class="grid gap-1 text-ink-muted">
				<li>A repository says <em>Last poll failed</em>: check <a class="text-accent underline" href="/activity?kind=error">errors in Activity</a>. A sign-in GitHub stopped accepting shows there too.</li>
				<li>A pull request that should merge doesn't: open it to see its merge readiness and why.</li>
				<li>Lost the sign-in token: run <code class="font-mono">docker exec &lt;container&gt; python -m app.mint</code> for another.</li>
				<li>The page says this address isn't allowed: add the name to <code class="font-mono">PRHERD_ALLOWED_HOSTS</code>, or set <code class="font-mono">PRHERD_ALLOW_PRIVATE_LAN=true</code> for a LAN address.</li>
			</ul>
		</div>
		<div class="grid gap-2 p-5 text-sm">
			<h2 class="font-semibold text-ink">Docs</h2>
			<a class="text-accent underline" href="https://github.com/pacnpal/prherd/blob/main/docs/docker.md" target="_blank" rel="noopener noreferrer">Running prherd in Docker</a>
			<a class="text-accent underline" href="https://github.com/pacnpal/prherd#readme" target="_blank" rel="noopener noreferrer">How prherd decides what to merge</a>
		</div>
	</div>
</section>
