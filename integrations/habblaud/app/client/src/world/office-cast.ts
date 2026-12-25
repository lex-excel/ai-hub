type CastKey = 'lead' | 'director' | 'reception' | 'leadRole' | 'directorRole' | 'receptionRole';
export let displayNames: Partial<Record<CastKey, string>> = {};

export async function loadOfficeCast(): Promise<void> {
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)) return;
  try {
    const response = await fetch('./api/ai-hub/office-cast', { signal: AbortSignal.timeout(1500) });
    if (response.ok) displayNames = await response.json();
  } catch {
    // The shared office renders its default labels without a local profile.
  }
}
