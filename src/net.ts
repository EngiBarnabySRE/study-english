import './net.css'

// On a weak network, such as a crowded VPN, an answer can stop halfway without
// an error, and the whole path can stay silent for half a minute. A new request
// goes over a new connection, so reading is repeated for about a minute. Sending
// is not: an answer to an exercise may have reached the server already.
const patience = [5000, 6000, 8000, 10000, 14000, 18000]
let struggling = 0
let notice: HTMLElement | undefined

function tell(change: number) {
  struggling += change
  if (!struggling) {
    notice?.remove()
    notice = undefined
  } else if (!notice) {
    notice = document.createElement('div')
    notice.className = 'net-notice'
    notice.setAttribute('role', 'status')
    notice.textContent = 'Связь прерывается, пробую ещё раз…'
    document.body.append(notice)
  }
}

export async function fetchAgain(url: string, init: RequestInit = {}, reading = (init.method ?? 'GET') === 'GET'): Promise<Response> {
  const outer = init.signal
  const waits = reading ? patience : [30000]
  let turn = 0
  try {
    for (;;) {
      const stop = new AbortController()
      const end = () => stop.abort()
      outer?.addEventListener('abort', end)
      const timer = setTimeout(end, waits[turn])
      try {
        const res = await fetch(url, {...init, signal: stop.signal})
        return new Response(await res.text(), {status: res.status, headers: res.headers})
      } catch (error) {
        if (outer?.aborted || turn === waits.length - 1) throw error
      } finally {
        clearTimeout(timer)
        outer?.removeEventListener('abort', end)
      }
      if (!turn++) tell(1)
      await new Promise(next => setTimeout(next, 300))
      if (outer?.aborted) throw new DOMException('Stopped', 'AbortError')
    }
  } finally {
    if (turn) tell(-1)
  }
}
