import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,CalendarDays,Check,ChevronDown,ChevronRight,Search,X,BookOpen,LibraryBig,GraduationCap} from 'lucide-react'
import {RememberLesson, type LessonProgress} from './RememberLesson'
import type {Content} from './CourseGuide'
import {CourseProject} from './CourseProject'
import {learnVoices} from './Speak'
import './course.css'

type Entry={key:string,code:string,level:string,title:string,unit:string,goal:string,focus:string,progress:LessonProgress|null}
type Index={lessons:Entry[],solved:number,total:number,next:string,continueKey:string,due:number,level:string}
const levels=['A1','A2','B1','B2']
const day=(value:string)=>new Date(value+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'short'})
const serial=(e:Entry)=>Number(e.code.slice(2))
const label=(e:Entry)=>e.level+' · '+serial(e)
const due=(e:Entry)=>e.progress?.ready
const pending=(e:Entry)=>e.progress?.started&&!e.progress?.done
function status(e:Entry){
  const p=e.progress
  if(pending(e))return 'В работе · '+(p!.index+1)+' из '+p!.total
  if(!p)return ''
  if(p.ready)return 'Пора повторить'
  if(p.due)return 'Пройдено · повтор '+day(p.due)
  return p.passed?'Повторения пройдены':''
}

export function CourseBanner({solved,total,onClick,busy}:{
  solved:number,total:number,onClick:()=>void,busy:boolean
}){
  return <button className="lesson-banner gc-banner" disabled={busy} onClick={onClick}>
    <span>
      <small><BookOpen size={15}/>Уровни A1–B2</small>
      <b>Курс грамматики</b>
      <span>{solved?'Пройдено '+solved+' из '+total:total+' подробных уроков'}<ArrowRight size={17}/></span>
    </span>
    <span className="gc-books" aria-hidden="true"><i/><i/><i><GraduationCap size={39}/></i></span>
  </button>
}

