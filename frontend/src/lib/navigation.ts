export type Link = { label: string; href: string };

export const sections: { label: string; items: Link[] }[] = [
	{ label: 'Workloads', items: [
		{ label: 'Pull requests', href: '/' },
		{ label: 'Repositories', href: '/repos' }
	] },
	{ label: 'Observability', items: [
		{ label: 'Activity', href: '/activity' }
	] },
	{ label: 'Instance', items: [
		{ label: 'Merging', href: '/instance/merging' },
		{ label: 'Notifications', href: '/instance/notifications' },
		{ label: 'GitHub accounts', href: '/instance/account' },
		{ label: 'MCP server', href: '/instance/mcp' }
	] }
];
export const reference: Link[] = [{ label: 'Help', href: '/help' }, { label: 'About', href: '/about' }];
