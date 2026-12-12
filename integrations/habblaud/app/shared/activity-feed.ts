import type { FeedItem } from './types';

export const JOURNAL_FEED_AGE_MS = 48 * 60 * 60_000;
const JOURNAL_FEED_MIN_ITEMS = 50;

export function retainFeed(items: FeedItem[], regularLimit: number, now = Date.now()): FeedItem[] {
  const cutoff = now - JOURNAL_FEED_AGE_MS;
  const journal = items.filter((item) => item.journaled);
  const older = journal.filter((item) => item.activity.at < cutoff);
  const olderLimit = Math.max(0, JOURNAL_FEED_MIN_ITEMS - (journal.length - older.length));
  const keptOlder = new Set(older.length <= olderLimit ? older :
    older.sort((a, b) => b.activity.at - a.activity.at).slice(0, olderLimit));
  let regularLeft = regularLimit;
  return items.slice().reverse().filter((item) =>
    item.journaled ? item.activity.at >= cutoff || keptOlder.has(item) : regularLeft-- > 0).reverse();
}
