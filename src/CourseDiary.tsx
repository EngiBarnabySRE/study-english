import {useEffect, useRef, useState} from 'react'
import {ArrowLeft, ArrowRight, ChevronDown, CircleCheck, RotateCcw} from 'lucide-react'
import './grammar.css'
import {Problem, type Feedback, type Task} from './RememberLesson'
import {hush, learnVoices, Speak} from './Speak'
import {count} from './drill-types'

type Item = {
  lesson:string, id:string, day:string, times:number, answer:string, context:string, prompt:string,
  example:string, why:string, tip:string|null
}
type Group = {key:string, code:string, title:string, level:string, items:Item[]}
type Diary = {groups:Group[], total:number, fixed:number}
type Turn = {task:Task, result?:Feedback, left?:number}
const ROUND = 10
const mistakes = (n:number) => count(n, 'ошибка', 'ошибки', 'ошибок')
const dateLabel = (s:string) => new Date(s+'T12:00:00').toLocaleDateString('ru-RU', {day:'numeric', month:'long'})

export function CourseDiary({initData, close, course}:{initData:string, close:()=>void, course:()=>void}) {
  const [diary, load] = useState<Diary>()
  const [queue, plan] = useState<Item[]>([])
  const [index, move] = useState(0)
  const [turn, show] = useState<Turn>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const lock = useRef(false)

  async function api(body:object) {
    const res = await fetch('/api/grammar', {method:'POST', body:JSON.stringify(body), signal:AbortSignal.timeout(20000),
      headers:{'X-Telegram-Init-Data':initData, 'Content-Type':'application/json'}})
    const data = await res.json()
    if (!res.ok) throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть дневник.')
    learnVoices(data.voice)
    return data
  }
  async function run(job:()=>Promise<void>) {
    if (lock.current) return
    lock.current=true; wait(true); fail('')
    try {await job()}
    catch (e) {fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')}
    finally {lock.current=false; wait(false)}
  }
  const list = () => run(async()=>{
    load(await api({action:'diary', key:'all'}))
    show(undefined); plan([]); window.scrollTo(0,0)
  })
  const open = (items:Item[], at=0) => run(async()=>{
    show(await api({action:'diary_task', key:items[at].lesson, token:items[at].id}))
    plan(items); move(at); window.scrollTo(0,0)
  })
  const item = queue[index]
  const send = (action:string, text:string, picked?:number) => run(async()=>
    show(await api({action, key:item.lesson, token:item.id, text, picked})))
  useEffect(()=>{void list()}, [])
  useEffect(()=>hush, [turn])
  const last = index+1===queue.length
  const next = () => last?list():open(queue, index+1)
  const all = diary?.groups.flatMap(g=>g.items)??[]

  return <div className="grammar rl">
    <header>
      <button className="icon" aria-label="Назад" disabled={busy} onClick={()=>turn?list():close()}><ArrowLeft/></button>
      <div className="title"><h1>Ошибки курса</h1>
        <small>{turn?'Вспомни ответ без подсказки':diary?mistakes(diary.total)+' · исправлено '+diary.fixed:'Все 105 уроков'}</small></div>
    </header>
    {error&&<div className="message" role="alert">{error}<button onClick={list}>Обновить</button></div>}
    {!diary&&busy&&<p role="status">Собираем ошибки…</p>}
    {turn&&item?<>
      <Problem key={item.id+index} label="Повтор ошибки" busy={busy} api={api} send={text=>send('diary_answer', text)}
        session={{task:turn.task, result:turn.result, retry:false, index, total:queue.length}}/>
      {turn.result&&<div className="actions rl-actions">
        {turn.result.uncertain?<div className="gr-grade">
          <button disabled={busy} onClick={()=>send('diary_rate', turn.result!.answer, 0)}>Оставить в ошибках</button>
          <button disabled={busy} onClick={()=>send('diary_rate', turn.result!.answer, 1)}>Смысл и форма верны</button>
        </div>:<button className="primary" disabled={busy} onClick={next}>{last?'К дневнику':'Дальше'}<ArrowRight size={18}/></button>}
      </div>}
    </>:diary&&(diary.total?<>
      <p>Ошибка уходит из списка, когда ты отвечаешь верно здесь или на следующем повторении урока. Вторая попытка сразу после ответа не считается.</p>
      <button className="primary cd-all" disabled={busy} onClick={()=>open(all.slice(0, ROUND))}>
        <RotateCcw size={18}/>Повторить подряд · {Math.min(all.length, ROUND)}</button>
      {diary.groups.map((g,i)=><details key={g.key} className="surface cd-topic" open={i===0}>
        <summary><span>{g.title}<small>{g.level} · Урок {Number(g.code.slice(2))} · {mistakes(g.items.length)}</small></span><ChevronDown size={18}/></summary>
        {g.items.map(x=><article key={x.lesson+x.id}>
          <small>{dateLabel(x.day)}{x.times>1&&' · '+count(x.times, 'раз', 'раза', 'раз')}</small>
          <p>{x.context}</p>
          {x.prompt&&<p lang="en">{x.prompt}</p>}
          <small>Твой ответ</small><span lang="en" className="cd-wrong">{x.answer}</span>
          <details><summary>Показать ответ и разбор<ChevronDown size={17}/></summary>
            <div className="cd-right"><b lang="en">{x.example}</b><Speak text={x.example}/></div>
            <p>{x.why}</p>{x.tip&&x.tip!==x.why&&<p>{x.tip}</p>}
          </details>
          <button className="link" disabled={busy} onClick={()=>open([x])}><RotateCcw size={16}/>Попробовать ещё раз</button>
        </article>)}
      </details>)}
    </>:<section className="surface grammar-done">
      <CircleCheck size={48}/><h2>{diary.fixed?'Все ошибки исправлены':'Ошибок пока нет'}</h2>
      <p>{diary.fixed?'Исправлено заданий: '+diary.fixed+'.':'Сюда попадут задания из уроков и тестов курса, в которых ты ошибёшься.'}</p>
      <button className="primary" disabled={busy} onClick={course}>К урокам<ArrowRight size={18}/></button>
    </section>)}
  </div>
}
