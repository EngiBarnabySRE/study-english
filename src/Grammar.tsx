import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,Check,ChevronRight,CircleCheck,RotateCcw,Lightbulb,BookOpen} from 'lucide-react'
import './grammar.css'

type Lesson={
  key:string, level:string, title:string, rule:string, example:string, translation:string,
  contrast:string, contrastTranslation:string, check:string, total:number, solved:number, active:boolean
}
type Task={done:boolean, key:string, token:string, context:string, prompt:string, options:string[],
  picked:number|null, correct?:number, why?:string, total:number, left:number, errors:number}

function Theory({lesson:l}:{lesson:Lesson}){
  return <div className="theory">
    <p>{l.rule}</p>
    <div className="paired">
      <div><b lang="en">{l.example}</b><p>{l.translation}</p></div>
      <div><b lang="en">{l.contrast}</b><p>{l.contrastTranslation}</p></div>
    </div>
    <div className="self-test"><Lightbulb size={20}/><p>{l.check}</p></div>
  </div>
}

export function Grammar({initData,close}:{initData:string,close:()=>void}){
  const [lessons,load]=useState<Lesson[]>([])
  const [level,selectLevel]=useState('')
  const [lesson,select]=useState<Lesson>()
  const [task,setTask]=useState<Task>()
  const [busy,setBusy]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  const levels=Array.from(new Set(lessons.map(l=>l.level)))
  const visible=lessons.filter(l=>l.level===level)
  const picked=task?.picked!=null
  const correct=picked && task?.correct===task?.picked

  async function request(action?:'start'|'answer'|'next', answer?:number){
    if(lock.current)return
    lock.current=true;setBusy(true);fail('')
    try{
      const res=await fetch('/api/grammar',{
        headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'},
        method:action?'POST':'GET',
        body:action?JSON.stringify({action,key:lesson?.key,token:task?.token,picked:answer}):undefined,
        signal:AbortSignal.timeout(20000)
      })
      const data=await res.json()
      if(!res.ok)throw new Error(typeof data.detail==='string'?data.detail:'Не удалось открыть задание.')
      if(action)setTask(data)
      else{
        const items:Lesson[]=data.lessons
        load(items)
        if(!level)selectLevel((items.find(l=>l.active)??items.find(l=>l.solved<l.total)??items[0]).level)
        select(undefined);setTask(undefined)
      }
      window.scrollTo(0,0)
    }catch(e){
      fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Проверь подключение и открой тему заново.')
    }finally{lock.current=false;setBusy(false)}
  }
  useEffect(()=>{void request()},[])
  function open(l:Lesson){select(l);setTask(undefined);fail('');window.scrollTo(0,0)}
  function back(){if(!lesson||error)close();else void request()}
  const start=()=>request('start')
  return <div className="grammar">
    <header>
      <button className="icon" aria-label="Назад" onClick={back} disabled={busy}><ArrowLeft/></button>
      <div className="title"><h1>Грамматика</h1>
        <small>{lesson?lesson.level+' · '+lesson.title:'В контексте'}</small></div>
    </header>
    {error&&<div className="message" role="alert">{error}<button onClick={()=>request()}>К темам</button></div>}
    {!lessons.length&&busy&&<p role="status">Загружаем темы…</p>}
    {!lesson&&lessons.length>0&&<>
      <h2>Выбери тему</h2>
      <p>Сравни два примера, затем выбери подходящую форму в новой ситуации. Если ошибёшься, задание вернётся.</p>
      <div className="levels" role="group" aria-label="Уровень">
        {levels.map(l=><button key={l} aria-pressed={l===level} onClick={()=>selectLevel(l)}>{l}</button>)}
      </div>
      <div className="surface lesson-list">
        {visible.map((l,i)=><button key={l.key} onClick={()=>open(l)}>
          <span className={'lesson-number '+(l.solved===l.total?'complete':'')}>{l.solved===l.total?<Check size={21}/>:i+1}</span>
          <span>{l.title}<small>{l.active?'Продолжить · ':''}Верно {l.solved} из {l.total}</small></span>
          <ChevronRight size={18}/>
        </button>)}
      </div>
      <p className="grammar-note">Уровни ориентировочные. Прогресс по заданиям сохраняется отдельно от оценок за слова.</p>
    </>}
    {lesson&&!task&&<>
      <section className="surface lesson"><h2>{lesson.title}</h2><Theory lesson={lesson}/></section>
      <div className="actions"><button disabled={busy} className="primary" onClick={start}>
        {lesson.active?'Продолжить':lesson.solved===lesson.total?'Пройти ещё раз':'К практике'}<ArrowRight size={19}/>
      </button></div>
    </>}
    {lesson&&task&&!task.done&&<>
      <section className="surface practice" key={task.token}>
        <div className="line"><small>Осталось заданий — {task.left}</small>
          <small>Ошибок — {task.errors}</small></div>
        <progress max={task.total} value={task.total-task.left+(correct?1:0)} aria-label="Выполнено"/>
        <p>{task.context}</p>
        <div className="task-prompt" lang="en">{task.prompt.split('___')[0]}
          <b>{task.correct===undefined?'___':task.options[task.correct]}</b>{task.prompt.split('___')[1]}</div>
        <div className="options">
          {task.options.map((option,i)=><button key={i} lang="en" onClick={()=>request('answer',i)}
            className={task.correct===i?'right':task.picked===i?'wrong':''} disabled={busy||picked}>
            <span>{String.fromCharCode(65+i)}</span>{option}
            {task.correct===i&&<Check size={20} aria-label="Верно"/>}
            {task.picked===i&&task.correct!==i&&<RotateCcw size={17} aria-label="Твой ответ"/>}
          </button>)}
        </div>
        {picked&&<div className="result-info" role="status">
          <b>{correct?'Верно!':'Вернёмся к этому заданию'}</b>
          <p>{task.why}</p>
        </div>}
        <details><summary><BookOpen size={17}/>Посмотреть правило</summary><Theory lesson={lesson}/></details>
      </section>
      {picked&&<div className="actions"><button disabled={busy} className="primary" onClick={()=>request('next')}>
        {correct&&task.left===1?'Итог':'Дальше'}<ArrowRight size={19}/></button></div>}
    </>}
    {lesson&&task?.done&&<section className="surface grammar-done">
      <CircleCheck size={50}/><h2>Все задания пройдены</h2>
      <p>Верно {task.total} из {task.total}. Ошибок за этот круг — {task.errors}.</p>
      <button className="primary" disabled={busy} onClick={()=>request()}>К темам</button>
      <button className="link" disabled={busy} onClick={start}><RotateCcw size={16}/>Пройти ещё раз</button>
    </section>}
  </div>
}
