import {useEffect,useRef,useState} from 'react'
import {ArrowLeft,ArrowRight,Check,ChevronDown,CircleCheck,CalendarDays,Lightbulb,RotateCcw,Undo2,Zap} from 'lucide-react'
import {RememberGuide} from './RememberGuide'
import {CourseGuide,type Content} from './CourseGuide'
import {LessonTheory} from './LessonTheory'
import {hush,Speak} from './Speak'
import {SheetPeek,type Api} from './Sheet'
import {Quiz} from './Quiz'
import './remember.css'

const deepKey='remember_forms'
type Skill='meaning'|'time'|'transfer'|'circle'|'test'
export type Task={
  id:string, kind:'choice'|'order'|'write', skill:Skill, stage:'guided'|'mixed'|'story'|'circle'|'recall'|'review'|'test',
  context:string, prompt:string, options:string[], scene?:string, hint?:string
}
export type LessonProgress={
  started:boolean,done:boolean,index:number,total:number,due:string|null,ready:boolean,step:number,
  review:boolean,passed:boolean,remainingErrors:number,
  recent:{day:string,gap:number,right:number,total:number}[]
}
export type Feedback={answer:string,example:string,correct:boolean,why:string,tip?:string,topic?:string,sheet?:string,uncertain?:boolean}
type Session=LessonProgress&{
  token:string,task?:Task,retry:boolean,errors:number,uncertain:number,stats:Partial<Record<Skill,{right:number,total:number}>>,
  recap?:{
    kinds:Partial<Record<Task['kind'],{right:number,total:number}>>,
    notes:{id:string,context:string,answer:string,example:string,why:string,uncertain:boolean,fixed:boolean}[]
  },
  result?:Feedback
}
type Action='lesson'|'lesson_review'|'lesson_restart'|'lesson_answer'|'lesson_next'
type Page='theory'|'compare'|'practice'
type Props={initial:LessonProgress, api:Api,close:()=>void,guide:boolean,content?:Content}
const stages={guided:'С опорой на пример',mixed:'Самостоятельный перевод',story:'Диалог',circle:'Второй круг',recall:'Из прошлых уроков',review:'Повторение',test:'Тест'}
const skills={meaning:'Эпизод или задача',time:'Время воспоминания',transfer:'Остановка или цель',circle:'Второй круг',test:'Тест'}
const kinds={choice:'Выбор формы',order:'Сборка фразы',write:'Свой перевод'}
const dateLabel=(s:string)=>new Date(s+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'long'})

export function lessonAction(d:LessonProgress){
  if(d.started&&!d.done)return d.review?'Продолжить повторение':'Продолжить занятие'
  if(d.ready)return 'Повторить без подсказок'
  return d.done?'Посмотреть итог':'К практике'
}

