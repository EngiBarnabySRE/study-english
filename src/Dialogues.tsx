import {useEffect, useRef, useState} from 'react'
import {ArrowLeft, ArrowRight, BriefcaseBusiness, CalendarDays, Check, ChevronRight,
  CircleCheck, HandCoins, Hotel, KeyRound, Lightbulb, MessagesSquare, RotateCcw,
  Users, Utensils, Video, X} from 'lucide-react'
import {hush, learnVoices, Speak, SpeakAll} from './Speak'
import './dialogues.css'
import { fetchAgain } from './net'

type Scenario = {key:string, title:string, goal:string, total:number}
type Entry = Scenario & {active:boolean, completed:boolean, today:boolean}
type Turn = {line:string, say:string, why:string, first:boolean}
type Session = Scenario & {
  token:string, role:string, done:boolean, history:Turn[], line:string, score:number,
  mistakes:{say:string, why:string}[], tried:number[], task:string, hint:string, choices:string[]
}
type Request = {action:'next'} | {action:'start', key:string} |
  {action:'answer', key:string, token:string, picked:number} | {action:'restart', key:string, token:string}
const icons:Record<string,typeof Hotel> = {
  hotel:Hotel, restaurant:Utensils, appointment:CalendarDays, meet:Users, rent:KeyRound,
  call:Video, interview:BriefcaseBusiness, salary:HandCoins
}

function Transcript({turns}:{turns:Turn[]}) {
  return <details className="dg-history">
    <summary>Разговор и разбор реплик <ChevronRight size={17}/></summary>
    {turns.map((turn, i)=><div key={i}>
      <div className="dg-said"><p lang="en">{turn.line}</p><Speak text={turn.line}/></div>
      <div className="dg-said"><b lang="en">{turn.say}</b><Speak text={turn.say}/></div>
      <p>{turn.why}</p>
    </div>)}
  </details>
}

export function Dialogues({initData, close, initial='menu'}:{
  initData:string, close:()=>void, initial?:'menu'|'next'
}) {
  const [entries, setEntries] = useState<Entry[]>([])
  const [scene, setScene] = useState<Session>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  async function request(body?:Request) {
    if (lock.current) return
    lock.current=true
    setBusy(true)
    setError('')
    try {
      const res = await fetchAgain('/api/dialogues', {
        headers:{'X-Telegram-Init-Data':initData, 'Content-Type':'application/json'},
        method:body?'POST':'GET', body:body?JSON.stringify(body):undefined,
        signal:AbortSignal.timeout(20000)
      })
      const data = await res.json()
      if (!res.ok) throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть диалог.')
      learnVoices(data.voice)
      if (body) setScene(data)
      else {
        setEntries(data.scenarios)
        setScene(undefined)
      }
      window.scrollTo(0, 0)
    } catch (err) {
      setError(err instanceof Error && err.name==='Error'?err.message:'Нет связи. Обнови диалог, чтобы проверить последний ответ.')
    } finally {
      lock.current=false
      setBusy(false)
    }
  }
  useEffect(()=>{void request(initial==='next'?{action:'next'}:undefined)}, [])
  useEffect(()=>hush, [scene?.token])
  const previous = scene?.history.at(-1)
  const mistake = scene?.tried.length?scene.mistakes.at(-1):undefined
  const completed = entries.filter(item=>item.completed).length
  return <div className="dialogues">
    <header>
      <button className="icon" aria-label={scene?'К диалогам':'Назад'}
        disabled={busy} onClick={()=>scene?request():close()}><ArrowLeft/></button>
      <div className="title"><h1>{scene?.title||'Диалоги'}</h1>
        <small>{scene?(scene.done?'Разговор завершён':
          'Шаг '+(scene.history.length+1)+' из '+scene.total):
          entries.length?'Пройдено '+completed+' из '+entries.length:'Разговорная практика'}</small>
      </div>
      {scene&&<button className="icon" onClick={close} aria-label="Закрыть диалоги"><X/></button>}
    </header>
    {error&&<div role="alert" className="message">{error}
      <button disabled={busy} onClick={()=>request(scene?{action:'start',key:scene.key}:undefined)}>Обновить</button>
    </div>}
    {!scene&&!entries.length&&busy&&<p role="status">Загружаем диалоги…</p>}
    {!scene&&entries.length>0&&<>
      <h2>Выбери ситуацию</h2>
      <p>Отвечай по-английски. От первой реплики зависит продолжение. Если ошибёшься, можно попробовать ещё раз.</p>
      <div className="dg-list surface">
        {entries.map(item=>{
          const Icon = icons[item.key]||MessagesSquare
          return <button key={item.key} disabled={busy} onClick={()=>request({action:'start',key:item.key})}>
            <span className="dg-icon"><Icon size={20}/></span>
            <span>{item.title}<small>{item.goal}</small>
              {item.active?<b>Продолжить</b>:item.completed&&
                <b className="dg-ok"><Check size={15}/>{item.today?'Пройдено сегодня':'Пройдено'} · Итог</b>}
            </span>
            <ChevronRight size={18}/>
          </button>
        })}
      </div>
    </>}
    {scene&&<section key={scene.token} className="dg-play" aria-live="polite">
      <progress aria-label="Выполнено шагов" max={scene.total} value={scene.history.length}/>
      {previous&&<div className="dg-user"><span lang="en">{previous.say}</span><Speak text={previous.say}/></div>}
      <div className="dg-host"><small>{scene.role}</small><span lang="en">{scene.line}</span><Speak text={scene.line}/></div>
      {scene.done?<div className="surface dg-result">
        <h2><CircleCheck size={25}/>Диалог пройден</h2>
        <p>С первой попытки — {scene.score} из {scene.total}. Ошибок — {scene.mistakes.length}.</p>
        <SpeakAll texts={[...scene.history.flatMap(turn=>[turn.line,turn.say]),scene.line]}>Весь диалог</SpeakAll>
        <Transcript turns={scene.history}/>
        {scene.mistakes.length>0&&<details className="dg-history">
          <summary>Что можно улучшить <ChevronRight size={17}/></summary>
          {scene.mistakes.map((entry,i)=><div key={i}><b lang="en">{entry.say}</b><p>{entry.why}</p></div>)}
        </details>}
        <button className="primary" disabled={busy} onClick={()=>initial==='next'?close():request()}>
          {initial==='next'?'Вернуться к плану':'К диалогам'}<ArrowRight size={18}/>
        </button>
        <button className="link" disabled={busy}
          onClick={()=>request({action:'restart',key:scene.key,token:scene.token})}>
          <RotateCcw size={17}/>Пройти ещё раз
        </button>
      </div>:<>
        {mistake&&<div className="dg-error" role="status"><b>Попробуй ещё раз</b>
          <p>{mistake.why}</p></div>}
        <h2>{scene.task}</h2>
        <div className="dg-answers">
          {scene.choices.map((answer,i)=><button key={i} lang="en"
            className={scene.tried.includes(i)?'dg-tried':''}
            disabled={busy||scene.tried.includes(i)||!!error}
            onClick={()=>request({action:'answer',key:scene.key,token:scene.token,picked:i})}>
            <span>{scene.tried.includes(i)?<X size={16}/>:String.fromCharCode(65+i)}</span>
            {answer}
          </button>)}
        </div>
        <details className="dg-tip"><summary><Lightbulb size={17}/>Подсказка</summary>
          <p>{scene.hint}</p>
        </details>
        {!!scene.history.length&&<Transcript turns={scene.history}/>}
      </>}
    </section>}
  </div>
}
