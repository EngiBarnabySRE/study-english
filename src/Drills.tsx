import {useEffect, useRef, useState} from 'react'
import {ArrowLeft} from 'lucide-react'
import './library.css'
import './drills.css'
import {BlockScreen, ErrorsScreen, Home, ModesScreen, SectionScreen} from './DrillMenu'
import {Finish, Task} from './DrillTask'
import type {Block, Menu, Question, Repeat, Result, Section, Setup} from './drill-types'
import { fetchAgain } from './net'

type Place = {at:'home'|'modes'|'errors'} | {at:'section', source:string} | {at:'block', source:string, block:number}
type Props = {initData:string, close:()=>void, initial?:'menu'|'errors'|'quick'}
const SETUP = 'drill-setup'

function saved():Setup {
  try {
    const value = JSON.parse(localStorage.getItem(SETUP) ?? '')
    if ([5,10,20].includes(value.size)&&[0,1,2,3].includes(value.level)) return {size:value.size, level:value.level}
  } catch {/* The storage may be empty or closed. */}
  return {size:10, level:0}
}

export function Drills({initData, close, initial='menu'}:Props) {
  const [menu, load] = useState<Menu>()
  const [section, setSection] = useState<Section>()
  const [block, setBlock] = useState<Block>()
  const [place, move] = useState<Place>({at:initial==='errors'?'errors':'home'})
  const [question, open] = useState<Question|Result>()
  const [setup, change] = useState(saved)
  const [tab, pick] = useState('topics')
  const [source, select] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const lock = useRef(false)

  async function run(job:()=>Promise<void>) {
    if (lock.current) return
    lock.current=true; wait(true); fail('')
    try {await job()}
    catch (e) {fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')}
    finally {lock.current=false; wait(false)}
  }
  async function api(body?:Record<string,unknown>) {
    const reading = !body || body.action==='section' || body.action==='words'
    const res = await fetchAgain('/api/drills', {
      headers:{'X-Telegram-Init-Data':initData, 'Content-Type':'application/json'},
      method:body?'POST':'GET', body:body?JSON.stringify(body):undefined, signal:AbortSignal.timeout(20000)
    }, reading)
    const data = await res.json()
    if (!res.ok) throw new Error(typeof data.detail==='string'?data.detail:'Не удалось получить задание.')
    return data
  }
  const visit = (next:Place) => run(async()=>{
    if (next.at==='section') setSection(await api({action:'section', source:next.source}))
    else if (next.at==='block') setBlock(await api({action:'words', source:next.source, block:next.block}))
    else {
      const data:Menu = await api()
      load(data)
      select(old=>old||(data.seen?'seen':data.active))
    }
    move(next); open(undefined); window.scrollTo(0,0)
  })
  const begin = (body:Record<string,unknown>) => run(async()=>{open(await api(body)); window.scrollTo(0,0)})
  const act = (action:string, extra:Record<string,unknown>={}) => run(async()=>{
    const next = await api({action, token:question&&!question.done?question.token:undefined, ...extra})
    open(next)
    if (action==='next') window.scrollTo(0,0)
  })
  function adjust(next:Setup) {
    change(next)
    try {localStorage.setItem(SETUP, JSON.stringify(next))} catch {/* Not important. */}
  }
  useEffect(()=>{void (initial==='quick'?begin({action:'quick', resume:true, size:5, level:0}):visit(place))}, [])

  function back() {
    if (question) return void visit(place)
    if (place.at==='block') return void visit({at:'section', source:place.source})
    if (place.at==='home'||initial==='errors'&&place.at==='errors') return close()
    void visit({at:'home'})
  }
  const again = (repeat:Repeat) => Object.keys(repeat).length?()=>void begin({action:'start', ...repeat}):undefined
  const task = question&&!question.done?question:undefined
  const title = task?task.name:question?'Итоги':place.at==='errors'?'Повтор ошибок':place.at==='modes'?'Виды заданий':
    place.at==='block'&&block?'Блок '+block.block:place.at==='section'&&section?section.name:'Тренировка слов'
  const note = question?question.label:place.at==='block'&&block?block.name:place.at==='section'?'Тренировка слов':'Расписание карточек не меняется'
  const returnTo = place.at==='block'?'К блоку':place.at==='section'?'К разделу':'К тренировкам'
  return <div className="drills">
    <header>
      <button className="icon" aria-label="Назад" onClick={back} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>{title}</h1><small>{note}</small></div>
    </header>
    {error&&<div className="message" role="alert">{error}<button onClick={()=>visit({at:'home'})}>К разделам</button></div>}
    {question?(question.done?<Finish r={question} busy={busy} again={again(question.repeat)} place={returnTo} leave={()=>visit(place)} close={close}
        errors={()=>begin({action:'errors', size:setup.size})}/>:
      <Task key={question.token} q={question} busy={busy} act={act}/>):
    place.at==='section'&&section?<SectionScreen key={section.key} data={section} busy={busy} setup={setup} change={adjust}
      open={n=>visit({at:'block', source:section.key, block:n})} start={()=>begin({action:'start', source:section.key, ...setup})}/>:
    place.at==='block'&&block?<BlockScreen data={block} busy={busy} setup={setup} change={adjust}
      start={()=>begin({action:'start', source:block.source, block:block.block, level:setup.level})}/>:
    !menu?busy&&<p role="status">Готовим тренировку…</p>:
    place.at==='modes'?<ModesScreen menu={menu} busy={busy} source={source} select={select} setup={setup} change={adjust}
      start={mode=>begin({action:'start', mode, source, size:setup.size})}/>:
    place.at==='errors'?<ErrorsScreen menu={menu} busy={busy} home={()=>visit({at:'home'})} start={mode=>begin({action:'errors', mode, size:setup.size})}/>:
    <Home menu={menu} busy={busy} setup={setup} change={adjust} tab={tab} pick={pick} resume={()=>{open(menu.session!);window.scrollTo(0,0)}}
      quick={()=>begin({action:'quick', ...setup})} recall={()=>begin({action:'recall', size:setup.size})} section={key=>visit({at:'section', source:key})} show={screen=>visit({at:screen})}/>}
  </div>
}
