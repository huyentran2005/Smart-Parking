import { useEffect, useState } from 'react'

export function usePolling(load, revision = 0) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!load) return
    const controller = new AbortController()
    let timer

    async function refresh() {
      if (document.hidden) {
        timer = setTimeout(refresh, 5000)
        return
      }
      try {
        const next = await load(controller.signal)
        if (!controller.signal.aborted) {
          setData(next)
          setError('')
        }
      } catch (error) {
        if (!controller.signal.aborted) setError(error.message)
      } finally {
        if (!controller.signal.aborted) {
          timer = setTimeout(refresh, 5000)
        }
      }
    }

    void refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [load, revision])

  return { data, error }
}