/** After a mistake the cheat sheet of the topic is one tap away. */
export function Problem({session:s,send,busy,label,api,quiz}:{label?:string,quiz?:boolean,api:Api,session:Pick<Session,'task'|'result'|'retry'|'index'|'total'>,send:(text:string)=>void,busy:boolean}){
  const t=s.task!,r=s.result
  const [draft,type]=useState('')
  const [order,pick]=useState<number[]>([])
  const chosen=order.map(i=>t.options[i]).join(' ')
  const scene=t.scene?.split('\n')
  const form=t.kind==='write'?'Переведи на английский':t.kind==='order'?'Собери предложение':'Выбери продолжение'
  return <>
    <section className="surface rl-problem">
      <div className="line">
        <b>{label??(s.retry?'Вторая попытка':stages[t.stage])}</b>
        <small>{s.index+1} из {s.total}</small>
      </div>
      <progress value={s.index+(r?1:0)} max={s.total} aria-label="Прогресс занятия"/>
      {scene&&<div className="rl-dialogue">
        <small>{scene[0]}</small>{scene.slice(1).map((part,i)=>
          <div lang="en" key={i} className={part.includes('…')?'mine':''}>{part.includes('…')?(r?.answer||'…'):part.replace(/^— /,'')}</div>)}
      </div>}
      <p className="rl-instruction">{form}</p>
      <h2>{t.context}</h2>
      {t.prompt&&<div className="rl-english" lang="en">{t.prompt.split('___')[0]}<em>{r?r.answer:'___'}</em>{t.prompt.split('___')[1]}</div>}
      {!r&&<>
        {t.kind==='choice'&&<div className="options">
          {t.options.map((o,i)=><button key={o} lang="en" onClick={()=>send(o)} disabled={busy}>
            <span>{String.fromCharCode(65+i)}</span>{o}</button>)}
        </div>}
        {t.kind==='order'&&<>
          <div className="rl-pieces rl-sentence" aria-live="polite">
            {!order.length&&<p>Нажимай на части по порядку</p>}
            {order.map((k,pos)=><button key={k} lang="en" onClick={()=>pick(order.filter((_,i)=>i!==pos))}
              aria-label={'Убрать '+t.options[k]} disabled={busy}>{t.options[k]}</button>)}
          </div>
          <div className="rl-pieces">
            {t.options.map((o,i)=><button key={i} disabled={busy||order.includes(i)} onClick={()=>pick([...order,i])} lang="en">{o}</button>)}
            <button onClick={()=>pick(order.slice(0,-1))} disabled={busy||!order.length} aria-label="Отменить последний выбор"><Undo2 size={18}/></button>
          </div>
          <button className="primary" onClick={()=>send(chosen)} disabled={busy||order.length!==t.options.length}>Проверить</button>
        </>}
        {t.kind==='write'&&<form onSubmit={e=>{e.preventDefault();if(draft.trim())send(draft.trim())}}>
          <textarea rows={3} maxLength={400} spellCheck={false} autoComplete="off" autoCorrect="off" autoCapitalize="sentences"
            aria-label="Твой перевод" lang="en" placeholder="Твой перевод" value={draft} disabled={busy}
            onChange={e=>type(e.target.value)}/>
          <button className="primary" disabled={busy||!draft.trim()}>Проверить</button>
          <small>Сверим с несколькими вариантами перевода. Свободную формулировку можем не распознать.</small>
        </form>}
        {t.hint&&<details><summary><Lightbulb size={18}/>Подсказка<ChevronDown size={18}/></summary><p>{t.hint}</p></details>}
      </>}
      {r&&<div role="status" className={'rl-feedback '+(r.correct?'good':'again')}>
        <strong>{r.correct?<Check size={20}/>:<RotateCcw size={17}/>}
          {r.correct?'Верно':r.uncertain?'Сравни с примером':s.retry?'Разберём ещё раз':quiz?'Неверно':'Вернёмся к этой фразе'}</strong>
        {t.kind!=='choice'&&!scene&&<><small>Твой ответ</small><div lang="en">{r.answer}</div></>}
        {(!r.correct||t.kind==='write'||t.kind==='order')&&r.answer!==r.example&&<>
          <small>{r.correct?'Ещё один вариант':'Пример ответа'}</small><div lang="en">{r.example}</div></>}
        <Speak text={r.example}>Послушать</Speak>
        <p>{r.why}</p>
        {r.tip&&<p className="rl-tip"><Lightbulb size={17}/>{r.tip}</p>}
        {r.topic&&<small className="rl-topic">{r.topic}</small>}
        {!r.correct&&r.sheet&&<SheetPeek topic={r.sheet} api={api}/>}
      </div>}
    </section>
  </>
}

export function History({progress:d}:{progress:LessonProgress}){
  if(!d.recent.length)return null
  return <section className="surface rl-history">
    <h3>После перерыва</h3>
    <p>Зачтено с первой попытки</p>
    {d.recent.map((item,i)=><div className="line" key={i}>
      <span>{dateLabel(item.day)} · перерыв {item.gap} дн.</span><b>{item.right} / {item.total}</b>
    </div>)}
  </section>
}

