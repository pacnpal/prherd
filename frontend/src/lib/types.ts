// Shapes the prherd backend returns (backend/app/api.py).

export type Tone = 'ok' | 'warn' | 'bad' | 'err' | 'hold' | 'none' | 'acc';

export type Verdict = { key: string; label: string; tone: Tone; icon: string };

export type Pull = {
	id: string;
	repo: string;
	number: number;
	title: string;
	url: string;
	branch: string;
	base: string;
	author: string;
	state: 'Open' | 'Draft' | 'Queued';
	head: string;
	head_oid: string;
	age: string;
	verdict: Verdict;
	headline: { tone: Tone; title: string; note: string };
	readiness: { tone: Tone; title: string; note: string }[];
	timeline: { at: string; when: string; tone: Tone; text: string }[];
};

export type RepoStatus = 'ok' | 'attention' | 'failed' | 'waiting' | 'paused';

export type Repo = {
	id: string;
	name: string;
	active: boolean;
	account: string;
	status: RepoStatus;
	open: number;
	polled_at: number | null;
	polling: boolean;
	/** GitHub refused the account it's watched as: not polled until it's connected again. */
	signed_out: boolean;
};

export type View = { key: string; label: string; icon: string; verdicts: string[] | null };

export type Settings = { mode: '' | 'force' | 'admin'; interval: number; auto_merge: boolean };

export type State = {
	version: string;
	settings: Settings;
	modes: { label: string; value: Settings['mode'] }[];
	max_interval: number;
	hosts: string[];
	repos: Repo[];
	prs: Pull[];
	views: View[];
	next_poll_in: number | null;
	merged_today: number;
	notices: Notice[];
};

/** What a poll found worth a notification (prherd.notices), newest last. */
export type Notice = { id: number; kind: 'merged' | 'conflict' | 'failed' | 'cleared'; title: string; body: string; repo: string };

export type LogLine = { id: number; at: number; text: string; kind: string };

export type AuthStatus = { required: boolean; ok: boolean };

/** The optional MCP server at /mcp. token_required: whether its clients need a sign-in token. */
export type McpStatus = { enabled: boolean; token_required: boolean };

/** A sign-in token, without its plaintext. current: the one this browser is signed in with. */
export type SignInToken = { id: number; name: string; prefix: string; created_at: number; current: boolean };

export type HealthResponse = { status: string; version: string };

/** A connected GitHub account. name is its login, or "" for the host's own sign-in from GH_TOKEN. */
export type Account = {
	host: string;
	name: string;
	login: string;
	env: string | null;
	via: string;
	where?: string;
	scopes: string[] | null;
	error: string;
	repos: number;
};

/** A connected account's repos not yet watched, most recently pushed first, to pick one to add. */
export type AvailableRepos = {
	host: string;
	name: string;
	repos: { id: string; name: string; pushed_at: string | null; private: boolean; can_merge: boolean }[];
	error: string;
};

export type RepoChange = { id: string; active: boolean; account: string; can_merge: boolean | null };

export type DeviceFlow = {
	state: 'none' | 'starting' | 'waiting' | 'done' | 'failed' | 'cancelled';
	code?: string;
	url?: string;
	error?: string;
	login?: string;
};

export type ActionResult = { pr: string; result: string; kind: string };
