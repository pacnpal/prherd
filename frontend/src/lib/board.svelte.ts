// How Pull requests lays out its repos: in one list or in columns, and which repos are folded. This browser's own
// choice, kept in localStorage like the live log's.

const KEY = 'prherd-board';

function load(): { columns: boolean; collapsed: string[] } {
	try {
		const saved = JSON.parse(localStorage.getItem(KEY) ?? '{}');
		return {
			columns: saved.columns === true,
			collapsed: Array.isArray(saved.collapsed) ? saved.collapsed.filter((id: unknown) => typeof id === 'string') : []
		};
	} catch {
		return { columns: false, collapsed: [] };
	}
}

export const board = $state(load());

function save() {
	try {
		localStorage.setItem(KEY, JSON.stringify(board));
	} catch {
		// Still applies until the page is closed.
	}
}

export function setColumns(on: boolean) {
	board.columns = on;
	save();
}

/** Fold or unfold these repos. */
export function setCollapsed(repos: string[], on: boolean) {
	const rest = board.collapsed.filter((id) => !repos.includes(id));
	board.collapsed = on ? [...rest, ...repos] : rest;
	save();
}
