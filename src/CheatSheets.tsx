import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,BookOpen,Check,ChevronRight,Search,X} from 'lucide-react'
import './grammar.css'
import './course.css'
import './remember.css'
import './lesson-theory.css'
import {label,levels,found,serial,type Entry} from './course-map'
import {SheetBody,type SheetData} from './Sheet'
import {fetchAgain} from './net'
import {learnVoices} from './Speak'

type Index={lessons:(Entry&{short:boolean})[],level:string}

/** One screen for every topic of the course: the forms, the steps and a few worked phrases. */
export function CheatSheets({initData,close,lesson}:{initData:string,close:()=>void,lesson:(key:string)=>void}){
  const [index,load]=useState<Index>()
  const [level,select]=useState('')
  const [search,filter]=useState('')
  const [sheet,open]=useState<SheetData>()
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  const scroll=useRef(0)
  const items=index?.lessons??[]
  const group=items.filter(e=>e.level===level)
  const place=items.findIndex(e=>e.key===sheet?.key)

  async function api(body?:object){
    // Reading a sheet changes nothing, so on a weak network the request may be repeated.
    const res=await fetchAgain('/api/grammar',{method:body?'POST':'GET',body:body&&JSON.stringify(body),
      headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'}},true)
    const data=await res.json()
    if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть шпаргалку.')
    learnVoices(data.voice)
    return data
  }
  async function run(job:()=>Promise<void>){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{await job()}catch(e){fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Попробуй ещё раз.')}
    finally{lock.current=false;wait(false)}
  }
  const start=()=>run(async()=>{const data:Index=await api();load(data);select(data.level)})
  const read=(e:Entry)=>run(async()=>{
    const data=await api({action:'sheet',key:e.key})
    if(!sheet)scroll.current=window.scrollY
    open(data.sheet);window.scrollTo(0,0)
  })
  function back(){
    if(!sheet){close();return}
    select(sheet.level);open(undefined)
    requestAnimationFrame(()=>window.scrollTo(0,scroll.current))
  }
  useEffect(()=>{void start()},[])

  function row(e:Entry&{short:boolean},full=false){
    const passed=e.progress?.passed||e.short
    return <button className="gc-row" key={e.key} disabled={busy} onClick={()=>read(e)}>
      <span className={'gc-number '+(passed?'passed':'')}>{passed?<Check size={18} aria-label="Пройдено"/>:serial(e)}</span>
      <span><b>{full?label(e)+' · ':''}{e.title}</b><small>{e.focus}</small></span>
      <ChevronRight size={17}/>
    </button>
  }
  const hits=found(items,search)
  const next=items[place+1],previous=items[place-1]
  const current=items[place]
  return <div className="grammar gc rl cs">
    <header>
      <button className="icon" aria-label="Назад" onClick={back} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>{sheet?label(sheet):'Шпаргалки'}</h1>
        <small>{sheet?sheet.title:'Правило за минуту'}</small></div>
    </header>
    {error&&<div role="alert" className="message">{error}{!index&&<button onClick={start}>Обновить</button>}</div>}
    {!index&&busy&&<p role="status">Загружаем темы…</p>}
    {sheet?<>
      <article className="lesson-theory"><SheetBody sheet={sheet}/></article>
      <div className="actions rl-actions">
        <button className="primary" disabled={busy} onClick={()=>lesson(sheet.key)}>
          <BookOpen size={18}/>{current?.progress?.passed?'Открыть урок ещё раз':'Открыть урок'}</button>
      </div>
      <nav className="cs-turn" aria-label="Соседние темы">
        {previous?<button disabled={busy} onClick={()=>read(previous)}><ArrowLeft size={17}/><span><small>{label(previous)}</small>{previous.title}</span></button>:<span/>}
        {next&&<button disabled={busy} onClick={()=>read(next)}><span><small>{label(next)}</small>{next.title}</span><ArrowRight size={17}/></button>}
      </nav>
    </>:index&&<>
      <div className="gc-search"><Search size={19}/>
        <input aria-label="Найти тему" placeholder="Поиск по всем уровням" value={search} onChange={e=>filter(e.target.value)}/>
        {search&&<button aria-label="Очистить поиск" onClick={()=>filter('')}><X size={18}/></button>}
      </div>
      {search.trim()?hits.length?<div className="surface gc-list">{hits.map(e=>row(e,true))}</div>:
        <p>Такой темы не нашли. Попробуй «артикл», «пассив» или «perfect».</p>:<>
        <div className="levels" role="group" aria-label="Уровень">
          {levels.map(l=><button key={l} onClick={()=>select(l)} aria-pressed={l===level}>{l}</button>)}
        </div>
        {Array.from(new Set(group.map(e=>e.unit))).map(name=><section key={name}>
          <h2 className="gc-plan">{name}</h2>
          <div className="surface gc-list">{group.filter(e=>e.unit===name).map(e=>row(e))}</div>
        </section>)}
      </>}
    </>}
  </div>
}
