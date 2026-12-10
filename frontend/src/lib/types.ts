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
	status: RepoStatus;
	open: number;
	polled_at: number | null;
	polling: boolean;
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
};

export type LogLine = { id: number; at: number; text: string; kind: string };

export type AuthStatus = { required: boolean; ok: boolean };

export type HealthResponse = { status: string; version: string };

export type Account = {
	host: string;
	env: string | null;
	device_flow: boolean;
	signed_in: boolean;
	login?: string;
	via?: string;
	where?: string;
	scopes?: string[] | null;
	error?: string;
};

export type DeviceFlow = {
	state: 'none' | 'starting' | 'waiting' | 'done' | 'failed' | 'cancelled';
	code?: string;
	url?: string;
	error?: string;
	login?: string;
};

export type ActionResult = { pr: string; result: string; kind: string };