function Results({session:s,start,close,busy,pilot}:{
  session:Session,start:()=>void,close:()=>void,busy:boolean,pilot:boolean
}){
  const totals=Object.values(s.stats)
  const count=totals.reduce((n,x)=>n+x.total,0)
  const right=totals.reduce((n,x)=>n+x.right,0)
  return <>
    <section className="surface rl-results">
      <CircleCheck size={40}/>
      <h2>{s.review?'Повторение завершено':'Занятие завершено'}</h2>
      <p>С первой попытки зачтено {right} из {count}</p>
      {pilot&&(Object.keys(skills) as Skill[]).map(k=>{
        const score=s.stats[k]
        return score&&<div className="line" key={k}>
          <span>{skills[k]}</span><b>{score.right} / {score.total}</b>
        </div>
      })}
      {s.uncertain>0&&<p>Не удалось проверить с первого раза · {s.uncertain}. Эти ответы не считаются ошибками.</p>}
      {count>right&&<p>Со второй попытки зачтено {count-right-s.remainingErrors} из {count-right}. {s.remainingErrors>0&&'Загляни в разбор перед следующей тренировкой.'}</p>}
      {s.recap&&!s.review&&<details open={!pilot}>
        <summary>По видам заданий<ChevronDown size={17}/></summary>
        {(Object.keys(kinds) as Task['kind'][]).map(k=>{
          const n=s.recap?.kinds[k]
          return n&&<div key={k} className="line"><span>{kinds[k]}</span><b>{n.right} / {n.total}</b></div>
        })}
      </details>}
      {!!s.recap?.notes.length&&<details>
        <summary>Разбор ответов · {s.recap.notes.length}<ChevronDown size={17}/></summary>
        {s.recap.notes.map(n=><article key={n.id} className="rl-review-item">
          <small>{n.fixed?'Получилось со второй попытки':n.uncertain?'Нужна сверка':'Стоит повторить'}</small>
          <p>{n.context}</p>
          <small>Первая попытка</small><span lang="en">{n.answer}</span>
          <small>Один из вариантов</small><b lang="en">{n.example}</b>
          <Speak text={n.example}/>
          <p>{n.why}</p>
        </article>)}
      </details>}
      <div className="rl-date">
        <CalendarDays size={20}/>
        <div><b>{s.ready?'Пора повторить':s.due?'Повторение · '+dateLabel(s.due):'Все повторения пройдены'}</b>
          <p>{s.due?'Две фразы без подсказок. '+(s.review&&s.errors?'После ошибки возвращаемся к интервалу в один день.':'Проверим, что получится вспомнить после перерыва.'):'Можно ещё раз пройти практику, когда захочешь.'}</p>
        </div>
      </div>
    </section>
    <History progress={s}/>
    <div className="actions rl-actions">
      <button className="primary" onClick={s.ready?start:close} disabled={busy}>{s.ready?'Повторить':'Готово'}<ArrowRight size={18}/></button>
      {!s.ready&&<button className="link" onClick={start} disabled={busy}><RotateCcw size={16}/>Пройти практику заново</button>}
    </div>
  </>
}

