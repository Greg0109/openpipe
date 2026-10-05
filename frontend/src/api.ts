export type DummyItem = { item_id: number; message: string };

/** Typed wrapper around the backend API. All calls go through `/api`. */
export async function getDummy(itemId: number): Promise<DummyItem> {
  const response = await fetch(`/api/dummy/${itemId}`);
  if (!response.ok) throw new Error(`API error: ${response.status}`);
  return (await response.json()) as DummyItem;
}
