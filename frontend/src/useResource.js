import { useEffect, useState } from 'react'

export function useResource(load, revision = 0, interval = 0) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!load) return
    const controller = new AbortController()
    let timer

    async function refresh() {
      if (interval && document.hidden) {
        timer = setTimeout(refresh, interval)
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
        if (!controller.signal.aborted && interval) {
          timer = setTimeout(refresh, interval)
        }
      }
    }

    void refresh()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [load, revision, interval])

  return { data, error }
}
