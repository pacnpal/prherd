// Typed fetch helpers for the prherd backend.
//
// All requests target the same-origin `/api` base. In dev, Vite proxies this
// to the FastAPI backend (see vite.config.ts); in production the backend
// serves both the API and the built SPA, so the path is identical.
//
// Every helper throws `ApiError` on a non-2xx response, carrying the status
// and the response body text so callers can surface a useful message.

import { goto } from '$app/navigation';

import { clearToken, getToken } from './auth';
import type {
	Account,
	ActionResult,
	AvailableRepos,
	AuthStatus,
	DeviceFlow,
	HealthResponse,
	LogLine,
	McpStatus,
	Repo,
	RepoChange,
	Settings,
	SignInToken,
	State
} from './types';

const BASE = '/api';

export class ApiError extends Error {
	readonly status: number;
	readonly body: string;

	constructor(status: number, body: string, url: string) {
		super(`${status} ${url} — ${body || 'request failed'}`);
		this.name = 'ApiError';
		this.status = status;
		this.body = body;
	}
}

/**
 * Extract a human-friendly message from an unknown error. For ApiError this
 * unwraps FastAPI's `{ "detail": ... }` envelope when present, so form errors
 * read cleanly instead of dumping raw JSON.
 */
export function errorMessage(err: unknown): string {
	if (err instanceof ApiError) {
		const text = err.body?.trim();
		if (text) {
			try {
				const parsed = JSON.parse(text);
				const detail = parsed?.detail;
				if (typeof detail === 'string') return detail;
				if (Array.isArray(detail)) {
					// FastAPI validation errors: [{ loc, msg, ... }, ...]
					const msgs = detail
						.map((d) => (typeof d?.msg === 'string' ? d.msg : null))
						.filter(Boolean);
					if (msgs.length) return msgs.join('; ');
				}
				if (typeof parsed?.message === 'string') return parsed.message;
			} catch {
				// Not JSON — fall through and use the raw text.
			}
			return text;
		}
		return `Request failed (${err.status})`;
	}
	if (err instanceof Error) return err.message;
	return 'Unexpected error';
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
	const headers = new Headers(init.headers);
	const token = getToken();
	if (token) headers.set('authorization', `Bearer ${token}`);
	if (init.body && !headers.has('content-type')) headers.set('content-type', 'application/json');
	const res = await fetch(BASE + path, { ...init, headers });
	if (res.status === 401) {
		// A token that stopped working: drop it and ask for another.
		clearToken();
		if (location.pathname !== '/login') {
			void goto('/login?next=' + encodeURIComponent(location.pathname + location.search));
		}
	}
	if (!res.ok) throw new ApiError(res.status, await res.text(), BASE + path);
	return (await res.json()) as T;
}

const send = <T>(method: string, path: string, body?: unknown) =>
	request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export const getHealth = () => request<HealthResponse>('/health');
export const getAuthStatus = () => request<AuthStatus>('/auth/status');
export const getState = () => request<State>('/state');
export const getLog = (after = 0) => request<LogLine[]>(`/log?after=${after}`);
export const saveSettings = (changes: Partial<Settings>) => send<Settings>('PATCH', '/settings', changes);
export const pollNow = () => send<{ ok: boolean }>('POST', '/poll');

/** Watch a repo. account and active set it up in one step, as Undo puts a removed one back. */
export const addRepo = (target: string, settings: { account?: string; active?: boolean } = {}) =>
	send<Pick<Repo, 'id' | 'name' | 'active' | 'account'> & { can_merge: boolean }>('POST', '/repos', { target, ...settings });
export const getAvailableRepos = () => request<AvailableRepos[]>('/repos-available');
export const setRepoActive = (id: string, active: boolean) => send<RepoChange>('PATCH', `/repos/${id}`, { active });
export const setRepoAccount = (id: string, account: string) => send<RepoChange>('PATCH', `/repos/${id}`, { account });
export const refreshRepo = (id: string) => send('POST', `/repos/${id}/refresh`);
export const removeRepo = (id: string) => send('DELETE', `/repos/${id}`);
export const orderRepos = (order: string[]) => send<string[]>('PUT', '/repos-order', { order });

export type PullAction = 'merge' | 'review' | 'hold' | 'allow' | 'update';
export const act = (action: PullAction, prs: string[], heads: Record<string, string> = {}) =>
	send<ActionResult[]>('POST', '/prs/actions', { action, prs, heads });

export const getMcp = () => request<McpStatus>('/mcp');
export const setMcp = (enabled: boolean) => send<McpStatus>('PUT', '/mcp', { enabled });
export const getTokens = () => request<SignInToken[]>('/tokens');
export const createToken = (name: string) => send<{ token: string }>('POST', '/tokens', { name });
export const revokeToken = (id: number) => send('DELETE', `/tokens/${id}`);

export const getAccounts = () => request<Account[]>('/accounts');
export const startDeviceFlow = (host: string) => send<DeviceFlow>('POST', '/signin/device', { host });
export const deviceFlow = (host: string) => request<DeviceFlow>(`/signin/device?host=${encodeURIComponent(host)}`);
export const cancelDeviceFlow = (host: string) => send('DELETE', `/signin/device?host=${encodeURIComponent(host)}`);
export const pasteToken = (host: string, token: string) => send<Account>('POST', '/accounts/token', { host, token });
export const disconnect = (host: string, name: string) =>
	send<{ ok: boolean; moved: { repo: string; account: string }[] }>(
		'DELETE',
		`/accounts?host=${encodeURIComponent(host)}&name=${encodeURIComponent(name)}`
	);
