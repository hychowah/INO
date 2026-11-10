import type { LucideIcon } from 'lucide-react';
import { Activity, BookMarked, LayoutDashboard, MessageSquareMore, TrendingUp } from 'lucide-react';

export type AppNavItem = {
  label: string;
  href: string;
  icon: LucideIcon;
  description: string;
  matches: string[];
};

export function resolvePreferredNavHref(activePath: string, itemHref: string) {
  if (itemHref === '/knowledge') {
    if (activePath === '/knowledge/concepts') {
      return '/knowledge/concepts';
    }
    if (activePath === '/knowledge/graph') {
      return '/knowledge/graph';
    }
    return '/knowledge';
  }

  if (itemHref === '/progress' && activePath === '/progress/forecast') {
    return '/progress/forecast';
  }

  return itemHref;
}

export const primaryNavItems: readonly AppNavItem[] = [
  {
    label: 'Dashboard',
    href: '/',
    icon: LayoutDashboard,
    description: 'Overview, due work, and live system health.',
    matches: ['/'],
  },
  {
    label: 'Chat',
    href: '/chat',
    icon: MessageSquareMore,
    description: 'Direct agent interaction with command actions and notes.',
    matches: ['/chat'],
  },
  {
    label: 'Knowledge',
    href: '/knowledge',
    icon: BookMarked,
    description: 'Topics, concepts, and graph exploration.',
    matches: ['/knowledge', '/topic', '/concept'],
  },
  {
    label: 'Progress',
    href: '/progress',
    icon: TrendingUp,
    description: 'Review history, forecast load, and performance trends.',
    matches: ['/progress'],
  },
] as const;

export const utilityNavItems: readonly AppNavItem[] = [
  {
    label: 'Activity',
    href: '/actions',
    icon: Activity,
    description: 'Operational log with filters and event detail.',
    matches: ['/actions'],
  },
] as const;

export function isNavItemActive(activePath: string, item: AppNavItem) {
  if (item.href === '/') {
    return activePath === '/';
  }

  return item.matches.some((match) => activePath === match || activePath.startsWith(`${match}/`));
}

export function resolveActiveNavItem(activePath: string) {
  return [...primaryNavItems, ...utilityNavItems].find((item) => isNavItemActive(activePath, item)) ?? primaryNavItems[0];
}