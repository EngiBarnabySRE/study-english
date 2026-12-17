import {useLayoutEffect} from 'react'

// The first view can be the daily plan, a signed invitation, or a recoverable
// error. Only that view dismisses the HTML splash. Later requests stay in place.
export function useLaunchReady(ready: boolean) {
  useLayoutEffect(() => {
    if (!ready) return
    const screen = document.getElementById('launch-screen')
    if (!screen || screen.inert) return
    document.getElementById('root')?.removeAttribute('inert')
    screen.inert = true
    screen.style.pointerEvents = 'none'
    if (!screen.animate || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      screen.remove()
      return
    }
    const fade = screen.animate([{opacity: 1}, {opacity: 0}], {duration: 160, easing: 'ease-out', fill:'forwards'})
    fade.onfinish = fade.oncancel = () => screen.remove()
  }, [ready])
}
