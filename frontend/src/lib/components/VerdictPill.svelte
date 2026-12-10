<script lang="ts">
	// mcpelevator's StatePill, colored by prherd's verdict tone. Reviewing pulses, as a transient state does.
	import { toneColor } from '#lib/pulls.js';
	import type { Tone } from '#lib/types.js';

	let { label, tone, pulse = false }: { label: string; tone: Tone; pulse?: boolean } = $props();
	const color = $derived(toneColor[tone] ?? toneColor.none);
</script>

<span
	class="inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium tracking-wide whitespace-nowrap"
	style="color: {color}; border-color: color-mix(in oklab, {color} 35%, transparent); background-color: color-mix(in oklab, {color} 12%, transparent);"
>
	<span class="size-1.5 rounded-full" class:animate-pulse-dot={pulse} style="background-color: {color};"></span>
	{label}
</span>
