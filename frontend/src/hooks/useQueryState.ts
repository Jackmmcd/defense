import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'

/**
 * Filter state lives in the URL so views are shareable/bookmarkable; the last
 * used state per view is also remembered in localStorage (per-viewer convenience).
 */
export function useQueryState(storageKey?: string) {
  const [params, setParams] = useSearchParams()

  const state = useMemo(() => Object.fromEntries(params.entries()) as Record<string, string>, [params])

  const set = useCallback((patch: Record<string, string | number | null | undefined>, resetPage = true) => {
    const next = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) => {
      if (v === undefined || v === null || v === '') next.delete(k)
      else next.set(k, String(v))
    })
    if (resetPage && !('page' in patch)) next.delete('page')
    setParams(next, { replace: true })
    if (storageKey) {
      try { localStorage.setItem(storageKey, next.toString()) } catch { /* storage unavailable */ }
    }
  }, [params, setParams, storageKey])

  const restore = useCallback(() => {
    if (!storageKey) return false
    try {
      const saved = localStorage.getItem(storageKey)
      if (saved) { setParams(new URLSearchParams(saved), { replace: true }); return true }
    } catch { /* storage unavailable */ }
    return false
  }, [setParams, storageKey])

  const clear = useCallback(() => {
    setParams(new URLSearchParams(), { replace: true })
    if (storageKey) { try { localStorage.removeItem(storageKey) } catch { /* ignore */ } }
  }, [setParams, storageKey])

  return { state, set, restore, clear }
}
