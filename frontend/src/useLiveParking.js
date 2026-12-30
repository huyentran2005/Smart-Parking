import { useEffect, useState } from 'react'

const empty = { connected: false, parking: null, parkingSync: 0, sync: 0, sessions: 0, captures: 0, cards: 0 }

export function useLiveParking(token) {
  const [live, setLive] = useState(empty)

  useEffect(() => {
    if (!token) return
    let socket
    let retry
    let idle
    let stopped = false
    const url = new URL('/api/v1/live', window.location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'

    function connect() {
      socket = new WebSocket(url)
      function waitForServer() {
        clearTimeout(idle)
        idle = setTimeout(() => socket.close(), 45000)
      }
      waitForServer()
      socket.onopen = () => socket.send(`Bearer ${token}`)
      socket.onmessage = event => {
        if (stopped) return
        waitForServer()
        const message = JSON.parse(event.data)
        setLive(current => {
          if (message.type === 'offline') return { ...current, connected: false }
          if (message.type === 'sync') return { ...current, connected: true, sync: current.sync + 1 }
          if (message.type !== 'change') return current
          return {
            ...current,
            parking: message.parking ?? current.parking,
            parkingSync: message.parking ? current.sync : current.parkingSync,
            sessions: current.sessions + Number(message.topics.includes('sessions')),
            captures: current.captures + Number(message.topics.includes('captures')),
            cards: current.cards + Number(message.topics.includes('cards')),
          }
        })
      }
      socket.onclose = () => {
        if (stopped) return
        clearTimeout(idle)
        setLive(current => ({ ...current, connected: false }))
        retry = setTimeout(connect, 2500)
      }
    }

    connect()
    return () => {
      stopped = true
      clearTimeout(retry)
      clearTimeout(idle)
      socket.close()
    }
  }, [token])

  return live
}
