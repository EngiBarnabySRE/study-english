import {useEffect, useState, useSyncExternalStore} from 'react'
import {Snail, Square, Volume2, VolumeX} from 'lucide-react'
import './speak.css'

// iOS lets a page play sound only through an element that was used during a tap.
// One shared player is unlocked by the first tap and then works for autoplay too.
const player = new Audio()
player.preload = 'auto'
document.addEventListener('click', () => {if (!player.src) player.load()}, {once:true, capture:true})

type Sound = {src:string, whole?:string, slow:boolean, state:'loading'|'playing'|'failed'}
let sound:Sound|undefined
let queue:string[] = []
let whole:string|undefined
let automatic = false
const recordings = new Map<string,string>()
const listeners = new Set<()=>void>()
const subscribe = (fn:()=>void) => {listeners.add(fn); return () => {listeners.delete(fn)}}
function update(next:Sound|undefined) {
  sound = next
  listeners.forEach(fn => fn())
}
function start(src:string, slow:boolean) {
  const current:Sound = {src, slow, whole, state:'loading'}
  update(current)
  player.src = src
  player.defaultPlaybackRate = player.playbackRate = slow ? .75 : 1
  player.play().then(() => {if (sound === current) update({...current, state:'playing'})}, error => {
    // The browser may refuse to start without a tap. The button is still there.
    if (sound === current) update(error?.name === 'NotAllowedError' || error?.name === 'AbortError' ? undefined : {...current, state:'failed'})
  })
}
player.addEventListener('ended', () => {
  const next = queue.shift()
  if (next) start(next, !!sound?.slow)
  else update(undefined)
})

/** Play one phrase or several in a row. */
export function play(src:string|string[], slow=false) {
  const list = Array.isArray(src) ? src : [src]
  whole = Array.isArray(src) ? src.join() : undefined
  queue = list.slice(1)
  if (list[0]) start(list[0], slow)
}
export function hush() {
  queue = []
  player.pause()
  if (sound) update(undefined)
}

/** Remember the recordings that came with an answer of the server. */
export function learnVoices(voice?:Record<string,string>) {
  if (voice) for (const [text, src] of Object.entries(voice)) recordings.set(text, src)
}
export const recording = (text:string) => recordings.get(text)

export function setAutoplay(enabled:boolean) {
  if (automatic === enabled) return
  automatic = enabled
  listeners.forEach(fn => fn())
}
export const useAutoplay = () => useSyncExternalStore(subscribe, () => automatic)
export const useSound = () => useSyncExternalStore(subscribe, () => sound)

/** Say the phrase when it appears on the screen, if the learner asked for it, and stop when it leaves. */
export function useAutoSpeech(src:string|null|undefined, key:unknown, enabled=true) {
  useEffect(() => {
    if (automatic && enabled && src) play(src)
    return hush
  }, [src, key, enabled])
}

/** The learner decides once: play every new word at once or only by a tap. */
export function AutoplayChoice({initData}:{initData:string}) {
  const enabled = useAutoplay()
  const [failed, fail] = useState(false)
  async function choose(value:boolean) {
    if (value === enabled) return
    setAutoplay(value)
    fail(false)
    try {
      const res = await fetch('/api/vocabulary/autoplay', {method:'POST', signal:AbortSignal.timeout(15000),
        headers:{'X-Telegram-Init-Data':initData, 'Content-Type':'application/json'}, body:JSON.stringify({enabled:value})})
      if (!res.ok) throw new Error()
    } catch {
      setAutoplay(!value)
      fail(true)
    }
  }
  return <div className="speak-choice">
    <span id="autoplay">Включать звук</span>
    <div role="group" aria-labelledby="autoplay">
      <button type="button" aria-pressed={!enabled} onClick={()=>choose(false)}>По нажатию</button>
      <button type="button" aria-pressed={enabled} onClick={()=>choose(true)}>Сразу</button>
    </div>
    {failed&&<small role="alert">Не удалось сохранить выбор. Проверь связь.</small>}
  </div>
}

type Props = {src?:string|null, text?:string, label?:string, slow?:boolean, children?:string}
export function Speak({src, text, label='Послушать', slow=false, children}:Props) {
  const current = useSound()
  const file = src ?? (text === undefined ? undefined : recording(text))
  if (!file) return null
  const mine = current?.src === file && current.slow === slow && !current.whole ? current.state : undefined
  const Icon = mine === 'failed' ? VolumeX : mine ? Square : slow ? Snail : Volume2
  const name = mine === 'failed' ? 'Не удалось загрузить звук. Ещё раз' : mine ? 'Остановить' : slow ? label+' медленно' : label
  return <button type="button" className={'speak'+(mine ? ' speak-'+mine : '')+(children ? ' speak-wide' : '')}
    aria-label={name} title={name} onClick={event => {
      event.stopPropagation()
      if (mine && mine !== 'failed') hush()
      else play(file, slow)
    }}>
    <Icon size={children ? 18 : 20} fill={mine && mine !== 'failed' ? 'currentColor' : 'none'}/>{children}
  </button>
}

/** One button for a story or a conversation. Appears only when every part has a recording. */
export function SpeakAll({texts, slow=false, children}:{texts:string[], slow?:boolean, children:string}) {
  const current = useSound()
  const files = texts.flatMap(text => recording(text) ?? [])
  if (!files.length || files.length < texts.length) return null
  const mine = current?.whole === files.join() && current.slow === slow && current.state !== 'failed'
  const Icon = slow ? Snail : Volume2
  return <button type="button" className={'speak speak-wide speak-all'+(mine ? ' speak-playing' : '')} onClick={() => mine ? hush() : play(files, slow)}>
    {mine ? <Square size={18} fill="currentColor"/> : <Icon size={18}/>}{mine ? 'Остановить' : children}
  </button>
}

/** Usual and slow speech side by side. */
export function SpeakPair({src, text, children='Послушать'}:{src?:string|null, text?:string, children?:string}) {
  const file = src ?? (text === undefined ? undefined : recording(text))
  if (!file) return null
  return <div className="speak-pair"><Speak src={file}>{children}</Speak><Speak src={file} slow>Медленно</Speak></div>
}
