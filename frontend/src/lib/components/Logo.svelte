<script lang="ts">
	// Wordmark for prherd, in mcpelevator's frame: the mark is a merge, two branches
	// joining into one. One color, themeable via the accent token.
	let { compact = false }: { compact?: boolean } = $props();
</script>

<span class="inline-flex items-center gap-2.5 select-none">
	<span
		class="flex size-7 items-center justify-center rounded-lg border border-[var(--color-line-strong)] bg-[var(--color-surface-2)]"
		aria-hidden="true"
	>
		<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="var(--color-accent)" stroke-width="2.4" stroke-linecap="round" aria-hidden="true">
			<circle cx="6" cy="5" r="2.2" />
			<circle cx="6" cy="19" r="2.2" />
			<circle cx="18" cy="12" r="2.2" />
			<path d="M6 7.2v9.6M6 9c0 3 3 3 9.8 3" />
		</svg>
	</span>
	{#if !compact}
		<span class="text-[15px] font-semibold tracking-tight text-[var(--color-ink)]">
			<span style="color: var(--color-accent);">pr</span>herd
		</span>
	{/if}
</span>
