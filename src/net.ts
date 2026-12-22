// On a weak network, such as a crowded VPN, an answer can stop halfway without
// an error. A new request goes over a new connection. Only reading is repeated:
// an answer to an exercise may have reached the server before the link broke.
const patience = [5000, 5000, 20000]

export async function fetchAgain(url: string, init: RequestInit = {}, reading = (init.method ?? 'GET') === 'GET'): Promise<Response> {
  const outer = init.signal
  for (let turn = reading ? 0 : patience.length - 1; ; turn++) {
    const stop = new AbortController()
    const end = () => stop.abort()
    outer?.addEventListener('abort', end)
    const timer = reading ? setTimeout(end, patience[turn]) : undefined
    try {
      const res = await fetch(url, {...init, signal: stop.signal})
      return new Response(await res.text(), {status: res.status, headers: res.headers})
    } catch (error) {
      if (outer?.aborted || turn === patience.length - 1) throw error
      await new Promise(next => setTimeout(next, 300))
      if (outer?.aborted) throw error
    } finally {
      clearTimeout(timer)
      outer?.removeEventListener('abort', end)
    }
  }
}
