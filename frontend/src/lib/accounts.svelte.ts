// The connected GitHub accounts, shared by the accounts page and the repositories page. Listing them asks GitHub
// who each one is, so it's loaded when a page needs it rather than on every poll.

import { getAccounts } from './api';
import type { Account } from './types';

export const accounts = $state<{ list: Account[]; loaded: boolean; error: string | null }>({
	list: [],
	loaded: false,
	error: null
});

export async function loadAccounts(): Promise<void> {
	try {
		accounts.list = await getAccounts();
		accounts.error = null;
	} catch (err) {
		accounts.error = err instanceof Error ? err.message : String(err);
	} finally {
		accounts.loaded = true;
	}
}

/** How an account reads in a picker or a sentence: @login, and where the default one comes from. */
export function accountLabel(account: Pick<Account, 'name' | 'login' | 'env'>): string {
	const env = `$${account.env ?? 'GH_TOKEN'}`;
	if (account.name) return `@${account.name}`;
	return account.login ? `@${account.login} (${env})` : env;
}
