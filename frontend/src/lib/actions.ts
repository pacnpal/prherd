// Acting on pull requests, the same from the list's selection bar and the detail page.

import { act, errorMessage, type PullAction } from './api';
import { refresh } from './live.svelte';
import { flashToast } from './toast.svelte';

export const ACTIONS: { action: Exclude<PullAction, 'merge'>; label: string }[] = [
	{ action: 'review', label: 'Request review' },
	{ action: 'hold', label: "Don't merge" },
	{ action: 'allow', label: 'Allow merge' },
	{ action: 'update', label: 'Update branch' }
];

/** Run action on each PR; the toast says how it went, and every result is in Activity. */
export async function run(action: PullAction, ids: string[]): Promise<boolean> {
	try {
		const results = await act(action, ids);
		const failed = results.filter((r) => r.kind === 'error');
		if (results.length === 1) flashToast(`${results[0].pr.replace(/^github\.com\//, '')}: ${results[0].result}`, failed.length ? 'error' : 'info');
		else flashToast(failed.length ? `${failed.length} of ${results.length} failed. See Activity.` : `Done for ${results.length} pull requests.`, failed.length ? 'error' : 'info');
		return !failed.length;
	} catch (err) {
		flashToast(errorMessage(err));
		return false;
	} finally {
		void refresh();
	}
}