export function RememberLesson({initial,api,close,guide,content}:Props){
  const lessonKey=content?.key??deepKey
  const pilot=lessonKey===deepKey
  const level=content?.code.slice(0,2)??'B2'
  const [s,update]=useState<Session>()
  const theory=content?.theory
  const [page,show]=useState<Page>(!guide&&((initial.started&&!initial.done)||initial.ready)?'practice':theory?'theory':'compare')
  const [checking,check]=useState(false)
  const [busy,wait]=useState(false)
  const [error,fail]=useState('')
  const lock=useRef(false)
  const current=s??initial
  const practicing=page==='practice'&&s&&!s.done
  const guided=practicing&&!s.retry&&s.task?.stage==='guided'
  function focus(next:Page){
    show(next);fail('');window.scrollTo(0,0)
  }
  async function run(action:Action,text?:string){
    if(lock.current)return
    lock.current=true;wait(true);fail('')
    try{
      const data:Session=await api({action,key:lessonKey,token:s?.token,text})
      update(data);focus('practice')
    }catch(e){
      fail(e instanceof Error&&e.name==='Error'?e.message:'Нет связи. Можно вернуться к последнему сохранённому заданию.')
    }finally{lock.current=false;wait(false)}
  }
  function start(){
    if(s&&!s.ready){focus('practice');return}
    void run(current.ready?'lesson_review':'lesson')
  }
  useEffect(()=>{if(page==='practice')start()},[])
  useEffect(()=>hush,[page,s?.token])
  const label=lessonAction(current)
  if(checking)return <Quiz name={lessonKey} title={content!.title} unit={false} api={api} close={passed=>{
    if(passed)close()
    else{check(false);window.scrollTo(0,0)}
  }}/>
  return <div className="grammar rl">
    <header>
      <button className="icon" aria-label="Назад" disabled={busy} onClick={close}><ArrowLeft/></button>
      <div className="title">
        <h1>{practicing?(s.review?'Повторение':'Практика'):content?level+' · Урок '+Number(content.code.slice(2)):'Подробный урок'}</h1>
        <small>{practicing?'Грамматика · '+level:content?content.title:'B2 · Remember doing / to do'}</small>
      </div>
      {practicing&&<button className="link" disabled={busy} onClick={close}>Выйти</button>}
    </header>
    {!practicing&&<nav className={theory?'gr-tabs':'gr-tabs rl-two'} aria-label="Этапы урока">
      {theory&&<button disabled={busy} aria-pressed={page==='theory'} onClick={()=>focus('theory')}>Теория</button>}
      <button disabled={busy} aria-pressed={page==='compare'} onClick={()=>focus('compare')}>Сравни</button>
      <button disabled={busy} aria-pressed={page==='practice'} onClick={start}>{current.done&&!current.ready?'Итог':'Практика'}</button>
    </nav>}
    {error&&<div className="message" role="alert">{error}<button onClick={()=>run('lesson')}>Обновить</button></div>}
    {content&&page!=='practice'&&!current.started&&!current.passed&&<button className="cs-known" disabled={busy} onClick={()=>check(true)}>
      <Zap size={19}/><span><b>Я это знаю</b><small>Пять переводов без теории, и урок засчитан</small></span><ArrowRight size={17}/>
    </button>}
    {theory&&page!=='practice'&&<div hidden={page!=='theory'}>
      <LessonTheory theory={theory} next={()=>focus('compare')} busy={busy}/>
    </div>}
    {page==='theory'?null:page==='compare'?(content&&!pilot?
      <CourseGuide content={content} start={start} label={label} busy={busy} revealed={current.started}/>:
      <RememberGuide start={start} label={label} busy={busy}/>):
      !s?busy&&<p role="status">Загружаем занятие…</p>:s.done?
        <Results pilot={pilot} session={s} start={()=>run(s.ready?'lesson_review':'lesson_restart')} close={close} busy={busy}/>:
        <>
          <Problem key={s.task!.id+'-'+s.index} session={s} send={text=>run('lesson_answer',text)} busy={busy} api={api}/>
          {s.result&&<div className="actions rl-actions">
            <button className="primary" disabled={busy} onClick={()=>run('lesson_next')}>
              {s.index+1===s.total?'Итог':'Дальше'}<ArrowRight size={18}/>
            </button>
          </div>}
          {(guided||s.result)&&<button className="link rl-read" disabled={busy}
            onClick={()=>focus('compare')}>Вернуться к сравнению</button>}
          {!s.result&&<p className="rl-save">После проверки ответ сохранится. Можно выйти и продолжить позже.</p>}
        </>}
  </div>
}