export function GrammarCourse({initData,close,quick,short}:{
  initData:string,close:()=>void,quick:boolean,short:()=>void
}){
  const [index,load]=useState<Index>()
  const [level,select]=useState('')
  const [view,show]=useState<'map'|'review'|'history'>('map')
  const [search,filter]=useState('')
  const [unit,expand]=useState('')
  const [lesson,open]=useState<{content:Content,progress:LessonProgress,guide:boolean}>()
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  const scroll=useRef(0)
  const items=index?.lessons??[]
  const group=items.filter(e=>e.level===level)
  const groups=Array.from(new Set(group.map(e=>e.unit)))
  const passed=group.filter(e=>e.progress?.passed).length
  const recommended=group.find(e=>e.key===index?.next)??group.find(due)??group.find(pending)??group.find(e=>!e.progress?.passed)
  const scheduled=items.filter(e=>e.progress?.due).sort((a,b)=>a.progress!.due!.localeCompare(b.progress!.due!))
  const history=items.filter(e=>e.progress?.passed)
  const query=search.toLocaleLowerCase().trim().replace(/ё/g,'е')
  const hits=query?items.filter(e=>[e.title,e.code,e.unit,e.focus].join(' ').toLowerCase().replace(/ё/g,'е').includes(query)):[]
  async function api(body:object){
    const res=await fetch('/api/grammar',{method:'POST',headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
      signal:AbortSignal.timeout(20000),body:JSON.stringify(body)})
    const data=await res.json()
    if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть урок.')
    learnVoices(data.voice)
    return data
  }
  async function run(fn:()=>Promise<void>){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{await fn()}catch(e){
      fail(e instanceof Error&&e.name==='Error'?e.message:'Проверь связь и попробуй ещё раз.')
    }finally{wait(false);lock.current=false}
  }
  async function read(e:Entry,guide=false){
    const data=await api({action:'course_guide',key:e.key})
    scroll.current=window.scrollY
    open({content:{...e,...data.guide},progress:data.progress,guide})
    window.scrollTo(0,0)
  }
  function reload(first=false){
    return run(async()=>{
      const data:Index=await api({action:'course_index',key:'index'})
      load(data)
      const pick=data.lessons.find(e=>e.key===data.next)!
      if(!level){select(pick.level);expand(pick.unit)}
      if(first&&quick)await read(pick)
      else if(!first)requestAnimationFrame(()=>window.scrollTo(0,scroll.current))
    })
  }
  useEffect(()=>{void reload(true)},[])
  if(lesson)return <RememberLesson key={lesson.content.key} initial={lesson.progress} api={api}
    close={()=>{open(undefined);void reload()}} guide={lesson.guide} content={lesson.content}/>
  function changeLevel(l:string){
    select(l);filter('');show('map')
    const entries=items.filter(e=>e.level===l)
    expand((entries.find(due)??entries.find(pending)??entries.find(e=>!e.progress?.passed)??entries[0]).unit)
  }
  function row(e:Entry,full=false){
    const p=e.progress, last=p?.recent[0]
    return <button className="gc-row" key={e.code} disabled={busy} onClick={()=>run(()=>read(e,view!=='review'))}>
      <span className={'gc-number '+(due(e)?'due':p?.passed?'passed':'')}>
        {due(e)?<CalendarDays size={18}/>:p?.passed?<Check size={18}/>:serial(e)}
      </span>
      <span><b>{full?label(e)+' · ':''}{e.title}</b>
        <small>{view==='review'?'Повторение '+((p?.step??0)+1)+' из 5 · '+day(p!.due!):e.focus}</small>
        {view!=='review'&&status(e)&&<small className="gc-status">{status(e)}</small>}
        {view==='history'&&last&&<small>После паузы {last.gap} дн. · {last.right} из {last.total}</small>}
      </span>
      <ChevronRight size={17}/>
    </button>
  }
  return <div className="grammar gc">
    <header>
      <button aria-label="Назад" className="icon" onClick={close} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>Курс грамматики</h1>
        <small>{index?'Пройдено '+index.solved+' из '+index.total+' уроков':'От A1 до B2'}</small></div>
      <button className="icon" aria-label="Короткие уроки" onClick={short}><LibraryBig/></button>
    </header>
    {error&&<div role="alert" className="message">{error}<button onClick={()=>reload()}>Обновить</button></div>}
    {!index&&busy&&<p role="status">Загружаем курс…</p>}
    {index&&<>
      <nav className="gr-tabs" aria-label="Курс грамматики">
        <button aria-pressed={view==='map'} onClick={()=>show('map')}>Курс</button>
        <button aria-pressed={view==='review'} onClick={()=>show('review')}>Повторить{index.due?' · '+index.due:''}</button>
        <button aria-pressed={view==='history'} onClick={()=>show('history')}>Итоги</button>
      </nav>
      {view==='map'&&<>
        <div className="line gr-level-label"><b>Выбери уровень</b><small>{passed} из {group.length}</small></div>
        <div className="levels" role="group" aria-label="Уровень">
          {levels.map(l=><button key={l} onClick={()=>changeLevel(l)} aria-pressed={l===level}>{l}</button>)}
        </div>
        <div className="gc-search"><Search size={19}/>
          <input aria-label="Найти тему" placeholder="Поиск по всем уровням" value={search} onChange={e=>filter(e.target.value)}/>
          {search&&<button aria-label="Очистить поиск" onClick={()=>filter('')}><X size={18}/></button>}
        </div>
        {query?<>{hits.length?<div className="surface gc-list">{hits.map(e=>row(e,true))}</div>:
          <p>Такой темы не нашли. Попробуй «артикл», «пассив» или «perfect».</p>}</>:<>
          {recommended?<section className="gc-next">
            <small>{due(recommended)?'Пора повторить':pending(recommended)?'Продолжить':'Следующий урок'} · {label(recommended)}</small>
            <h2>{recommended.title}</h2><p>{recommended.focus}</p>
            <button disabled={busy} onClick={()=>run(()=>read(recommended))}>
              {pending(recommended)?'Продолжить':due(recommended)?'Повторить':'Открыть урок'}<ArrowRight size={18}/>
            </button>
          </section>:<section className="surface gc-done"><h2>{level} пройден</h2>
            <p>Дата ближайшего повторения есть во вкладке «Повторить».</p>
            {level!=='B2'&&<button className="link" onClick={()=>changeLevel(levels[levels.indexOf(level)+1])}>Следующий уровень<ArrowRight size={17}/></button>}
          </section>}
          <h2 className="gc-plan">Программа {level}</h2>
          {groups.map((name,i)=>{
            const entries=group.filter(e=>e.unit===name)
            const count=entries.filter(e=>e.progress?.passed).length
            return <section key={name} className="surface gc-unit">
              <button className="gc-toggle" aria-expanded={unit===name} onClick={()=>expand(unit===name?'':name)}>
                <span><small>Блок {i+1} · {count} из {entries.length}</small><b>{name}</b></span>
                <ChevronDown size={20}/>
              </button>
              {unit===name&&<><p>{entries[0].goal}</p>{entries.map(e=>row(e))}
                <CourseProject code={entries[entries.length-1].code}/>
              </>}
            </section>
          })}
          <button className="link gc-short" onClick={short}>Короткие уроки и дневник<ChevronRight size={17}/></button>
        </>}
      </>}
      {view==='review'&&<>
        <h2>{index.due?'Сегодня · '+index.due:'Сегодня всё повторено'}</h2>
        <p>После урока тебя ждут пять повторений по две фразы. Интервалы — 1, 3, 7, 14 и 30 дней от предыдущей попытки. Если ошибёшься, вернёмся к теме завтра.</p>
        {!!scheduled.length&&<div className="surface gc-list">{scheduled.map(e=>row(e,true))}</div>}
      </>}
      {view==='history'&&<>
        <h2>Результаты занятий</h2>
        <p>Пройденный урок означает, что ты закончил практику. Открой тему и выбери «Итог», чтобы посмотреть результаты. Повторения после перерыва показывают, что удалось вспомнить.</p>
        {history.length?<div className="surface gc-list">{history.map(e=>row(e,true))}</div>:<button className="link" onClick={()=>show('map')}>К первому уроку<ArrowRight size={16}/></button>}
      </>}
    </>}
  </div>
}
