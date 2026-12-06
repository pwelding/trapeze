/** Read the hand-off id from /edit?doc=<id> (set by the Word add-in's "Open in PDF Studio"). */
export function handoffId(search: string = window.location.search): string | null {
  const id = new URLSearchParams(search).get("doc");
  return id && /^[A-Za-z0-9_-]{8,64}$/.test(id) ? id : null;
}
